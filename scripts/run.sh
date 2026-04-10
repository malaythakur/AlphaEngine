#!/usr/bin/env bash
# Startup: .env check, venv, deps, then main.py (Chapter 12).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  echo "error: .env not found — copy .env.example to .env and fill values." >&2
  exit 1
fi

if [[ -d .venv ]]; then
  # shellcheck source=/dev/null
  source ".venv/bin/activate"
elif [[ -d venv ]]; then
  # shellcheck source=/dev/null
  source "venv/bin/activate"
fi

pip install -q -r requirements.txt

exec python main.py "$@"
