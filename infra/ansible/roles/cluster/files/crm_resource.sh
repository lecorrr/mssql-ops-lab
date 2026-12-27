#!/bin/bash
# Stands in front of the cluster's own command of this name, because /usr/local/sbin comes first in the PATH.
#
# Microsoft's agent asks it for the primary before every health check. When a primary comes back from the dead, the
# cluster takes it for the primary for one more second, beside the new one, and the answer has two names. The agent does
# not expect that, and takes the new primary offline: docs/postmortems/26-two-primaries-for-a-second.md
set -euo pipefail

real=/usr/sbin/crm_resource
[[ " $* " == *" --locate "* ]] || exec "$real" "$@"

# A health check needs six seconds and may take 30. If there are two names for ten, they are not left over from before,
# and the agent has to know.
for _ in $(seq 20); do
    code=0
    answer=$("$real" "$@") || code=$?
    primaries=$(grep --count --extended-regexp ' (Master|Promoted)$' <<<"$answer") || true
    [ "$primaries" -gt 1 ] || break
    sleep 0.5
done
[ -z "$answer" ] || echo "$answer"
exit "$code"
