#!/usr/bin/env sh
# 一键启动 Skills Console（macOS / Linux）
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PY=${PYTHON:-python3}

if ! command -v "$PY" >/dev/null 2>&1; then
  echo "需要 Python 3.10 或更新版本：https://www.python.org/downloads/" >&2
  exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "当前 Python 版本太旧，需要 3.10+（$("$PY" -V 2>&1)）" >&2
  exit 1
fi

exec "$PY" -X utf8 "$DIR/server.py" "$@"
