"""Command-line interface for running backtests, robustness checks, and the Web UI."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from .data import generate_synthetic_bars, load_bars_from_csv
from .engine import BacktestEngine
from .models import BacktestConfig, BacktestResult
from .robustness import RobustnessReport, evaluate_robustness
from .schema import StrategySpec
from .schema_strategy import JsonRuleStrategy
from .strategies import RsiMeanReversionStrategy, SmaCrossoverStrategy
from .templates import STARTER_TEMPLATES


def format_summary(result: BacktestResult, robustness: RobustnessReport | None = None) -> str:
    m = result.metrics
    pf_str = "inf" if m.profit_factor == float("inf") else f"{m.profit_factor:.2f}"
    lines = [
        "=" * 64,
        f" Backtest Summary | {result.strategy_name} on {result.symbol}",
        "=" * 64,
        f" Initial Capital   : ${m.initial_capital:,.2f}",
        f" Final Equity      : ${m.final_equity:,.2f}",
        f" Total Return      : {m.total_return_pct:+.2f}%",
        f" CAGR              : {m.cagr_pct:+.2f}%",
        f" Max Drawdown      : {m.max_drawdown_pct:.2f}%",
        f" Sharpe Ratio      : {m.sharpe_ratio:.2f}",
        f" Sortino Ratio     : {m.sortino_ratio:.2f}",
        "-" * 64,
        f" Closed Trades     : {m.total_trades} (Wins: {m.winning_trades}, Losses: {m.losing_trades})",
        f" Win Rate          : {m.win_rate_pct:.2f}%",
        f" Profit Factor     : {pf_str}",
        f" Avg Trade Net PnL : ${m.avg_trade_pnl:+,.2f}",
        f" Total Commissions : ${m.total_commissions:,.2f}",
        f" Rejected Orders   : {len(result.rejected_orders)}",
    ]
    if robustness is not None:
        lines.extend([
            "-" * 64,
            f" Health Scorecard  : {robustness.health_score}/100 ({robustness.health_grade})",
            f" Profit Prob (MC)  : {robustness.prob_positive_return_pct:.1f}%",
            f" Risk of >=20% DD  : {robustness.prob_20pct_drawdown_pct:.1f}%",
            f" MC Equity P5/50/95: ${robustness.p5_final_equity:,.0f} / ${robustness.p50_final_equity:,.0f} / ${robustness.p95_final_equity:,.0f}",
            f" In/Out-of-Sample  : {robustness.in_sample_return_pct:+.2f}% / {robustness.out_of_sample_return_pct:+.2f}%",
            f" Walk-Forward Cons.: {robustness.walk_forward_consistency_pct:.1f}%",
        ])
        for w in robustness.warnings:
            lines.append(f" [!] {w}")
    lines.append("=" * 64)
    return "\n".join(lines)


def export_trades_csv(result: BacktestResult, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "symbol", "quantity", "entry_time", "exit_time",
            "entry_price", "exit_price", "commission_total",
            "gross_pnl", "net_pnl", "return_pct", "entry_tag", "exit_tag",
        ])
        for t in result.trades:
            writer.writerow([
                t.symbol, f"{t.quantity:.6f}", t.entry_time.isoformat(), t.exit_time.isoformat(),
                f"{t.entry_price:.4f}", f"{t.exit_price:.4f}", f"{t.commission_total:.4f}",
                f"{t.gross_pnl:.4f}", f"{t.net_pnl:.4f}", f"{t.return_pct:.4f}",
                t.entry_tag, t.exit_tag,
            ])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run backtests + robustness checks or launch the Web UI.")
    parser.add_argument("--serve", action="store_true", help="Start the full Web UI & API server")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Host for --serve (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port for --serve (default: 8000)")

    parser.add_argument("--strategy", choices=["sma", "rsi", "json"], default="sma", help="Strategy mode")
    parser.add_argument("--strategy-file", type=str, default=None, help="Path to a JSON strategy file (with --strategy json)")
    parser.add_argument("--template", type=str, default=None, help="Starter template ID (e.g. tpl_sma_golden_cross)")

    parser.add_argument("--capital", type=float, default=10_000.0, help="Initial virtual capital")
    parser.add_argument("--commission", type=float, default=0.001, help="Commission rate per side (e.g. 0.001 = 0.1%%)")
    parser.add_argument("--slippage-bps", type=float, default=5.0, help="Adverse slippage in basis points")
    parser.add_argument("--csv", type=str, default=None, help="Path to OHLCV CSV file (uses synthetic data if omitted)")
    parser.add_argument("--symbol", type=str, default="DEMO", help="Ticker symbol")
    parser.add_argument("--days", type=int, default=365, help="Synthetic bar count if --csv is omitted")
    parser.add_argument("--fast", type=int, default=10, help="Fast SMA window (for --strategy sma)")
    parser.add_argument("--slow", type=int, default=30, help="Slow SMA window (for --strategy sma)")
    parser.add_argument("--robustness", action="store_true", help="Run Phase 3 Out-of-Sample, Walk-Forward & Monte Carlo")
    parser.add_argument("--export-trades", type=str, default=None, help="Optional CSV path to write closed trades")
    return parser


def _resolve_cli_strategy_factory(args: argparse.Namespace):
    if args.template:
        for tpl in STARTER_TEMPLATES:
            if tpl.id == args.template:
                return lambda s=tpl: JsonRuleStrategy(s)
        available = ", ".join(t.id for t in STARTER_TEMPLATES)
        raise ValueError(f"Unknown template '{args.template}'. Available: {available}")

    if args.strategy == "json":
        if not args.strategy_file:
            raise ValueError("--strategy json requires --strategy-file <path>")
        raw = Path(args.strategy_file).read_text(encoding="utf-8")
        spec = StrategySpec.model_validate_json(raw)
        return lambda s=spec: JsonRuleStrategy(s)

    if args.strategy == "sma":
        return lambda: SmaCrossoverStrategy(fast_window=args.fast, slow_window=args.slow)

    return RsiMeanReversionStrategy


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.serve:
        from .api import run_server
        print(f"Starting Quant Sandbox Web UI at http://{args.host}:{args.port}")
        run_server(host=args.host, port=args.port)
        return 0

    bars = (
        load_bars_from_csv(args.csv, symbol=args.symbol if args.symbol != "DEMO" else None)
        if args.csv
        else generate_synthetic_bars(symbol=args.symbol, days=args.days)
    )

    factory = _resolve_cli_strategy_factory(args)
    config = BacktestConfig(
        initial_capital=args.capital,
        commission_rate=args.commission,
        slippage_bps=args.slippage_bps,
    )
    result = BacktestEngine(config).run(factory(), bars)
    rob = evaluate_robustness(factory, bars, config, full_result=result) if args.robustness else None
    print(format_summary(result, robustness=rob))

    if args.export_trades:
        out_path = Path(args.export_trades)
        export_trades_csv(result, out_path)
        print(f"Exported {len(result.trades)} trades to {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
