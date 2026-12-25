"""The alert rules, with Prometheus' own test tool. Every case starts from a lab in which all is well, and changes one
thing. So it also shows that nothing else fires because of it.
"""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import yaml

from opslab import lab

RULES = lab.ROOT / "monitoring" / "prometheus" / "rules" / "alerts.yml"
REPLICAS = [replica.name for replica in lab.REPLICAS]


def _healthy() -> dict[str, str]:
    """Series and their values, as `promtool` writes them: 5+2x3 is 5, 7, 9, 11."""
    series = {'up{job="sql_exporter"}': "1"}
    for server in (server.name for server in lab.SERVERS):
        reads = f'{{database="trade",kind="data",operation="read",server="{server}"}}'
        series |= {
            f'up{{job="sqlserver",server="{server}"}}': "1",
            f'mssql_settings_different{{server="{server}"}}': "0",
            f'mssql_certificate_days_left{{certificate="backup_certificate",server="{server}"}}': "3000",
            f'mssql_damaged_pages{{server="{server}"}}': "0",
            f'mssql_repaired_pages{{server="{server}"}}': "0",
            f'mssql_blocked_longest_seconds{{server="{server}"}}': "0",
            f'mssql_oldest_transaction_seconds{{server="{server}"}}': "2",
            f'mssql_deadlocks_total{{server="{server}"}}': "5",
            f'mssql_waiting_for_memory{{server="{server}"}}': "0",
            f'mssql_disk_free_bytes{{folder="/sql/data",server="{server}"}}': "50e9",
            f'mssql_disk_size_bytes{{folder="/sql/data",server="{server}"}}': "100e9",
            f'mssql_log_in_use_bytes{{database="trade",server="{server}"}}': "1e7",
            f"mssql_file_seconds_total{reads}": "0+0.3x1000",
            f"mssql_file_operations_total{reads}": "0+300x1000",
            f'mssql_job_since_success_seconds{{agent_job="dba - statistics",server="{server}"}}': "40000",
            f'mssql_job_allowed_seconds{{agent_job="dba - statistics",server="{server}"}}': "93600",
        }
    for server in REPLICAS:
        series |= {
            f'mssql_replica_is_primary{{database="trade",server="{server}"}}': "1" if server == "sql1" else "0",
            f'mssql_replica_is_synchronized{{database="trade",replica="{server}",server="sql1"}}': "1",
            f'mssql_login_checksum{{server="{server}"}}': "-1261833753",
            f'mssql_group_secondaries_needed{{server="{server}"}}': "1",
            f'ha_cluster_corosync_quorate{{server="{server}"}}': "1",
            f'ha_cluster_pacemaker_maintenance_mode_enabled{{server="{server}"}}': "0",
            **{
                f'ha_cluster_pacemaker_nodes{{node="{node}",server="{server}",status="online"}}': "1"
                for node in REPLICAS
            },
            **{
                f'ha_cluster_pacemaker_fail_count{{node="{node}",resource="ag_cluster",server="{server}"}}': "0"
                for node in REPLICAS
            },
        }
    return series | {
        'mssql_login_checksum{server="sql4"}': "17",
        'mssql_backup_age_seconds{backup="log",database="trade",server="sql4"}': "200",
        'mssql_backup_allowed_age_seconds{backup="log",database="trade",server="sql4"}': "480",
        'mssql_backup_age_seconds{backup="full",database="trade",server="sql4"}': "50000",
        'mssql_backup_allowed_age_seconds{backup="full",database="trade",server="sql4"}': "93600",
        'mssql_job_last_failed{agent_job="dba - backup chain",server="sql4"}': "0",
        'mssql_drill_is_good{database="trade",server="sql4"}': "1",
        'mssql_delayed_copy_behind_seconds{database="trade",server="sql4"}': "1900",
        'mssql_delayed_copy_wanted_seconds{database="trade",server="sql4"}': "1800",
        'mssql_delayed_copy_is_held{database="trade",server="sql4"}': "0",
        'mssql_package_since_success_seconds{package="Sales",server="sql4"}': "250",
        'mssql_package_allowed_seconds{package="Sales",server="sql4"}': "1200",
        'mssql_package_last_failed{package="SupplierPrices",server="sql4"}': "0",
        'mssql_website_delay_seconds{server="sql4"}': "40",
    }


@dataclass(frozen=True)
class Case:
    name: str
    after: str
    changes: dict[str, str | None]
    # What has to fire: the alert's name and the labels it fires with. Nothing at all if there is none.
    fires: dict[str, dict[str, str]] = field(default_factory=dict)


CRITICAL, WARNING = {"severity": "critical"}, {"severity": "warning"}
CASES = [
    Case("all is well", "2h", {}),
    Case(
        "a server does not answer",
        "3m",
        {'up{job="sqlserver",server="sql4"}': "0"},
        {"ServerDown": {**CRITICAL, "job": "sqlserver", "server": "sql4"}},
    ),
    Case("a server is restarted", "3m", {'up{job="sqlserver",server="sql4"}': "1x3 0x2 1x100"}),
    Case(
        "no primary",
        "3m",
        {'mssql_replica_is_primary{database="trade",server="sql1"}': "0"},
        {"NoPrimary": {**CRITICAL, "database": "trade"}},
    ),
    Case(
        "two primaries",
        "3m",
        {'mssql_replica_is_primary{database="trade",server="sql2"}': "1"},
        {"NoPrimary": {**CRITICAL, "database": "trade"}},
    ),
    Case(
        "a primary that waits for a second server, and none has everything",
        "3m",
        {
            f'mssql_replica_is_synchronized{{database="trade",replica="{replica}",server="sql1"}}': "0"
            for replica in ("sql2", "sql3")
        },
        {"NoPrimary": {**CRITICAL, "database": "trade"}},
    ),
    Case(
        # What the monitoring saw on the day of docs/postmortems/20-the-cancelled-check.md. Nobody was told.
        "the primary comes back for some seconds and is gone again",
        "3m",
        {
            'mssql_replica_is_primary{database="trade",server="sql1"}': "1x2 0x100",
            'mssql_replica_is_primary{database="trade",server="sql2"}': "0x4 1 1 0x4 1 1 0x5 1x100",
            **{
                f'mssql_replica_is_synchronized{{database="trade",replica="{replica}",server="sql1"}}': "1x2 stale"
                for replica in REPLICAS
            },
            **{
                f'mssql_replica_is_synchronized{{database="trade",replica="{replica}",server="sql2"}}': values
                for replica, values in (
                    ("sql1", "_x4 0 1 stale _x3 0 1 stale _x4 0 1x100"),
                    ("sql2", "_x4 1 1 stale _x3 1 1 stale _x4 1x100"),
                    ("sql3", "_x4 0 0 stale _x3 0 0 stale _x4 0 0 0 1x100"),
                )
            },
        },
        {"NoPrimary": {**CRITICAL, "database": "trade"}},
    ),
    Case(
        "the primary moves",
        "3m",
        {
            'mssql_replica_is_primary{database="trade",server="sql1"}': "1x3 0x100",
            'mssql_replica_is_primary{database="trade",server="sql2"}': "0x6 1x100",
        },
    ),
    Case(
        "the old primary is gone and a new one took over",
        "10m",
        {
            'mssql_replica_is_primary{database="trade",server="sql1"}': "1x3 _x100",
            'mssql_replica_is_primary{database="trade",server="sql2"}': "0x5 1x100",
        },
    ),
    Case(
        "no replica answers",
        "10m",
        {f'mssql_replica_is_primary{{database="trade",server="{server}"}}': None for server in REPLICAS},
        {"GroupSilent": CRITICAL},
    ),
    Case(
        "after the primary is lost nobody answers at all, which is no reason to say that it is over",
        "6m",
        {f'mssql_replica_is_primary{{database="trade",server="{server}"}}': "0x19 stale" for server in REPLICAS},
        {"NoPrimary": {**CRITICAL, "database": "trade"}},
    ),
    Case(
        "a replica falls behind",
        "6m",
        {'mssql_replica_is_synchronized{database="trade",replica="sql3",server="sql1"}': "0"},
        {"ReplicaNotSynchronized": {**WARNING, "database": "trade", "server": "sql3"}},
    ),
    Case(
        "the old primary has not heard yet that there is a new one, and both speak for all replicas",
        "10m",
        {f'mssql_replica_is_synchronized{{database="trade",replica="{name}",server="sql2"}}': "1" for name in REPLICAS},
    ),
    Case(
        "a rebuild was not finished",
        "20m",
        {'mssql_group_secondaries_needed{server="sql1"}': "0"},
        {"CommitsAlone": CRITICAL},
    ),
    Case(
        "one member of the cluster says that another is gone",
        "3m",
        {'ha_cluster_pacemaker_nodes{node="sql3",server="sql1",status="online"}': "0"},
        {"ClusterMemberMissing": {**WARNING, "node": "sql3"}},
    ),
    Case(
        "a member is cut off",
        "2m",
        {'ha_cluster_corosync_quorate{server="sql2"}': "0"},
        {"ClusterWithoutMajority": {**CRITICAL, "server": "sql2"}},
    ),
    Case(
        "a rule keeps the primary where it is",
        "20m",
        {
            "ha_cluster_pacemaker_location_constraints{"
            'constraint="cli-prefer-ag_cluster-clone",node="sql2",resource="ag_cluster-clone",role="Promoted",'
            'server="sql1"}': "1"
        },
        {"PrimaryPinned": {**WARNING, "constraint": "cli-prefer-ag_cluster-clone"}},
    ),
    Case(
        "maintenance is over and the cluster does not know",
        "40m",
        {'ha_cluster_pacemaker_maintenance_mode_enabled{server="sql1"}': "1"},
        {"MaintenanceModeLeftOn": CRITICAL},
    ),
    Case(
        "Pacemaker could not promote",
        "6m",
        {'ha_cluster_pacemaker_fail_count{node="sql2",resource="ag_cluster",server="sql1"}': "3"},
        {"ClusterActionFailed": {**WARNING, "node": "sql2", "resource": "ag_cluster"}},
    ),
    Case(
        "a password was changed on one replica only",
        "15m",
        {'mssql_login_checksum{server="sql2"}': "99"},
        {"LoginsDiffer": WARNING},
    ),
    Case(
        "log backups stopped, and the last one is eleven minutes old",
        "6m",
        {'mssql_backup_age_seconds{backup="log",database="trade",server="sql4"}': "300+15x1000"},
        {"BackupTooOld": {**CRITICAL, "backup": "log", "database": "trade", "server": "sql4"}},
    ),
    Case(
        "a log backup is missing",
        "7m",
        {'mssql_job_last_failed{agent_job="dba - backup chain",server="sql4"}': "1"},
        {"BackupChainBroken": {**CRITICAL, "agent_job": "dba - backup chain", "server": "sql4"}},
    ),
    Case(
        "a restore did not work",
        "1m",
        {'mssql_drill_is_good{database="trade",server="sql4"}': "0"},
        {"RestoreDrillFailed": {**CRITICAL, "database": "trade", "server": "sql4"}},
    ),
    Case(
        "the delayed copy stands still",
        "12m",
        {'mssql_delayed_copy_behind_seconds{database="trade",server="sql4"}': "3700"},
        {"DelayedCopyBehind": {**WARNING, "database": "trade", "server": "sql4"}},
    ),
    Case(
        "somebody works with the delayed copy",
        "2h",
        {
            'mssql_delayed_copy_behind_seconds{database="trade",server="sql4"}': "9000",
            'mssql_delayed_copy_is_held{database="trade",server="sql4"}': "1",
        },
    ),
    Case(
        "somebody forgot the delayed copy",
        "13h",
        {'mssql_delayed_copy_is_held{database="trade",server="sql4"}': "1"},
        {"DelayedCopyHeld": {**WARNING, "database": "trade", "server": "sql4"}},
    ),
    Case(
        "a disk is nearly full",
        "16m",
        {'mssql_disk_free_bytes{folder="/sql/data",server="sql1"}': "4e9"},
        {"DiskNearlyFull": {**CRITICAL, "folder": "/sql/data", "server": "sql1"}},
    ),
    Case(
        "a large disk is nearly full of other things, and there is still room for a long time",
        "4h",
        {
            'mssql_disk_size_bytes{folder="/sql/data",server="sql1"}': "2e12",
            'mssql_disk_free_bytes{folder="/sql/data",server="sql1"}': "80e9-1e6x1000",
        },
    ),
    Case(
        "a new server fills its disk for the first time",
        "1h",
        {'mssql_disk_free_bytes{folder="/sql/data",server="sql1"}': "60e9-200e6x1000"},
    ),
    Case(
        "a disk will be full tomorrow",
        "4h",
        {'mssql_disk_free_bytes{folder="/sql/data",server="sql1"}': "50e9-100e6x1000"},
        {"DiskNearlyFull": {**CRITICAL, "folder": "/sql/data", "server": "sql1"}},
    ),
    Case(
        "the log grows",
        "40m",
        {'mssql_log_in_use_bytes{database="trade",server="sql1"}': "3e9"},
        {"LogNotReused": {**WARNING, "database": "trade", "server": "sql1"}},
    ),
    Case(
        "a page is damaged",
        "1m",
        {'mssql_damaged_pages{server="sql2"}': "1"},
        {"DamagedPages": {**CRITICAL, "server": "sql2"}},
    ),
    Case(
        "a page was damaged and came back from another replica",
        "1m",
        {'mssql_repaired_pages{server="sql2"}': "1"},
        {"PagesRepaired": {**WARNING, "server": "sql2"}},
    ),
    Case(
        "the disk is slow",
        "30m",
        {'mssql_file_seconds_total{database="trade",kind="data",operation="read",server="sql1"}': "0+30x1000"},
        {"SlowDisk": {**WARNING, "database": "trade", "kind": "data", "operation": "read", "server": "sql1"}},
    ),
    Case(
        "somebody waits for a lock",
        "3m",
        {'mssql_blocked_longest_seconds{server="sql1"}': "0+15x100"},
        {"Blocked": {**CRITICAL, "server": "sql1"}},
    ),
    Case(
        "somebody went home without a COMMIT",
        "10m",
        {'mssql_oldest_transaction_seconds{server="sql1"}': "3700"},
        {"OldTransaction": {**WARNING, "server": "sql1"}},
    ),
    Case(
        "deadlocks",
        "1h",
        {'mssql_deadlocks_total{server="sql1"}': "0+1x1000"},
        {"Deadlocks": {**WARNING, "server": "sql1"}},
    ),
    Case(
        "no memory for a query",
        "6m",
        {'mssql_waiting_for_memory{server="sql1"}': "2"},
        {"NoMemoryForQueries": {**WARNING, "server": "sql1"}},
    ),
    Case(
        "a job was switched off",
        "6m",
        {'mssql_job_since_success_seconds{agent_job="dba - statistics",server="sql2"}': "100000"},
        {"JobOverdue": {**WARNING, "agent_job": "dba - statistics", "server": "sql2"}},
    ),
    Case(
        "the warehouse is not loaded",
        "6m",
        {'mssql_package_since_success_seconds{package="Sales",server="sql4"}': "1300"},
        {"WarehouseLoadOverdue": {**WARNING, "package": "Sales", "server": "sql4"}},
    ),
    Case(
        "a price list was refused",
        "1m",
        {'mssql_package_last_failed{package="SupplierPrices",server="sql4"}': "1"},
        {"PriceListRefused": {**WARNING, "package": "SupplierPrices", "server": "sql4"}},
    ),
    Case(
        "replication stands still",
        "20m",
        {'mssql_website_delay_seconds{server="sql4"}': "0+15x1000"},
        {"WebsiteBehind": {**WARNING, "server": "sql4"}},
    ),
    Case(
        "a setting was changed by hand",
        "20m",
        {'mssql_settings_different{server="sql3"}': "2"},
        {"SettingsChanged": {**WARNING, "server": "sql3"}},
    ),
    Case(
        "a certificate expires",
        "1m",
        {'mssql_certificate_days_left{certificate="backup_certificate",server="sql1"}': "30"},
        {"CertificateExpires": {**WARNING, "certificate": "backup_certificate", "server": "sql1"}},
    ),
    Case(
        "the exporter does not answer",
        "3m",
        {'up{job="sql_exporter"}': "0"},
        {"MonitoringBlind": {**CRITICAL, "job": "sql_exporter"}},
    ),
]


def _values(text: str, steps: int) -> str:
    """A single number is that number all the time."""
    return f"{text}x{steps}" if "x" not in text and "_" not in text else text


def _seconds(text: str) -> int:
    return int(text[:-1]) * {"m": 60, "h": 3600}[text[-1]]


def _as_promtool_wants_it(case: Case, step_s: int) -> dict[str, object]:
    steps = _seconds(case.after) // step_s + 1
    series = {name: value for name, value in (_healthy() | case.changes).items() if value is not None}
    fires = [
        "ALERTS{"
        + ",".join(f'{key}="{value}"' for key, value in {"alertname": alert, "alertstate": "firing", **labels}.items())
        + "}"
        for alert, labels in case.fires.items()
    ]
    return {
        "name": case.name,
        "interval": f"{step_s}s",
        "input_series": [{"series": name, "values": _values(value, steps)} for name, value in series.items()],
        "promql_expr_test": [
            {
                "expr": 'ALERTS{alertstate="firing"}',
                "eval_time": case.after,
                "exp_samples": [{"labels": labels, "value": 1} for labels in fires],
            }
        ],
    }


def test_every_alert_fires_when_it_should_and_nothing_else_does(tmp_path: Path) -> None:
    # A clock that ticks every 15 seconds would take half a minute for the cases that last hours.
    files = {15: "minutes.yml", 120: "hours.yml"}
    for step_s, name in files.items():
        cases = [case for case in CASES if (_seconds(case.after) >= 3600) == (name == "hours.yml")]
        content = {
            "rule_files": ["/rules/alerts.yml"],
            "evaluation_interval": f"{step_s}s",
            "tests": [_as_promtool_wants_it(case, step_s) for case in cases],
        }
        (tmp_path / name).write_text(yaml.safe_dump(content, sort_keys=False), encoding="utf-8")
    tmp_path.chmod(0o755)
    compose = yaml.safe_load((lab.ROOT / "compose.yaml").read_text(encoding="utf-8"))
    command = [
        "docker", "run", "--rm", "--network", "none", "-v", f"{RULES.parent}:/rules:ro", "-v", f"{tmp_path}:/tests:ro",
        "--entrypoint", "promtool", compose["services"]["prometheus"]["image"], "test", "rules",
        *(f"/tests/{name}" for name in files.values()),
    ]  # fmt: skip
    done = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


def _alerts() -> list[dict[str, Any]]:
    content = yaml.safe_load(RULES.read_text(encoding="utf-8"))
    return [rule for group in content["groups"] for rule in group["rules"] if "alert" in rule]


@pytest.mark.parametrize("alert", _alerts(), ids=lambda alert: alert["alert"])
def test_every_alert_has_a_case_here_and_a_runbook(alert: dict[str, Any]) -> None:
    assert any(alert["alert"] in case.fires for case in CASES)
    assert alert["labels"]["severity"] in {"critical", "warning"}
    runbook = lab.ROOT / "docs" / "runbooks" / f"{alert['annotations']['runbook']}.md"
    assert runbook.is_file(), f"{runbook.name} is missing"
