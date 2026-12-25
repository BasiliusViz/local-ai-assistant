# Новая серверная часть

Отдельный стек рядом со старым (корневой `docker-compose.yml`). Старое не правим,
из `kb/` ничего не импортируем. План — `guides/PLAN-SERVER.md`, команды — `COMMANDS.md`,
что сделано и что дальше — `HANDOFF.md`.

```
OpenCode ──Bearer <токен>──> gate :8020 ─┬─ /kb/mcp          общий токен
                                         ├─ /code-graph/mcp  общий токен
                                         ├─ /cb-graph/mcp    общий токен
                                         └─ /dojo/mcp        свой токен (AppSec)
```

| Папка | Что это |
|---|---|
| `gate/` | nginx: проверяет токен и пересылает к старым контейнерам по их сети Docker |
| `agents/`, `skills/` | субагенты OpenCode и их скиллы; схема — `guides/PLAN-SERVER.md`, раздел 2 |
| `install_opencode.py` | ставит их и дописывает конфиг на машине пользователя (`check`, `install`, `remove`) |
| `eval/` | замер поиска на своих вопросах через MCP; вопросы — в `data/eval/`, не в git |

## Что важно знать

- **Вход `gate` пока не запущен** (ждёт образа nginx), OpenCode и замер ходят на 8010 напрямую.
- **Пока порты 8010–8013 открыты по сети, токен можно обойти**: старые серверы отвечают
  без него. Закрыть их — шаг 1а, правка корневого `docker-compose.yml`, отдельным решением.
- Находки Dojo лежат в общей базе с документами. `kb_search` их не отдаёт
  (`CLOSED_SOURCES` в `server/mcp/kb/retriever.py`), но на сервере это заработает только после
  `docker compose up -d --build kb dojo` из корня. До этого общий токен их открывает.
- Без HTTPS токен идёт по сети открытым текстом.
- Токен один на всех: кто спросил, не видно. Утёк — сменить в `.env`, `docker compose up -d`,
  раздать новый.
- Compose запускать **из папки `server/gate/`**: в корневом `.env` стоит `COMPOSE_PROJECT_NAME`
  старого стека.
- `server/gate/.env` в git не попадает. Токены видны тому, кто может выполнить `docker inspect`.

## Тесты

```bash
python -m pytest server/gate -q -p no:anyio     # нужен Docker, иначе пропустятся
python -m pytest server/eval -q -p no:anyio
python -m pytest pc/test_install_opencode.py -q -p no:anyio
```

Тесты `gate` поднимают настоящий nginx и заглушки в своей временной сети, старый стек
не трогают и образы не скачивают.
