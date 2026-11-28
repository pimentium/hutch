#!/usr/bin/env bash
# Starts the Hutch service and restarts it if it fails. Run with --help for usage.

scriptDir="$(cd "$(dirname "$0")" && pwd)" || exit 1

# Do not cd: relative paths on the command line belong to the caller's directory.
SERVICE="${HUTCH_SERVICE:-$scriptDir/server.py}"
RESTART_DELAY="${HUTCH_RESTART_DELAY:-3}"
if [ -n "$HUTCH_PYTHON" ]; then
    PYTHON="$HUTCH_PYTHON"
elif [ -x "$scriptDir/.venv/bin/python" ]; then
    PYTHON="$scriptDir/.venv/bin/python"
else
    PYTHON=python3
fi

ShowUsage() {
    cat <<'EOF'
usage: start.sh [--restart-delay SECONDS] [server options]

Runs server.py and restarts it after a failure. Stops on Ctrl-C, SIGTERM, a normal
exit, or invalid arguments/settings (exit status 2).

  --help                   show this help and the server options
  --restart-delay SECONDS  wait before restarting (default 3) [HUTCH_RESTART_DELAY]

All other arguments are passed to server.py:

EOF
}

UsageError() {
    echo "start.sh: error: $1" >&2
    exit 2
}

# Take out the options meant for this script; keep everything else for the service.
serviceArgs=()
wantsHelp=0
while [ $# -gt 0 ]; do
    case "$1" in
        --restart-delay)
            [ $# -ge 2 ] || UsageError "--restart-delay needs a value"
            RESTART_DELAY="$2"
            shift
            ;;
        --restart-delay=*)
            RESTART_DELAY="${1#*=}"
            ;;
        --help)
            wantsHelp=1
            ;;
        *)
            serviceArgs[${#serviceArgs[@]}]="$1"
            ;;
    esac
    shift
done

if [ "$wantsHelp" -eq 1 ]; then
    ShowUsage
    exec "$PYTHON" "$SERVICE" --help
fi

case "$RESTART_DELAY" in
    ''|*[!0-9]*) UsageError "restart delay must be a whole number of seconds" ;;
esac

stopping=0
childPid=""

StopRequested() {
    if [ -n "$childPid" ]; then
        # First request asks politely; a second one forces a hung service to exit.
        if [ "$stopping" -eq 0 ]; then
            kill -TERM "$childPid" 2>/dev/null
        else
            kill -KILL "$childPid" 2>/dev/null
        fi
    fi
    stopping=1
}
trap StopRequested INT TERM

while [ "$stopping" -eq 0 ]; do
    "$PYTHON" "$SERVICE" "${serviceArgs[@]}" &
    childPid=$!
    wait "$childPid"
    status=$?
    # A trapped signal interrupts 'wait': keep waiting until the service has really gone.
    while kill -0 "$childPid" 2>/dev/null; do
        wait "$childPid"
        status=$?
    done
    childPid=""

    [ "$stopping" -eq 1 ] && break
    case "$status" in
        0|130|143)  # normal exit, SIGINT, SIGTERM
            exit 0
            ;;
        2)  # bad arguments or settings: restarting cannot help
            exit 2
            ;;
    esac

    echo "Hutch exited with status $status; restarting in ${RESTART_DELAY}s (Ctrl-C to stop)" >&2
    sleep "$RESTART_DELAY" &
    childPid=$!
    wait "$childPid"
    childPid=""
done

exit 0
