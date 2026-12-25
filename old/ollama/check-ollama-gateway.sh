#!/usr/bin/env bash
# УСТАРЕЛО: стек перешёл с Ollama на vLLM. Вместо него — server/README.md и server/checks/
# Какие пути API Ollama пропускает шлюз — перед установкой Open WebUI.
#
#     ./check-ollama-gateway.sh
#
# Open WebUI ходит в Ollama не только за ответом модели: список моделей
# (/api/tags), версия (/api/version), загруженные модели (/api/ps), описание
# модели (/api/show). Если шлюз пускает только /api/chat и /api/embed,
# список моделей в Open WebUI будет пустым.
#
# Только чтение: модель не загружается, видеокарта не трогается, ничего не
# меняется. /api/chat и /api/embed не проверяются — ими уже пользуются
# Continue и kb. Адрес и ключ — из .env (OLLAMA_URL, OLLAMA_API_KEY,
# OLLAMA_AUTH_HEADER, OLLAMA_AUTH_PREFIX); ключ на экран не выводится.
#
# Код выхода: 0 — всё нужное открыто, 1 — что-то закрыто, 2 — ошибка запуска.
#
#     ./check-ollama-gateway.sh --v1           # длинный запрос ~8 тыс. токенов
#     ./check-ollama-gateway.sh --v1 32000     # ~32 тыс.: настоящий размер окна
#
# Проверка под OpenCode и другие клиенты с OpenAI-совместимым API: пускает ли
# шлюз /v1/models и /v1/chat/completions и какое окно контекста у модели при
# запросе через /v1 (там num_ctx не передать — действует настройка сервера
# Ollama). В этом режиме модель ГЕНЕРИРУЕТ: один ответ длиной в токен на
# короткий запрос и на длинный, то есть грузит видеокарту на несколько
# секунд (на 32 тыс. токенов — до минуты).

MODE=api
[ "${1:-}" = "--v1" ] && MODE=v1
SIZE="${2:-8000}"
case "$SIZE" in *[!0-9]*|"") echo "Размер запроса — число токенов" >&2; exit 2 ;; esac

set -u
cd "$(dirname "$0")"

[ -f .env ] || { echo "Нет .env рядом со скриптом" >&2; exit 2; }
command -v curl >/dev/null || { echo "Нужен curl" >&2; exit 2; }
set -a
. ./.env
set +a

BASE="${OLLAMA_URL:-}"
BASE="${BASE%/}"
BASE="${BASE%/v1}"
[ -n "$BASE" ] || { echo "OLLAMA_URL пуст в .env" >&2; exit 2; }
HEADER="${OLLAMA_AUTH_HEADER:-Authorization}: ${OLLAMA_AUTH_PREFIX-Bearer }${OLLAMA_API_KEY:-}"
MODEL="${GEN_MODEL:-}"

red() { printf '\033[31m%s\033[0m\n' "$*"; }
grn() { printf '\033[32m%s\033[0m\n' "$*"; }

echo "Шлюз: $BASE (заголовок ${OLLAMA_AUTH_HEADER:-Authorization})"
echo

FAIL=0
probe() {   # $1 — метод, $2 — путь, $3 — тело (для POST), $4 — зачем
    local out code body
    if [ "$1" = POST ]; then
        out=$(curl -s -m 15 -w '\n%{http_code}' -H "$HEADER" -H 'Content-Type: application/json' \
            -X POST -d "$3" "$BASE$2" 2>/dev/null)
    else
        out=$(curl -s -m 15 -w '\n%{http_code}' -H "$HEADER" "$BASE$2" 2>/dev/null)
    fi
    code=${out##*$'\n'}
    body=${out%$'\n'*}
    body=$(printf '%s' "$body" | tr -d '\n' | cut -c1-120)
    if [ "$code" = 200 ]; then
        grn "  открыто   $1 $2 — $4"
        echo "            $body"
    else
        case "$code" in
            000) why="нет связи (адрес, сеть, таймаут)" ;;
            401|403) why="доступ запрещён (путь закрыт или ключ не принят)" ;;
            404) why="не найдено (путь закрыт шлюзом)" ;;
            *) why="ответ $code" ;;
        esac
        red "  ЗАКРЫТО   $1 $2 — $4: $why"
        [ -n "$body" ] && echo "            $body"
        FAIL=1
    fi
}

if [ "$MODE" = v1 ]; then
    [ -n "$MODEL" ] || { echo "GEN_MODEL не задан в .env" >&2; exit 2; }
    command -v python3 >/dev/null || { echo "Нужен python3" >&2; exit 2; }
    probe GET /v1/models "" "список моделей в OpenAI-формате"
    F0=$FAIL
    probe POST /v1/chat/completions \
        "{\"model\": \"$MODEL\", \"messages\": [{\"role\": \"user\", \"content\": \"Ответь одним словом: да\"}], \"max_tokens\": 1}" \
        "ответ модели (без него OpenCode не работает)"
    if [ "$FAIL" = "$F0" ]; then
        # Длинный запрос: Ollama молча обрезает промпт до своего окна, а в usage
        # пишет, сколько токенов осталось. Меньше отправленного — это и есть окно
        echo
        echo "Окно контекста через /v1 (отправляем ~$SIZE токенов)..."
        REQ=$(python3 -c "import json,sys; print(json.dumps({'model': sys.argv[1], 'max_tokens': 1,
'messages': [{'role': 'user', 'content': 'apple ' * int(sys.argv[2]) + 'Ответь: да'}]}))" "$MODEL" "$SIZE")
        OUT=$(printf '%s' "$REQ" | curl -s -m 300 -H "$HEADER" -H 'Content-Type: application/json' \
            -X POST --data-binary @- "$BASE/v1/chat/completions")
        PT=$(printf '%s' "$OUT" | python3 -c "import json,sys
try: print(json.load(sys.stdin)['usage']['prompt_tokens'])
except Exception: print('')")
        if [ -z "$PT" ]; then
            red "  не удалось прочитать usage: $(printf '%s' "$OUT" | cut -c1-200)"
            FAIL=1
        elif [ "$PT" -lt $((SIZE * 7 / 8)) ]; then
            # Промпт обрезан: сколько дошло — столько и окно
            if [ "$PT" -lt 16000 ]; then
                red "  окно ~$PT токенов: промпт обрезан. Для OpenCode мало — на сервере"
                red "  Ollama нужен OLLAMA_CONTEXT_LENGTH=32768 или вариант модели с num_ctx 32768"
                FAIL=1
            else
                grn "  окно ~$PT токенов (промпт обрезан до него) — для OpenCode хватает"
            fi
        else
            grn "  окно не меньше $PT токенов: длинный промпт прошёл целиком"
            [ "$SIZE" -lt 16000 ] && echo "  Настоящий размер окна: ./check-ollama-gateway.sh --v1 32000"
        fi
    fi
    echo
    if [ "$FAIL" = 0 ]; then
        grn "ИТОГ: /v1 открыт и окно достаточное — OpenCode можно пробовать."
    else
        red "ИТОГ: для OpenCode не хватает того, что выше."
    fi
    exit "$FAIL"
fi

probe GET /api/version "" "версия Ollama"
probe GET /api/tags "" "список моделей (без него Open WebUI пуст)"
probe GET /api/ps "" "какие модели сейчас в памяти"
if [ -n "$MODEL" ]; then
    probe POST /api/show "{\"model\": \"$MODEL\"}" "описание модели $MODEL"
else
    echo "  пропуск   POST /api/show — GEN_MODEL не задан в .env"
fi

echo
if [ "$FAIL" = 0 ]; then
    grn "ИТОГ: всё нужное Open WebUI шлюз пропускает."
else
    red "ИТОГ: шлюз закрывает часть путей (выше). Обязателен /api/tags;"
    red "      без /api/version, /api/ps, /api/show Open WebUI работает, но с ошибками в журнале."
fi
exit "$FAIL"
