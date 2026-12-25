#!/bin/bash
# Runs after every start of SQL Server and returns when it has opened its databases, or after ten minutes.
#
# For its first seconds SQL Server ignores a request to stop. systemd then waits half an hour for a stop that never
# comes, and so did the first version of this lab, which restarted the service right after installing it. While this
# script runs the service counts as "starting", and nobody restarts it too early.
#
# The cluster starts after that. It would kill a SQL Server that does not answer yet.
#
# It gives up without an error: recovery after a crash can take longer than that on a large database, and systemd must not
# shoot SQL Server for it.
set -uo pipefail

for _ in $(seq 3000); do
    if journalctl --quiet --output=cat "_SYSTEMD_INVOCATION_ID=$INVOCATION_ID" | grep --quiet --text "Recovery is complete"; then
        exit 0
    fi
    # systemd starts a service that has died again, but not before this script has ended.
    kill -0 "$MAINPID" 2>/dev/null || exit 0
    sleep 0.2
done
echo "SQL Server is still opening its databases. The service counts as started, its log says how far it is."
