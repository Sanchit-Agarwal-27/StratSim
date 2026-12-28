# Quant Sandbox — Full Implementation (Phases 1–5)

A complete algorithmic strategy testing, probabilistic evaluation, verified strategy marketplace, and guarded automation platform.

## Implemented Capabilities
- **Phase 1 — Core Event-Driven Backtester**: Strict chronological `on_bar` execution (zero look-ahead), `MARKET`/`LIMIT`/`STOP` orders, commission & slippage modeling, portfolio ledger, and KPIs.
- **Phase 2 — No-Code Strategy Builder & Web UI**: Declarative Pydantic JSON `StrategySpec`, starter templates, SQLite persistence, async worker pool, FastAPI backend, and interactive Canvas charts.
- **Phase 3 — Probability & Robustness Engine**: 70/30 Out-of-Sample validation, rolling Walk-Forward consistency, 1,000-path Monte Carlo forward simulation (P5/P50/P95 fan chart, probability of profit, risk of >=20% drawdown), and overfitting warnings.
- **Phase 4 — Verified Strategy Marketplace & Learning Hub**: Platform-verified performance badges, `public` vs `protected` (black-box) strategy sharing, 1-click clone/sandbox testing, plain-English trade narratives, and beginner glossary.
- **Phase 5 — Full Automation & Risk Guardrails**: Encrypted Broker Credential Vault (`Fernet`), `PaperBrokerAdapter` & `AlpacaBrokerAdapter`, pre-trade risk guardrails (daily max loss auto-halt, max position cap, daily order cap), and Global Emergency Kill Switch.
- **Real Data Ready**: Supports uploading real historical OHLCV CSV exports (Yahoo Finance, Binance/CCXT, TradingView, NSE exports) directly from the UI or CLI.

## Quick Start

```powershell
$env:PYTHONPATH = "src"

# Launch the complete Web Dashboard (Phases 1-5)
python -m quant_sandbox.cli --serve

# Run CLI backtest + Phase 3 robustness evaluation
python -m quant_sandbox.cli --template tpl_sma_golden_cross --csv data\sample_ohlcv.csv --capital 10000 --robustness

# Run full test suite
pytest -v
```
