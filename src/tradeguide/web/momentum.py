"""The momentum page: monthly momentum, kept apart from the daily swing feed.

It gives no instruction until momentum D has passed its one final test
(reports/momentum-final-test.json) and you have set its real capital
(`momentum.capital_is_placeholder = false`). Until then it shows the status, the
rules and the development record, labelled as such. Wording is fixed text.
"""

from __future__ import annotations

import calendar
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from ..risk import rupees
from ..settings import PROJECT_ROOT, Settings

FINAL_RECORD = PROJECT_ROOT / "reports" / "momentum-final-test.json"
SUMMARY = PROJECT_ROOT / "reports" / "momentum-summary.json"
PAPER = PROJECT_ROOT / "reports" / "paper-summary.json"

RULES = (
    "Each month, on the last trading day, the Nifty 50 members as they stand that day are ranked by their return "
    "from 12 months ago to 1 month ago, divided by how much they swung.",
    "Hold the top 10 in equal slots. Sell a holding that drops below 20th or leaves the index.",
    "Hold less in shares when the chosen 10 have been swinging hard: aim for 12% yearly volatility, never borrowing.",
    "If the portfolio falls 25% from its peak, sell everything; start again at the next monthly rebalance, after you "
    "review.",
    "Orders go in at the next day's open. You place them yourself in Angel One.",
)


def last_weekday_of_month(day: date) -> date:
    """The month's last Monday-to-Friday day. Exchange holidays are not known yet (stage 4)."""
    last = date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])
    while last.weekday() >= 5:
        last -= timedelta(days=1)
    return last


def paper_timeline(paper: dict | None, months_needed: int) -> list[dict]:
    """The paper test's milestones, each "done", "next" or "later". Fixed text from docs/paper-test.md."""
    running = bool(paper and paper.get("status") == "running")
    return [
        {"title": "Plan registered", "detail": "Fixed before any paper-trading code was written (docs/paper-test.md).",
         "state": "done" if paper else "next"},
        {"title": "First monthly decision", "detail": "The last trading day of December 2026. Paper trades follow at "
                                                      "the next day's open.",
         "state": "done" if running else "next" if paper else "later"},
        {"title": "Monthly returns build up", "detail": "The update runs every weekday at 17:00 once it is scheduled "
                                                        "(scripts/schedule_paper.py).",
         "state": "next" if running else "later"},
        {"title": "Judged against the index fund", "detail": f"After {months_needed} monthly returns (early 2030), "
                                                             "with the same pass rule as the final test.",
         "state": "later"},
    ]


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def momentum_view(settings: Settings, now: datetime, sample: bool, final_record: Path = FINAL_RECORD,
                  summary: Path = SUMMARY, paper: Path = PAPER) -> dict:
    record = _read(final_record)
    passed = bool(record and record.get("passed", {}).get("momentum-D"))
    placeholder = settings.momentum.capital_is_placeholder
    if sample:
        status = ("info", "Momentum is not part of the sample session.",
                  "The sample data has 3 made-up shares, too few to rank. Open the screens without --sample to see "
                  "momentum's status.")
    elif record is None:
        status = ("info", "Not tested on untouched data yet: no instructions.",
                  "Momentum D has passed only on the development period (2012–2022). It gives no instructions until "
                  "it passes its one final test on 2023 onward.")
    elif not passed:
        status = ("blocked", "Did not pass its final test: no instructions.",
                  f"The one final test, on data up to {record.get('data_through')}, did not pass. See "
                  "reports/momentum-final.md.")
    elif placeholder:
        status = ("blocked", "Passed, but its capital is not set: no instructions.",
                  f"The {rupees(settings.momentum.capital)} in the settings is a backtest placeholder. Set the real "
                  "amount and capital_is_placeholder = false.")
    else:
        status = ("ready", "Passed its final test.",
                  "Instructions appear here on the last trading day of each month, once live prices are connected "
                  "(stage 4).")
    kind, headline, detail = status
    paper_summary = None if sample else _read(paper)
    months_needed = settings.momentum.min_monthly_returns
    return {
        "mode": "SAMPLE DATA" if sample else "LIVE",
        "status": {"kind": kind, "headline": headline, "detail": detail},
        "instructions": [],  # none until stage 4 connects live prices, and only for kind "ready"
        "today": now.date().isoformat(),
        "next_rebalance": last_weekday_of_month(now.date()).isoformat(),
        "next_rebalance_note": "The last weekday of the month. Exchange holidays are not counted yet.",
        "rules": list(RULES),
        "final": None if record is None or sample else {
            "passed": passed, "data_through": record.get("data_through"),
            "after_tax": record.get("after_tax"), "index_after_tax": record.get("index_after_tax"),
        },
        "record": _read(summary),
        "record_note": "Development period only, not the final test. Past results do not promise future ones.",
        "paper": paper_summary,
        "paper_months_needed": months_needed,
        "paper_timeline": paper_timeline(paper_summary, months_needed),
        "paper_note": f"Paper test from 2026-12-31 (docs/paper-test.md): no real money, no instructions. "
                      f"Judged after {months_needed} monthly returns.",
    }
