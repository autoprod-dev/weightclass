#!/usr/bin/env bash
# WeightClass HQ pre-deploy gate (v1.23.145). Run before publishing a build.
# Usage: tools/deploy-gate.sh [base-url]      default: the built release at http://127.0.0.1:18793
# Runs the frame-by-frame load check for coach (incl. Admin -> My app), Solo and client,
# at 375/390/430 px, cold load and reload, as web and as the Android app wrapper.
# Exit 0 = safe to publish. Anything else = do NOT publish.
set -u
BASE="${1:-http://127.0.0.1:18793}"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="/workspace/flicker-gate-$(date +%Y%m%d-%H%M%S)"
if [ -z "${WC_DEPLOY_LOCK_HELD:-}" ]; then
  exec 9>/workspace/pp381/deploy.lock
  flock -w 600 9 || { echo "DEPLOY GATE: could not get deploy lock"; exit 2; }
fi
fail=0
for mode in web android; do
  flag=""; [ "$mode" = android ] && flag="--android"
  echo "== frame check ($mode) on $BASE"
  python3 "$HERE/flicker-check.py" --base "$BASE" --refresh-admin $flag --out "$OUT/$mode"
  rc=$?
  [ $rc -ne 0 ] && { echo "frame check ($mode) failed rc=$rc"; fail=1; }
done
if [ $fail -ne 0 ]; then echo "DEPLOY GATE: BLOCKED - do not publish"; exit 1; fi
echo "DEPLOY GATE: PASSED - ok to publish"
