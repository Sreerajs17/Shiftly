"""Automated code review and security scans. Writes reports/ and the health page reads it."""
import json
import os
import shutil
import subprocess  # runs a fixed list of checking tools # nosec B404
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
PY = sys.executable

CHECKS = [
    ("Automated tests", "tests", [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings"], "backend"),
    ("Code review (flake8)", "review", [PY, "-m", "flake8", "--max-line-length=130", "backend/app", "backend/tests",
                                        "scripts"], "."),
    ("Security scan of our code (bandit)", "security", [PY, "-m", "bandit", "-q", "-r", "backend/app", "scripts"], "."),
    ("Known flaws in Python packages (pip-audit)", "python-packages",
     [PY, "-m", "pip_audit", "--local", "--progress-spinner=off"], "."),
    ("Known flaws in web packages (npm audit)", "web-packages",
     [shutil.which("npm") or "npm", "audit", "--audit-level=high"], "web"),
]
# the checks must not touch the running app's data or servers
PRIVATE = ("DATA_DIR", "DATABASE_URL", "REDIS_URL", "MONGO_URL", "KAFKA_BOOTSTRAP", "RESET_DEMO", "LEGACY_SOAP_URL")
BROKEN = ("No module named", "ConnectionError", "getaddrinfo", "ENOTFOUND", "ETIMEDOUT", "Max retries exceeded")


def run(name, slug, command, folder):
    env = {k: v for k, v in os.environ.items() if k not in PRIVATE}
    try:
        done = subprocess.run(command, cwd=ROOT / folder, env=env, capture_output=True,  # nosec B603
                              text=True, errors="replace", timeout=300)
        output = (done.stdout + done.stderr).strip()
        status = "passed" if done.returncode == 0 else "found issues"
        if done.returncode and any(word in output for word in BROKEN):
            status = "could not run"
    except (OSError, subprocess.TimeoutExpired) as error:
        output, status = str(error), "could not run"
    (REPORTS / f"{slug}.txt").write_text(output or "No output: nothing to report.\n", encoding="utf-8")
    lines = [line for line in output.splitlines() if line.strip()]
    return {"name": name, "status": status, "detail": lines[-1][:160] if lines else "no problems reported",
            "report": f"reports/{slug}.txt"}


def main():
    quiet = "--quiet" in sys.argv
    REPORTS.mkdir(exist_ok=True)
    results = []
    for check in CHECKS:
        results.append(run(*check))
        if not quiet:
            print(f"{results[-1]['status'].upper():14} {results[-1]['name']}")
        (REPORTS / "summary.json").write_text(json.dumps(
            {"ran_at": datetime.now().strftime("%d %b %H:%M"), "checks": results}, indent=2), encoding="utf-8")
    if not quiet:
        print(f"\nFull reports are in {REPORTS}")
    return 0 if all(r["status"] == "passed" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
