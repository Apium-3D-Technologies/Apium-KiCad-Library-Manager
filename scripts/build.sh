#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python -m pip install -e '.[build]'
.venv/bin/python -m PyInstaller --noconfirm apium-library-manager.spec
