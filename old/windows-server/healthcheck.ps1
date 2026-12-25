# УСТАРЕЛО: сервер теперь только на Linux. Вместо него — server/
# Проверка развёрнутой системы на Windows. Аналог healthcheck.sh.
#
#     .\healthcheck.ps1
#
# Код возврата 0 — всё в порядке, 1 — есть неисправности.
# Проверяет не «порт открыт», а что поиск реально что-то находит: сервис
# может отвечать двухсоткой и при этом возвращать пустоту из-за пустой базы.

$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

$problems = 0
function Ok($text)   { Write-Host "  [ok]    $text" -ForegroundColor Green }
function Bad($text)  { Write-Host "  [нет]   $text" -ForegroundColor Red; $script:problems++ }
function Warn($text) { Write-Host "  [!]     $text" -ForegroundColor Yellow }

$cfg = @{}
if (Test-Path ".env") {
    Get-Content ".env" | Where-Object { $_ -match "^\s*[^#].*=" } | ForEach-Object {
        $name, $value = $_ -split "=", 2
        $cfg[$name.Trim()] = $value.Trim()
    }
}
$ollamaPort = if ($cfg.OLLAMA_PORT) { $cfg.OLLAMA_PORT } else { "11434" }
$qdrantPort = if ($cfg.QDRANT_PORT) { $cfg.QDRANT_PORT } else { "6333" }
$graphPort  = if ($cfg.CODE_GRAPH_PORT) { $cfg.CODE_GRAPH_PORT } else { "8011" }
$genModel   = if ($cfg.GEN_MODEL) { $cfg.GEN_MODEL } else { "qwen3:8b" }
$embedModel = if ($cfg.EMBED_MODEL) { $cfg.EMBED_MODEL } else { "bge-m3" }

# Модель всегда внешняя: её контейнера здесь нет и быть не должно
$ollamaUrl = if ($cfg.OLLAMA_URL) { $cfg.OLLAMA_URL } else { "" }
$ollamaBase = $ollamaUrl -replace "/v1/?$", ""
# host.docker.internal понимают только контейнеры; скрипт работает на хосте,
# для него это localhost. Актуально, когда модель крутится на этой же машине
$ollamaProbe = $ollamaBase -replace "host\.docker\.internal", "localhost"

Write-Host "=== Контейнеры ==="
foreach ($name in @("qdrant", "kb", "code-graph")) {
    $state = docker inspect -f "{{.State.Status}}" $name 2>$null
    if ($LASTEXITCODE -ne 0) { Bad "$name не создан" }
    elseif ($state -eq "running") { Ok "$name работает" }
    else { Bad "$name в состоянии $state (docker logs $name)" }
}

Write-Host ""
Write-Host "=== Сервисы ==="
$code = curl.exe -s -o NUL -w "%{http_code}" "http://localhost:$qdrantPort/readyz" 2>$null
if ($code -eq "200") { Ok "Qdrant :$qdrantPort" } else { Bad "Qdrant :$qdrantPort отвечает $code" }

# Модели проверяем ПО СЕТИ, а не через docker exec: контейнера может не быть
$headers = @{}
if ($cfg.OLLAMA_API_KEY) {
    $hdr = if ($cfg.OLLAMA_AUTH_HEADER) { $cfg.OLLAMA_AUTH_HEADER } else { "Authorization" }
    $pfx = if ($null -ne $cfg.OLLAMA_AUTH_PREFIX) { $cfg.OLLAMA_AUTH_PREFIX } else { "Bearer " }
    $headers[$hdr] = "$pfx$($cfg.OLLAMA_API_KEY)"
}

if (-not $ollamaBase) {
    Bad "не задан OLLAMA_URL — адрес сервера с моделью"
    $names = ""
} else {
    try {
        $tags = Invoke-RestMethod -Uri "$ollamaProbe/api/tags" -Headers $headers -TimeoutSec 30
        Ok "модель: $ollamaBase"
        $names = $tags.models.name -join " "
    } catch {
        Bad "сервер с моделью недоступен ($ollamaProbe): $($_.Exception.Message)"
        $names = ""
    }
}

Write-Host ""
Write-Host "=== Модели ==="
foreach ($model in @($genModel, $embedModel)) {
    $short = ($model -split ":")[0]
    if ($names -match [regex]::Escape($short)) { Ok $model }
    elseif ($names) { Bad "$model не найдена на сервере с моделью" }
    else { Bad "$model — не удалось получить список моделей" }
}

Write-Host ""
Write-Host "=== Данные ==="
foreach ($coll in @("knowledge", "code")) {
    try {
        $info = Invoke-RestMethod -Uri "http://localhost:$qdrantPort/collections/$coll" -TimeoutSec 30
        $count = $info.result.points_count
        if ($count -gt 0) { Ok "коллекция ${coll}: $count чанков" }
        else { Warn "коллекция $coll пуста — данные не проиндексированы" }
    } catch {
        Warn "коллекции $coll нет — она создастся при первой индексации"
    }
}

# Через Invoke-WebRequest, а не curl.exe: PowerShell съедает кавычки при
# передаче JSON нативной программе, и запрос уходит битым
try {
    $r = Invoke-WebRequest -Method Post -Uri "http://localhost:$graphPort/mcp" `
        -Body '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' `
        -ContentType "application/json" `
        -Headers @{ "Accept" = "application/json, text/event-stream" } `
        -TimeoutSec 30 -UseBasicParsing
    if ($r.StatusCode -eq 200) { Ok "граф кода :$graphPort отвечает" }
    else { Warn "граф кода :$graphPort отвечает $($r.StatusCode)" }
} catch {
    Warn "граф кода :$graphPort не отвечает (нормально, если CODE_REPOS пуста)"
}

Write-Host ""
Write-Host "=== Живой поиск ==="
# Код состояния — латиницей: json.dumps экранирует кириллицу в \uXXXX,
# и поиск русской фразы в ответе не срабатывал
$search = docker exec kb python -c @"
import json
from kb.retriever import search, collection_ready
try:
    if not collection_ready():
        print(json.dumps({'ok': False, 'code': 'no_collection'}))
    else:
        hits = search('как это работает', top_k=3)
        print(json.dumps({'ok': True, 'found': len(hits.hits)}))
except Exception as e:
    print(json.dumps({'ok': False, 'code': 'error', 'error': str(e)[:120]}, ensure_ascii=False))
"@ 2>$null | Select-Object -Last 1

if ($search -match '"ok": true') {
    $found = [regex]::Match($search, '"found": (\d+)').Groups[1].Value
    if ([int]$found -gt 0) { Ok "поиск по документам работает (найдено: $found)" }
    else { Warn "поиск отработал, но ничего не нашёл — проверьте, что документы проиндексированы" }
} elseif ($search -match "no_collection") {
    # Свежее развёртывание: это не поломка, а отсутствие данных
    Warn "документы ещё не проиндексированы — коллекция не создана"
    Warn "docker compose exec kb python -m kb.doc_index /docs/<папка> --source <имя>"
} else {
    Bad "поиск по документам сломан: $search"
}

Write-Host ""
if ($problems -eq 0) {
    Write-Host "Всё в порядке." -ForegroundColor Green
    exit 0
}
Write-Host "Неисправностей: $problems" -ForegroundColor Red
exit 1
