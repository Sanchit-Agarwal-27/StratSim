"""Performance metrics calculation for backtest equity curves and trades."""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from .models import EquityPoint, PerformanceMetrics, Trade


def compute_metrics(
    initial_capital: float,
    equity_curve: Sequence[EquityPoint],
    trades: Sequence[Trade],
    total_commissions: float,
    periods_per_year: int = 252,
) -> PerformanceMetrics:
    """Compute portfolio and trade-level KPIs."""
    if not equity_curve:
        return PerformanceMetrics(
            initial_capital=initial_capital,
            final_equity=initial_capital,
            total_return_pct=0.0,
            cagr_pct=0.0,
            max_drawdown_pct=0.0,
            sharpe_ratio=0.0,
            sortino_ratio=0.0,
            total_trades=0,
            winning_trades=0,
            losing_trades=0,
            win_rate_pct=0.0,
            profit_factor=0.0,
            avg_trade_pnl=0.0,
            total_commissions=total_commissions,
        )

    final_equity = equity_curve[-1].equity
    total_return_pct = ((final_equity - initial_capital) / initial_capital) * 100.0
    max_drawdown_pct = max(pt.drawdown_pct for pt in equity_curve)

    # CAGR using calendar duration
    elapsed_days = (equity_curve[-1].timestamp - equity_curve[0].timestamp).total_seconds() / 86400.0
    if elapsed_days >= 1.0 and final_equity > 0:
        years = elapsed_days / 365.25
        cagr_pct = (((final_equity / initial_capital) ** (1.0 / years)) - 1.0) * 100.0
    elif final_equity <= 0:
        cagr_pct = -100.0
    else:
        cagr_pct = total_return_pct

    # Period-over-period returns starting from initial capital
    equities = np.array([initial_capital] + [pt.equity for pt in equity_curve], dtype=float)
    prev = equities[:-1]
    curr = equities[1:]
    valid = prev > 0
    returns = np.where(valid, (curr - prev) / prev, 0.0)

    sharpe_ratio = 0.0
    sortino_ratio = 0.0
    if len(returns) > 1:
        mean_ret = float(np.mean(returns))
        std_ret = float(np.std(returns, ddof=1))
        if std_ret > 1e-12:
            sharpe_ratio = (mean_ret / std_ret) * math.sqrt(periods_per_year)

        downside = np.minimum(returns, 0.0)
        downside_dev = float(np.sqrt(np.mean(downside ** 2)))
        if downside_dev > 1e-12:
            sortino_ratio = (mean_ret / downside_dev) * math.sqrt(periods_per_year)

    total_trades = len(trades)
    winning_pnls = [t.net_pnl for t in trades if t.net_pnl > 0]
    losing_pnls = [t.net_pnl for t in trades if t.net_pnl < 0]
    winning_trades = len(winning_pnls)
    losing_trades = len(losing_pnls)

    win_rate_pct = (winning_trades / total_trades) * 100.0 if total_trades > 0 else 0.0
    gross_wins = sum(winning_pnls)
    gross_losses = abs(sum(losing_pnls))
    if gross_losses > 1e-12:
        profit_factor = gross_wins / gross_losses
    elif gross_wins > 0:
        profit_factor = float("inf")
    else:
        profit_factor = 0.0

    avg_trade_pnl = sum(t.net_pnl for t in trades) / total_trades if total_trades > 0 else 0.0

    return PerformanceMetrics(
        initial_capital=initial_capital,
        final_equity=final_equity,
        total_return_pct=total_return_pct,
        cagr_pct=cagr_pct,
        max_drawdown_pct=max_drawdown_pct,
        sharpe_ratio=sharpe_ratio,
        sortino_ratio=sortino_ratio,
        total_trades=total_trades,
        winning_trades=winning_trades,
        losing_trades=losing_trades,
        win_rate_pct=win_rate_pct,
        profit_factor=profit_factor,
        avg_trade_pnl=avg_trade_pnl,
        total_commissions=total_commissions,
    )
