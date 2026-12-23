#!/usr/bin/env bash
# Проверка входа к MCP: без токена не пускает, с токеном отвечает каждый сервер.
# Только чтение. Токены берёт из server/.env и на экран не печатает.
#
#   ./gate/check-gate.sh                       на сервере, из папки server
#   ./gate/check-gate.sh http://АДРЕС:8020     с другой машины
#
# MCP_TOKEN, MCP_TOKEN_DOJO, GATE_PORT из окружения важнее .env
set -u
cd "$(dirname "$0")/.." || exit 1

value() { # имя: сначала из окружения, потом из .env (без source: там могут быть любые знаки)
    if [ -n "${!1:-}" ]; then printf '%s' "${!1}"; return; fi
    [ -f .env ] && sed -n "s/^$1=//p" .env | tail -1 | tr -d "\r\"'"
}

common=$(value MCP_TOKEN)
dojo=$(value MCP_TOKEN_DOJO)
port=$(value GATE_PORT)
url=${1:-http://127.0.0.1:${port:-8020}}
if [ -z "$common" ] || [ -z "$dojo" ]; then
    echo "Нет токенов: заполните server/.env (образец — .env.example)"
    exit 1
fi

body='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"check-gate","version":"1"}}}'

code() { # путь, токен (может быть пустым) -> код ответа
    # Заголовок через stdin: в аргументах его увидел бы любой в списке процессов
    { [ -n "$2" ] && printf 'header = "Authorization: Bearer %s"\n' "$2"; } |
        curl -s -o /dev/null -w '%{http_code}' -m 20 --noproxy '*' -K - \
            -H 'Content-Type: application/json' \
            -H 'Accept: application/json, text/event-stream' \
            -d "$body" "$url$1"
}

bad=0
expect() { # что проверяем, ждём, получили
    if [ "$2" = "$3" ]; then
        echo "  [+] $1: $3"
    else
        bad=$((bad + 1))
        hint=""
        case "$3" in
            000) hint=" — gate не отвечает: docker compose ps, docker compose logs gate" ;;
            502) hint=" — контейнер выключен или OLD_NETWORK в .env не та" ;;
            401) hint=" — токен в .env новее запущенного gate: docker compose up -d" ;;
        esac
        echo "  [-] $1: $3, ждали $2$hint"
    fi
}

echo "Вход $url"
for name in kb code-graph cb-graph dojo; do
    token=$common
    [ "$name" = dojo ] && token=$dojo
    expect "$name без токена" 401 "$(code "/$name/mcp" "")"
    expect "$name с токеном" 200 "$(code "/$name/mcp" "$token")"
done
expect "dojo с общим токеном" 401 "$(code /dojo/mcp "$common")"
expect "kb с токеном Dojo" 401 "$(code /kb/mcp "$dojo")"

if [ "$bad" -eq 0 ]; then echo "Всё хорошо"; else echo "Не прошло: $bad"; exit 1; fi
