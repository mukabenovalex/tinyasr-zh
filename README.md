# tinyasr-local

Offline, CPU-only speech recognition for Russian and Mandarin Chinese with spoken language identification, built on [TinyASR](https://github.com/dkaraush/tinyasr).

The project is an early prototype of a push-to-talk `zh ↔ ru` speech translation pipeline. This repository covers the ASR stage (speech to text), language detection between Russian and Chinese, and per-stage latency measurement. Machine translation (MT) and text-to-speech (TTS) are planned as separate stages.

## Features

- **Fully offline inference on CPU** — no cloud APIs, no GPU required. Runs on an Intel i5-8300H laptop with ~120 MiB RAM per loaded ASR model.
- **Two input languages, two directions of use** — Russian (`en-ru-uk` pack) and Simplified/Traditional Chinese (`zh` pack).
- **Automatic language detection** — optional `--lang auto` mode uses `tinylid` (~4 MiB) constrained to `ru` and `zh-Hans`, then routes audio to the matching recognizer.
- **Two recognition modes** — full-context file transcription (`Transcription`, higher accuracy) and streaming (`Session` with `partial`, `commit`, and end-of-turn `eou` events).
- **Version-safe model management** — `scripts/fetch_models.py` resolves model packs from the official Hugging Face `models.json` manifest using the compatibility rule from `INTEGRATION.md` (`version <= tinyasr::version()`).
- **Reproducible builds** — TinyASR library sources are vendored under `vendor/tinyasr` (`src/`, `Cargo.toml`, `LICENSE`, ~0.8 MB). Cloning and building this repository never downloads multi-gigabyte git history or model weights.

## Benchmarks

Measured on Intel Core i5-8300H (4 cores / 8 threads, CPU only, INT4 models), `beam = 4`:

| Workload | Audio length | Wall time | Speed |
|---|---:|---:|---:|
| Russian `Transcription` (`--threads 4`) | 9.2 s | 0.52–0.57 s | ~16–18× realtime |
| Russian `Transcription` (`--threads 1`) | 9.2 s | 0.98 s | ~9.4× realtime |
| Chinese `Transcription` (`--threads 4`) | 5.6 s | 0.36–0.40 s | ~14–16× realtime |
| Chinese `Transcription` (`--threads 1`) | 5.6 s | 0.76 s | ~7.4× realtime |
| Language ID (`tinylid` with Silero VAD) | 1.0–9.2 s | ~17 ms | — |

Model loading takes ~0.45–0.5 s once per model instance. In `--lang auto` mode, detection is included before model loading; observed language probabilities on the test clips were `0.927` (`ru`) and `0.984` (`zh-Hans`).

## Quick start

Prerequisites:

- Rust **1.85+** (the vendored TinyASR crate uses Rust edition 2024; tested with 1.101)
- Python **3.9+**
- `curl` (used by the downloader; falls back to Python `urllib` if `curl` is unavailable)

```bash
git clone <repository-url>
cd tinyasr-zh

python3 scripts/fetch_models.py
cargo build --release
```

After downloading test audio into `audio/` (or recording your own, see below):

```bash
# Russian file transcription
./target/release/tinyasr-local --lang ru --wav audio/ru_16k.wav

# Chinese file transcription (zh.tzf is selected automatically)
./target/release/tinyasr-local --lang zh --wav audio/zh_16k.wav

# Automatic language detection (ru vs zh-Hans) + transcription
./target/release/tinyasr-local --lang auto --wav audio/ru_16k.wav
./target/release/tinyasr-local --lang auto --wav audio/zh_16k.wav

# Streaming events (partial / commit / eou)
./target/release/tinyasr-local --mode stream --lang ru --wav audio/ru_16k.wav
```

## Recording test audio

Input must be **16-bit PCM WAV, mono, 16 kHz**. To record from a Linux ALSA microphone:

```bash
mkdir -p audio
arecord -f S16_LE -r 16000 -c 1 -d 5 audio/my_ru.wav
./target/release/tinyasr-local --lang ru --wav audio/my_ru.wav
```

For non-WAV sources, convert with `ffmpeg` first:

```bash
ffmpeg -i input.mp3 -ac 1 -ar 16000 -c:a pcm_s16le output_16k.wav
```

## CLI reference

| Flag | Default | Description |
|---|---|---|
| `--wav` | `audio/ru_16k.wav` | Input 16-bit PCM mono 16 kHz WAV |
| `--lang` | `ru` | Language code (`ru`, `zh`, `zh-Hans`, `zh-Hant`, `en`, `uk`) or `auto` |
| `--model` | auto from `--lang` | Path to unpacked `.tzf` recognizer (`models/en-ru-uk.tzf` or `models/zh.tzf` by default) |
| `--vad` | `models/silero_vad.onnx` | Path to Silero VAD ONNX file |
| `--lid` | `models/tinylid.bin` | Path to unpacked `tinylid` model (used when `--lang auto`) |
| `--mode` | `file` | `file` (full-context pass) or `stream` (`Session` events) |
| `--threads` | `4` | Number of CPU threads |
| `--beam` | `4` | Beam width for the full-context pass (`1` = greedy, faster) |
| `--fallback-lang` | `ru` | Language used when `--lang auto` has low confidence or hears no speech |
| `--candidates` | `ru,zh-Hans` | Comma-separated language candidates for `tinylid` |

Language detection follows the end-of-recording rule from TinyASR's `INTEGRATION.md`: `tinylid`'s guess is accepted when its probability is `>= 0.4`, otherwise `--fallback-lang` is used. Short utterances can be ambiguous — for example, a 1-second Russian slice scored `p = 0.404` while a 1-second Chinese slice scored `p = 0.956`. In an interactive push-to-talk UI, keeping a manual direction toggle is recommended for very short phrases.

## Model management

`scripts/fetch_models.py` implements the model resolution and download flow from TinyASR's `INTEGRATION.md`:

1. Fetches `models.json` from Hugging Face (caches `models/models.json` and reuses it for 24 hours or on network errors).
2. Selects, **per language code**, the entry with the highest `version <= tinyasr::version()`. Base code `zh` resolves to its default variant (`zh-Hans`).
3. Downloads `en-ru-uk` (or resolved file for `ru`), `zh`, `silero-vad`, and `tinylid`.
4. Unpacks `.gz` into a temporary file and atomically renames it into place, recording each file's URL and version in `models/.meta.json`. Existing files are re-downloaded only when the resolved URL or version changes.

Options:

```bash
python3 scripts/fetch_models.py --offline              # use cached models/models.json only
python3 scripts/fetch_models.py --codes ru,zh --with-tinypar
python3 scripts/fetch_models.py --dir /custom/models/dir
```

`models/resolved.json` maps each requested code to its resolved language code and unpacked filename.

## Repository layout

```text
.
├── src/main.rs               # CLI: WAV reader, tinylid routing, Transcription and Session runners
├── vendor/tinyasr/           # Vendored TinyASR library sources (Apache-2.0)
├── scripts/fetch_models.py   # Manifest-based model downloader with version checks
├── models/                   # Local models and manifest cache (git-ignored)
├── audio/                    # Local test recordings (git-ignored)
└── target/                   # Cargo build artifacts (git-ignored)
```

To update the vendored library, replace `vendor/tinyasr/src`, `Cargo.toml`, and `LICENSE` from a chosen commit of `dkaraush/tinyasr`, then rebuild and run `python3 scripts/fetch_models.py` (it reads `tinyasr::version()` directly from the vendored `lib.rs`).

## Limitations

- WAV reader accepts uncompressed PCM16 mono at 16 kHz without resampling; convert other formats before passing them to the binary.
- Only Chinese Simplified (`zh-Hans`), Chinese Traditional (`zh-Hant`), Russian, English, and Ukrainian are used by default configuration; `tinylid` cannot distinguish spoken variants that sound identical.
- Streaming `Session` is benchmarked here on prerecorded files; real microphone capture and continuous barge-in handling are not part of this CLI.

## Third-party licenses and attribution

- TinyASR engine and models — [Apache-2.0](https://github.com/dkaraush/tinyasr/blob/main/LICENSE), © Dmytro Karaush / Telegram contributors. Models are trained primarily on YODAS v3 (CC BY 3.0); see the [model card](https://huggingface.co/TelegramMessenger/TinyASR) for details.
- Silero VAD — [MIT](https://github.com/snakers4/silero-vad).

Integration guidance: [TinyASR INTEGRATION.md](https://github.com/dkaraush/tinyasr/blob/main/INTEGRATION.md).
