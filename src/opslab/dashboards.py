"""Grafana's dashboards. `make dashboards` writes them, and a test fails if the files are older than this.

They are made here and not by hand because some rules hold for all of them: a server has the same colour on every panel,
a panel has one axis, and a number only turns red when there is an alert for it.
"""

import json
from collections.abc import Sequence
from typing import Any

from opslab import lab, monitoring

FOLDER = lab.ROOT / "monitoring" / "grafana" / "dashboards"
SOURCE = {"type": "prometheus", "uid": "prometheus"}
# Told apart by people who are colour-blind too, on Grafana's dark background. The order is part of that.
PALETTE = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
GREY = "#8e8e8e"
SERVERS = dict(zip((server.name for server in lab.SERVERS), PALETTE, strict=False))
DATABASES = dict(zip(("trade", "service", "dwh", "web", "tempdb"), PALETTE, strict=False))
# The categories of perf.WaitCategory.
WAITS = {
    **dict(
        zip(
            (
                "locks", "processor", "the other replicas", "reading from disk", "writing the log", "backups",
                "whoever asked", "the same page in memory",
            ),
            PALETTE,
            strict=True,
        )
    ),
    "memory": "#b8b8b8",
    "other": GREY,
}  # fmt: skip
COLUMNS = 24
Panel = dict[str, Any]


def _target(query: str, legend: str, letter: str = "A", *, table: bool = False, now: bool = False) -> dict[str, Any]:
    return {
        "refId": letter,
        "expr": query,
        "legendFormat": legend,
        "instant": now or table,
        "range": not (now or table),
        "format": "table" if table else "time_series",
    }


def number(  # noqa: PLR0913 - a panel has this many properties
    title: str,
    query: str,
    unit: str,
    text: str,
    *,
    legend: str = "",
    bad_from: float | None = None,
    bad_below: float | None = None,
    nothing: str = "unknown",
) -> Panel:
    """One value. It stays the colour of text until it is bad."""
    steps: list[dict[str, Any]] = [{"color": "text", "value": None}]
    if bad_from is not None:
        steps.append({"color": "red", "value": bad_from})
    if bad_below is not None:
        steps = [{"color": "red", "value": None}, {"color": "text", "value": bad_below}]
    return {
        "type": "stat",
        "title": title,
        "description": text,
        "targets": [_target(query, legend or title, now=True)],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "decimals": 0,
                "noValue": nothing,
                "color": {"mode": "thresholds"},
                "thresholds": {"mode": "absolute", "steps": steps},
            },
            "overrides": [],
        },
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "colorMode": "value",
            "graphMode": "none",
            "textMode": "name" if legend else "value",
        },
    }


def lines(  # noqa: PLR0913 - a panel has this many properties
    title: str,
    queries: str | Sequence[tuple[str, str]],
    unit: str,
    text: str,
    *,
    legend: str = "{{server}}",
    colours: dict[str, str] | None = None,
    most: float | None = None,
) -> Panel:
    """Something over time, on one axis. Several queries only if they are about the same thing in the same unit."""
    pairs = [(queries, legend)] if isinstance(queries, str) else list(queries)
    defaults: dict[str, Any] = {
        "unit": unit,
        "min": 0,
        "color": {"mode": "fixed", "fixedColor": GREY},
        "custom": {
            "lineWidth": 2,
            "fillOpacity": 0,
            "showPoints": "auto",
            "pointSize": 4,
            "spanNulls": 90_000,
            "axisBorderShow": False,
        },
    }
    if most is not None:
        defaults["custom"]["axisSoftMax"] = most
    return {
        "type": "timeseries",
        "title": title,
        "description": text,
        "targets": [_target(query, name, chr(ord("A") + index)) for index, (query, name) in enumerate(pairs)],
        "fieldConfig": {
            "defaults": defaults,
            "overrides": [
                {
                    "matcher": {"id": "byName", "options": name},
                    "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": colour}}],
                }
                for name, colour in (colours or SERVERS).items()
            ],
        },
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
    }


def table(
    title: str, queries: Sequence[tuple[str, str, str]], text: str, *, keys: Sequence[tuple[str, str]], nothing: str
) -> Panel:
    """Queries that have the same labels side by side: (query, column, unit). `keys` are the labels to show.

    A number without a name for its column stays away. Then only the labels say something.
    """
    letters = [chr(ord("A") + index) for index in range(len(queries))]
    # That is what Grafana calls them.
    fields = ["Value"] if len(queries) == 1 else [f"Value #{letter}" for letter in letters]
    names = {field: column for field, (_, column, _) in zip(fields, queries, strict=True) if column}
    names.update(dict(keys))
    order = {label: index for index, (label, _) in enumerate(keys)} | {
        field: len(keys) + index
        for index, (field, (_, column, _)) in enumerate(zip(fields, queries, strict=True))
        if column
    }
    return {
        "type": "table",
        "title": title,
        "description": text,
        "targets": [
            _target(query, "", letter, table=True) for letter, (query, _, _) in zip(letters, queries, strict=True)
        ],
        "transformations": [
            {"id": "merge", "options": {}},
            {"id": "filterFieldsByName", "options": {"include": {"names": list(order)}}},
            {"id": "organize", "options": {"indexByName": order, "renameByName": names}},
        ],
        "fieldConfig": {
            "defaults": {"noValue": nothing, "custom": {"align": "auto", "filterable": False, "minWidth": 90}},
            "overrides": [
                # The text above is for a table without lines. This is for a line without a value.
                {"matcher": {"id": "byRegexp", "options": "/.*/"}, "properties": [{"id": "noValue", "value": "–"}]},
                *(
                    {
                        "matcher": {"id": "byName", "options": column},
                        "properties": [{"id": "unit", "value": unit}, {"id": "decimals", "value": 0}],
                    }
                    for _, column, unit in queries
                    if unit
                ),
            ],
        },
        "options": {"showHeader": True, "cellHeight": "sm", "sortBy": [{"displayName": keys[0][1], "desc": False}]},
    }


def _dashboard(
    name: str,
    title: str,
    rows: Sequence[tuple[int, Sequence[Panel]]],
    variables: Sequence[dict[str, Any]] = (),
    hours: int = 1,
) -> dict[str, Any]:
    """Rows of panels that share the width equally."""
    panels: list[Panel] = []
    top = 0
    for height, row in rows:
        width = COLUMNS // len(row)
        for index, panel in enumerate(row):
            position = {"x": index * width, "y": top, "w": width, "h": height}
            panels.append({"id": len(panels) + 1, "datasource": SOURCE, "gridPos": position, **panel})
        top += height
    return {
        "uid": name,
        "title": title,
        "schemaVersion": 41,
        "editable": False,
        "time": {"from": f"now-{hours}h", "to": "now"},
        "refresh": "15s",
        "timezone": "browser",
        "links": [
            {"type": "dashboards", "title": "Dashboards", "asDropdown": False, "includeVars": False, "tags": ["lab"]}
        ],
        "tags": ["lab"],
        "templating": {"list": list(variables)},
        "panels": panels,
    }


def overview() -> dict[str, Any]:
    about = ", ".join(f'"{label}"' for label in monitoring.ABOUT)
    return _dashboard(
        "overview",
        "Overview",
        [
            (
                4,
                [
                    number(
                        "Primary",
                        '(mssql_replica_is_primary{database="trade"} == 1)'
                        ' or on () label_replace(vector(0), "server", "none", "", "")',
                        "none",
                        "The replica that takes the writes of trade.",
                        legend="{{server}}",
                        bad_below=1,
                    ),
                    number(
                        "Full replicas",
                        'sum(min by (replica) (mssql_replica_is_synchronized{database="trade"}))',
                        "suffix: of 3",
                        "They have everything that was confirmed. Any of them can take over without losing a sale.",
                        bad_below=3,
                    ),
                    number(
                        "In the cluster",
                        'sum(max by (node) (ha_cluster_pacemaker_nodes{status="online"}))',
                        "suffix: of 3",
                        "Two are a majority, one is not.",
                        bad_below=3,
                    ),
                    number(
                        "Last log backup",
                        'mssql_backup_age_seconds{database="trade", backup="log"}',
                        "s",
                        "Of trade, ago. If all three replicas were lost now, this much would be lost with them.",
                        bad_from=1020,
                    ),
                    number(
                        "Website behind",
                        "mssql_website_delay_seconds",
                        "s",
                        "From a change in the service centre to the website, all the way.",
                        bad_from=300,
                    ),
                    number(
                        "Last load",
                        "max(mssql_package_since_success_seconds)",
                        "s",
                        "Of the warehouse, ago, by the package that has waited longest.",
                        bad_from=1200,
                    ),
                ],
            ),
            (
                6,
                [
                    table(
                        "What somebody has to look at now",
                        [(f'label_join(ALERTS{{alertstate="firing"}}, "about", " ", {about})', "", "")],
                        "The alerts that are firing. The mail about each of them names the page with the first step.",
                        keys=[("severity", "Severity"), ("alertname", "Alert"), ("about", "About")],
                        nothing="Nothing",
                    )
                ],
            ),
            (
                8,
                [
                    lines(
                        "Batches per second",
                        "rate(mssql_batches_total[1m])",
                        "short",
                        "Everything that was sent to a server, large or small.",
                    ),
                    lines(
                        "Cores in use",
                        "rate(mssql_processor_seconds_total[1m])",
                        "short",
                        "By SQL Server itself. The lab gives each server at most four.",
                        most=1,
                    ),
                ],
            ),
            (
                8,
                [
                    lines(
                        "Confirmed, but not applied yet",
                        "max by (server) (mssql_replica_not_applied_bytes)"
                        ' and on (server) mssql_replica_is_primary{database="trade"} == 0',
                        "bytes",
                        "Safe on the replica's disk. After a failover it has to be applied before anybody can work.",
                    ),
                    lines(
                        "Longest wait for a lock",
                        "mssql_blocked_longest_seconds",
                        "s",
                        "Of the requests that are waiting right now.",
                    ),
                ],
            ),
        ],
    )


def server_load() -> dict[str, Any]:
    server = {
        "name": "server",
        "label": "Server",
        "type": "query",
        "datasource": SOURCE,
        "definition": "label_values(mssql_uptime_seconds, server)",
        "query": {"query": "label_values(mssql_uptime_seconds, server)", "refId": "servers"},
        "refresh": 2,
        "sort": 1,
        "current": {"text": "sql1", "value": "sql1"},
    }

    def counter(name: str) -> str:
        return f'rate(mssql_{name}_total{{server="$server"}}[2m])'

    def latency(operation: str, kind: str) -> str:
        ours = 'database!~"model|master|msdb|dba|distribution"'
        labels = f'{{server="$server", operation="{operation}", kind="{kind}", {ours}}}'
        return f"rate(mssql_file_seconds_total{labels}[2m]) / (rate(mssql_file_operations_total{labels}[2m]) > 0)"

    one = {"used": PALETTE[0], "wanted": PALETTE[1]}
    return _dashboard(
        "load",
        "What keeps a server busy",
        [
            (
                9,
                [
                    lines(
                        "What requests wait for",
                        'rate(mssql_wait_seconds_total{server="$server"}[2m])',
                        "short",
                        "Seconds of waiting in every second, of all requests. perf.WaitsBetween has the single kinds.",
                        legend="{{waited_for}}",
                        colours=WAITS,
                    ),
                ],
            ),
            (
                8,
                [
                    lines(
                        "Time of a read from a data file",
                        latency("read", "data"),
                        "s",
                        "What is not in memory has to be read from the disk.",
                        legend="{{database}}",
                        colours=DATABASES,
                    ),
                    lines(
                        "Time of a write to the log",
                        latency("write", "log"),
                        "s",
                        "Every confirmed change waits for this one, and then for the other replicas.",
                        legend="{{database}}",
                        colours=DATABASES,
                    ),
                ],
            ),
            (
                8,
                [
                    lines(
                        "Memory of SQL Server",
                        [
                            ('mssql_memory_bytes{server="$server", kind="used"}', "used"),
                            ('mssql_memory_bytes{server="$server", kind="wanted"}', "wanted"),
                        ],
                        "bytes",
                        "If it stays below what it wants, the machine has no more to give.",
                        colours=one,
                    ),
                    lines(
                        "How long a page stays in memory",
                        'mssql_page_life_seconds{server="$server"} / 60',
                        "m",
                        "A sudden fall means that something read a lot and pushed everything else out.",
                        legend="{{server}}",
                    ),
                ],
            ),
            (
                8,
                [
                    lines(
                        "Compilations in a hundred batches",
                        f"100 * {counter('compilations')} / {counter('batches')}",
                        "short",
                        "High numbers: the application sends values as text, and every statement is a new one.",
                        legend="{{server}}",
                    ),
                    lines(
                        "Waits for locks per second",
                        counter("lock_waits"),
                        "short",
                        "How often a request found that somebody else holds what it needs.",
                        legend="{{server}}",
                    ),
                ],
            ),
        ],
        [server],
    )


def recovery() -> dict[str, Any]:
    return _dashboard(
        "recovery",
        "Could we get everything back?",
        [
            (
                10,
                [
                    table(
                        "Newest backups in the store",
                        [
                            ("max by (database, backup) (mssql_backup_age_seconds)", "Age", "s"),
                            ("max by (database, backup) (mssql_backup_allowed_age_seconds)", "Allowed", "s"),
                            ("max by (database, backup) (mssql_backup_stored_bytes)", "Stored", "bytes"),
                        ],
                        "Of the store's own list of files, not of what a server says it has sent.",
                        keys=[("database", "Database"), ("backup", "Backup")],
                        nothing="None",
                    ),
                    table(
                        "Last restore drills",
                        [
                            ("max by (database) (mssql_drill_is_good)", "Good (1 = yes)", ""),
                            ("max by (database) (mssql_drill_restore_seconds)", "Restore took", "s"),
                        ],
                        "Every week each database is restored from the store and checked.",
                        keys=[("database", "Database")],
                        nothing="No drill yet",
                    ),
                ],
            ),
            (
                8,
                [
                    lines(
                        "Delayed copies are behind by",
                        "mssql_delayed_copy_behind_seconds / 60",
                        "m",
                        "On purpose, by half an hour. That long there is to notice that something was deleted.",
                        legend="{{database}}",
                        colours=DATABASES,
                    ),
                    lines(
                        "Log that cannot be used again yet",
                        'max by (database) (mssql_log_in_use_bytes{database=~"trade|service|dwh"})',
                        "bytes",
                        "It waits for a backup, for a replica or for replication. mssql_log_waits_for says which.",
                        legend="{{database}}",
                        colours=DATABASES,
                    ),
                ],
            ),
            (
                8,
                [
                    lines(
                        "Free on the disk with the data",
                        'mssql_disk_free_bytes{folder="/sql/data"}',
                        "bytes",
                        "In the lab all servers share the disk of one computer.",
                    ),
                    lines(
                        "Taken in the store",
                        'sum by (database) (mssql_backup_stored_bytes{database=~"trade|service|dwh"})',
                        "bytes",
                        "Full and log backups together, compressed and encrypted.",
                        legend="{{database}}",
                        colours=DATABASES,
                    ),
                ],
            ),
        ],
        hours=3,
    )


DASHBOARDS = {"overview.json": overview, "load.json": server_load, "recovery.json": recovery}


def build() -> dict[str, str]:
    return {name: json.dumps(make(), indent=1) + "\n" for name, make in DASHBOARDS.items()}


def write_all() -> list[str]:
    """Writes the dashboards that differ from what is there. Returns their names."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    changed = []
    for name, content in build().items():
        path = FOLDER / name
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8")
            changed.append(name)
    return changed
