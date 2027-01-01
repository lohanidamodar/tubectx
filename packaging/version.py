"""Print the version, after checking that every place that holds it agrees (and the tag, if given)."""

import json
import re
import sys
from pathlib import Path

root = Path(__file__).parent.parent
found = {
    "pyproject.toml": re.search(r'^version = "(.+)"', (root / "pyproject.toml").read_text(), re.M)[1],
    "src/tubectx/__init__.py": re.search(r'__version__ = "(.+)"', (root / "src/tubectx/__init__.py").read_text())[1],
    "npm/package.json": json.loads((root / "npm/package.json").read_text())["version"],
}
if len(sys.argv) > 1:
    found["the tag"] = sys.argv[1].removeprefix("v")
if len(set(found.values())) != 1:
    sys.exit(f"The versions don't match: {found}")
print(found["pyproject.toml"])
