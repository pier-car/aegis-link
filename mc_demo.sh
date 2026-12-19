#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
runs="${1:-10}"
if (($#)); then shift; fi
if (($# == 0)) || [[ "$1" == --* ]]; then set -- 45 "$@"; fi
exec python3 -m tools.demo --batch --runs "$runs" "$@"
