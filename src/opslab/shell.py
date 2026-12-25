"""Runs other programs. A program that fails raises, and the message carries what it said."""

import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from opslab import lab
from opslab.errors import LabError


class CommandError(LabError):
    """A program ended with an error. The message is the end of what it said, and output is all of it."""

    def __init__(self, command: Sequence[str], code: int, output: str) -> None:
        super().__init__(f"Exit code {code} from: {' '.join(command)}\n{output[-1500:]}")
        self.output = output


def run(
    command: Sequence[str],
    *,
    stdin: str | bytes | None = None,
    env: Mapping[str, str] | None = None,
    timeout_s: float = 120,
    cwd: Path = lab.ROOT,
) -> str:
    """Returns what the program printed. Use it for everything whose output matters."""
    given = stdin.encode() if isinstance(stdin, str) else stdin
    try:
        result = subprocess.run(
            command, input=given, env=env, timeout=timeout_s, cwd=cwd, capture_output=True, check=False
        )
    except FileNotFoundError as error:
        raise LabError(f"'{command[0]}' is not installed") from error
    except subprocess.TimeoutExpired as error:
        raise LabError(f"No answer within {timeout_s:.0f} s from: {' '.join(command)}") from error
    output, errors = (text.decode(errors="replace") for text in (result.stdout, result.stderr))
    if result.returncode != 0:
        # Ansible gives the reason to one of them and a mere warning to the other.
        raise CommandError(command, result.returncode, "\n".join(filter(None, (output.strip(), errors.strip()))))
    return output


def show(command: Sequence[str], *, env: Mapping[str, str] | None = None, cwd: Path = lab.ROOT) -> None:
    """Lets the program write to the screen itself, for long work that a person wants to follow."""
    result = subprocess.run(command, env=env, cwd=cwd, check=False)
    if result.returncode != 0:
        raise LabError(f"Exit code {result.returncode} from: {' '.join(command)}")


def compose(*arguments: str, stdin: str | None = None, timeout_s: float = 120) -> str:
    return run(["docker", "compose", *arguments], stdin=stdin, timeout_s=timeout_s)


def on_server(server: str, script: str, *, stdin: str | None = None, timeout_s: float = 60) -> str:
    """Runs a root shell on a server. For drills and for the first contact; everything regular goes through Ansible."""
    return compose("exec", "-T", server, "bash", "-ec", script, stdin=stdin, timeout_s=timeout_s)
