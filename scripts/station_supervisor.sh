#!/usr/bin/env bash
# Keep the station up across a reset, the way a charge point comes back after one.
#
# EVerest's system module answers Reset by exiting the whole manager ("Performing hard reset
# now", then "Unexpected module exit; manager is exiting"), so a run that sends Reset lost the
# station and every case after it errored with "the station went away ... and did not come back
# within 90s" - 18 of 27 cases in run 52061693014. A real charge point reboots and dials back in,
# so this restarts the station and lets the suite's reconnect wait cover the gap.
#
# It runs as its own script rather than as an inline loop in the workflow step because a GitHub
# Actions `run:` block is executed with `bash -e`. An inline `while` loop whose station command
# exits non-zero is killed by -e on the first crash: run 52067889498's log ends at "manager is
# exiting" with no restart line, which is exactly that. A script with its own options is immune,
# and tests/test_interop_workflow.py runs this one against a station that exits non-zero to keep
# it that way.
#
# usage: station_supervisor.sh <working-directory> <station-script> <log-file>
set -u
# A station that exits non-zero is the normal case here, not an error: `set +e` makes the loop
# survive it however this script is invoked, including `bash -e`.
set +e

workdir=${1:?working directory}
station=${2:?station script}
log=${3:?log file}
delay=${STATION_RESTART_DELAY:-2}

while true; do
  ( cd "$workdir" && exec "$station" ) >>"$log" 2>&1
  status=$?
  echo "--- station exited with status $status, restarting in ${delay}s ---" >>"$log"
  sleep "$delay"
done
