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
  log_opts="upstream/main..HEAD"
else
  # Custom log options replace the Gitleaks defaults.
  log_opts="--full-history --all --diff-filter=tuxdb"
fi
gitleaks git --no-banner --log-opts="--diff-merges=first-parent $log_opts" .
