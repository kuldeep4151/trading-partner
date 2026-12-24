"""Install or remove the macOS launch agent that runs the paper test's update.

    python scripts/schedule_paper.py install    every weekday at 17:00, after NSE closes
    python scripts/schedule_paper.py remove
    python scripts/schedule_paper.py status

If the Mac is asleep at 17:00, macOS runs the job when it wakes. The job only
reads prices and writes the paper test's own files; it places no orders.
"""

import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL = "in.tradeguide.paper-update"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
DOMAIN = f"gui/{subprocess.run(['id', '-u'], capture_output=True, text=True).stdout.strip()}"


def install() -> int:
    plist = {
        "Label": LABEL,
        "ProgramArguments": [str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "paper_scheduled.py")],
        "WorkingDirectory": str(ROOT),
        "StartCalendarInterval": [{"Weekday": day, "Hour": 17, "Minute": 0} for day in range(1, 6)],
        "StandardOutPath": str(ROOT / "data" / "paper" / "launchd.out"),
        "StandardErrorPath": str(ROOT / "data" / "paper" / "launchd.err"),
    }
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    if PLIST.exists():
        subprocess.run(["launchctl", "bootout", DOMAIN, str(PLIST)], check=False, capture_output=True)
    PLIST.write_bytes(plistlib.dumps(plist))
    result = subprocess.run(["launchctl", "bootstrap", DOMAIN, str(PLIST)], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Could not load the launch agent: {result.stderr.strip()}")
        return 1
    print(f"Installed {PLIST}: the paper update runs every weekday at 17:00.")
    return 0


def remove() -> int:
    if not PLIST.exists():
        print("Not installed.")
        return 0
    subprocess.run(["launchctl", "bootout", DOMAIN, str(PLIST)], check=False, capture_output=True)
    PLIST.unlink()
    print(f"Removed {PLIST}.")
    return 0


def status() -> int:
    result = subprocess.run(["launchctl", "print", f"{DOMAIN}/{LABEL}"], capture_output=True, text=True)
    print("Installed and loaded." if result.returncode == 0 else "Not loaded.")
    return 0


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    sys.exit({"install": install, "remove": remove, "status": status}.get(command, status)())
