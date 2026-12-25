#!/usr/bin/env bash
# Managed by Ansible
# Runs the packages one after the other: the lists, the sales, and every price list that lies in the inbox.
#
# Only warehouse-load.service starts this, and systemd does not run a service twice at the same time. That matters:
# two dtexec at once get in each other's way on Linux.
set -uo pipefail

cd /opt/etl || exit 1
failed=0

run() {
    # E and W: errors and warnings go to the journal. What a run did is in dwh.etl.Run.
    echo "$1"
    /opt/ssis/bin/dtexec /F "$1.dtsx" /Conf "$1.dtsConfig" /Rep EW "${@:2}"
}

run Dimensions || failed=1
run Sales || failed=1

for file in /srv/etl/inbox/*.csv; do
    [[ -e "$file" ]] || continue
    name=$(basename "$file")
    # The name goes on a command line and comes from outside.
    if [[ ! "$name" =~ ^[A-Za-z0-9._-]+$ ]]; then
        echo "refused, because of the characters in its name: $name" >&2
        mv -- "$file" "/srv/etl/refused/$(date -u +%Y%m%dT%H%M%S).csv"
        failed=1
        continue
    fi
    mv -- "$file" /srv/etl/work/prices.csv
    folder=archive
    run SupplierPrices /Set "\\Package.Variables[User::FileName].Properties[Value];$name" || { folder=refused; failed=1; }
    mv -- /srv/etl/work/prices.csv "/srv/etl/$folder/$(date -u +%Y%m%dT%H%M%S)_$name"
done
exit "$failed"
