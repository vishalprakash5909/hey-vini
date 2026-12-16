#!/bin/bash
# Runs the full Hey Vini test suite (used by the self-fix flow; protected file).
APP="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP" && PYTHONPATH="$APP/src" exec "$APP/.venv/bin/python" -m pytest -q "$APP/tests"
