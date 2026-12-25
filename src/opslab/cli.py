"""The command line. It reads the arguments and calls functions that live elsewhere."""

import argparse
import contextlib
import sys
import time
from collections.abc import Callable, Sequence

from opslab import (
    __version__,
    big,
    cases,
    cashiers,
    cluster,
    console,
    dashboards,
    databases,
    drills,
    explain,
    group,
    history,
    install,
    lab,
    lifecycle,
    measurements,
    packages,
    patch,
    promises,
    pruning,
    rebuild,
    replication,
    room,
    servers,
    shell,
    sql,
    ssis,
    status,
    store,
    turn,
    up,
    vault,
)
from opslab.errors import LabError

REPLICAS = [replica.name for replica in lab.REPLICAS]
# Only one of these at a time. All others can run beside them: cashiers sell while a drill breaks something.
CHANGING = {
    "up", "start", "stop", "purge", "servers", "load", "drill", "case", "move", "patch", "replicate", "replace",
    "recover",
}  # fmt: skip
# `recover` asks for itself, because it is for the day on which servers are switched off or gone.
ASKING = {
    "status", "verify", "sell", "drill", "case", "sql", "shell", "move", "patch", "prune", "explain", "replicate",
    "replace", "load",
}  # fmt: skip
type Command = Callable[[argparse.Namespace], None]
type Add = Callable[[str, Command, str], argparse.ArgumentParser]


def _up(arguments: argparse.Namespace) -> None:
    up.everything(arguments.scale)


def _packages(_: argparse.Namespace) -> None:
    for package, downloaded in packages.fetch_all():
        console.say(f"{'downloaded' if downloaded else 'have it'}  {package.name} {package.version}")


def _secrets(arguments: argparse.Namespace) -> None:
    made = vault.create(renew=arguments.renew)
    console.say("\n".join(f"made {item}" for item in made) or "secrets/ has everything")
    if made:
        console.say("Keep a copy of secrets/ on another disk. Without it the backups cannot be opened.")


def _servers(_: argparse.Namespace) -> None:
    up.servers_only()


def _start(_: argparse.Namespace) -> None:
    lifecycle.start()


def _stop(_: argparse.Namespace) -> None:
    freed = lifecycle.stop()
    console.say(
        f"Everything has stopped, and {freed.memory / room.GIB:.1f} GiB of memory are free again. The disks stay."
    )


def _purge(arguments: argparse.Namespace) -> None:
    if not arguments.yes:
        console.say("This deletes the servers with their databases, all backups, the images, packages/ and secrets/.")
        console.confirm("Type yes to go on: ", "yes")
    freed = lifecycle.remove()
    memory, disk = freed.memory / room.GIB, freed.disk / room.GIB
    console.say(f"Nothing of the lab is left. {memory:.1f} GiB of memory and {disk:.1f} GiB of disk are free again.")
    console.say(
        f"What all projects share is still there: {lifecycle.build_cache()} that Docker keeps from building images "
        "(docker builder prune) and what uv has downloaded (uv cache clean)."
    )


def _status(_: argparse.Namespace) -> None:
    for part in status.read():
        console.say(f"\n{part.title}")
        if part.rows:
            console.table(part.header, part.rows)
        else:
            console.say("nothing")


def _verify(_: argparse.Namespace) -> None:
    broken = 0
    for promise, problem in promises.check():
        console.say(f"{'BROKEN' if problem else 'ok':6}  {promise}{f': {problem}' if problem else ''}")
        broken += bool(problem)
    if broken:
        raise LabError(f"{broken} promises are not kept")


def _load(arguments: argparse.Namespace) -> None:
    if arguments.replace:
        console.say("This deletes the trade system's database with every sale in it, and makes a new history.")
        console.confirm("Type yes to go on: ", "yes")
    history.load(history.SCALES[arguments.scale], replace=arguments.replace)


def _sql(arguments: argparse.Namespace) -> None:
    if arguments.statement is None:
        shell.interactive(arguments.server, arguments.database)
        return
    with sql.connect(arguments.server, arguments.database, timeout_s=arguments.timeout) as session:
        rows = session.rows(arguments.statement)
    console.say("\n".join(session.messages))
    if rows:
        console.table(list(rows[0]), [list(row.values()) for row in rows])
    else:
        console.say("Done, and no rows came back.")


def _shell(arguments: argparse.Namespace) -> None:
    if arguments.command_line is None:
        shell.interactive(arguments.server)
    else:
        console.say(shell.on_server(arguments.server, arguments.command_line, timeout_s=600).rstrip())


def _move(arguments: argparse.Namespace) -> None:
    to = arguments.server or cluster.successor()
    if to == group.primary():
        console.step(f"{to} is the primary already")
        return
    seconds = cluster.move_primary(to)
    console.step(f"{to} is the primary after {seconds:.0f} s")
    group.wait_until_synchronized(lab.GROUP_DATABASES)
    console.step("all three replicas have everything")


def _replace(arguments: argparse.Namespace) -> None:
    console.say(f"This throws away {arguments.server} with its disk and builds a new one in its place.")
    console.confirm("Type yes to go on: ", "yes")
    rebuild.replace(arguments.server, console.step)


def _replicate(_: argparse.Namespace) -> None:
    replication.start_over()
    console.step("replication has started again")
    replication.wait_until_equal()
    console.step("the website has what the service centre has")


def _recover_alone(arguments: argparse.Namespace) -> None:
    servers.expect_running()
    others = " and ".join(name for name in REPLICAS if name != arguments.server)
    console.say(
        f"{arguments.server} will work without the others. If they come back by themselves, there are two primaries."
    )
    console.confirm(f"Type yes if {others} are off and stay off: ", "yes")
    names = rebuild.go_on_alone(arguments.server, accept_loss=arguments.accept_loss)
    cluster.wait_for_primary(arguments.server, timeout_s=30)
    console.step(f"{arguments.server} works alone, with: {', '.join(names)}")


def _recover_three(arguments: argparse.Namespace) -> None:
    servers.expect_there()
    others = " and ".join(name for name in REPLICAS if name != arguments.server)
    console.say(f"This deletes the databases of the group on {others}, and copies those of {arguments.server} there.")
    console.confirm("Type yes to go on: ", "yes")
    rebuild.three_again(arguments.server, lab.GROUP_DATABASES)
    console.step("all three replicas have everything again")


def _recover_from_store(_: argparse.Namespace) -> None:
    console.say(
        "This throws away sql1, sql2 and sql3 with whatever is still on their disks, and restores the last backups."
    )
    console.confirm("Type yes to go on: ", "yes")
    rebuild.from_the_store(console.step)
    rebuild.fill_the_group(lab.GROUP_DATABASES)
    console.step("all three replicas have everything again")
    rebuild.connect_the_others(console.step)


def _sell(arguments: argparse.Namespace) -> None:
    """Something to look at on the dashboards."""
    crew = cashiers.Crew(per_second=arguments.per_second)
    console.say(f"Cashiers sell for {arguments.minutes:g} min. Ctrl+C sends them home earlier.")
    crew.start()
    try:
        time.sleep(arguments.minutes * 60)
    except KeyboardInterrupt:
        console.say()
    finally:
        report = crew.stop()
    console.say(f"{report}. Lost: {len(cashiers.missing(report.sales))}")


def _drill(arguments: argparse.Namespace) -> None:
    if arguments.name is None:
        console.table(("drill", "what happens"), [(name, drills.title(name)) for name in drills.DRILLS])
        return
    for name in drills.DRILLS if arguments.name == "all" else [arguments.name]:
        console.say(f"\n{name}: {drills.title(name)}")
        runs = [story.measured for story in drills.run(name, arguments.times)]
        header = ("measured", *(f"run {number}" for number in range(1, len(runs) + 1)))
        every = dict.fromkeys(what for run in runs for what in run)
        console.table(header, [(what, *(run.get(what, "") for run in runs)) for what in every])


def _case(arguments: argparse.Namespace) -> None:
    if arguments.name is None:
        console.table(("case", "what it is about"), [(name, cases.title(name)) for name in cases.CASES])
        return
    for case in cases.run(list(cases.CASES) if arguments.name == "all" else [arguments.name]):
        console.say(f"\n{case.name}: {case.title}")
        rows = [
            (what, f"{cost.ms:,.1f} ms", f"{cost.pages:,}" if cost.pages else "") for what, cost in case.costs.items()
        ]
        console.table(("", "time", "pages read"), rows)
        for what, value in case.facts.items():
            console.say(f"{what} {value}")


def _big(arguments: argparse.Namespace) -> None:
    found = big.run(arguments.gb, console.step, keep=arguments.keep)
    rows = [(each.task, each.usual, f"{each.usual_s:,.1f} s", each.better, f"{each.better_s:,.1f} s") for each in found]
    console.table(("task", "the usual way", "", "the way for a large database", ""), rows)
    for note in filter(None, (each.note for each in found)):
        console.say(note)


def _patch(arguments: argparse.Namespace) -> None:
    patch.roll(install.build_in_use() if arguments.to == "same" else arguments.to)


def _prune(_: argparse.Namespace) -> None:
    result = pruning.prune()
    console.say(f"{result.deleted} files with {result.bytes / 1e9:.1f} GB are out of the store, {result.kept} stay")
    if result.locked:
        console.say(f"{result.locked} more are old enough, but the lock on them has not run out yet")
    if result.deleted:
        console.step("the store gives the room back to the disk, and that can take some minutes")
        store.give_room_back()


def _explain(arguments: argparse.Namespace) -> None:
    header, rows = explain.fields(arguments.table) if arguments.table else explain.objects()
    console.table(header, rows)


def _ssis(_: argparse.Namespace) -> None:
    console.say("\n".join(ssis.write_all()))


def _dashboards(_: argparse.Namespace) -> None:
    console.say("\n".join(dashboards.write_all()))


def _numbers(_: argparse.Namespace) -> None:
    console.say("\n".join(measurements.write_all()) or "The documentation has the numbers that were measured last")


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="opslab", description=__doc__)
    top.add_argument("--version", action="version", version=f"mssql-ops-lab {__version__}")
    commands = top.add_subparsers(dest="command", required=True)

    def add(name: str, run: Command, text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(run=run)
        return command

    _on_and_off(add)
    _to_try(add)
    _every_day(add)
    _to_repair(add)
    _to_build(add)
    return top


def _on_and_off(add: Add) -> None:
    command = add("up", _up, "build the whole lab, or bring it up to date")
    _add_scale(command)
    add("start", _start, "start a lab that was stopped")
    add("stop", _stop, "stop everything, which gives the memory back; the disks stay")
    command = add("purge", _purge, "delete the lab: containers, disks, images, packages and secrets")
    command.add_argument("--yes", action="store_true", help="do not ask")


def _to_try(add: Add) -> None:
    command = add("sell", _sell, "let cashiers sell through the listener")
    command.add_argument("--minutes", type=_positive, default=10.0)
    command.add_argument("--per-second", type=_positive, default=20.0, metavar="SALES")
    command = add("drill", _drill, "break something on purpose, repair it and measure; without a name: list the drills")
    command.add_argument("name", nargs="?", choices=[*drills.DRILLS, "all"])
    command.add_argument("--times", type=_times, default=1, metavar="N", help="one run alone can be a lucky one")
    command = add("case", _case, "a slow query, its repair and both times; without a name: list the cases")
    command.add_argument("name", nargs="?", choices=[*cases.CASES, "all"])
    command = add("big", _big, "measure what changes with a large database, on an instance that is deleted afterwards")
    command.add_argument("--gb", type=_positive, default=120.0, metavar="GIGABYTES")
    command.add_argument("--keep", action="store_true", help="do not delete the instance at the end")


def _every_day(add: Add) -> None:
    add("status", _status, "one look at everything")
    add("verify", _verify, "check what the lab promises; fails if a promise is not kept")
    command = add("sql", _sql, "run a statement on a server, or open sqlcmd there")
    command.add_argument("server", choices=[machine.name for machine in (*lab.SERVERS, lab.LISTENER, lab.BIG)])
    command.add_argument("statement", nargs="?")
    command.add_argument("--database", default=databases.TOOLBOX)
    command.add_argument("--timeout", type=int, default=3600, metavar="SECONDS")
    command = add("shell", _shell, "run a command on a server as root, or open a shell there")
    command.add_argument("server", choices=[machine.name for machine in (*lab.SERVERS, lab.BIG)])
    command.add_argument("command_line", nargs="?", metavar="COMMAND")
    command = add("move", _move, "make another server the primary")
    command.add_argument("server", nargs="?", choices=REPLICAS, help="default: any that has everything")
    command = add("patch", _patch, "update SQL Server on one server after the other")
    command.add_argument(
        "--to",
        choices=[*install.BUILDS, "same"],
        default=install.BUILDS[-1],
        help="same: only restart the servers where a changed setting waits for it",
    )
    add("prune", _prune, "delete backups from the store that nobody needs any more")
    command = add("explain", _explain, "the trade system's tables with the names people know, or the fields of one")
    command.add_argument("table", nargs="?")


def _to_repair(add: Add) -> None:
    add("replicate", _replicate, "forget what was on its way to the website, and make its copy anew")
    command = add("replace", _replace, "build a new server in the place of one that is lost")
    command.add_argument("server", choices=[machine.name for machine in lab.SERVERS])
    recover = add("recover", _recover_alone, "for when the cluster cannot help itself, see docs/runbooks")
    ways = recover.add_subparsers(dest="way", required=True)
    way = ways.add_parser("alone", help="the last server of three goes on without the others")
    way.set_defaults(run=_recover_alone)
    way.add_argument("server", choices=REPLICAS)
    way.add_argument("--accept-loss", action="store_true", help="even if it lacks work that was confirmed")
    way = ways.add_parser("three", help="build the group again around the server that works alone")
    way.set_defaults(run=_recover_three)
    way.add_argument("server", choices=REPLICAS)
    way = ways.add_parser("from-store", help="all three are lost: new servers, and the databases from their backups")
    way.set_defaults(run=_recover_from_store)


def _to_build(add: Add) -> None:
    command = add("load", _load, "make the trade system's database with a history of sales")
    _add_scale(command)
    command.add_argument("--replace", action="store_true", help="drop the one that is there first")
    add("packages", _packages, "download Microsoft's packages and check their checksums")
    command = add("secrets", _secrets, "make the passwords, keys and certificates that are missing")
    command.add_argument("--renew", action="store_true", help="also new certificates for the servers and the store")
    add("servers", _servers, "start the servers and give all of them their settings, logins and jobs")
    add("ssis", _ssis, "write the packages of Integration Services to ssis/")
    add("dashboards", _dashboards, "write Grafana's dashboards to monitoring/")
    add("numbers", _numbers, "write what was measured into the documentation")


def _add_scale(command: argparse.ArgumentParser) -> None:
    sizes = "; ".join(f"{name}: {scale.text}" for name, scale in history.SCALES.items())
    command.add_argument("--scale", choices=history.SCALES, default="small", help=sizes)


def _positive(text: str) -> float:
    value = float(text)
    if not 0 < value < 10_000:
        raise argparse.ArgumentTypeError(f"{text} is not a number between 0 and 10,000")
    return value


def _times(text: str) -> int:
    value = int(text)
    if not 1 <= value <= 20:
        raise argparse.ArgumentTypeError(f"{text} is not a whole number from 1 to 20")
    return value


def only_lists(parsed: argparse.Namespace) -> bool:
    """`drill` and `case` without a name."""
    return getattr(parsed, "name", "") is None


def changes_the_lab(parsed: argparse.Namespace) -> bool:
    return parsed.command in CHANGING and not only_lists(parsed)


def asks_the_servers(parsed: argparse.Namespace) -> bool:
    """The instance for large databases is no part of the lab, and can be there without it."""
    elsewhere = getattr(parsed, "server", None) == lab.BIG.name
    return parsed.command in ASKING and not only_lists(parsed) and not elsewhere


def main(arguments: Sequence[str] | None = None) -> int:
    parsed = parser().parse_args(arguments)
    try:
        with turn.take(parsed.command) if changes_the_lab(parsed) else contextlib.nullcontext():
            if asks_the_servers(parsed):
                servers.expect_running()
            parsed.run(parsed)
    except LabError as error:
        console.warn(f"{parsed.command}: {error}")
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
