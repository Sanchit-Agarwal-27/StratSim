"""Asynchronous background backtest job runner connecting Phases 1-4."""

from __future__ import annotations

import math
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Literal, Optional
from pydantic import BaseModel, Field

from .data import generate_synthetic_bars, load_bars_from_csv
from .engine import BacktestEngine
from .market_universe import preload_company_bars
from .marketplace import explain_trade_plain_english
from .models import BacktestConfig, BacktestResult, Bar
from .robustness import RobustnessReport, evaluate_robustness
from .schema import StrategySpec
from .schema_strategy import JsonRuleStrategy
from .storage import Storage
from .strategies import RsiMeanReversionStrategy, SmaCrossoverStrategy
from .strategy import Strategy
from .templates import STARTER_TEMPLATES


class BacktestRequest(BaseModel):
    """API payload to launch an asynchronous backtest + robustness job."""

    strategy_id: Optional[str] = None
    listing_id: Optional[str] = None
    strategy_spec: Optional[StrategySpec] = None
    preset: Optional[Literal["sma", "rsi"]] = None

    company_symbol: Optional[str] = Field(default=None, min_length=1, max_length=20)
    market_range: Literal["6mo", "1y", "2y", "5y", "10y", "max"] = "2y"
    dataset: str = Field(default="synthetic", description="CSV filename in data/ or 'synthetic'")
    symbol: str = Field(default="DEMO", min_length=1, max_length=20)
    days: int = Field(default=365, ge=30, le=3650)

    initial_capital: float = Field(default=10_000.0, gt=0.0)
    commission_rate: float = Field(default=0.001, ge=0.0, le=0.1)
    flat_commission: float = Field(default=0.0, ge=0.0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=500.0)

    include_robustness: bool = Field(default=True)
    mc_simulations: int = Field(default=1000, ge=100, le=5000)


def serialize_backtest_result(
    result: BacktestResult,
    bars: list[Bar],
    robustness: Optional[RobustnessReport] = None,
) -> dict[str, Any]:
    """Convert Phase 1 BacktestResult + Phase 3 RobustnessReport into JSON payload."""
    m = result.metrics
    pf = None if math.isinf(m.profit_factor) else round(m.profit_factor, 4)
    first_close = bars[0].close if bars else 1.0
    last_close = bars[-1].close if bars else 1.0
    bh_return_pct = ((last_close - first_close) / first_close) * 100.0 if first_close > 0 else 0.0
    alpha_pct = m.total_return_pct - bh_return_pct

    return {
        "strategy_name": result.strategy_name,
        "symbol": result.symbol,
        "metrics": {
            "initial_capital": round(m.initial_capital, 2),
            "final_equity": round(m.final_equity, 2),
            "total_return_pct": round(m.total_return_pct, 2),
            "buy_hold_return_pct": round(bh_return_pct, 2),
            "alpha_vs_buy_hold_pct": round(alpha_pct, 2),
            "cagr_pct": round(m.cagr_pct, 2),
            "max_drawdown_pct": round(m.max_drawdown_pct, 2),
            "sharpe_ratio": round(m.sharpe_ratio, 3),
            "sortino_ratio": round(m.sortino_ratio, 3),
            "total_trades": m.total_trades,
            "winning_trades": m.winning_trades,
            "losing_trades": m.losing_trades,
            "win_rate_pct": round(m.win_rate_pct, 2),
            "profit_factor": pf,
            "avg_trade_pnl": round(m.avg_trade_pnl, 2),
            "total_commissions": round(m.total_commissions, 2),
            "rejected_orders": len(result.rejected_orders),
        },
        "robustness": robustness.to_dict() if robustness else None,
        "bars": [
            {
                "timestamp": b.timestamp.isoformat(),
                "open": b.open,
                "high": b.high,
                "low": b.low,
                "close": b.close,
                "volume": b.volume,
            }
            for b in bars
        ],
        "equity_curve": [
            {
                "timestamp": pt.timestamp.isoformat(),
                "cash": round(pt.cash, 2),
                "positions_value": round(pt.positions_value, 2),
                "equity": round(pt.equity, 2),
                "buy_hold_equity": round(
                    m.initial_capital * (bars[idx].close / first_close) if idx < len(bars) and first_close > 0 else m.initial_capital,
                    2,
                ),
                "drawdown_pct": round(pt.drawdown_pct, 2),
            }
            for idx, pt in enumerate(result.equity_curve)
        ],
        "fills": [
            {
                "order_id": f.order_id,
                "side": f.side.value,
                "quantity": round(f.quantity, 6),
                "fill_price": round(f.fill_price, 4),
                "commission": round(f.commission, 4),
                "timestamp": f.timestamp.isoformat(),
                "tag": f.tag,
            }
            for f in result.fills
        ],
        "trades": [
            {
                "symbol": t.symbol,
                "quantity": round(t.quantity, 6),
                "entry_time": t.entry_time.isoformat(),
                "exit_time": t.exit_time.isoformat(),
                "entry_price": round(t.entry_price, 4),
                "exit_price": round(t.exit_price, 4),
                "commission_total": round(t.commission_total, 4),
                "gross_pnl": round(t.gross_pnl, 2),
                "net_pnl": round(t.net_pnl, 2),
                "return_pct": round(t.return_pct, 2),
                "entry_tag": t.entry_tag,
                "exit_tag": t.exit_tag,
                "explanation": explain_trade_plain_english(t),
            }
            for t in result.trades
        ],
    }


class BacktestJobRunner:
    """Executes Phase 1 backtests + Phase 3 robustness evaluation asynchronously."""

    def __init__(
        self,
        storage: Storage,
        data_dir: str | Path = "data",
        max_workers: int = 4,
        market_fetcher: Optional[Callable[[str, str, str], dict[str, Any]]] = None,
    ) -> None:
        self.storage = storage
        self.data_dir = Path(data_dir)
        self.market_fetcher = market_fetcher
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="bt-worker")
        self._futures: dict[str, Future[None]] = {}

    def shutdown(self) -> None:
        self._executor.shutdown(wait=True)

    def submit(self, req: BacktestRequest) -> str:
        strategy_factory, strategy_name = self._resolve_strategy_factory(req)
        bars = self._load_bars(req)
        symbol = bars[0].symbol

        config_dict = req.model_dump(exclude={"strategy_spec"})
        job_id = self.storage.create_job(strategy_name=strategy_name, symbol=symbol, config_dict=config_dict)

        future = self._executor.submit(self._execute_job, job_id, strategy_factory, bars, req)
        self._futures[job_id] = future
        return job_id

    def wait_for_job(self, job_id: str, timeout: float = 15.0) -> None:
        fut = self._futures.get(job_id)
        if fut is not None:
            fut.result(timeout=timeout)

    def _execute_job(
        self,
        job_id: str,
        strategy_factory: Callable[[], Strategy],
        bars: list[Bar],
        req: BacktestRequest,
    ) -> None:
        self.storage.update_job_status(job_id, "RUNNING")
        try:
            config = BacktestConfig(
                initial_capital=req.initial_capital,
                commission_rate=req.commission_rate,
                flat_commission=req.flat_commission,
                slippage_bps=req.slippage_bps,
            )
            result = BacktestEngine(config).run(strategy_factory(), bars)
            robustness = None
            if req.include_robustness and len(bars) >= 30:
                robustness = evaluate_robustness(
                    strategy_factory=strategy_factory,
                    bars=bars,
                    config=config,
                    full_result=result,
                    mc_simulations=req.mc_simulations,
                )
            payload = serialize_backtest_result(result, bars, robustness=robustness)
            self.storage.update_job_status(job_id, "COMPLETED", result_dict=payload)
        except Exception as exc:
            self.storage.update_job_status(job_id, "FAILED", error_message=str(exc))

    def _resolve_strategy_factory(self, req: BacktestRequest) -> tuple[Callable[[], Strategy], str]:
        if req.strategy_spec is not None:
            spec = req.strategy_spec
            return (lambda s=spec: JsonRuleStrategy(s)), spec.name

        if req.listing_id is not None:
            spec = self.storage.get_listing_spec(req.listing_id)
            if spec is None:
                raise ValueError(f"Marketplace listing '{req.listing_id}' not found")
            self.storage.increment_listing_clones(req.listing_id)
            return (lambda s=spec: JsonRuleStrategy(s)), spec.name

        if req.strategy_id is not None:
            for tpl in STARTER_TEMPLATES:
                if tpl.id == req.strategy_id:
                    return (lambda s=tpl: JsonRuleStrategy(s)), tpl.name
            saved = self.storage.get_strategy(req.strategy_id)
            if saved is None:
                raise ValueError(f"Strategy '{req.strategy_id}' not found")
            return (lambda s=saved: JsonRuleStrategy(s)), saved.name

        if req.preset == "sma":
            return SmaCrossoverStrategy, "SMA_Crossover(10/30)"
        if req.preset == "rsi":
            return RsiMeanReversionStrategy, "RSI_MeanReversion(14, 30.0/70.0)"

        raise ValueError("Provide one of: strategy_spec, listing_id, strategy_id, or preset ('sma'/'rsi')")

    def _load_bars(self, req: BacktestRequest) -> list[Bar]:
        if req.company_symbol:
            bars, _ = preload_company_bars(
                symbol=req.company_symbol,
                data_dir=self.data_dir,
                range_str=req.market_range,
                fetcher=self.market_fetcher,
            )
            return bars

        if req.dataset and req.dataset != "synthetic":
            safe_name = Path(req.dataset).name
            csv_path = self.data_dir / safe_name
            bars = load_bars_from_csv(csv_path)
            if not bars:
                raise ValueError(f"Dataset '{safe_name}' contains no valid OHLCV bars")
            return bars

        return generate_synthetic_bars(symbol=req.symbol, days=req.days)
