# Выгрузка из источников

Скрипты забирают данные из рабочих систем и кладут их туда, откуда читает индексация. Модель в
этом не участвует: выгрузка идёт по расписанию, служебной учётной записью с правом **только на
чтение**. Что не выгружено, того ассистент не расскажет, — это и есть главная граница доступа.

| Источник | Скрипт | Что получается | Индексация | Подробно |
|---|---|---|---|---|
| Confluence | `confluence/sync.py` | файл `.md` на страницу | `kb.doc_index` | [confluence/README.md](confluence/README.md) |
| Jira Server/DC | `jira/sync.py` | файл `.json` на задачу | `kb.jira_index` | [jira/README.md](jira/README.md) |
| DefectDojo | нет, сразу в базу | — | `kb.dojo_index` | ниже |
| Git | `repos/sync.py` | клоны репозиториев | `kb.code_index` и граф | [repos/README.md](repos/README.md) |

Выгрузка Confluence и Jira работает внутри контейнера `kb`, Git — на самом сервере. `cron.sh` в
каждой папке — один прогон «выгрузить и проиндексировать»; их запускает расписание
(`server/schedule/`). Повторный прогон забирает только изменения; код
переиндексируется целиком.

## DefectDojo

В `.env`: `DOJO_URL`, `DOJO_TOKEN`; ограничить продукты — `DOJO_PRODUCTS`.

```bash
docker compose exec kb python -m kb.dojo --check
```

```bash
docker compose exec kb python -m kb.dojo_index
```
