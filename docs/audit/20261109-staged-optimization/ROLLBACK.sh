#!/usr/bin/env bash
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -ne 2 ]]; then echo 'Usage: ROLLBACK.sh MARKED_FIXTURE PYTHON_EXECUTABLE'; exit 2; fi
"$2" "$here/rollback.py" "$1"
