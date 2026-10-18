#!/usr/bin/env bash
set -eu
DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
PYTHON_EXE="${PYTHON_EXE:-C:/Users/Administrator/miniconda3/envs/gemini_yolo/python.exe}"
exec "$PYTHON_EXE" -B -X utf8 "$DIR/rollback_review.py" "$1"
