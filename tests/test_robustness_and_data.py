import pytest

from quant_sandbox.data import generate_synthetic_bars, parse_bars_from_csv_text
from quant_sandbox.models import BacktestConfig
from quant_sandbox.robustness import evaluate_robustness
from quant_sandbox.schema_strategy import JsonRuleStrategy
from quant_sandbox.templates import STARTER_TEMPLATES


def test_robustness_engine_outputs_oos_walk_forward_and_monte_carlo():
    bars = generate_synthetic_bars(symbol="DEMO", days=300, seed=42)
    config = BacktestConfig(initial_capital=10_000.0)
    tpl = STARTER_TEMPLATES[0]

    report = evaluate_robustness(
        strategy_factory=lambda: JsonRuleStrategy(tpl),
        bars=bars,
        config=config,
        mc_simulations=300,
        seed=99,
    )

    assert 0 <= report.health_score <= 100
    assert report.health_grade in ("Strong", "Moderate", "Fragile")
    assert 0.0 <= report.prob_positive_return_pct <= 100.0
    assert 0.0 <= report.prob_20pct_drawdown_pct <= 100.0
    assert report.p5_final_equity <= report.p50_final_equity <= report.p95_final_equity
    assert len(report.walk_forward_folds) == 4
    assert len(report.fan_chart) >= 5
    for pt in report.fan_chart:
        assert pt["p5"] <= pt["p25"] <= pt["p50"] <= pt["p75"] <= pt["p95"]


def test_real_world_csv_formats_yahoo_and_binance_unix_ms():
    yahoo_csv = (
        "Date,Open,High,Low,Close,Adj Close,Volume\n"
        "2024-01-02,100.0,102.0,99.0,101.0,101.0,500000\n"
        "2024-01-03,null,null,null,null,null,null\n"
        "2024-01-04,101.0,104.0,100.5,103.5,103.5,620000\n"
    )
    bars_y = parse_bars_from_csv_text(yahoo_csv, symbol="AAPL")
    assert len(bars_y) == 2
    assert bars_y[0].symbol == "AAPL"
    assert bars_y[1].close == pytest.approx(103.5)

    binance_csv = (
        "open_time,open,high,low,close,volume\n"
        "1704067200000,42000.5,42500.0,41900.0,42300.0,120.5\n"
        "1704153600000,42300.0,43000.0,42100.0,42900.0,145.2\n"
    )
    bars_b = parse_bars_from_csv_text(binance_csv, symbol="BTCUSDT")
    assert len(bars_b) == 2
    assert bars_b[0].timestamp.year == 2024
    assert bars_b[1].close == pytest.approx(42900.0)
