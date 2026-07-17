#!/bin/bash
# macOS 起動スクリプト（.venv があれば自動で使用）
cd "$(dirname "$0")"
if [ -x ".venv/bin/mjpython" ]; then
    exec .venv/bin/mjpython main.py "$@"
fi
exec mjpython main.py "$@"
