"""Starter strategy templates for beginners and strategy builders."""

from __future__ import annotations

from .schema import IndicatorSpec, RiskSpec, RuleCondition, RuleGroup, StrategySpec


STARTER_TEMPLATES: list[StrategySpec] = [
    StrategySpec(
        id="tpl_sma_golden_cross",
        name="Golden Cross (SMA 10 / 30)",
        description="Classic trend-following strategy: buys when the 10-day SMA crosses above the 30-day SMA and exits on a bearish cross or 5% stop-loss.",
        author="Quant Sandbox Team",
        difficulty="Beginner",
        indicators=[
            IndicatorSpec(id="sma_fast", type="SMA", period=10, source="close"),
            IndicatorSpec(id="sma_slow", type="SMA", period=30, source="close"),
        ],
        entry_rules=RuleGroup(
            logic="AND",
            conditions=[
                RuleCondition(left="sma_fast", operator="crosses_above", right="sma_slow"),
            ],
        ),
        exit_rules=RuleGroup(
            logic="AND",
            conditions=[
                RuleCondition(left="sma_fast", operator="crosses_below", right="sma_slow"),
            ],
        ),
        risk=RiskSpec(allocation_pct=0.95, stop_loss_pct=0.05, take_profit_pct=None),
    ),
    StrategySpec(
        id="tpl_ema_momentum",
        name="Fast EMA Momentum (9 / 21)",
        description="Responsive exponential moving average crossover with a 4% stop-loss and 12% take-profit target.",
        author="Quant Sandbox Team",
        difficulty="Beginner",
        indicators=[
            IndicatorSpec(id="ema_fast", type="EMA", period=9, source="close"),
            IndicatorSpec(id="ema_slow", type="EMA", period=21, source="close"),
        ],
        entry_rules=RuleGroup(
            logic="AND",
            conditions=[
                RuleCondition(left="ema_fast", operator="crosses_above", right="ema_slow"),
            ],
        ),
        exit_rules=RuleGroup(
            logic="AND",
            conditions=[
                RuleCondition(left="ema_fast", operator="crosses_below", right="ema_slow"),
            ],
        ),
        risk=RiskSpec(allocation_pct=0.95, stop_loss_pct=0.04, take_profit_pct=0.12),
    ),
    StrategySpec(
        id="tpl_rsi_reversion",
        name="RSI Oversold Bounce (14)",
        description="Mean-reversion strategy that buys oversold dips (RSI <= 30) and exits when momentum recovers (RSI >= 68).",
        author="Quant Sandbox Team",
        difficulty="Beginner",
        indicators=[
            IndicatorSpec(id="rsi_14", type="RSI", period=14, source="close"),
        ],
        entry_rules=RuleGroup(
            logic="AND",
            conditions=[
                RuleCondition(left="rsi_14", operator="<=", right=30),
            ],
        ),
        exit_rules=RuleGroup(
            logic="AND",
            conditions=[
                RuleCondition(left="rsi_14", operator=">=", right=68),
            ],
        ),
        risk=RiskSpec(allocation_pct=0.90, stop_loss_pct=0.06, take_profit_pct=None),
    ),
    StrategySpec(
        id="tpl_trend_rsi_pullback",
        name="Uptrend Pullback Buyer (SMA 50 + RSI 14)",
        description="Combines trend filtering (price above 50-bar SMA) with short-term pullback entry (RSI <= 42) and a 10% profit target.",
        author="Quant Sandbox Team",
        difficulty="Intermediate",
        indicators=[
            IndicatorSpec(id="sma_50", type="SMA", period=50, source="close"),
            IndicatorSpec(id="rsi_14", type="RSI", period=14, source="close"),
        ],
        entry_rules=RuleGroup(
            logic="AND",
            conditions=[
                RuleCondition(left="price.close", operator=">", right="sma_50"),
                RuleCondition(left="rsi_14", operator="<=", right=42),
            ],
        ),
        exit_rules=RuleGroup(
            logic="OR",
            conditions=[
                RuleCondition(left="rsi_14", operator=">=", right=72),
                RuleCondition(left="price.close", operator="crosses_below", right="sma_50"),
            ],
        ),
        risk=RiskSpec(allocation_pct=0.95, stop_loss_pct=0.05, take_profit_pct=0.10),
    ),
    StrategySpec(
        id="tpl_roc_breakout",
        name="Momentum ROC Surge (12-Bar)",
        description="Captures strong upward momentum when 12-bar Rate of Change exceeds +4% while price is above its 20-bar EMA.",
        author="Quant Sandbox Team",
        difficulty="Intermediate",
        indicators=[
            IndicatorSpec(id="roc_12", type="ROC", period=12, source="close"),
            IndicatorSpec(id="ema_20", type="EMA", period=20, source="close"),
        ],
        entry_rules=RuleGroup(
            logic="AND",
            conditions=[
                RuleCondition(left="roc_12", operator=">", right=4.0),
                RuleCondition(left="price.close", operator=">", right="ema_20"),
            ],
        ),
        exit_rules=RuleGroup(
            logic="OR",
            conditions=[
                RuleCondition(left="roc_12", operator="<", right=-1.5),
                RuleCondition(left="price.close", operator="crosses_below", right="ema_20"),
            ],
        ),
        risk=RiskSpec(allocation_pct=0.90, stop_loss_pct=0.04, take_profit_pct=0.15),
    ),
]


def get_starter_templates() -> list[StrategySpec]:
    return [tpl.model_copy(deep=True) for tpl in STARTER_TEMPLATES]
