#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="$ROOT/models"
BASE="https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models"
mkdir -p "$DEST"

for name in en-ru-uk.tzf silero_vad.onnx zh.tzf; do
    if [ -f "$DEST/$name" ]; then
        echo "skip $name (already exists)"
        continue
    fi
    echo "download $name.gz"
    curl -fSL "$BASE/$name.gz" -o "$DEST/$name.gz"
    gunzip -f "$DEST/$name.gz"
done

echo "models ready in $DEST"
