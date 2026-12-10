#!/usr/bin/env bash
# Local gate: everything CI would run. Usage: ./verify.sh
set -euo pipefail
cd "$(dirname "$0")"

uv lock --check
uv run ruff format --check .
uv run ruff check .
uv run pytest -q
uv run garmentbind.py validate --images
if git rev-parse --verify --quiet upstream/main >/dev/null; then
  gitleaks git --no-banner --log-opts="upstream/main..HEAD" .
else
  gitleaks git --no-banner .
fi
