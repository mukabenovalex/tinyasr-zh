# tinyasr-local

Офлайн распознавание речи на CPU для пары русский ↔ китайский на базе [TinyASR](https://github.com/dkaraush/tinyasr) (Apache-2.0). Без GPU, веса и библиотека работают локально.

## Что хранится в git, а что нет

В репозитории только код, `Cargo.lock` и скрипт скачивания моделей. Исходники движка `tinyasr` лежат в `vendor/tinyasr` (`src/`, `Cargo.toml`, `LICENSE`, ~800 КБ без моделей), поэтому сборка не тянет полный git-репозиторий авторов (там ~1,3 ГБ чужих моделей).

В `.gitignore` исключены:
- `/target` — сборочные артефакты;
- `/models` и файлы `*.tzf*`, `*.onnx*` — модели (скачиваются отдельно с Hugging Face);
- `/audio` — тестовые и собственные записи голоса.

## Быстрый старт

Нужны Rust ≥ 1.85 (`cargo`, `rustc`), `curl` и `gunzip`.

```bash
./scripts/fetch_models.sh
cargo build --release
```

Проверка на тестовых семплах (если лежат в `audio/`):
```bash
./target/release/tinyasr-local --mode file --lang ru
./target/release/tinyasr-local \
  --model models/zh.tzf --lang zh \
  --wav audio/zh_16k.wav --mode file
```

## Своя запись для проверки

Формат на входе: WAV 16-bit PCM, моно, 16 кГц. Записать с микрофона через ALSA:
```bash
mkdir -p audio
arecord -f S16_LE -r 16000 -c 1 -d 5 audio/my_ru.wav
./target/release/tinyasr-local --mode file --lang ru --wav audio/my_ru.wav
```

Для китайского: `--lang zh` и `--model models/zh.tzf` (внутри пака коды `zh-Hans` и `zh-Hant`, короткий код `zh` выбирает упрощённый). Режим `--mode stream` показывает `Partial`, `Commit` и события конца фразы `Eou`.

## Флаги бинарника

- `--model` — путь к распакованному `.tzf` (по умолчанию `models/en-ru-uk.tzf`)
- `--vad` — путь к `silero_vad.onnx` (по умолчанию `models/silero_vad.onnx`)
- `--wav` — путь к WAV 16 кГц моно
- `--lang` — код языка (`ru`, `zh`, `en`, `uk`...)
- `--mode` — `file` (по умолчанию) или `stream`
- `--threads` — число потоков CPU (по умолчанию 4)
- `--beam` — ширина луча поиска (по умолчанию 4; 1 — быстрее и жаднее)
