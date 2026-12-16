#!/bin/bash
# 第 58 轮：开发机本地 CI（与 .github/workflows/ci.yml 同款检查 + 活账本门禁）。
# 用法：bash tools/local_ci.sh
# 依赖：/var/tmp/polyglotlab_runtime/{deps,devtools,mypy,pyshim}（bootstrap_env.sh 构建）
# 说明：本机存在 /var/tmp/polyglotlab_runtime 时优先用它，否则回退系统检查器。
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
R=${POLYGLOTLAB_RUNTIME_ROOT:-/var/tmp/polyglotlab_runtime}
PYBIN=${POLYGLOTLAB_PYTHON:-python3}
if [ -d "$R/deps" ]; then
  export PATH="$R/pyshim:$R/devtools/bin:$HOME/.bun/bin:$PATH"
  export PYTHONPATH="$R/deps:$R/devtools"
  export POLYGLOTLAB_DEPS="$R/deps" POLYGLOTLAB_DEVTOOLS="$R/devtools" POLYGLOTLAB_MYPY="$R/mypy"
fi
export TMPDIR="${TMPDIR:-$HOME/projects/.pl_tmp}"
mkdir -p "$TMPDIR"
fail=0

echo "=== [1/4] 哈希锁一致性（重新生成后必须与已提交文件一致） ==="
tmp=$(mktemp)
if "$PYBIN" tools/gen_hash_lock.py --out "$tmp" >/dev/null; then
  if diff -q requirements.lock.hashes.txt "$tmp" >/dev/null 2>&1; then
    echo "hash-lock: PASS"
  else
    echo "hash-lock: FAIL（已提交文件与生成器不一致，请重跑 tools/gen_hash_lock.py）"
    fail=1
  fi
else
  echo "hash-lock: FAIL（生成器报告问题）"
  fail=1
fi
rm -f "$tmp"

echo "=== [2/4] 全量 pytest ==="
"$PYBIN" -m pytest -p no:pylama -q >/tmp/local_ci_pytest.log 2>&1 \
  && echo "pytest: PASS" || { echo "pytest: FAIL (tail)"; tail -20 /tmp/local_ci_pytest.log; fail=1; }

echo "=== [3/4] ruff + mypy 严格口径 ==="
RUFF="$R/devtools/bin/ruff"; [ -x "$RUFF" ] || RUFF=ruff
"$RUFF" check --ignore EXE002 src tools tests benchmarks \
  && echo "ruff: PASS" || { echo "ruff: FAIL"; fail=1; }
MYPYPATH= PYTHONPATH="$R/mypy:$R/deps:$R/devtools:$PWD/src" "$PYBIN" -m mypy src/polyglotlab \
  --ignore-missing-imports --show-error-codes --check-untyped-defs \
  && echo "mypy: PASS" || { echo "mypy: FAIL"; fail=1; }

echo "=== [4/4] 活账本门禁（仅当仓外回归日志存在） ==="
if [ -f "$HOME/projects/PolyglotLab_最终回归日志.txt" ]; then
  "$PYBIN" - <<'PYEOF' || fail=1
import json, sys
sys.path.insert(0, "tools")
import claim_gate as cg
r = cg.check_claim_gate()
print("CLAIM_GATE=" + r["status"])
sys.exit(0 if r["status"] == "PASS" else 1)
PYEOF
else
  echo "SKIP: 仓外回归日志不存在（干净克隆的预期状态）"
fi

echo "=== LOCAL_CI_RESULT=$([ $fail -eq 0 ] && echo PASS || echo FAIL) ==="
exit $fail
