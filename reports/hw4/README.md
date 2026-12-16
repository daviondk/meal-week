# MealWeek · Запуск сервиса и повторение замеров

[Результаты и выводы](../../docs/ml_system_design_doc.md#49-нагрузочное-тестирование) ·
[API](../../mealweek/api.py) · [Инференс](../../mealweek/inference.py) ·
[Генератор нагрузки](../../scripts/load_hw4.py) · [Проверка отчётов](../../scripts/report_hw4.py)

Все команды выполняются из корня проекта. Для работы нужны Python 3.12 и uv.
Используйте только вымышленные данные. Сервис слушает `127.0.0.1`.
Для остановки каждого процесса нажмите Ctrl+C в его терминале.

## 1. Подготовить каталог

```bash
uv sync --locked
uv run --locked python scripts/run_hw3.py --prepare
```

[Скрипт загрузки](../../scripts/mealweek_eda.py) при первом запуске скачивает
[архив FNDDS](https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_survey_food_csv_2024-10-31.zip)
в `data/usda/fndds-2021-2023-csv.zip`. Повторный запуск использует локальную
копию с проверкой SHA-256. В `data/hw3/` появятся каталог из 44 учебных карточек,
сценарии и манифест. Сервис загружает только каталог и манифест из этой папки.
SQLite создаётся при первом старте. Каталог, базу, веса и ключи в Git не добавляйте.

## 2. Выбрать режим

### Готовые примеры без GPU

```bash
uv run --locked python -m mealweek.api --provider replay
```

Откройте [веб-интерфейс](http://127.0.0.1:8000/) или [Swagger UI](http://127.0.0.1:8000/docs).
Для быстрого старта выберите T01 и нажмите «Подготовить черновик».
В режиме `replay` [записи модели](../hw3/workflow/followup/README.md) подменяют
только обращения к LLM. Агент выполняет инструменты, проверяет выбор и заново
считает покупки. Поддерживаются записанные запросы с исходным состоянием меню.
После подтверждения выберите новый пример или сбросьте сессию. Для незнакомого
запроса сервер вернёт 422. Значения `usage` взяты из записи, текущих расходов нет.

### Реальная локальная модель

Для повторения основного замера понадобятся [llama.cpp b12383](https://github.com/ggml-org/llama.cpp/releases/tag/b12383)
и [Qwen3-4B-Q4_K_M.gguf](https://huggingface.co/Qwen/Qwen3-4B-GGUF/blob/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf).
На стенде использовалась сборка `llama-b12383-bin-win-vulkan-x64.zip`, коммит
`c56be864f`. Положите веса в `models/`, добавьте папку с `llama-server` в PATH.
SHA-256 весов — `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`.

В первом терминале запустите модель и дождитесь сообщения `model loaded`.

```bash
llama-server -m models/Qwen3-4B-Q4_K_M.gguf --alias Qwen3-4B-Q4_K_M --host 127.0.0.1 --port 18081 --parallel 2 --ctx-size 49152 -ngl 99 --jinja --reasoning off --no-webui --no-slots --no-context-shift
```

Во втором терминале запустите API. Если на порту 8000 работает `replay`, сначала
остановите его или задайте другой порт и замените его в клиентских командах.

```bash
uv run --locked python -m mealweek.api --provider local --local-port 18081 --method agent_v4 --port 8000 --limit 4 --timeout 120 --db data/hw4/local.sqlite3
```

Проверьте [готовность](http://127.0.0.1:8000/readyz). Ожидаются `ready`,
`local`, `agent_v4` и хеш каталога из `data/hw3/manifest.json`. Можно менять
текст запроса в браузере. Вход включает учебный профиль, состояние недели и
каталог. Доступны также `--method baseline_v3` и `--method hybrid`.
Параметры локальной генерации — температура 0, до 1 200 выходных токенов
за шаг, один вызов инструмента за ответ, режим рассуждения выключен.

### Внешняя модель по выбору

Для `--provider openrouter` процесс должен получить `OPENROUTER_API_KEY`
через переменную окружения. В этом режиме контекст уходит внешнему провайдеру,
модель задаётся в [mealweek/llm.py](../../mealweek/llm.py). Проверьте доступность,
условия передачи данных и тариф до запуска. Сервис не переключается между
провайдерами автоматически. В испытаниях ниже использованы только `local` и `replay`.

## 3. Проверить API без браузера

В PowerShell при запущенном `replay` выполните блок целиком. Он создаст
учебную сессию, запросит первый пример и проверит неизменность версии меню.

```powershell
$base = "http://127.0.0.1:8000"
$example = (Invoke-RestMethod "$base/v1/examples") | Where-Object { $_.id -eq "T01" }
$json = "application/json; charset=utf-8"
$body = @{ variant = $example.variant } | ConvertTo-Json
$session = Invoke-RestMethod "$base/v1/sessions" -Method Post -ContentType $json -Body $body
$headers = @{ Authorization = "Bearer " + $session.token }
$query = @{ text = $example.text } | ConvertTo-Json
$reply = Invoke-RestMethod "$base/v1/infer" -Headers $headers -Method Post -ContentType $json -Body $query
$reply.outcome | Select-Object status, preview_id, base_version
(Invoke-RestMethod "$base/v1/menu" -Headers $headers).version
```

Ожидаются `preview` и версия 1. Просмотрите `$reply.outcome.plan`, `days` и
`shopping`. Только если хотите сохранить этот учебный черновик, выполните
следующий блок в том же терминале. Два одинаковых подтверждения дают версию 2.

```powershell
$confirmation = @{
    preview_id = $reply.outcome.preview_id
    version = $reply.outcome.base_version
    operation_id = [guid]::NewGuid().ToString()
    user_confirmed = $true
} | ConvertTo-Json
1..2 | ForEach-Object {
    Invoke-RestMethod "$base/v1/confirm" -Headers $headers -Method Post -ContentType $json -Body $confirmation
}
(Invoke-RestMethod "$base/v1/menu" -Headers $headers).version
```

Если ответ подтверждения потерян, повторите запрос с тем же `operation_id`.
При 409 перечитайте меню. При 429 выдержите паузу `Retry-After`.
Для 502, 503 и 504 проверьте готовность модели и сохранённое меню.
`GET /metrics` показывает число активных задач и счётчики процесса с момента старта.

## 4. Повторить нагрузку

В третьем терминале выполните команду для одного запущенного режима. Для другого
режима смените сервер и имя выходного файла. Существующий файл не перезаписывается.

```bash
uv run --locked python scripts/load_hw4.py --url http://127.0.0.1:8000 --levels 1 2 4 8 --requests 40 --warmup 4 --output data/hw4/repeat.json
```

Генератор принимает только локальный адрес и отказывается запускаться для
`openrouter`. Для каждого уровня он создаёт две сессии на клиента, выполняет
четыре запроса прогрева, затем отправляет по кругу T01, T08, T23, H11.
Время измеряется от отправки `POST /v1/infer` до получения тела ответа.
Сверка меню и [оценка качества](../../mealweek/scoring.py) идут отдельно.
Тест завершается ошибкой, если сохранённое меню изменилось. В `rows` нет
токенов доступа, текстов запросов и меню. В `summary` указаны перцентили
в миллисекундах, частота ответов в секунду и результаты по каждому сценарию.

| Отчёт | Назначение |
| --- | --- |
| [local.json](local.json) | Основной замер после включения чтения SQLite в общий лимит времени. Два слота модели по 24 576 токенов. |
| [replay.json](replay.json) | Контрольный замер без обращения к LLM. |
| [local_initial.json](local_initial.json) и [replay_initial.json](replay_initial.json) | Первый замер до переноса чтения SQLite под общий лимит. |
| [slots4.json](slots4.json) | Дополнительный замер на 2 и 4 клиентах. Вместо параметров основного запуска использованы `--parallel 4 --ctx-size 65536 --batch-size 512 --ubatch-size 256`. |
| [memory_limit.json](memory_limit.json) | Неудачный запуск с `--parallel 4 --ctx-size 73728` и стандартным размером пакета. Во время теста сервер модели завершился из-за нехватки видеопамяти. |

Проверить арифметику сохранённых сводок и пересобрать [график](load.svg)
можно без модели и подготовки каталога.

```bash
uv run --locked python scripts/report_hw4.py
```

Скрипт пересчитывает сводки по строкам измерений и длительности каждого уровня.
Для повторной проверки смысловой корректности ответов нужен новый прогон.

## 5. Проверить чтение и подтверждение под нагрузкой

При запущенном `replay` с `agent_v4` выполните команду в другом терминале.

```bash
uv run --locked python scripts/check_menu_http.py --url http://127.0.0.1:8000
```

[Два клиента](../../scripts/check_menu_http.py) открывают независимые сессии T01
и синхронно начинают каждую операцию. После двух прогревочных пар идут 20 пар.
Скрипт выводит p50 и p95 в миллисекундах для чтения меню, сохранения и повтора
подтверждения. Подготовка черновика и проверка конечного состояния не входят
в замер. При расхождении версии, меню или покупок с ожидаемыми тест завершается
с ошибкой.
