#!/usr/bin/env bash
# 本地「CI」等价物（WBS 3.12 / 5.4）：一条命令跑完全部验收，任一步失败即非零退出。
#
#   ./scripts/check.sh             离线：pytest（unit + contract）→ vitest → tsc
#   ./scripts/check.sh --real      追加真实流水线用例（只在临时副本上跑，生产批次与台账 SHA-256 零变化）
#   ./scripts/check.sh --e2e       追加浏览器端到端回归 scripts/e2e_regression.py（需本机 Chrome；会先 npm run build）
#   ./scripts/check.sh --openapi   追加 OpenAPI → 前端类型漂移检查（scripts/gen_openapi_types.sh）
#   ./scripts/check.sh --ledger    追加 task-list.md 结构检查
#
# 全程只监听/访问回环地址；不提交、不推送。验收清单见 tests/acceptance-matrix.md。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONDONTWRITEBYTECODE=1

if ! python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 13))'; then
  echo "需要 Python 3.13+ 且已安装项目依赖；当前 python3：$(command -v python3)" >&2
  exit 2
fi

REAL=0; E2E=0; OPENAPI=0; LEDGER=0
for arg in "$@"; do
  case "$arg" in
    --real) REAL=1 ;;
    --e2e) E2E=1 ;;
    --openapi) OPENAPI=1 ;;
    --ledger) LEDGER=1 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "未知参数：$arg（可用 --real --e2e --openapi --ledger）" >&2; exit 2 ;;
  esac
done

FAILED=()
run() {
  local name="$1"; shift
  echo; echo "==> $name"
  local started=$SECONDS
  if "$@"; then
    echo "    OK（$((SECONDS - started))s）"
  else
    echo "    FAILED：$*" >&2
    FAILED+=("$name")
  fi
}

run "后端离线用例 pytest" python3 -m pytest -p no:cacheprovider -o addopts="" -q tests/unit tests/contract
run "前端单元测试 vitest" bash -c 'cd src/web && npx vitest run'
run "前端类型检查 tsc" bash -c 'cd src/web && npx tsc --noEmit -p tsconfig.json'
if [[ "$REAL" == "1" ]]; then
  run "真实流水线用例（临时副本）" env WORKBENCH_REAL_PIPELINE=1 python3 -m pytest -p no:cacheprovider -o addopts="" -q tests/real -m real_pipeline
fi
if [[ "$E2E" == "1" ]]; then
  run "前端生产构建" bash -c 'cd src/web && npm run build'
  run "浏览器端到端回归（一次性实例）" python3 scripts/e2e_regression.py
fi
if [[ "$OPENAPI" == "1" ]]; then
  run "OpenAPI → TypeScript 类型漂移" bash -c '
    cp src/web/src/api/openapi.d.ts "$TMPDIR/openapi.before.d.ts"
    scripts/gen_openapi_types.sh >/dev/null || exit 1
    if ! diff -q "$TMPDIR/openapi.before.d.ts" src/web/src/api/openapi.d.ts >/dev/null; then
      echo "OpenAPI 类型有漂移：请提交重新生成的 src/web/src/api/openapi.d.ts" >&2
      diff "$TMPDIR/openapi.before.d.ts" src/web/src/api/openapi.d.ts | head -40 >&2
      exit 1
    fi'
fi
if [[ "$LEDGER" == "1" ]]; then
  CLI="$HOME/.agents/skills/task-list-initialization/scripts/task_list_cli.py"
  if [[ -f "$CLI" ]]; then
    run "task-list.md 结构检查" python3 "$CLI" check --file task-list.md
  else
    echo "    跳过：未安装 task-list-initialization 技能 CLI"
  fi
fi

echo
if (( ${#FAILED[@]} )); then
  echo "✗ 未通过：${FAILED[*]}"
  exit 1
fi
echo "✓ 全部通过"
