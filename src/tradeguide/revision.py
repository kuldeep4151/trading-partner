"""Pre-registered swing-rule revisions (docs/decisions.md, 2026-12-24).

Off by default. The charges filter (A) is a rule check in the patterns. The
bigger target with a longer hold (B) replaces the exit settings through
effective(), which the backtest calls and the live app must call too, so both
see the same target and time limit.
"""

from __future__ import annotations

from dataclasses import replace

from .settings import ExitSettings, Settings


def effective(settings: Settings) -> Settings:
    """The settings the rules run with once the revision switches are applied."""
    r = settings.revision
    if not r.longer_target:
        return settings
    return replace(settings, exit=ExitSettings(r.target_risk_multiple, r.max_holding_days))


def with_revisions(settings: Settings, charges_filter: bool, longer_target: bool) -> Settings:
    """A copy of the settings with the two revision switches set."""
    return replace(
        settings,
        revision=replace(settings.revision, charges_filter=charges_filter, longer_target=longer_target),
    )
