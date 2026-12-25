#!/bin/bash
# Tells the cluster what to look after: the availability group, and the address that has to be where the primary is.
# Everything goes in as one change, so that the cluster never sees a half of it.
set -euo pipefail

group=$1
address=$2

if pcs resource config ag_cluster >/dev/null 2>&1; then
    echo "the resources are there"
    exit 0
fi

work=$(mktemp -d)
finish() {
    local code=$?
    [ "$code" -eq 0 ] || tail -n 5 "$work/log" >&2
    rm -rf "$work"
    exit "$code"
}
trap finish EXIT
change() { pcs -f "$work/after.xml" "$@"; }

describe() {
    pcs cluster cib "$work/before.xml"
    cp "$work/before.xml" "$work/after.xml"

    # A cluster for real data needs fencing: a way to switch off a server that no longer answers, through its power supply
    # or its hypervisor. Containers have neither, so it is off here. docs/high-availability.md says what protects the data
    # in its place, and what does not.
    change property set stonith-enabled=false
    change property set cluster-recheck-interval=2min
    change property set start-failure-is-fatal=true
    # By default the cluster does only one thing at a time, on all servers together, as soon as one of them has a load average
    # above 1.6 for each processor. Linux counts who waits for a disk, too, so for a busy SQL Server that is nothing. Before
    # a promotion the agent needs ten seconds on each server, and one after the other that is a longer outage.
    change property set load-threshold=400%
    # After its start each server waits this long for the one that is in charge. After a power cut there is none, and by
    # default that would be 20 seconds in which nobody can sell.
    change property set dc-deadtime=5s
    # What runs stays where it is. Without this, a server that comes back after its network was gone still has the score
    # of a primary, and the cluster restarts healthy replicas to make room for it. That was a second outage.
    change resource defaults update resource-stickiness=100

    # A check needs 6 seconds when all is well, and nothing else can happen to a server while it runs. The agent suggests two
    # for each secondary, every 10 and every 12 seconds, so in a failover each step had to wait for one of them.
    # One is enough, but it has to come often: after a failover the agent takes the other secondary offline, and only that
    # server's next check brings it back. Until then no commit gets a second copy, and nobody can work. 11 seconds is a
    # little more than what the agent sleeps before each promotion, so no check falls due in that time.
    # The two roles need different intervals. The cluster tells the checks of a resource apart by nothing else.
    # By default it waits 60 seconds for the answer. For a primary that hangs that is too long.
    # A server whose check has failed is left alone for a minute (failure-timeout). Without the threshold the cluster
    # waited until the server that had hung was there again, and made that same one the primary.
    change resource create ag_cluster ocf:mssql:ag ag_name="$group" \
        op monitor interval=10s timeout=30s role=Master \
        op monitor interval=11s timeout=60s role=Slave \
        meta failure-timeout=60s migration-threshold=1 promotable notify=true
    change resource create listener_address ocf:heartbeat:IPaddr2 ip="$address" cidr_netmask=24 op monitor interval=10s
    change constraint colocation add listener_address with Promoted ag_cluster-clone INFINITY
    change constraint order promote ag_cluster-clone then start listener_address
}

# In its first seconds the cluster still writes into its configuration itself, and refuses a change to what was there
# before.
for attempt in 1 2 3 4 5; do
    describe >"$work/log" 2>&1
    if pcs cluster cib-push "$work/after.xml" diff-against="$work/before.xml" >>"$work/log" 2>&1; then
        echo "changed: resources"
        exit 0
    fi
    sleep 3
done
echo "The cluster refused its resources $attempt times. The last answer was:" >&2
exit 1
