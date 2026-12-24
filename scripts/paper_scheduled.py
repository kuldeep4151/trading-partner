"""Run the paper test's update on a schedule and tell you when something happened.

    python scripts/paper_scheduled.py

Started by the launch agent that scripts/schedule_paper.py installs. It runs
`python -m tradeguide.paper update`, appends the output to
data/paper/update.log, and shows a macOS notification only when a new monthly
decision was recorded or the update failed. No real money; no instructions.
"""

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "bin" / "python"
SUMMARY = ROOT / "reports" / "paper-summary.json"
LOG = ROOT / "data" / "paper" / "update.log"


def decisions() -> int:
    try:
        return int(json.loads(SUMMARY.read_text()).get("decisions", 0))
    except (OSError, ValueError):
        return 0


def notify(title: str, message: str) -> None:
    script = f"display notification {json.dumps(message)} with title {json.dumps(title)}"
    subprocess.run(["osascript", "-e", script], check=False)


def main() -> int:
    before = decisions()
    result = subprocess.run([str(PYTHON), "-m", "tradeguide.paper", "update"], cwd=ROOT,
                            capture_output=True, text=True, timeout=1800)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as log:
        log.write(f"\n=== {datetime.now().isoformat(timespec='seconds')} exit {result.returncode}\n")
        log.write(result.stdout[-4000:] + result.stderr[-4000:])
    if result.returncode != 0:
        notify("Trading guide: paper update failed", f"See {LOG}")
        return result.returncode
    after = decisions()
    if after > before:
        notify("Trading guide: paper test", f"Monthly decision {after} recorded (paper only, no real money). "
                                            "Open http://127.0.0.1:8420/momentum or reports/paper.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
