#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "${BASH_SOURCE[0]%/*}" && pwd)"
: "${PYTHON:?Set PYTHON to the Python executable}"
"$PYTHON" "$HERE/rollback_copy.py" "${1:?Pass a marked independent copy}"
