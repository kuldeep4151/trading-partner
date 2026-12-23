# Trading guide

A personal app that says when to buy, sell or do nothing in large NSE shares,
with a plain reason and a known risk for every trade. You place every order
yourself in Angel One. **The app never places, changes or cancels orders.**

Rules decide. Nothing here promises a profit, a setup can fail, and "don't
trade" is a normal result.

- Build spec: [docs/spec.md](docs/spec.md)
- Rulings and changes to the spec: [docs/decisions.md](docs/decisions.md)

## Status

**Stage 1 of 6 done:** indicators, the breakout and hammer-at-support patterns,
risk sizing and entry rules, on made-up sample data. There's no Angel One
connection yet.

## Setup

```sh
cd ~/trading-guide
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## Run

```sh
.venv/bin/pytest                      # unit tests
.venv/bin/python -m tradeguide.demo   # scan the sample data and print the setups
```

## Layout

| Path | What it holds |
|---|---|
| `config/settings.toml` | Every rule and risk number. Change values here, never in code. |
| `config/secrets.example.toml` | Empty login template. Copy to `secrets.toml` (git-ignored) when stage 2 needs it. |
| `src/tradeguide/indicators.py` | Moving average, RSI(14), average volume |
| `src/tradeguide/levels.py` | Support and resistance from swing touches |
| `src/tradeguide/patterns.py` | Breakout and hammer at support, with every rule checked |
| `src/tradeguide/risk.py` | Tick rounding, quantity, target, daily and total limits |
| `src/tradeguide/engine.py` | The one rule engine shared by backtest and live |
| `src/tradeguide/candles.py` | Loading and checking daily candles |
| `src/tradeguide/demo.py` | Prints what the rules find in the sample data |
| `sample_data/` | Made-up candles from `scripts/make_sample_data.py` |
| `tests/` | Unit tests |
