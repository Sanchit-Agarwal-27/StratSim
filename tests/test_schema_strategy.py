from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError

from quant_sandbox.data import generate_synthetic_bars
from quant_sandbox.engine import BacktestEngine
from quant_sandbox.models import BacktestConfig, Bar
from quant_sandbox.schema import IndicatorSpec, RiskSpec, RuleCondition, RuleGroup, StrategySpec
from quant_sandbox.schema_strategy import JsonRuleStrategy
from quant_sandbox.strategies import SmaCrossoverStrategy
from quant_sandbox.templates import get_starter_templates


def test_schema_validation_rejects_bad_references_and_missing_exits():
    with pytest.raises(ValidationError):
        StrategySpec(
            name="Bad Ref",
            indicators=[IndicatorSpec(id="sma_1", type="SMA", period=10)],
            entry_rules=RuleGroup(conditions=[RuleCondition(left="unknown_ind", operator=">", right=10)]),
            risk=RiskSpec(stop_loss_pct=0.05),
        )

    with pytest.raises(ValidationError):
        StrategySpec(
            name="No Exit",
            indicators=[IndicatorSpec(id="sma_1", type="SMA", period=10)],
            entry_rules=RuleGroup(conditions=[RuleCondition(left="price.close", operator=">", right="sma_1")]),
            exit_rules=RuleGroup(conditions=[]),
            risk=RiskSpec(stop_loss_pct=None, take_profit_pct=None),
        )


def test_all_starter_templates_execute_cleanly_in_phase1_engine():
    bars = generate_synthetic_bars(symbol="DEMO", days=200, seed=7)
    config = BacktestConfig(initial_capital=10_000.0)
    for tpl in get_starter_templates():
        res = BacktestEngine(config).run(JsonRuleStrategy(tpl), bars)
        assert len(res.equity_curve) == len(bars)
        assert len(res.rejected_orders) == 0


def test_json_sma_matches_phase1_sma_crossover_strategy():
    bars = generate_synthetic_bars(symbol="DEMO", days=250, seed=42)
    config = BacktestConfig(initial_capital=10_000.0, commission_rate=0.001, slippage_bps=5.0)

    phase1_res = BacktestEngine(config).run(
        SmaCrossoverStrategy(fast_window=10, slow_window=30, allocation_pct=0.95, stop_loss_pct=0.05),
        bars,
    )

    json_spec = StrategySpec(
        name="Equivalent SMA 10/30",
        indicators=[
            IndicatorSpec(id="sma_fast", type="SMA", period=10),
            IndicatorSpec(id="sma_slow", type="SMA", period=30),
        ],
        entry_rules=RuleGroup(conditions=[RuleCondition(left="sma_fast", operator="crosses_above", right="sma_slow")]),
        exit_rules=RuleGroup(conditions=[RuleCondition(left="sma_fast", operator="crosses_below", right="sma_slow")]),
        risk=RiskSpec(allocation_pct=0.95, stop_loss_pct=0.05),
    )
    phase2_res = BacktestEngine(config).run(JsonRuleStrategy(json_spec), bars)

    assert phase2_res.metrics.final_equity == pytest.approx(phase1_res.metrics.final_equity, rel=1e-6)
    assert phase2_res.metrics.total_trades == phase1_res.metrics.total_trades


def test_oco_take_profit_cancels_stop_loss():
    base = datetime(2025, 1, 1, 9, 30, tzinfo=timezone.utc)
    # Bar 0: close 100 triggers entry
    # Bar 1: open 100 fills buy -> sets 10% SL (90) and 10% TP (110)
    # Bar 2: spikes to 112 -> TP fills at 110 -> SL must be cancelled cleanly
    # Bar 3: drops to 85 -> SL must NOT trigger because OCO cancelled it
    prices = [
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (102, 112, 101, 111),
        (95, 96, 85, 86),
    ]
    bars = [
        Bar(base + timedelta(days=i), "TEST", o, h, l, c, 1000.0)
        for i, (o, h, l, c) in enumerate(prices)
    ]
    spec = StrategySpec(
        name="Immediate Buy + OCO",
        indicators=[],
        entry_rules=RuleGroup(conditions=[RuleCondition(left="price.close", operator=">", right=0)]),
        exit_rules=RuleGroup(conditions=[]),
        risk=RiskSpec(allocation_pct=0.5, stop_loss_pct=0.10, take_profit_pct=0.10),
    )
    res = BacktestEngine(BacktestConfig(initial_capital=10_000.0, commission_rate=0.0, slippage_bps=0.0)).run(
        JsonRuleStrategy(spec), bars
    )
    assert len(res.rejected_orders) == 0
    assert len(res.trades) == 1
    assert res.trades[0].exit_tag == "take_profit"
    assert res.trades[0].exit_price == pytest.approx(110.0)
