"""Bootstrap on Python 3.11+ with no global installs."""

import argparse
import importlib.metadata
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)


def ready():
    try:
        for line in Path("requirements.txt").read_text().splitlines():
            name, version = line.split("==")
            if importlib.metadata.version(name) != version:
                return False
        # Reuse a working environment. Fresh environments get pinned transitive dependencies.
        import fastapi
        import uvicorn

        return bool(fastapi.FastAPI and uvicorn.run)
    except (importlib.metadata.PackageNotFoundError, ImportError):
        return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Credential Desk local console")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--large", action="store_true", help="serve a standalone 100,000-row dataset")
    mode.add_argument(
        "--verify", action="store_true", help="run API tests against a temporary database"
    )
    mode.add_argument("--ui-check", action="store_true", help="serve the browser checks in isolation")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11+ is required.")
    if not ready():
        python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not python.exists():
            venv.create(ROOT / ".venv", with_pip=True)
        if Path(sys.executable).absolute() == python:
            subprocess.check_call(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "-r",
                    "requirements.txt",
                    "-c",
                    "constraints.txt",
                ]
            )
            subprocess.check_call([sys.executable, "-m", "pip", "check"])
            if not ready():
                sys.exit("Could not load dependencies. Check the project virtual environment.")
        sys.exit(subprocess.call([str(python), "run.py", *sys.argv[1:]]))
    if args.ui_check:
        import ui_check

        ui_check.main(int(os.getenv("PORT", "8128")))
        sys.exit(0)
    if args.large:
        os.environ.setdefault("CERT_DB", str(ROOT / "data" / "large.sqlite3"))
        from database import generate

        generate()
    if args.verify:
        from verify import main

        main()
    else:
        import uvicorn

        uvicorn.run("app:app", host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
