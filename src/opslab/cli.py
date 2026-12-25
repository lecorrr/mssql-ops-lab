"""The command line. It reads the arguments and calls functions that live elsewhere."""

import argparse
import contextlib
import sys
from collections.abc import Callable, Sequence

from opslab import (
    __version__,
    console,
    packages,
    pruning,
    store,
    turn,
    vault,
)
from opslab.errors import LabError

# Only one of these at a time. All others can run beside them: cashiers sell while a drill breaks something.
CHANGING = {
    "up", "start", "stop", "purge", "servers", "load", "drill", "case", "move", "patch", "replicate", "replace",
    "recover",
}  # fmt: skip
type Command = Callable[[argparse.Namespace], None]
type Add = Callable[[str, Command, str], argparse.ArgumentParser]


def _packages(_: argparse.Namespace) -> None:
    for package, downloaded in packages.fetch_all():
        console.say(f"{'downloaded' if downloaded else 'have it'}  {package.name} {package.version}")


def _secrets(arguments: argparse.Namespace) -> None:
    made = vault.create(renew=arguments.renew)
    console.say("\n".join(f"made {item}" for item in made) or "secrets/ has everything")
    if made:
        console.say("Keep a copy of secrets/ on another disk. Without it the backups cannot be opened.")


def _prune(_: argparse.Namespace) -> None:
    result = pruning.prune()
    console.say(f"{result.deleted} files with {result.bytes / 1e9:.1f} GB are out of the store, {result.kept} stay")
    if result.locked:
        console.say(f"{result.locked} more are old enough, but the lock on them has not run out yet")
    if result.deleted:
        console.step("the store gives the room back to the disk, and that can take some minutes")
        store.give_room_back()


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="opslab", description=__doc__)
    top.add_argument("--version", action="version", version=f"mssql-ops-lab {__version__}")
    commands = top.add_subparsers(dest="command", required=True)

    def add(name: str, run: Command, text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(run=run)
        return command

    _every_day(add)
    _to_build(add)
    return top


def _every_day(add: Add) -> None:
    add("prune", _prune, "delete backups from the store that nobody needs any more")


def _to_build(add: Add) -> None:
    add("packages", _packages, "download Microsoft's packages and check their checksums")


def changes_the_lab(parsed: argparse.Namespace) -> bool:
    """Without a name, `drill` and `case` only list what there is."""
    return parsed.command in CHANGING and getattr(parsed, "name", "") is not None


def main(arguments: Sequence[str] | None = None) -> int:
    parsed = parser().parse_args(arguments)
    try:
        with turn.take(parsed.command) if changes_the_lab(parsed) else contextlib.nullcontext():
            parsed.run(parsed)
    except LabError as error:
        console.warn(f"{parsed.command}: {error}")
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
