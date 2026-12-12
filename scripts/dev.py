"""Run all three services with one command.

    python scripts/dev.py

Ctrl+C stops all three, including the Node process trees.
"""

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NPM = "npm.cmd" if sys.platform.startswith("win") else "npm"


def load_dotenv(path):
    """Optional .env at the repo root (gitignored). Real environment wins."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k:
            os.environ.setdefault(k, v)


load_dotenv(ROOT / ".env")

API_PORT = int(os.getenv("API_PORT", "8000"))
CUSTOMER_PORT = int(os.getenv("CUSTOMER_PORT", "3000"))
OPS_PORT = int(os.getenv("OPS_PORT", "3001"))

procs = []
stopping = False


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def kill_tree(pid):
    """A bare proc.kill() orphans node on Windows. Kill the whole tree."""
    if sys.platform.startswith("win"):
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except Exception:
            pass


def stop_all(*_):
    global stopping
    if stopping:
        return
    stopping = True
    print("\nStopping ClaimDesk…")
    for p in procs:
        kill_tree(p.pid)
    sys.exit(0)


def spawn(args, cwd, label):
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env.setdefault("API_PORT", str(API_PORT))
    env.setdefault("CUSTOMER_PORT", str(CUSTOMER_PORT))
    env.setdefault("OPS_PORT", str(OPS_PORT))
    print("Starting %s…" % label)
    p = subprocess.Popen(args, cwd=str(cwd), env=env)
    procs.append(p)
    return p


def wait_for_backend(timeout=40):
    url = "http://127.0.0.1:%d/api/health" % API_PORT
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.6)
    return False


def main():
    for port, name in [(API_PORT, "API"), (CUSTOMER_PORT, "customer app"), (OPS_PORT, "ops app")]:
        if not port_free(port):
            print(
                "Port %d is already in use. Stop the process holding it, or set a different port."
                % port
            )
            sys.exit(1)

    signal.signal(signal.SIGINT, stop_all)
    signal.signal(signal.SIGTERM, stop_all)

    try:
        spawn(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", str(API_PORT)],
            ROOT / "backend",
            "backend :%d" % API_PORT,
        )
        if not wait_for_backend():
            print("Backend did not become healthy in time. Check the output above.")
            stop_all()

        spawn([NPM, "run", "dev"], ROOT / "customer", "customer app :%d" % CUSTOMER_PORT)
        spawn([NPM, "run", "dev"], ROOT / "ops", "ops app :%d" % OPS_PORT)

        print(
            "\nClaimDesk is up:\n"
            "  customer  http://localhost:%d\n"
            "  ops       http://localhost:%d\n"
            "  api       http://localhost:%d/api/health\n"
            "Ctrl+C stops all three." % (CUSTOMER_PORT, OPS_PORT, API_PORT)
        )
        while True:
            time.sleep(1)
            for p in procs:
                if p.poll() is not None:
                    print("A service exited. Shutting the rest down.")
                    stop_all()
    except KeyboardInterrupt:
        stop_all()
    finally:
        if not stopping:
            for p in procs:
                kill_tree(p.pid)


if __name__ == "__main__":
    main()
