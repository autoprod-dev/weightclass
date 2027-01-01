#!/usr/bin/env bash
# Shared WeightClass HQ publish step (v1.23.146). Every deploy path (feature work, clip rollouts) must finish through this.
# Usage: tools/wc-publish.sh "commit message" [candidate-base-url]
# The candidate defaults to the live repo served locally on http://127.0.0.1:18794 (started here if needed).
# 1) takes the deploy lock  2) runs the frame-by-frame gate (coach incl. Admin -> My app, Solo, client; 375/390/430;
#    cold, reload; web + Android; admin login refreshed; a skipped My app counts as FAIL)  3) commits and pushes only if it passes.
set -u
MSG="${1:?commit message required}"
LIVE=/home/box/prototypes/weightclass-live
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$LIVE" || exit 2
if [ -z "${WC_DEPLOY_LOCK_HELD:-}" ]; then
  exec 9>/workspace/pp381/deploy.lock
  flock -w 900 9 || { echo "PUBLISH: could not get deploy lock"; exit 2; }
fi
BASE="${2:-}"
if [ -z "$BASE" ]; then
  BASE=http://127.0.0.1:18794
  if ! curl -s -o /dev/null "$BASE/app/version.json"; then
    (cd "$LIVE" && nohup python3 -m http.server 18794 --bind 127.0.0.1 >/tmp/srv18794.log 2>&1 &)
    sleep 1
  fi
fi
SERVED=$(curl -s "$BASE/app/version.json?nc=$RANDOM")
WANT=$(cat app/version.json)
[ "$SERVED" = "$WANT" ] || { echo "PUBLISH: candidate server serves $SERVED but repo has $WANT"; exit 2; }
if ! WC_DEPLOY_LOCK_HELD=1 "$HERE/deploy-gate.sh" "$BASE"; then
  echo "PUBLISH: BLOCKED by flicker gate - nothing committed or pushed"
  exit 1
fi
python3 /workspace/wc-fcm/secretscan.py "$LIVE" || { echo "PUBLISH: secret scan failed"; exit 1; }
git add -u
if git diff --cached --quiet; then
  git fetch -q origin main || true
  if [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ]; then echo "PUBLISH: nothing to commit"; exit 0; fi
  echo "PUBLISH: already committed locally; pushing through the pre-push gate"
else
  git commit -q -m "$MSG" || exit 1
fi
git push -q origin main || exit 1
echo "PUBLISHED: $(git log -1 --oneline)"
