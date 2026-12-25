"""MCP-сервер поиска по внутренней базе знаний.

Запуск (streamable-http, порт 8010):
    .venv\\Scripts\\python.exe -m kb.server

Только чтение: писать в базу может индексатор, но не модель. Иначе
ассистент начнёт «запоминать» собственные галлюцинации в корпоративную вики.
"""

import logging
import os
import sys

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from kb import code_retriever, config, jira_live, jira_retriever
from kb.code_index import CB_COLLECTION, CODE_COLLECTION
from kb.embedder import EmbedError
from kb.jira_retriever import JiraSearchError
from kb.retriever import SearchError, known_values, qdrant_alive, search

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("kb")

HOST = os.getenv("KB_HOST", "0.0.0.0")
PORT = int(os.getenv("KB_PORT", "8010"))

mcp = MCPServer(
    "knowledge-base",
    instructions=(
        "Поиск по внутренним данным компании на русском языке: документация "
        "(kb_search), исходный код (code_search), код релиза CB18.5 "
        "(cb_search), задачи Jira: снимок и поиск по смыслу (jira_search), "
        "живая Jira по JQL (jira_query). "
        "Инструменты вызываются только по явной просьбе, у каждого своё "
        "условие — оно описано в самом инструменте."
    ),
)


@mcp.tool(
    # readOnlyHint: инструмент только читает, ничего не меняет —
    # клиент может не спрашивать подтверждения на каждый вызов
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
)
def kb_search(
    query: str,
    top_k: int = config.DEFAULT_TOP_K,
    source_filter: str | None = None,
    space_filter: str | None = None,
    response_format: str = "concise",
) -> dict:
    """Ищет ответ во внутренней базе знаний компании.

    В базе лежит внутренняя документация на русском языке: регламенты выкатки
    сервисов, требования безопасности, инструкции по онбордингу, описания
    процессов. Это закрытая информация, которой нет в интернете.

    ВЫЗЫВАЙ ТОЛЬКО ПО ЯВНОЙ ПРОСЬБЕ. Явная просьба — это ОБРАЩЕНИЕ К ТЕБЕ:
    «поищи в базе», «посмотри в документации», «найди в вики», «проверь по
    регламенту», либо слово «mcp» в сообщении.

    Просто вопрос про внутренние процессы просьбой НЕ является. «Какие
    требования к секретам?» — вопрос, инструмент не вызывать. «Поищи в базе
    требования к секретам» — просьба, вызывать. Разница в глаголе-обращении.

    НАЗВАНИЕ ИСТОЧНИКА — ТОЖЕ ЯВНАЯ ПРОСЬБА. «Что у меня в конфлюэнсе про
    дежурство», «есть в вики что-нибудь про отпуска», «посмотри в confluence» —
    человек назвал, где искать, глагол уже не нужен. Вызывай и ставь
    source_filter по названному источнику: конфлюэнс, вики, wiki, confluence —
    это source_filter="confluence".

    Описания репозиториев и папок кода, написанные моделью, — источник
    "code-summaries". «Что делает репозиторий X», «где у нас отвечают за Y»,
    «из чего состоит сервис» — source_filter="code-summaries"; потом за
    подробностями — code_search.

    Если такого источника в базе нет, инструмент вернёт ошибку со списком
    доступных — возьми из него подходящий и позови ещё раз, а не отвечай, что
    ничего не нашлось.

    Если не уверен — не вызывай, ответь своими знаниями и предложи поискать
    в базе, если нужно.

    Когда просьба есть — ищи по внутренней документации: регламенты, процессы,
    доступы, требования, принятые практики. Если по первому ответу картина
    неполная, сделай ещё несколько узких запросов вместо одного широкого.

    НЕ вызывай для общих вопросов о программировании, публичных технологиях
    и всего, что не относится к внутренней кухне компании: там база бесполезна.

    НЕ ВЫЗЫВАЙ ДЛЯ ВОПРОСОВ ПРО ИСХОДНЫЙ КОД. «Где в коде...», «в каком файле
    реализовано», «куда править», «как написана эта функция» — это к
    инструменту code_search, он ищет по самому коду. Здесь лежат только
    тексты документации, кода в них нет.

    НЕ ВЫЗЫВАЙ, ЕСЛИ В СООБЩЕНИИ ЕСТЬ СЛОВО «jira». Задачи, тикеты, номера
    вида ABC-123, вопросы «что на ком», «в каком статусе» — это jira_search.
    Задач здесь нет вовсе: этот инструмент их не видит, и на вопрос про Jira
    вернёт похожий по словам текст из документации — то есть неверный ответ.

    Формулируй query как обычный вопрос на естественном языке, а не набор
    ключевых слов: поиск семантический, ему нужен смысл, а не термины.

    Args:
        query: вопрос на естественном языке, например
            "как откатить деплой платёжного шлюза"
        top_k: сколько фрагментов вернуть, 1-25. По умолчанию 8
        source_filter: ограничить источником (например "local", "confluence").
            Без него ищет везде
        space_filter: ограничить пространством или разделом. Без него ищет везде
        response_format: "concise" (по умолчанию) — обрезанный текст и ссылка,
            экономит контекст. "detailed" — полный текст фрагмента, дата
            обновления, релевантность. Начинай с concise, переходи на detailed,
            только если краткого не хватило

    Returns:
        found: сколько фрагментов найдено, results: список фрагментов. У каждого
        фрагмента есть text (содержимое), document (имя документа) и location
        (путь или ссылка).

        ОБЯЗАТЕЛЬНО заверши ответ строкой "Источник: <document> (<location>)",
        перечислив все документы, которые использовал. Ответ по внутренней
        документации без ссылки бесполезен — его нельзя проверить.
    """
    detailed = response_format == "detailed"

    try:
        result = search(query, top_k=top_k, source=source_filter, space=space_filter)
    except SearchError as e:
        return {"error": str(e)}
    except EmbedError as e:
        return {"error": str(e)}

    if not result.hits:
        if result.dropped:
            # Нашлось, но всё ниже порога релевантности: вопрос не про
            # внутреннюю кухню компании. Прямо говорим модели не выдумывать.
            return {
                "found": 0,
                "results": [],
                "hint": (
                    "В базе знаний нет ничего по этому вопросу — похоже, он не "
                    "про внутреннюю документацию компании. Отвечай своими "
                    "знаниями и не ссылайся на базу."
                ),
            }
        hint = "В базе ничего похожего нет."
        if source_filter or space_filter:
            hint += " Попробуй без фильтров: возможно, документ в другом разделе."
        else:
            hint += " Попробуй переформулировать вопрос другими словами."
        return {"found": 0, "results": [], "hint": hint}

    # Готовая строка цитирования на верхнем уровне: если оставить пути только
    # внутри фрагментов, модель ленится их собирать и теряет ссылку.
    # Так ей остаётся скопировать готовое.
    seen: dict[str, str] = {}
    for h in result.hits:
        # Прямые слеши: обратные при передаче через JSON удваиваются
        # и в ответе модели вылезает C:\\Users\\... Для http-ссылок
        # (Confluence) замена ничего не меняет
        seen.setdefault(h.source_id, h.url.replace("\\", "/"))
    citation = "Источник: " + "; ".join(f"{doc} ({loc})" for doc, loc in seen.items())

    return {
        "found": len(result.hits),
        "results": [h.as_dict(detailed=detailed) for h in result.hits],
        "citation": citation,
        "citation_instruction": (
            "Заверши ответ строкой источников. Возьми её из поля citation, но "
            "оставь только те документы, из которых действительно взял ответ — "
            "лишние вычеркни. Путь в скобках сохраняй целиком, не сокращай до "
            "имени файла. Это обычная строка текста: НЕ оборачивай её в блок "
            "кода, не ставь обратные кавычки и не помечай как код."
        ),
    }


@mcp.tool(
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
)
def code_search(
    query: str,
    top_k: int = 8,
    repo_filter: str | None = None,
    response_format: str = "concise",
) -> dict:
    """ПОИСК ПО ИСХОДНОМУ КОДУ: где что реализовано и куда править.

    ЭТОТ инструмент, а не kb_search, отвечает на любые вопросы со словами
    «в коде», «в каком файле», «куда править», «как реализовано», «есть ли
    функция». kb_search ищет по текстам документации, кода там нет.

    Отвечает на вопросы «где у нас сделано X», «есть ли уже функция для Y»,
    «в каком файле менять, чтобы добавить Z». Возвращает файл, номер строки и
    сам фрагмент кода — то есть конкретное место, откуда начинать работу.

    Ищет ПО СМЫСЛУ, а не по имени: описывай задачу словами, как объяснил бы
    коллеге («ограничение частоты запросов к API», «повторные попытки при
    сетевых ошибках»), а не пытайся угадать имя функции.

    ВЫЗЫВАЙ ТОЛЬКО ПО ЯВНОЙ ПРОСЬБЕ. Явная просьба — это ОБРАЩЕНИЕ К ТЕБЕ:
    «посмотри в коде», «найди в репозитории», «поищи», «проверь по коду», либо
    слово «mcp» в сообщении.

    Просто вопрос про код просьбой НЕ является. «Где в коде обрабатываются
    куки?» — вопрос, инструмент не вызывать. «Посмотри в коде, где
    обрабатываются куки» — просьба, вызывать. Разница в глаголе-обращении.

    Если не уверен — не вызывай, ответь своими знаниями и предложи посмотреть
    в коде, если нужно.

    НЕ вызывай для вопросов про регламенты и процессы — для них есть
    kb_search. И не вызывай для общих вопросов о языке или библиотеках.

    Код релиза CB18.5 здесь НЕ лежит: «в релизе», «CB», «18.5» — это
    cb_search.

    Если нужно узнать, КТО ВЫЗЫВАЕТ найденную функцию и что сломается при
    изменении — после этого инструмента используй инструменты графа кода
    (get_neighbors, query_graph).

    Args:
        query: описание того, что ищешь, обычными словами
        top_k: сколько фрагментов вернуть, 1-25. По умолчанию 8
        repo_filter: ограничить одним репозиторием. Без него ищет по всем
        response_format: "concise" (по умолчанию) — первые два фрагмента
            целиком, остальные — начало; "detailed" — все целиком

    Returns:
        found и results: для каждого найденного — location вида
        репозиторий/файл.py:42, символ, сигнатура и код.
        В ответе ОБЯЗАТЕЛЬНО указывай location: без него человек не найдёт
        место в коде.
    """
    return _search_code(
        query, top_k, repo_filter, response_format,
        collection=CODE_COLLECTION,
        build_hint="python -m kb.code_index <каталог с репозиториями>",
    )


@mcp.tool(
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
)
def cb_search(
    query: str,
    top_k: int = 8,
    repo_filter: str | None = None,
    response_format: str = "concise",
) -> dict:
    """ПОИСК ПО КОДУ РЕЛИЗА CB18.5: где что реализовано в релизе.

    Код релиза лежит ОТДЕЛЬНО от остального кода. Вызывай этот инструмент,
    только если в сообщении есть слово «релиз» («в релизе», «по релизу»),
    «CB» или «18.5»: «посмотри в релизе, где проверяется лицензия». Без
    этих слов про код — code_search, а не этот.

    Спрашивают и про релиз, и про «наш» код сразу («сравни, как сделано у нас
    и в релизе») — вызови оба: cb_search и code_search.

    Ищет ПО СМЫСЛУ, а не по имени: описывай задачу словами, как объяснил бы
    коллеге, а не пытайся угадать имя функции.

    Кто вызывает найденную функцию и что сломается при изменении — после
    этого инструмента инструменты графа релиза (cb_get_neighbors,
    cb_query_graph), а не общего графа.

    Args:
        query: описание того, что ищешь, обычными словами
        top_k: сколько фрагментов вернуть, 1-25. По умолчанию 8
        repo_filter: ограничить одним репозиторием релиза. Без него — по всем
        response_format: "concise" (по умолчанию) — первые два фрагмента
            целиком, остальные — начало; "detailed" — все целиком

    Returns:
        found и results: для каждого найденного — location вида
        репозиторий/файл:42, символ, сигнатура и код.
        В ответе ОБЯЗАТЕЛЬНО указывай location и что это код релиза.
    """
    return _search_code(
        query, top_k, repo_filter, response_format,
        collection=CB_COLLECTION,
        build_hint="./update-cb.sh на сервере",
    )


def _search_code(
    query: str,
    top_k: int,
    repo_filter: str | None,
    response_format: str,
    collection: str,
    build_hint: str,
) -> dict:
    """Общее тело code_search и cb_search: различаются только коллекцией."""
    if not code_retriever.available(collection):
        return {
            "error": (
                f"Индекс {collection} не создан. Он строится командой {build_hint}"
            )
        }

    if repo_filter:
        known = code_retriever.repos(collection)
        if known and repo_filter not in known:
            return {
                "error": (
                    f"Репозитория '{repo_filter}' в индексе нет. "
                    f"Доступные: {', '.join(known)}."
                )
            }

    try:
        hits = code_retriever.search(
            query, top_k=top_k, repo=repo_filter, collection=collection
        )
    except Exception as e:
        return {"error": f"Поиск по коду не удался: {e}"}

    if not hits:
        return {
            "found": 0,
            "results": [],
            "hint": (
                "В индексе кода ничего похожего нет. Возможно, этот репозиторий "
                "не проиндексирован, либо стоит описать задачу другими словами."
            ),
        }

    detailed = response_format == "detailed"
    return {
        "found": len(hits),
        "results": code_retriever.shape(hits, detailed),
        "citation_instruction": (
            "Для каждого фрагмента указывай его location (файл и строку) — "
            "это ответ на вопрос «куда идти править»."
        ),
    }


@mcp.tool(
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
)
def jira_search(
    query: str | None = None,
    person: str | None = None,
    role: str = "assignee",
    project: str | None = None,
    status: str | None = None,
    issue_key: str | None = None,
    epic: str | None = None,
    sprint: str | None = None,
    field: str | None = None,
    field_value: str | None = None,
    top_k: int = 5,
    response_format: str = "concise",
    offset: int = 0,
) -> dict:
    """ЗАДАЧИ JIRA: кто над чем работает и что в каком статусе.

    ВЫЗЫВАЙ ТОЛЬКО ЕСЛИ В СООБЩЕНИИ ЕСТЬ СЛОВО «jira» («@jira», «жира»,
    «джира»). Это единственное условие, и оно жёсткое. Вопрос «чем занят
    Иванов» без этого слова — не повод вызывать инструмент: ответь, что можешь
    посмотреть в Jira, если попросят. «@jira чем занят Иванов» — вызывай.

    В индексе лежат задачи ОДНОЙ КОМАНДЫ из нескольких проектов: заголовки,
    описания и комментарии. Чужих проектов там нет — если задача не нашлась,
    возможно, она просто вне охвата, а не отсутствует в Jira.

    Как задавать вопрос. Человек, проект и статус — это ФИЛЬТРЫ, их надо
    класть в отдельные аргументы, а не в query:
      «@jira что на Иванове»            -> person="Иванов"
      «@jira что открыто в DEVSEC»      -> project="DEVSEC", status="открытые"
      «@jira задачи Петрова про импорт» -> person="Петров", query="импорт"
      «@jira где обсуждали дедупликацию» -> query="дедупликация"
      «@jira что там с DEVSEC-412»      -> issue_key="DEVSEC-412"
      «@jira задачи эпика Импорт»       -> epic="Импорт"
      «@jira что в текущем спринте»     -> sprint="текущий"
      «@jira что в спринте 42 на Петрове» -> sprint="42", person="Петров"
      «@jira задачи стрима заказчика Розница»
                                        -> field="Стрим заказчика", field_value="Розница"
      «@jira какие бывают стримы заказчика» -> field="Стрим заказчика" (без значения)
    Если положить фамилию в query, поиск будет искать её в ТЕКСТЕ задач, а там
    её нет: исполнитель хранится отдельным полем. Это главная ошибка. То же с
    эпиком, спринтом, компонентом, версией и любым другим полем задачи.

    query нужен, только когда в вопросе есть смысловая часть — про что задача.
    Для «какие задачи на человеке» query не нужен вовсе: вернутся последние
    изменённые, а это и требуется.

    ДАННЫЕ — СНИМОК, а не живая Jira: статусы верны на дату из поля updated.
    Всегда показывай номер задачи и эту дату, чтобы человек мог проверить.

    Args:
        query: о чём задача, обычными словами. Без фамилий и статусов
        person: фамилия или логин человека. Можно неполно: «Иванов»
        role: "assignee" (исполнитель, по умолчанию) или "reporter" (автор)
        project: ключ проекта, например "DEVSEC"
        status: название статуса как в Jira, либо «открытые» / «закрытые»
        issue_key: номер конкретной задачи, например "DEVSEC-412". Когда он
            задан, остальные условия не нужны. Номер НИКОГДА не кладут в query:
            там он ищется по смыслу и не находится
        epic: эпик — номер ("DEVSEC-100") или название, можно неполное
        sprint: спринт — название или номер ("42"), либо "текущий"
        field: любое другое поле задачи: "Стрим заказчика", "Компоненты",
            "Исправить в версиях", "Приоритет", "Тип", "Метки" и свои поля
            компании. Без field_value вернёт список значений этого поля
        field_value: значение поля field, можно неполное
        top_k: сколько задач вернуть, по умолчанию 5, максимум 10
        offset: пропустить столько первых задач — для «покажи ещё»: бери
            next_offset из прошлого ответа. Всего не больше 100
        response_format: "concise" (по умолчанию) — список строками «ссылка |
            название». "detailed" — плюс тип, приоритет, автор и
            фрагмент текста, по которому задача нашлась

    Returns:
        found и results: список задач. В ответе ОБЯЗАТЕЛЬНО указывай номер
        задачи и ссылку — без них человеку не с чем идти в Jira.
    """
    if not jira_retriever.available():
        if not qdrant_alive():
            return {
                "error": (
                    f"База поиска ({config.QDRANT_URL}) не отвечает — не "
                    "работают ни задачи, ни документация. Проверьте, что "
                    "контейнер qdrant поднят: docker compose ps"
                )
            }
        return {
            "error": (
                "Задачи Jira не проиндексированы. Выгрузка: python jira/sync.py, "
                "затем docker compose exec kb python -m kb.jira_index /docs/jira"
            )
        }

    k = max(1, min(int(top_k or 5), 10))
    start = max(0, min(int(offset or 0), 99))
    try:
        # Поле без значения — вопрос «какие бывают», а не выборка задач
        if field and not field_value:
            catalog = jira_retriever.field_catalog()
            name = jira_retriever.resolve_field(field, catalog)
            counts = catalog.get(name, {})
            return {
                "field": name,
                "values": sorted(counts, key=lambda v: -counts[v])[:100],
                "hint": "Задачи с нужным значением: тот же вызов с field_value.",
            }
        result = jira_retriever.search_issues(
            query=query,
            person=person,
            role=role,
            project=project,
            status=status,
            issue_key=issue_key,
            top_k=min(start + k, 100),
            epic=epic,
            sprint=sprint,
            field=field,
            field_value=field_value,
        )
        # Поиск по смыслу без страниц: берём первые start+k и отрезаем начало
        more = len(result.issues) == min(start + k, 100) and start + k < 100
        issues, applied = result.issues[start:], result.applied
    except JiraSearchError as e:
        # Не ошибка выполнения, а разъяснение: модель может исправить запрос
        # и позвать снова. Поэтому текст пишем ей, а не в лог
        return {"error": str(e)}
    except EmbedError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Поиск по задачам не удался: {e}"}

    if not issues:
        hint = "Под эти условия задач нет."
        if query and (person or project or status or epic or sprint or field):
            hint += (
                " Возможно, дело в query: попробуй без него — фильтров может "
                "быть достаточно."
            )
        return {"found": 0, "results": [], "applied_filters": applied, "hint": hint}

    detailed = response_format == "detailed"
    # Ответ ужимается тем же бюджетом, что и у jira_query: иначе вместе с
    # правилами и описаниями инструментов он не влезает в окно модели
    # Все найденные одной ссылкой в Jira. Место под неё вычитаем из бюджета
    base = jira_live._base_url([{"url": i.url} for i in issues])
    link = jira_live.keys_link(base, [i.key for i in issues]) if len(issues) > 1 else ""
    out = jira_live.trim_list({
        "found": len(issues),
        "results": [i.as_dict(detailed=detailed) for i in issues],
        # Что реально применилось. Молчаливый фильтр — самая частая причина
        # «нашлось не то»: под «Иванов» мог подставиться другой Иванов, а
        # «открытые» превратиться в набор колонок конкретного проекта
        "applied_filters": applied,
        "citation_instruction": (
            "Для каждой задачи указывай её номер и ссылку. Данные — снимок "
            "индекса: если статус важен, добавь «по данным на <updated>». "
            "Если в applied_filters подставилось не то, что просил человек "
            "(например другой однофамилец) — скажи об этом, а не делай вид, "
            "что нашёл именно запрошенное."
        ),
    }, "results", jira_live.MAX_CHARS - jira_live.MORE_RESERVE - len(link),
        compact=not detailed)
    shown = len(out["results"])
    if start:
        out["offset"] = start
    if more or shown < len(issues):
        out["next_offset"] = start + shown
        out["next_step"] = jira_live.more_hint(
            start, shown, None if more else start + len(issues))
    if link and (out.get("truncated") or out.get("format") or more):
        out["jira_link"] = link
    return out


@mcp.tool(
    # openWorldHint: ходит в живую Jira, а не в свой индекс. Только GET
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True),
)
def jira_query(
    jql: str | None = None,
    issue_key: str | None = None,
    count_only: bool = False,
    max_results: int = jira_live.DEFAULT_RESULTS,
    response_format: str = "concise",
    offset: int = 0,
) -> dict:
    """ЖИВАЯ JIRA по JQL: точные выборки, подсчёт, статус прямо сейчас.

    ВЫЗЫВАЙ ТОЛЬКО ЕСЛИ В СООБЩЕНИИ ЕСТЬ СЛОВО «jira» («@jira», «жира»,
    «джира») — как и jira_search.

    Чем отличается от jira_search. jira_search — снимок задач за последние
    недели и поиск ПО СМЫСЛУ («где обсуждали похожее»). jira_query — запрос
    в живую Jira: точные условия, без поиска по смыслу. Бери jira_query, когда:
      - нужно ПОСЧИТАТЬ: «сколько багов Critical в DEVSEC» -> count_only=True
      - нужен статус ПРЯМО СЕЙЧАС: «что с DEVSEC-412» -> issue_key="DEVSEC-412"
      - задачи СТАРЫЕ, вне снимка: «что закрыли в DEVSEC в 2024»
      - условие из нескольких точных полей: тип, приоритет, даты, версии
      - jira_search ничего не нашёл, а задача точно должна быть
    Для «где обсуждали X», «похожие проблемы» — jira_search, не этот.

    Пиши только УСЛОВИЕ JQL: рамки проектов подставляются сами. Здесь ВСЕ
    задачи проектов, без фильтра по команде и сроку, — в отличие от
    jira_search. Примеры:
      issuetype = Bug AND priority in (Critical, Blocker) AND statusCategory != Done
      assignee = "i.ivanov" AND statusCategory != Done ORDER BY priority DESC
      sprint in openSprints() AND project = DEVSEC
      resolved >= "2024-01-01" AND resolved < "2025-01-01"
      text ~ "импорт выписок"
      fixVersion = "2.0" AND statusCategory = Done
    Эпик ПО СМЫСЛУ («эпик про нейросети»): JQL ищет слова, а не смысл, поэтому
      1) возьми список: issuetype = Epic AND statusCategory != Done
         (если вопрос про старый — без statusCategory, max_results=50);
      2) сам выбери подходящий по названию: «KK LLM v3» — это про нейросети;
      3) его задачи: "Epic Link" = <номер эпика>.
      Если эпиков больше, чем вернулось (total), сузь по project или
      попробуй summary ~ "<слово>"; не нашёл — jira_search с epic=.
    Подсказки:
      - «не закрытые» — statusCategory != Done: названия статусов в проектах
        разные, категория одна
      - НЕ используй currentUser(): это учётка сервиса, а не тот, кто спросил
      - исполнителя пиши логином; если знаешь только фамилию — сначала
        jira_search с person, оттуда возьми логин
      - месяцы в датах — заглавная M (-3M), строчная m — минуты
      - функции — только встроенные (openSprints, membersOf, startOfMonth...);
        issueFunction и функции плагинов не работают
      - задачи указывай номером (DEVSEC-412), не числовым id
      - если Jira вернула ошибку JQL — исправь условие по её тексту и позови снова

    Args:
        jql: условие JQL, можно с ORDER BY в конце. Пусто — последние
            изменённые задачи
        issue_key: номер одной задачи ("DEVSEC-412"): полная карточка с
            описанием и последними комментариями. Тогда jql не нужен
        count_only: True — вернуть только число задач под условие
        max_results: сколько задач вернуть, по умолчанию и максимум 10 (список
            эпиков — до 50). Остальные — через offset, когда человек попросит
        offset: с какой задачи начать — для «покажи ещё»: бери next_offset
            из прошлого ответа. jira_link в ответе — весь список в самой Jira
        response_format: "concise" (по умолчанию) — список строками «ссылка |
            название», одна задача — карточкой. "detailed" — плюс тип, автор, эпик,
            спринты, версии, метки и начало описания

    Returns:
        total — сколько задач под условие всего (может быть больше, чем
        вернулось), issues — задачи, jql — что на самом деле ушло в Jira.
    """
    if not jira_live.available():
        return {
            "error": (
                "Живые запросы к Jira не настроены: нужны JIRA_URL, JIRA_TOKEN "
                "(или JIRA_USER), JIRA_PROJECTS и JIRA_LIVE=1 в .env. "
                "Пока можно искать по индексу — jira_search."
            )
        }
    try:
        result = jira_live.query(
            jql=jql or "",
            issue_key=issue_key,
            count_only=count_only,
            max_results=max_results,
            detailed=response_format == "detailed",
            offset=offset,
        )
    except jira_live.JiraLiveError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Запрос к Jira не удался: {e}"}

    if count_only:
        return result
    if not result["issues"]:
        result["hint"] = (
            "Под это условие задач нет. Проверь имена полей и значения — "
            "или попробуй jira_search, если вопрос по смыслу."
        )
        return result
    result["citation_instruction"] = (
        "Для каждой задачи указывай номер и ссылку. Данные живые, на момент "
        "запроса. Если total больше, чем вернулось, — скажи об этом."
    )
    return result


def main() -> None:
    sources = known_values("source") or ["(база пуста)"]
    log.info("База знаний: коллекция %s, источники: %s", config.COLLECTION, sources)
    if jira_retriever.available():
        log.info("Задачи Jira: проекты %s", jira_retriever.values("project"))
    if jira_live.available():
        log.info("Живая Jira (jira_query): %s", ", ".join(jira_live.projects()))
    log.info("MCP streamable-http на http://%s:%s/mcp", HOST, PORT)
    # stateless_http: без него сервер выдаёт session-id и требует его в каждом
    # запросе, а клиент может его не сохранить — отсюда "Session not found" после
    # любого перезапуска сервера. Поиск и так не имеет состояния между вызовами.
    # json_response: обычный JSON вместо потока SSE, клиенты переваривают надёжнее.
    mcp.run(
        transport="streamable-http",
        host=HOST,
        port=PORT,
        stateless_http=True,
        json_response=True,
    )


if __name__ == "__main__":
    main()
