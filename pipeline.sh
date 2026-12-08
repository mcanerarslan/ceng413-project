#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-}"
if [ -z "$PYTHON_BIN" ]; then
  if [ -x ".venv/bin/python" ]; then
    PYTHON_BIN=".venv/bin/python"
  else
    PYTHON_BIN="python3"
  fi
fi

echo "==> [1/4] Lint check (ruff)"
if [ -x ".venv/bin/ruff" ]; then
  .venv/bin/ruff check --target-version py39 --ignore E501,UP045 .
elif command -v ruff >/dev/null 2>&1; then
  ruff check --ignore E501,UP045 .
else
  echo "ruff not found; skipping local lint."
fi

echo "==> [2/4] Unit & integration tests (pytest)"
if [ -x ".venv/bin/pytest" ]; then
  PYTHONPATH=. .venv/bin/pytest -v
else
  PYTHONPATH=. "$PYTHON_BIN" -m pytest -v
fi

echo "==> [3/4] Dockerfile & secret hygiene checks"
grep -q "AS builder" Dockerfile
grep -q "AS runtime" Dockerfile
grep -q "USER 65532" Dockerfile
grep -q "EXPOSE 8080" Dockerfile
grep -q "HEALTHCHECK" Dockerfile
if grep -E "FROM .+:latest" Dockerfile; then
  echo "ERROR: Unpinned ':latest' base image found in Dockerfile."
  exit 1
fi
if grep -rnE "vhaat_|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}" app.py logic.py templates Dockerfile README.md; then
  echo "ERROR: Potential hardcoded secret detected."
  exit 1
fi

echo "==> [4/4] Optional SAST / SCA checks (bandit & pip-audit)"
if command -v bandit >/dev/null 2>&1; then
  bandit -q -r app.py logic.py
elif [ -x ".venv/bin/bandit" ]; then
  .venv/bin/bandit -q -r app.py logic.py
else
  echo "bandit not installed locally (enforced in GitHub Actions & VibeHub SAST)."
fi

if command -v pip-audit >/dev/null 2>&1; then
  pip-audit -r requirements.txt
elif [ -x ".venv/bin/pip-audit" ]; then
  .venv/bin/pip-audit -r requirements.txt
else
  echo "pip-audit not installed locally (enforced in GitHub Actions & VibeHub SCA)."
fi

echo "Pipeline checks passed."
