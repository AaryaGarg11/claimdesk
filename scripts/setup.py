"""One-time setup: install Python deps, install both frontends, seed the DB.

    python scripts/setup.py
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NPM = "npm.cmd" if sys.platform.startswith("win") else "npm"


def run(args, cwd):
    print("+", " ".join(args), "(in %s)" % cwd)
    subprocess.run(args, cwd=str(cwd), check=True)


def main():
    run([sys.executable, "-m", "pip", "install", "-r", "backend/requirements.txt"], ROOT)
    run([NPM, "install"], ROOT / "customer")
    run([NPM, "install"], ROOT / "ops")
    run([sys.executable, "scripts/seed.py"], ROOT)
    print("\nSetup complete. Start everything with:  python scripts/dev.py")


if __name__ == "__main__":
    main()
