#!/usr/bin/env bash
# 一键拉起 FastAPI(127.0.0.1:8787) 与 Vite(127.0.0.1:5173)，仅监听回环地址。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -f runtime/workbench.toml ]]; then
  echo "缺少 runtime/workbench.toml；请先执行："
  echo "  cp config/workbench.example.toml runtime/workbench.toml"
  exit 1
fi

export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
python3 -m uvicorn server.app:app --host 127.0.0.1 --port 8787 --app-dir src &
API_PID=$!
cleanup() { kill "$API_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM

cd src/web
if [[ ! -d node_modules ]]; then
  npm install --no-fund --no-audit
fi
npm run dev
