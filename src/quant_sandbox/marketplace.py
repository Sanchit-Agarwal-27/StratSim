"""Phase 4: Verified Strategy Marketplace & Beginner Learning Hub."""

from __future__ import annotations

from typing import Any

from .data import generate_synthetic_bars
from .engine import BacktestEngine
from .models import BacktestConfig, Trade
from .robustness import evaluate_robustness
from .schema import StrategySpec
from .schema_strategy import JsonRuleStrategy
from .storage import Storage
from .templates import STARTER_TEMPLATES


BEGINNER_GLOSSARY: list[dict[str, str]] = [
    {
        "term": "Total Return & CAGR",
        "meaning": "Total percentage profit or loss over the entire test, plus the smoothed yearly growth rate (Compound Annual Growth Rate).",
    },
    {
        "term": "Max Drawdown",
        "meaning": "The largest peak-to-trough drop your virtual account experienced. Shows the worst pain you would have felt before recovering.",
    },
    {
        "term": "Sharpe & Sortino Ratio",
        "meaning": "Measures return per unit of risk. Above 1.0 is generally solid; Sortino only penalizes downside drops rather than upside volatility.",
    },
    {
        "term": "Out-of-Sample Testing",
        "meaning": "Holds back the newest 30% of market data untouched to check whether a strategy still works on unseen prices instead of memorizing the past.",
    },
    {
        "term": "Monte Carlo P5 / P50 / P95",
        "meaning": "Runs 1,000 randomized simulations of your trade returns: P5 is the conservative bear-case (worst 5%), P50 is the median, and P95 is optimistic.",
    },
    {
        "term": "Protected (Black-Box) Strategy",
        "meaning": "A strategy shared by an experienced trader whose exact rules stay hidden, while letting beginners test it with their own virtual money and verified metrics.",
    },
]


def verify_and_publish_strategy(
    storage: Storage,
    spec: StrategySpec,
    creator: str,
    visibility: str = "public",
    listing_id: str | None = None,
) -> dict[str, Any]:
    """Run platform-verified Phase 1 backtest + Phase 3 robustness before publishing."""
    if visibility not in ("public", "protected"):
        raise ValueError("visibility must be 'public' or 'protected'")

    bars = generate_synthetic_bars(symbol="BENCHMARK", days=365, seed=42)
    config = BacktestConfig(initial_capital=10_000.0, commission_rate=0.001, slippage_bps=5.0)
    res = BacktestEngine(config).run(JsonRuleStrategy(spec), bars)
    rob = evaluate_robustness(lambda: JsonRuleStrategy(spec), bars, config, full_result=res, mc_simulations=400)

    verified_metrics = {
        "total_return_pct": round(res.metrics.total_return_pct, 2),
        "max_drawdown_pct": round(res.metrics.max_drawdown_pct, 2),
        "sharpe_ratio": round(res.metrics.sharpe_ratio, 2),
        "win_rate_pct": round(res.metrics.win_rate_pct, 1),
        "total_trades": res.metrics.total_trades,
        "health_score": rob.health_score,
        "health_grade": rob.health_grade,
        "prob_positive_return_pct": round(rob.prob_positive_return_pct, 1),
    }

    return storage.save_listing(
        spec=spec,
        creator=creator,
        visibility=visibility,
        verified_dataset="BENCHMARK-365D",
        verified_metrics=verified_metrics,
        listing_id=listing_id,
    )


def seed_default_marketplace(storage: Storage) -> None:
    """Populate initial verified strategies if the marketplace is empty."""
    if storage.list_marketplace():
        return

    seeds = [
        ("mkt_golden_cross", STARTER_TEMPLATES[0], "Aarav Mehta (Pro Quant)", "public"),
        ("mkt_trend_pullback", STARTER_TEMPLATES[3], "Elena Vance (Swing Desk)", "public"),
        ("mkt_alpha_momentum", STARTER_TEMPLATES[4], "AlphaVault Signals", "protected"),
    ]
    for lid, tpl, creator, vis in seeds:
        verify_and_publish_strategy(
            storage=storage,
            spec=tpl,
            creator=creator,
            visibility=vis,
            listing_id=lid,
        )


def explain_trade_plain_english(trade: Trade) -> str:
    """Generate a beginner-friendly narrative for a closed trade."""
    days = max(0, (trade.exit_time - trade.entry_time).days)
    outcome = "profit" if trade.net_pnl >= 0 else "loss"
    return (
        f"Bought {trade.quantity:.2f} {trade.symbol} at ${trade.entry_price:.2f} ({trade.entry_tag or 'signal'}) "
        f"and exited {days}d later at ${trade.exit_price:.2f} via {trade.exit_tag or 'exit'} "
        f"for a net {outcome} of ${trade.net_pnl:+.2f} ({trade.return_pct:+.2f}%) after ${trade.commission_total:.2f} fees."
    )
