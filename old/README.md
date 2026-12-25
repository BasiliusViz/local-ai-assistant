# Устаревшее

Здесь лежит то, чем проект пользовался раньше. **Ничего отсюда не запускается и не
импортируется**, пути внутри этих файлов — прежние и сейчас не работают. Хранится для справки
и на случай возврата.

| Что | Почему устарело | Чем заменено |
|---|---|---|
| `windows-server/` | сервер теперь только на Linux | `server/` |
| `continue/` — установка, конфиг, правила, инструкция Jira для Continue | клиент теперь OpenCode | `pc/` |
| `ollama/` — `deploy.sh`, `healthcheck.sh`, `selftest.py`, прокси и проверка шлюза | модель и эмбеддер теперь в vLLM | `server/README.md`, `server/checks/` |
| `webui/` — веб-чат Open WebUI, его nginx, вырезанные сервисы compose | работал через Ollama, отложен | — |
| `kb/reranker.py` | по замеру прибавил один вопрос из 15 и стоил 48 секунд на запрос | — |
| `kb/expander.py` — переформулировка запроса | шла через Ollama, была выключена | вернуть можно после замера в `server/eval/` |
| `kb/eval.py`, `corpus/`, `testdocs/` | замер на чужой книге о Git | `server/eval/` |
| `kb/dojo_tool_eval.py`, `tool_call_test.py`, `smoke_client.py`, `auth_probe.py` | проверки под Continue и Ollama | `server/checks/` |
| `code/mcp_prefix.py` и его тест | прослойка над Graphify, граф релиза в неё не помещался | `server/graph/graph_server.py` |
| `commands/` — прежние команды по шагам: проверки через Continue, запуск агентов, настройка Jira | живое перенесено | README своей папки: `server/`, `pc/` |
| `vllm/` — план и команды переезда на vLLM | переезд закончен | `server/README.md` |
| `guides/` — развёртывание, ручные проверки, прежняя спецификация агентов | описывают прежний стек | `server/README.md`, `pc/README.md` |
