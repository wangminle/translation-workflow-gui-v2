#!/usr/bin/env bash
# 从 FastAPI OpenAPI 生成前端 TypeScript 类型；生成结果参与 CI 漂移检查。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
OUT="src/web/src/api/openapi.d.ts"
python3 - <<'PY'
import json, sys
sys.path.insert(0, "src")
from server.app import app
with open("runtime/openapi.json", "w", encoding="utf-8") as fh:
    json.dump(app.openapi(), fh, ensure_ascii=False, indent=2)
print("wrote runtime/openapi.json")
PY
mkdir -p src/web/src/api
cd src/web
npx --yes openapi-typescript ../../runtime/openapi.json -o src/api/openapi.d.ts
echo "generated src/api/openapi.d.ts"
