"""Desktop-dev launcher.

Delegates to ``src/main.py`` — the same entry ``flet build`` ships on mobile.
Having the launcher at the repo root means ``python main.py`` Just Works
during development; on Android / iOS this file is ignored.
"""

from __future__ import annotations

import pathlib
import runpy
import sys


def _run() -> None:
    src = pathlib.Path(__file__).resolve().parent / "src"
    sys.path.insert(0, str(src))
    runpy.run_path(str(src / "main.py"), run_name="__main__")


if __name__ == "__main__":
    _run()
