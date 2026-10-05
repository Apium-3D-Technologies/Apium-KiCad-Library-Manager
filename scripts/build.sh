#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python -m pip install -e '.[build]'
.venv/bin/python src/build.py
