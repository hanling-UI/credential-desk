"""Bootstrap on Python 3.11+ with no global installs."""
import importlib.metadata
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)


def ready():
    try:
        for line in Path("requirements.txt").read_text().splitlines():
            name, version = line.split("==")
            if importlib.metadata.version(name) != version:
                return False
        return True
    except importlib.metadata.PackageNotFoundError:
        return False


if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11+ is required.")
    if not ready():
        python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not python.exists():
            venv.create(ROOT / ".venv", with_pip=True)
        if Path(sys.executable).absolute() == python:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])
        else:
            sys.exit(subprocess.call([str(python), "run.py", *sys.argv[1:]]))
    if "--ui-check" in sys.argv:
        import ui_check
        ui_check.main(int(os.getenv("PORT","8128")))
        sys.exit(0)
    if "--large" in sys.argv:
        os.environ.setdefault("CERT_DB", str(ROOT / "data" / "large.sqlite3"))
        from database import generate
        generate()
    if "--verify" in sys.argv:
        from verify import main
        main()
    else:
        import uvicorn
        uvicorn.run("app:app", host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
