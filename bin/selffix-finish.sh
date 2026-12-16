#!/bin/bash
# Reloads Vini after a self-fix and reverts the fix if Vini does not come back healthy (protected file, plain bash on purpose:
# it must work even when a fix broke Vini's Python). Usage: selffix-finish.sh <base-sha> <fix-sha>
# Writes state/selffix-result.json {"status": "fixed" | "reverted" | "broken", ...}; the next Vini announces it by voice.
# Test hooks (env): VINI_LAUNCHCTL, VINI_CURL, VINI_LOG, VINI_PGREP, VINI_WAIT (seconds to wait for "ready"), VINI_SETTLE, VINI_ALERT.
set -u
APP="$(cd "$(dirname "$0")/.." && pwd)"; BASE="${1:?base sha}"; FIX="${2:?fix sha}"
LOG="${VINI_LOG:-$HOME/Library/Logs/vol1/hey-vini.log}"; STATE="$APP/state"; mkdir -p "$STATE"
LAUNCHCTL="${VINI_LAUNCHCTL:-launchctl}"; CURL="${VINI_CURL:-curl}"; PGREP="${VINI_PGREP:-pgrep}"
LABEL="gui/$(id -u)/com.vol1.hey-vini"; WAIT="${VINI_WAIT:-90}"; SETTLE="${VINI_SETTLE:-20}"
ALERT="${VINI_ALERT:-$APP/../../monitoring/alerts/bin/alert}"
GIT=(git -c user.name="Vini self-fix" -c user.email="vini@localhost")

result() { printf '{"status":"%s","base":"%s","fix":"%s","at":"%s"}\n' "$1" "$BASE" "$FIX" "$(date '+%Y-%m-%d %H:%M:%S')" > "$STATE/selffix-result.json"; }

reload_and_check() {   # 0 = Vini came back healthy
  local n; n=$(wc -l < "$LOG" 2>/dev/null || echo 0)
  "$LAUNCHCTL" kickstart -k "$LABEL" >/dev/null 2>&1
  local i ready=0
  for ((i = 0; i < WAIT; i++)); do
    if tail -n +"$((n + 1))" "$LOG" 2>/dev/null | grep -q "Hey Vini ready"; then ready=1; break; fi
    sleep 1
  done
  [ "$ready" = 1 ] || return 1
  sleep "$SETTLE"
  "$PGREP" -f heyvini.main >/dev/null 2>&1 || return 1
  if tail -n +"$((n + 1))" "$LOG" 2>/dev/null | grep -q "phone app server on"; then
    "$CURL" -sf -m 5 "http://127.0.0.1:${VINI_PHONE_PORT:-8326}/health" >/dev/null 2>&1 || return 1
  fi
  return 0
}

cd "$APP" || exit 1
if reload_and_check; then result fixed; exit 0; fi

# Not healthy: put every file back exactly as it was before the fix, commit that, reload again.
for f in $(git diff --name-only --diff-filter=A "$BASE" HEAD); do git rm -q -f -- "$f" 2>/dev/null; rm -f -- "$f"; done
git checkout "$BASE" -- . 2>/dev/null
git add -A
"${GIT[@]}" commit -q -m "selffix: revert (Vini did not come back healthy after $FIX)" 2>/dev/null
if reload_and_check; then result reverted; else
  result broken
  [ -x "$ALERT" ] && "$ALERT" "Vini did not come back healthy, even after reverting the self-fix. Tell Claude to check Vini." >/dev/null 2>&1
fi
