"""Run the backtest and write a report to reports/.

    python -m tradeguide.backtest --sample   made-up sample data, for trying it out
    python -m tradeguide.backtest            development period on stored Angel One data
    python -m tradeguide.backtest --final    the one final test on the untouched period

The final test is recorded in reports/final-test.json and refuses to run a
second time unless given --again, since a test repeated after changes is no
longer on untouched data.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from ..candles import load_csv
from ..data.adjust import ActionsFileError, load_actions
from ..data.history import Series, load_history, load_index
from ..data.store import DB_PATH, Store
from ..data.watchlist import WatchlistError, load_watchlist
from ..demo import SAMPLE_DIR
from ..patterns import BREAKOUT, HAMMER
from ..settings import PROJECT_ROOT, load_settings
from .report import render
from .run import pass_checks, run_backtest

REPORTS_DIR = PROJECT_ROOT / "reports"
FINAL_RECORD = REPORTS_DIR / "final-test.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tradeguide.backtest", description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--sample", action="store_true", help="use the made-up sample data")
    which.add_argument("--final", action="store_true", help="the one final test on the untouched period")
    parser.add_argument("--again", action="store_true", help="repeat the final test (it is then no longer untouched)")
    args = parser.parse_args(argv)
    settings = load_settings()

    if args.sample:
        series = {
            path.stem: Series(path.stem, load_csv(path), settings.data.default_tick_size, ())
            for path in sorted(SAMPLE_DIR.glob("*.csv"))
        }
        start = min(s.candles["date"].iloc[0].date() for s in series.values())
        result = run_backtest(series, settings, start, None, None, "Sample data")
        return _write(render(result, settings, sample=True), "backtest-sample.md")

    if args.final and FINAL_RECORD.exists() and not args.again:
        record = json.loads(FINAL_RECORD.read_text())
        print(
            f"The final test already ran (fingerprint {record['fingerprint']}, data up to {record['data_through']}). "
            "Running it again after changing the rules means the data is no longer untouched. "
            "Add --again only if you accept that."
        )
        return 1
    if not DB_PATH.exists():
        print("No Angel One data stored yet. Run: python -m tradeguide.data fetch")
        return 1
    try:
        symbols = [w.symbol for w in load_watchlist()]
        actions = load_actions()
    except (WatchlistError, ActionsFileError) as error:
        print(error)
        return 1
    store = Store()
    series, problems = load_history(store, symbols, actions)
    adjustments = [a for s in series.values() for a in s.adjustments]
    b = settings.backtest
    if args.final:
        result = run_backtest(series, settings, b.holdout_start, None, load_index(store), "Final test", final=True)
    else:
        result = run_backtest(series, settings, b.start, b.holdout_start, load_index(store), "Development period")
    cutoff = None if args.final else b.holdout_start
    repaired = {
        symbol: days
        for symbol, s in series.items()
        if (days := tuple(d for d in s.repaired if cutoff is None or d < cutoff))
    }
    text = render(result, settings, sample=False, problems=problems, adjustments=adjustments, repaired=repaired)
    code = _write(text, "backtest-final.md" if args.final else "backtest-development.md")
    if args.final:
        record = {
            "fingerprint": result.fingerprint,
            "data_through": str(result.data_through),
            "passed": {name: all(c.passed for c in pass_checks(result.rules[name].summary, result.rules[name].portfolio.peak_capital, settings,
                                          result.index.max_drawdown_pct if result.index else None)) for name in (BREAKOUT, HAMMER)},
        }
        FINAL_RECORD.write_text(json.dumps(record, indent=2) + "\n")
    return code


def _write(text: str, name: str) -> int:
    REPORTS_DIR.mkdir(mode=0o700, exist_ok=True)
    os.chmod(REPORTS_DIR, 0o700)
    path = REPORTS_DIR / name
    path.write_text(text + "\n")
    print(text)
    print(f"\nWritten to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
