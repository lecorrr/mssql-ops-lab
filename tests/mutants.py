"""Changes the program in a thousand small ways, and fails if the tests notice fewer of them than before.

mutmut does it, with the settings in pyproject.toml, and has no limit of its own. What survives now is mostly a text or
a timeout. `uv run mutmut results` lists it, and `uv run mutmut show NAME` shows one.
"""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent.parent
# It only goes up.
NOTICED_PERCENT = 85
# Each of them is a Python with all the tests in it, and the lab may be running beside them.
AT_ONCE = min(8, os.cpu_count() or 1)


def mutmut(*arguments: str, capture: bool = False) -> str:
    command = [sys.executable, "-m", "mutmut", *arguments]
    done = subprocess.run(command, cwd=ROOT, check=True, text=True, stdout=subprocess.PIPE if capture else None)
    return done.stdout or ""


def main() -> str:
    """What is wrong, or nothing."""
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["mutmut"]
    # What a run that was stopped has left would count as if it were everything.
    shutil.rmtree(ROOT / settings["mutants_dir"], ignore_errors=True)
    mutmut("run", f"--max-children={AT_ONCE}")
    found = re.findall(r"^\s*opslab\.(\w+)\.\S+: (.+)$", mutmut("results", "--all", "true", capture=True), re.M)
    if untouched := {Path(name).stem for name in settings["only_mutate"]} - {module for module, _ in found}:
        return f"Nothing was changed in: {', '.join(sorted(untouched))}"
    results = Counter(result for _, result in found)
    noticed = results["killed"] + results["timeout"]
    percent = 100 * noticed / len(found)
    print(f"The tests noticed {noticed} of {len(found)} changes: {percent:.1f} %")
    return f"At least {NOTICED_PERCENT} % are expected" if percent < NOTICED_PERCENT else ""


if __name__ == "__main__":
    sys.exit(main() or 0)
