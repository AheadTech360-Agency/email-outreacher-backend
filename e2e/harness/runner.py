"""`e2e\\harness.cmd test [backend|browser|all] [-k EXPR]` (US6, FR-024): check the harness is up, reset its data, run the
suites, and print one summary line per suite plus where the full reports are."""

import argparse
import json
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from harness import services, settings
from harness.settings import E2E_DIR, STATE

EXIT_FAILED = 1
EXIT_NOT_RUNNING = 7
BROWSER = E2E_DIR / "browser"


def add_parser(sub) -> None:
    p = sub.add_parser("test", help="reset, then run the suites")
    p.add_argument("suite", nargs="?", choices=["backend", "browser", "all"], default="all")
    p.add_argument("-k", dest="expr", help="only tests whose names match (pytest -k for backend, --grep for browser)")
    p.set_defaults(func=cmd_test)


def _backend(run_dir: Path, values: dict[str, str], expr: str | None) -> dict:
    report = run_dir / "backend-report.xml"
    args = [sys.executable, "-m", "pytest", "backend", "-q", f"--junitxml={report}"] + (["-k", expr] if expr else [])
    started = time.monotonic()
    with open(run_dir / "backend.log", "w", encoding="utf-8") as log:
        subprocess.run(args, cwd=E2E_DIR, env=settings.process_env(values), stdout=log, stderr=subprocess.STDOUT)
    took = time.monotonic() - started
    if not report.exists():
        return {"passed": 0, "failed": 1, "skipped": 0, "seconds": took, "note": f"no report; see {run_dir / 'backend.log'}"}
    root = ET.parse(report).getroot()
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    total, failures, errors, skipped = (int(suite.get(k, 0)) for k in ("tests", "failures", "errors", "skipped"))
    return {"passed": total - failures - errors - skipped, "failed": failures + errors, "skipped": skipped, "seconds": took}


def _browser(run_dir: Path, values: dict[str, str], expr: str | None) -> dict:
    cli = BROWSER / "node_modules" / ".bin" / "playwright.cmd"
    if not cli.exists():
        return {"passed": 0, "failed": 1, "skipped": 0, "seconds": 0, "note": "Playwright isn't installed: run npm install in e2e\\browser"}
    env = settings.process_env(values) | {"E2E_RUN_DIR": str(run_dir)}
    args = [str(cli), "test"] + (["--grep", expr] if expr else [])
    started = time.monotonic()
    with open(run_dir / "browser.log", "w", encoding="utf-8") as log:
        subprocess.run(args, cwd=BROWSER, env=env, stdout=log, stderr=subprocess.STDOUT)
    took = time.monotonic() - started
    results = run_dir / "browser" / "results.json"
    if not results.exists():
        return {"passed": 0, "failed": 1, "skipped": 0, "seconds": took, "note": f"no report; see {run_dir / 'browser.log'}"}
    stats = json.loads(results.read_text(encoding="utf-8")).get("stats", {})
    return {"passed": stats.get("expected", 0) + stats.get("flaky", 0), "failed": stats.get("unexpected", 0),
            "skipped": stats.get("skipped", 0), "seconds": took}  # fmt: skip


def _line(name: str, r: dict) -> str:
    m, s = divmod(int(r["seconds"]), 60)
    text = f"{name:8}: {r['passed']:3} passed, {r['failed']} failed, {r['skipped']} skipped  ({m}m{s:02d}s)"
    return text + (f"  - {r['note']}" if r.get("note") else "")


class _StayAwake:
    """Keeps Windows from sleeping while the suites run (a sleep stalls the mail and database connections for hours).
    Only while the command runs; no power setting is changed. Does nothing elsewhere."""

    CONTINUOUS, SYSTEM_REQUIRED = 0x80000000, 0x00000001

    def __enter__(self) -> None:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(self.CONTINUOUS | self.SYSTEM_REQUIRED)

    def __exit__(self, *_) -> None:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(self.CONTINUOUS)


def cmd_test(args: argparse.Namespace) -> int:
    with _StayAwake():
        return _test(args)


def _test(args: argparse.Namespace) -> int:
    down = [name for name, (ok, _) in services.status().items() if not ok]
    if down:
        print(f"The harness isn't running ({', '.join(down)} stopped). Start the harness first: e2e\\harness.cmd up", file=sys.stderr)
        return EXIT_NOT_RUNNING
    from harness.__main__ import _activated, cmd_reset

    values = _activated()
    cmd_reset(args)
    run_dir = STATE / "runs" / datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    results: dict[str, dict] = {}
    if args.suite in ("backend", "all"):
        print("Running the backend suite ...", flush=True)
        results["backend"] = _backend(run_dir, values, args.expr)
    if args.suite in ("browser", "all"):
        print("Running the browser suite ...", flush=True)
        results["browser"] = _browser(run_dir, values, args.expr)

    lines = [_line(name, r) for name, r in results.items()] + [f"report  : {run_dir}"]
    (run_dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return EXIT_FAILED if any(r["failed"] for r in results.values()) else 0
