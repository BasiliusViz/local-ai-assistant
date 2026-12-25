"""Поиск по коллекции knowledge в Qdrant.

Отдаёт результат уже в том виде, в каком его удобно читать модели:
человекочитаемые поля, никаких UUID точек и внутренних идентификаторов.

Зовёт kb/server.py — инструмент kb_search.
"""

import logging
from dataclasses import dataclass, field

from qdrant_client import QdrantClient, models

from kb import config
from kb.embedder import embed

log = logging.getLogger(__name__)


class SearchError(RuntimeError):
    """Искать нельзя; текст уходит модели, поэтому в нём сказано, что исправить."""
    pass


@dataclass
class Hit:
    text: str
    title: str
    source: str
    source_id: str
    space: str
    url: str
    updated_at: str
    score: float
    chunk_idx: int = 0

    def as_dict(self, detailed: bool = False) -> dict:
        """concise отдаёт минимум: текст и откуда он. detailed — всё."""
        if not detailed:
            # Текст целиком, без обрезки: она экономила копейки контекста
            # (5 чанков по 1500 символов против окна в 32K), зато модель
            # копировала обрубок в ответ вместе с многоточием и обрывала
            # фразу на полуслове. concise/detailed различаются метаданными.
            #
            # location отдаём и в кратком режиме: без кликабельной ссылки
            # ответ по внутренней документации нечем проверить. Для Confluence
            # тут будет URL страницы, для локальных файлов - путь
            return {
                "text": self.text,
                "document": self.source_id,
                "location": self.url,
            }
        return {
            "text": self.text,
            "title": self.title,
            "source": self.source,
            "document": self.source_id,
            "space": self.space,
            "location": self.url,
            "updated": self.updated_at,
            "chunk": self.chunk_idx,
            "score": round(self.score, 4),
        }


@dataclass
class SearchResult:
    hits: list[Hit] = field(default_factory=list)
    dropped: int = 0


_client: QdrantClient | None = None


def client() -> QdrantClient:
    """Подключение к Qdrant, одно на процесс."""
    global _client
    if _client is None:
        _client = QdrantClient(url=config.QDRANT_URL, timeout=int(config.HTTP_TIMEOUT))
    return _client


def known_values(field_name: str) -> list[str]:
    """Какие значения реально есть в базе — для внятных сообщений об ошибках."""
    try:
        res = client().facet(
            collection_name=config.COLLECTION, key=field_name, limit=50
        )
        return sorted(str(h.value) for h in res.hits)
    except Exception as e:  # фасеты есть не во всех версиях Qdrant
        log.debug("facet по %s не сработал: %s", field_name, e)
        return []


# Источники, которые kb_search не показывает, пока их не попросили явно.
# У задач Jira и находок DefectDojo есть свои инструменты с фильтрами по
# полям, а лежат они в общей коллекции — без этого исключения поиск по
# документации возвращал бы вперемешку регламенты, тикеты и уязвимости, и на
# вопрос про Jira модель получала бы ответ из Confluence.
OWN_TOOL_SOURCES = ("jira", "dojo")
# Эти kb_search не отдаёт никогда, даже по source_filter: находки DefectDojo
# видит только AppSec, у dojo_findings свой порт и свой токен (server/gate)
CLOSED_SOURCES = ("dojo",)


def _build_filter(source: str | None, space: str | None) -> models.Filter:
    must = []
    must_not = [
        models.FieldCondition(
            key="source", match=models.MatchAny(any=list(CLOSED_SOURCES))
        )
    ]
    if source:
        must.append(
            models.FieldCondition(key="source", match=models.MatchValue(value=source))
        )
    else:
        must_not.append(
            models.FieldCondition(
                key="source", match=models.MatchAny(any=list(OWN_TOOL_SOURCES))
            )
        )
    if space:
        must.append(
            models.FieldCondition(key="space", match=models.MatchValue(value=space))
        )
    return models.Filter(must=must, must_not=must_not)


def _nearest(query: str, limit: int, flt) -> list:
    """Ближайшие по смыслу куски, лучший первым. Порог здесь не применяется."""
    return client().query_points(
        collection_name=config.COLLECTION,
        query=embed(query),
        using=config.DENSE_VECTOR,
        query_filter=flt,
        limit=limit,
        with_payload=True,
    ).points


def _to_hit(point) -> Hit:
    pl = point.payload or {}
    return Hit(
        text=pl.get("text", ""),
        title=pl.get("title", ""),
        source=pl.get("source", ""),
        source_id=pl.get("source_id", ""),
        space=pl.get("space", ""),
        url=pl.get("url", ""),
        updated_at=pl.get("updated_at", ""),
        chunk_idx=pl.get("chunk_idx", 0),
        score=point.score,
    )


def qdrant_alive() -> bool:
    """Отвечает ли вообще Qdrant.

    Нужно, чтобы отличать «данные не проиндексированы» от «база недоступна».
    Проверки наличия данных гасят исключения и в обоих случаях возвращают
    «нет», а это разные проблемы: в первой надо запустить индексацию, во
    второй — поднять контейнер. Неверная подсказка тут дороже её отсутствия.
    """
    try:
        client().get_collections()
        return True
    except Exception as e:
        log.debug("Qdrant не отвечает: %s", e)
        return False


def collection_ready() -> bool:
    """Есть ли коллекция. На свежем развёртывании её ещё нет."""
    try:
        return client().collection_exists(config.COLLECTION)
    except Exception as e:
        log.debug("не удалось проверить коллекцию: %s", e)
        return False


def search(
    query: str,
    top_k: int = config.DEFAULT_TOP_K,
    source: str | None = None,
    space: str | None = None,
) -> SearchResult:
    """Куски документов по смыслу. Ниже порога MIN_SCORE не отдаёт, их число — в dropped."""
    if not query or not query.strip():
        raise SearchError("Пустой запрос: нужен вопрос на естественном языке.")

    # Коллекция создаётся при первой индексации. Без этой проверки поиск
    # падал с невнятной ошибкой Qdrant вместо понятного объяснения
    if not collection_ready():
        raise SearchError(
            f"Коллекция «{config.COLLECTION}» ещё не создана — документы не "
            "проиндексированы. Положите их в каталог DOCS_DIR и выполните: "
            "docker compose exec kb python -m kb.doc_index /docs/<папка> "
            "--source <имя источника>"
        )

    top_k = max(1, min(top_k, config.MAX_TOP_K))

    # Фильтры проверяем заранее: пустой ответ из-за опечатки в источнике
    # неотличим от «ничего не нашлось», а это разные проблемы.
    if source in CLOSED_SOURCES:
        raise SearchError(
            f"Источник '{source}' через kb_search недоступен: у него свой инструмент."
        )
    if source:
        available = known_values("source")
        if available and source not in available:
            # В подсказке не перечисляем источники со своим инструментом:
            # предложить модели source_filter="jira" — значит подтолкнуть её
            # искать задачи не тем инструментом, от чего мы и уходили
            offered = [s for s in available if s not in OWN_TOOL_SOURCES]
            raise SearchError(
                f"Источника '{source}' в базе нет. "
                + (
                    f"Доступные: {', '.join(offered)}."
                    if offered
                    else "Документы ещё не проиндексированы."
                )
            )
    if space:
        available = known_values("space")
        if available and space not in available:
            raise SearchError(
                f"Пространства '{space}' в базе нет. "
                f"Доступные: {', '.join(available)}."
            )

    # Порог отсекает мусор: векторный поиск возвращает что-то всегда
    points = _nearest(query, top_k, _build_filter(source, space))
    hits = [_to_hit(p) for p in points if p.score >= config.MIN_SCORE]
    dropped = len(points) - len(hits)

    if dropped:
        log.info("отсеяно по порогу %.2f: %d из %d", config.MIN_SCORE, dropped, len(points))

    return SearchResult(hits=hits, dropped=dropped)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    questions = [
        "как откатить деплой платёжного шлюза?",
        "какие требования к паролям и хранению секретов?",
        "что делать новому сотруднику в первый день?",
    ]

    for q in questions:
        print(f"\n{'=' * 70}\nВОПРОС: {q}\n{'=' * 70}")
        for i, h in enumerate(search(q, top_k=3).hits, 1):
            snippet = " ".join(h.text.split())[:90]
            print(f"[{i}] {h.score:.3f}  {h.source_id}")
            print(f"    {snippet}…")

    print(f"\nИсточники в базе: {known_values('source')}")
    print(f"Пространства:     {known_values('space')}")

    print("\nПроверка ошибки на несуществующем источнике:")
    try:
        search("тест", source="jira")
    except SearchError as e:
        print(f"  {e}")
