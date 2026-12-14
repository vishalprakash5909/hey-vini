#!/bin/bash
# Idempotent: make this Mac ready for Hey Vini (also use after moving the drive to another Mac).
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
command -v brew >/dev/null || { echo "Install Homebrew first"; exit 1; }
brew list whisper-cpp >/dev/null 2>&1 || brew install whisper-cpp
brew list portaudio >/dev/null 2>&1 || brew install portaudio
command -v adb >/dev/null || brew install --cask android-platform-tools
[ -d "$APP/.venv" ] || /opt/homebrew/bin/python3.14 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
mkdir -p "$APP/models"
M="$APP/models/ggml-base.en.bin"; SHA=137c40403d78fd54d454da0f9bd998f78703390c
if [ ! -f "$M" ] || [ "$(shasum -a 1 "$M" | cut -d' ' -f1)" != "$SHA" ]; then
  curl -L -s -o "$M" https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin
  [ "$(shasum -a 1 "$M" | cut -d' ' -f1)" = "$SHA" ] || { echo "model checksum mismatch"; rm -f "$M"; exit 1; }
fi
[ -f "$APP/config.local.toml" ] || { cp "$APP/config.example.toml" "$APP/config.local.toml"; echo "created config.local.toml: check tv.host / audio.input_device"; }
"$APP/bin/heyvini" doctor
