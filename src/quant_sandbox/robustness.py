"""Phase 3: Probability & Robustness Engine ('Future Chances of Being Successful').

Implements Out-of-Sample validation, Walk-Forward window testing, Monte Carlo
bootstrapped forward simulations, and overfitting diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

import numpy as np

from .engine import BacktestEngine
from .models import BacktestConfig, BacktestResult, Bar
from .strategy import Strategy


@dataclass(slots=True)
class RobustnessReport:
    """Complete statistical health and forward-probability report."""

    health_score: int
    health_grade: str  # "Strong" | "Moderate" | "Fragile"
    prob_positive_return_pct: float
    prob_loss_return_pct: float
    prob_20pct_drawdown_pct: float
    expected_median_return_pct: float
    p5_return_pct: float
    p95_return_pct: float
    p5_final_equity: float
    p50_final_equity: float
    p95_final_equity: float
    p95_worst_drawdown_pct: float
    in_sample_return_pct: float
    out_of_sample_return_pct: float
    in_sample_sharpe: float
    out_of_sample_sharpe: float
    walk_forward_consistency_pct: float
    prediction_summary: str = ""
    walk_forward_folds: list[dict[str, Any]] = field(default_factory=list)
    fan_chart: list[dict[str, float]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    disclaimer: str = (
        "Statistical simulation based on historical trade distribution and volatility — "
        "past performance does not guarantee future market results."
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "health_score": self.health_score,
            "health_grade": self.health_grade,
            "prob_positive_return_pct": round(self.prob_positive_return_pct, 2),
            "prob_loss_return_pct": round(self.prob_loss_return_pct, 2),
            "prob_20pct_drawdown_pct": round(self.prob_20pct_drawdown_pct, 2),
            "expected_median_return_pct": round(self.expected_median_return_pct, 2),
            "p5_return_pct": round(self.p5_return_pct, 2),
            "p95_return_pct": round(self.p95_return_pct, 2),
            "p5_final_equity": round(self.p5_final_equity, 2),
            "p50_final_equity": round(self.p50_final_equity, 2),
            "p95_final_equity": round(self.p95_final_equity, 2),
            "p95_worst_drawdown_pct": round(self.p95_worst_drawdown_pct, 2),
            "in_sample_return_pct": round(self.in_sample_return_pct, 2),
            "out_of_sample_return_pct": round(self.out_of_sample_return_pct, 2),
            "in_sample_sharpe": round(self.in_sample_sharpe, 3),
            "out_of_sample_sharpe": round(self.out_of_sample_sharpe, 3),
            "walk_forward_consistency_pct": round(self.walk_forward_consistency_pct, 2),
            "prediction_summary": self.prediction_summary,
            "walk_forward_folds": self.walk_forward_folds,
            "fan_chart": self.fan_chart,
            "warnings": self.warnings,
            "disclaimer": self.disclaimer,
        }


def evaluate_robustness(
    strategy_factory: Callable[[], Strategy],
    bars: Sequence[Bar],
    config: BacktestConfig,
    full_result: BacktestResult | None = None,
    in_sample_ratio: float = 0.70,
    mc_simulations: int = 1000,
    seed: int = 42,
) -> RobustnessReport:
    """Evaluate a strategy's out-of-sample stability and Monte Carlo outcome distribution."""
    if len(bars) < 30:
        raise ValueError("Need at least 30 bars for robustness analysis")
    if not (0.4 <= in_sample_ratio <= 0.85):
        raise ValueError("in_sample_ratio must be between 0.40 and 0.85")

    engine = BacktestEngine(config)
    base_res = full_result or engine.run(strategy_factory(), bars)

    # 1. In-Sample vs Out-of-Sample split
    split_idx = max(15, min(len(bars) - 15, int(len(bars) * in_sample_ratio)))
    is_res = engine.run(strategy_factory(), bars[:split_idx])
    oos_res = engine.run(strategy_factory(), bars[split_idx:])

    # 2. Walk-Forward Evaluation across sequential unseen market windows
    n_folds = 4 if len(bars) >= 160 else 2
    fold_size = len(bars) // n_folds
    wf_folds: list[dict[str, Any]] = []
    profitable_folds = 0
    for fold_idx in range(n_folds):
        start = fold_idx * fold_size
        end = len(bars) if fold_idx == n_folds - 1 else (fold_idx + 1) * fold_size
        fold_bars = bars[start:end]
        if len(fold_bars) < 10:
            continue
        f_res = engine.run(strategy_factory(), fold_bars)
        ret = f_res.metrics.total_return_pct
        if ret > 0:
            profitable_folds += 1
        wf_folds.append({
            "fold": fold_idx + 1,
            "start": fold_bars[0].timestamp.date().isoformat(),
            "end": fold_bars[-1].timestamp.date().isoformat(),
            "return_pct": round(ret, 2),
            "max_drawdown_pct": round(f_res.metrics.max_drawdown_pct, 2),
            "trades": f_res.metrics.total_trades,
        })

    wf_consistency = (profitable_folds / len(wf_folds) * 100.0) if wf_folds else 0.0

    # 3. Monte Carlo Bootstrapped Forward Simulation
    warnings: list[str] = []
    trade_returns = np.array([t.return_pct / 100.0 for t in base_res.trades], dtype=float)
    if len(trade_returns) < 3:
        # Fallback to bar-by-bar portfolio returns when strategy produced < 3 closed trades
        eq = np.array([config.initial_capital] + [p.equity for p in base_res.equity_curve], dtype=float)
        bar_rets = np.diff(eq) / np.maximum(eq[:-1], 1e-9)
        sample_pool = bar_rets
        horizon = min(60, max(20, len(bar_rets) // 4))
        warnings.append(
            f"Only {len(trade_returns)} closed trade(s) detected; Monte Carlo used bar-return sampling (low statistical confidence)."
        )
    else:
        sample_pool = trade_returns
        horizon = max(20, min(100, len(trade_returns)))
        if len(trade_returns) < 30:
            warnings.append(
                f"Low sample size ({len(trade_returns)} closed trades). Aim for >= 30 trades for higher statistical reliability."
            )

    rng = np.random.default_rng(seed)
    sampled = rng.choice(sample_pool, size=(mc_simulations, horizon), replace=True)
    # Add small realistic execution-variance noise
    noise = rng.normal(loc=0.0, scale=0.002, size=(mc_simulations, horizon))
    step_rets = np.clip(sampled + noise, -0.95, 3.0)

    equity_paths = np.empty((mc_simulations, horizon + 1), dtype=float)
    equity_paths[:, 0] = config.initial_capital
    for step in range(horizon):
        equity_paths[:, step + 1] = equity_paths[:, step] * (1.0 + step_rets[:, step])

    final_equities = equity_paths[:, -1]
    prob_positive = float(np.mean(final_equities > config.initial_capital) * 100.0)

    # Compute path-by-path max drawdowns
    running_peaks = np.maximum.accumulate(equity_paths, axis=1)
    path_drawdowns = ((running_peaks - equity_paths) / np.maximum(running_peaks, 1e-9)) * 100.0
    max_path_dd = np.max(path_drawdowns, axis=1)
    prob_20_dd = float(np.mean(max_path_dd >= 20.0) * 100.0)
    p95_worst_dd = float(np.percentile(max_path_dd, 95))

    p5_eq = float(np.percentile(final_equities, 5))
    p50_eq = float(np.percentile(final_equities, 50))
    p95_eq = float(np.percentile(final_equities, 95))

    # Build downsampled fan chart (up to ~30 points for clean rendering)
    stride = max(1, horizon // 25)
    step_indices = list(range(0, horizon + 1, stride))
    if step_indices[-1] != horizon:
        step_indices.append(horizon)

    fan_chart = []
    for s in step_indices:
        col = equity_paths[:, s]
        fan_chart.append({
            "step": int(s),
            "p5": round(float(np.percentile(col, 5)), 2),
            "p25": round(float(np.percentile(col, 25)), 2),
            "p50": round(float(np.percentile(col, 50)), 2),
            "p75": round(float(np.percentile(col, 75)), 2),
            "p95": round(float(np.percentile(col, 95)), 2),
        })

    # 4. Overfitting & Risk Warnings
    is_ret = is_res.metrics.total_return_pct
    oos_ret = oos_res.metrics.total_return_pct
    if is_ret > 5.0 and oos_ret < 0.0:
        warnings.append(
            f"Overfitting warning: In-sample returned {is_ret:+.1f}%, but unseen out-of-sample lost {oos_ret:+.1f}%."
        )
    if p95_worst_dd > 25.0:
        warnings.append(
            f"High tail drawdown risk: 95th-percentile simulated drawdown reaches {p95_worst_dd:.1f}%."
        )
    if prob_positive < 50.0:
        warnings.append(
            f"Negative edge warning: Only {prob_positive:.1f}% of Monte Carlo paths ended profitable."
        )

    # 5. Composite Health Score (0..100)
    score = 0.0
    # OOS component (0..30)
    if oos_ret > 0:
        score += 18.0
    elif oos_ret > -5.0:
        score += 8.0
    if oos_res.metrics.sharpe_ratio > 0.5:
        score += 12.0
    elif oos_res.metrics.sharpe_ratio > 0.0:
        score += 6.0

    # Walk-forward consistency (0..25)
    score += (wf_consistency / 100.0) * 25.0

    # Monte Carlo edge & drawdown control (0..30)
    score += min(20.0, (prob_positive / 100.0) * 20.0)
    dd_penalty = min(10.0, max(0.0, (p95_worst_dd - 10.0) * 0.4))
    score += max(0.0, 10.0 - dd_penalty)

    # Sample size confidence (0..15)
    score += min(15.0, (len(base_res.trades) / 30.0) * 15.0)

    health_score = int(round(max(0.0, min(100.0, score))))
    if health_score >= 70:
        grade = "Strong"
    elif health_score >= 45:
        grade = "Moderate"
    else:
        grade = "Fragile"

    prob_loss = max(0.0, 100.0 - prob_positive)
    init_cap = config.initial_capital
    median_ret = ((p50_eq - init_cap) / init_cap) * 100.0
    p5_ret = ((p5_eq - init_cap) / init_cap) * 100.0
    p95_ret = ((p95_eq - init_cap) / init_cap) * 100.0
    sym = bars[0].symbol
    verdict = (
        "Favorable profit odds"
        if prob_positive >= 60.0
        else ("Near coin-flip odds" if prob_positive >= 45.0 else "Higher chance of loss")
    )
    summary = (
        f"{verdict} for {sym}: {prob_positive:.1f}% chance of future profit vs. "
        f"{prob_loss:.1f}% chance of loss across {mc_simulations:,} simulations "
        f"(median expected return: {median_ret:+.1f}%, range P5 {p5_ret:+.1f}% to P95 {p95_ret:+.1f}%)."
    )

    return RobustnessReport(
        health_score=health_score,
        health_grade=grade,
        prob_positive_return_pct=prob_positive,
        prob_loss_return_pct=prob_loss,
        prob_20pct_drawdown_pct=prob_20_dd,
        expected_median_return_pct=median_ret,
        p5_return_pct=p5_ret,
        p95_return_pct=p95_ret,
        p5_final_equity=p5_eq,
        p50_final_equity=p50_eq,
        p95_final_equity=p95_eq,
        p95_worst_drawdown_pct=p95_worst_dd,
        in_sample_return_pct=is_ret,
        out_of_sample_return_pct=oos_ret,
        in_sample_sharpe=is_res.metrics.sharpe_ratio,
        out_of_sample_sharpe=oos_res.metrics.sharpe_ratio,
        walk_forward_consistency_pct=wf_consistency,
        prediction_summary=summary,
        walk_forward_folds=wf_folds,
        fan_chart=fan_chart,
        warnings=warnings,
    )
