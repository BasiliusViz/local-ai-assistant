#!/usr/bin/env bash
# Все проверки сервера одной командой (шаг 0 из server/COMMANDS.md, а если
# вход gate уже настроен — то и он). Ничего не меняет, только читает.
#
#   bash server/check.sh
#
# Вывод идёт на экран и в data/server-check.txt (в git не попадает).
# Одна неудачная проверка остальные не останавливает.
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p data
report=data/server-check.txt

step() { # заголовок, предел в секундах, команда...
    local title=$1 limit=$2 rc
    shift 2
    printf '\n===== %s\n' "$title"
    timeout "$limit" "$@" </dev/null 2>&1
    rc=$?
    case $rc in
        0) echo "[ок]" ;;
        124) echo "[НЕ УСПЕЛО за $limit с]" ;;
        *) echo "[ОШИБКА, код $rc]" ;;
    esac
}

# Сколько записей в индексе по каждому значению поля: коллекция, поле
index() {
    local port
    port=$(sed -n 's/^QDRANT_PORT=//p' .env 2>/dev/null | tail -1 | tr -d "\r\"'")
    curl -sS --noproxy '*' -m 30 -X POST "http://127.0.0.1:${port:-6333}/collections/$1/facet" \
        -H 'Content-Type: application/json' -d "{\"key\":\"$2\",\"limit\":300}" |
        python3 -c 'import json,sys
try: d = json.load(sys.stdin)
except ValueError: sys.exit("Qdrant не ответил")
if not isinstance(d.get("result"), dict): sys.exit("Qdrant: " + str(d.get("status")))
for h in d["result"]["hits"]: print(h["count"], h["value"])'
}
export -f index

timers() {
    { systemctl list-timers --all; systemctl --user list-timers --all; } 2>/dev/null | grep local-ai && return
    echo "таймеров нет, смотрим cron:"
    crontab -l 2>/dev/null | grep -iE 'cron\.sh|local-ai' || { echo "в cron тоже нет"; return 1; }
}
export -f timers

# Есть ли сертификат для HTTPS. Закрытый ключ не читаем, только его наличие.
# Нет сертификата — не ошибка: сейчас всё работает по HTTP
cert() {
    local dir f found=0
    dir=$(sed -n 's/^WEBUI_CERT_DIR=//p' .env 2>/dev/null | tail -1 | tr -d "\r\"'")
    dir=${dir:-data/webui-cert}
    grep -E '^WEBUI_(MODE|ORIGIN)=' .env 2>/dev/null
    echo "папка: $dir"
    if [ -d "$dir" ] && [ ! -r "$dir" ]; then echo "нет прав на чтение, повторить через sudo"; return 1; fi
    for f in "$dir"/*.crt "$dir"/*.pem "$dir"/*.cer; do
        [ -f "$f" ] || continue
        grep -q 'BEGIN CERTIFICATE' "$f" || continue
        found=1
        echo "сертификат: $f"
        openssl x509 -in "$f" -noout -subject -issuer -enddate
        openssl x509 -in "$f" -noout -text | grep -A1 'Subject Alternative Name' | tail -1
        openssl x509 -in "$f" -noout -checkend 0 >/dev/null || echo "СРОК ИСТЁК"
    done
    ls "$dir"/*.key >/dev/null 2>&1 && echo "файл ключа есть"
    [ "$found" = 1 ] || echo "сертификата нет — доступ только по HTTP"
    return 0
}
export -f cert

main() {
    echo "Проверка сервера $(date '+%F %T')"
    step "Версия кода" 20 bash -c 'git log --oneline -1; git status --short | head'
    step "Контейнеры" 30 docker compose ps
    step "Сети Docker (для OLD_NETWORK)" 20 bash -c 'docker network ls | grep _default'
    # healthcheck и selftest написаны под Ollama: без неё ругаются на /api/tags и
    # GEN_MODEL. Это не поломка, модель и эмбеддер ниже проверены отдельно
    step "healthcheck.sh (жалобы на модель и Ollama не считать)" 300 bash healthcheck.sh
    step "Расписание обновлений" 20 bash -c timers
    step "selftest.py (жалобы на модель и Ollama не считать)" 600 python3 selftest.py
    step "Эмбеддер из контейнера kb" 90 docker compose exec -T kb python -c \
        'from kb import config, embedder; print(config.EMBED_MODEL, "размерность", len(embedder.embed("проверка")))'
    step "Индекс: источники документов" 60 bash -c 'set -o pipefail; index knowledge source'
    step "Индекс: пространства" 60 bash -c 'set -o pipefail; index knowledge space'
    step "Индекс: репозитории" 60 bash -c 'set -o pipefail; index code repo'
    step "Индекс: релиз CB18.5" 60 bash -c 'set -o pipefail; index code_cb repo'
    step "Модель vLLM и длинный запрос" 300 python3 vllm/check_vllm.py --long 24000 --no-route
    step "Эмбеддер совпадает с базой" 200 python3 vllm/check_vllm.py --skip-main --compare-index 5
    step "Порты: 0.0.0.0 или * — виден по сети" 20 \
        bash -c "ss -ltn | grep -E ':(6333|6334|8010|8011|8012|8013|8020|8081) '"
    step "Сертификат для HTTPS" 20 bash -c cert
    if [ -f server/.env ]; then
        step "Вход gate" 250 bash server/gate/check-gate.sh
    else
        printf '\n===== Вход gate\n[пропущено: server/.env ещё нет, это шаг 1в]\n'
    fi
}

main | tee "$report"
echo
echo "===== ИТОГ"
# Заголовок проверки, под которой стоит неудача
awk '/^===== /{t=substr($0,7)} /^\[(ОШИБКА|НЕ УСПЕЛО)/{print "  [-] " t " " $0; n++}
     END{if(!n) print "  Все проверки выполнились"}' "$report" | tee -a "$report"
echo "Прислать файл $report. Адреса и названия закрытых пространств можно замазать."
