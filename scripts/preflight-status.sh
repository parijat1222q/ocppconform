#!/usr/bin/env bash
# Is a preflight actually running? Asked as a command, because the way it was asked before lied.
#
# `pgrep -f preflight.sh` matches the command line of the shell that runs it, so it answered
# RUNNING for a preflight that had been dead for three quarters of an hour - the push looked like
# it was waiting its turn while nothing was running at all, and the next wake discovered it. A
# liveness check you have to remember is the same check that lies again tomorrow, so the states a
# caller has to tell apart are named here and the caller reads the exit code.
#
#   scripts/preflight-status.sh <log>                    # pid file from .git/preflight.pid
#   scripts/preflight-status.sh <log> --stale-seconds 600
#   PREFLIGHT_PIDFILE=/tmp/x.pid scripts/preflight-status.sh <log>
#
# Exit: 0 finished green, 1 finished red, 2 running, 3 dead without a verdict, 4 running but quiet.
# State 3 is the one that cost an hour: no process and no verdict is a killed run, not a slow one.
set -u

log=${1:?usage: scripts/preflight-status.sh <log> [--pidfile PATH] [--stale-seconds N]}

# A guard that is not installed is not a guard: say so on every call.
hooks_path=$(git config --get core.hooksPath 2>/dev/null || true)
if [ "${hooks_path:-}" != "scripts/hooks" ]; then
  echo "WARNING: the pre-push hook is not installed (core.hooksPath=${hooks_path:-<unset>})."
  echo "  A push is not gated by a preflight verdict. Run scripts/install-hooks.sh."
fi
shift

gitdir=$(git rev-parse --git-dir 2>/dev/null || echo .git)
pidfile=${PREFLIGHT_PIDFILE:-$gitdir/preflight.pid}
stale=600
while [ $# -gt 0 ]; do
  case "$1" in
    --pidfile) pidfile=$2; shift 2 ;;
    --stale-seconds) stale=$2; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 64 ;;
  esac
done

age_of() {
  if [ -f "$1" ]; then
    echo $(( $(date +%s) - $(stat -c %Y "$1" 2>/dev/null || echo "$(date +%s)") ))
  else
    echo -1
  fi
}

pid=""
if [ -f "$pidfile" ]; then
  pid=$(tr -dc '0-9' < "$pidfile" 2>/dev/null)
fi

running=0
if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
  running=1
fi

log_age=$(age_of "$log")
if [ "$log_age" -lt 0 ]; then
  echo "NO LOG: $log does not exist, so no preflight has written anything there."
  if [ "$running" -eq 1 ]; then
    echo "  pid $pid is alive; it may be writing somewhere else."
    exit 2
  fi
  exit 3
fi

verdict=$(grep -aE '^(PREFLIGHT OK|PREFLIGHT FAILED)' "$log" 2>/dev/null | tail -1)

if [ "$running" -eq 1 ]; then
  if [ "$log_age" -gt "$stale" ]; then
    echo "RUNNING BUT QUIET: pid $pid, no output for ${log_age}s (threshold ${stale}s)."
    echo "  A live pid with a frozen log is a hang, not progress."
    exit 4
  fi
  echo "RUNNING: pid $pid, last output ${log_age}s ago."
  exit 2
fi

case "$verdict" in
  "PREFLIGHT OK"*)
    echo "FINISHED GREEN: $verdict (last output ${log_age}s ago)."
    exit 0
    ;;
  "PREFLIGHT FAILED"*)
    echo "FINISHED RED:"
    grep -a '^FAILED: ' "$log" 2>/dev/null | sed 's/^/  /'
    exit 1
    ;;
esac

echo "DEAD WITHOUT A VERDICT: no preflight process and no PREFLIGHT OK/FAILED line in $log."
echo "  last output ${log_age}s ago; last line: $(tail -n 1 "$log" 2>/dev/null)"
echo "  That is a killed run, not a slow one. Relaunch it, and say in the report that it died."
exit 3
