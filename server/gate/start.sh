#!/bin/sh
# Запуск gate: проверяет токены, собирает из них карту для nginx и стартует.
# Токены в сообщениях не печатаем — они попали бы в docker logs.
set -eu

check() { # имя, значение
    if [ -z "$2" ]; then
        echo "gate: $1 пуст. Сгенерировать: openssl rand -hex 32" >&2
        exit 1
    fi
    case "$2" in
        *[!A-Za-z0-9_-]*)
            echo "gate: в $1 есть лишние знаки. Можно латиницу, цифры, - и _" >&2
            exit 1 ;;
    esac
    if [ "${#2}" -lt 32 ]; then
        echo "gate: $1 короче 32 знаков. Сгенерировать: openssl rand -hex 32" >&2
        exit 1
    fi
}

check MCP_TOKEN "${MCP_TOKEN:-}"
check MCP_TOKEN_DOJO "${MCP_TOKEN_DOJO:-}"
if [ "$MCP_TOKEN" = "$MCP_TOKEN_DOJO" ]; then
    echo "gate: MCP_TOKEN и MCP_TOKEN_DOJO одинаковы — Dojo увидели бы все" >&2
    exit 1
fi

umask 077
# Регулярка (~), а не строка: строки map сравнивает без учёта регистра
cat > /run/gate/tokens.conf <<EOF
map \$http_authorization \$gate_common {
    default 0;
    "~^(?i:bearer) $MCP_TOKEN\$" 1;
}
map \$http_authorization \$gate_dojo {
    default 0;
    "~^(?i:bearer) $MCP_TOKEN_DOJO\$" 1;
}
EOF

unset MCP_TOKEN MCP_TOKEN_DOJO
exec nginx -c /gate/nginx.conf -g 'daemon off;'
