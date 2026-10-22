#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "$0")" && pwd)"
: "${PYTHON:?Set PYTHON}"
"$PYTHON" "$HERE/rollback_copy.py" "${1:?Pass marked copy}"
