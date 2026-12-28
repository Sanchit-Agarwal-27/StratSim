"""FastAPI backend serving Phases 1-5 REST API and the integrated Web UI."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .automation import AutomationManager
from .broker import CredentialVault
from .data import parse_bars_from_csv_text, save_bars_to_csv
from .jobs import BacktestJobRunner, BacktestRequest
from .market_universe import CompanyDirectory, preload_company_bars
from .marketplace import BEGINNER_GLOSSARY, seed_default_marketplace, verify_and_publish_strategy
from .models import Bar
from .schema import StrategySpec
from .storage import Storage
from .templates import STARTER_TEMPLATES, get_starter_templates

WEB_DIR = Path(__file__).resolve().parent / "web"


class DatasetUploadRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=80)
    csv_text: str = Field(..., min_length=10)
    symbol: Optional[str] = Field(default=None, max_length=20)


class PublishListingRequest(BaseModel):
    spec: StrategySpec
    creator: str = Field(..., min_length=2, max_length=60)
    visibility: Literal["public", "protected"] = "public"


class CreateBotRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    symbol: str = Field(default="DEMO", min_length=1, max_length=20)
    mode: Literal["paper", "live"] = "paper"
    strategy_spec: Optional[StrategySpec] = None
    listing_id: Optional[str] = None
    initial_capital: float = Field(default=10_000.0, gt=0.0)
    max_daily_loss_pct: float = Field(default=5.0, gt=0.1, le=100.0)
    max_position_pct: float = Field(default=95.0, gt=1.0, le=100.0)
    max_orders_per_day: int = Field(default=20, ge=1, le=500)


class BotTickRequest(BaseModel):
    steps: int = Field(default=1, ge=1, le=200)
    open: Optional[float] = Field(default=None, gt=0.0)
    high: Optional[float] = Field(default=None, gt=0.0)
    low: Optional[float] = Field(default=None, gt=0.0)
    close: Optional[float] = Field(default=None, gt=0.0)
    volume: float = Field(default=10_000.0, ge=0.0)


class BrokerCredentialRequest(BaseModel):
    broker_name: Literal["alpaca"] = "alpaca"
    mode: Literal["paper", "live"] = "paper"
    api_key: str = Field(..., min_length=4, max_length=200)
    api_secret: str = Field(..., min_length=4, max_length=200)


def create_app(
    db_path: str | Path = "data/quant_sandbox.db",
    data_dir: str | Path = "data",
    vault_key_path: Optional[str | Path] = None,
    market_fetcher: Optional[Callable[[str, str, str], dict[str, Any]]] = None,
) -> FastAPI:
    data_path = Path(data_dir)
    storage = Storage(db_path=db_path)
    seed_default_marketplace(storage)

    companies_file = data_path / "companies.json"
    if not companies_file.exists():
        # Fall back to bundled repository data/companies.json when tests use tmp_path
        bundled = Path(__file__).resolve().parents[2] / "data" / "companies.json"
        if bundled.exists():
            companies_file = bundled
    directory = CompanyDirectory(companies_path=companies_file)

    key_file = vault_key_path or (Path(db_path).parent / ".vault.key")
    vault = CredentialVault(key_path=key_file)
    runner = BacktestJobRunner(storage=storage, data_dir=data_path, market_fetcher=market_fetcher)
    automation = AutomationManager(storage=storage, vault=vault)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        runner.shutdown()
        storage.close()

    app = FastAPI(
        title="Quant Sandbox — Full Trading Strategy & Automation Platform",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.storage = storage
    app.state.runner = runner
    app.state.automation = automation
    app.state.data_dir = data_path

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.middleware("http")
    async def no_cache_web_assets(request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_file = WEB_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="Web UI index.html not found")
        return FileResponse(index_file)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "1.0.0",
            "kill_switch_active": automation.risk_guard.kill_switch_active,
        }

    # ---- 5,000+ Company Directory & Live Preload ----

    @app.get("/api/companies")
    def list_companies(q: str = "", limit: int = 150) -> dict[str, Any]:
        safe_limit = min(max(limit, 1), 500)
        return {
            "total_count": directory.total_count,
            "items": directory.search(query=q, limit=safe_limit),
        }

    @app.post("/api/companies/{symbol}/preload")
    def preload_company(
        symbol: str,
        range: Literal["6mo", "1y", "2y", "5y", "10y", "max"] = "2y",
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        try:
            _, meta = preload_company_bars(
                symbol=symbol,
                data_dir=data_path,
                range_str=range,
                force_refresh=force_refresh,
                fetcher=market_fetcher,
            )
            company_info = directory.get(symbol)
            meta["name"] = company_info["name"] if company_info else symbol.upper()
            return meta
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    # ---- Datasets ----

    @app.get("/api/datasets")
    def list_datasets() -> list[dict[str, str]]:
        datasets = [
            {"id": "synthetic", "label": "Synthetic Market Generator (Simulated / Not Real Data)"},
        ]
        if data_path.exists():
            for csv_file in sorted(data_path.glob("*.csv")):
                tag = "Sample Synthetic CSV" if csv_file.name == "sample_ohlcv.csv" else "Uploaded / Local CSV"
                datasets.append({
                    "id": csv_file.name,
                    "label": f"{csv_file.name} ({tag})",
                })
        return datasets

    @app.post("/api/datasets/upload", status_code=201)
    def upload_dataset(req: DatasetUploadRequest) -> dict[str, Any]:
        safe_name = Path(req.filename).name
        if not safe_name.lower().endswith(".csv"):
            safe_name = f"{safe_name}.csv"
        default_sym = (req.symbol or Path(safe_name).stem).upper()
        try:
            bars = parse_bars_from_csv_text(req.csv_text, symbol=req.symbol, default_symbol=default_sym)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if len(bars) < 30:
            raise HTTPException(status_code=400, detail="Uploaded CSV must contain at least 30 valid OHLCV bars")
        out_path = save_bars_to_csv(bars, data_path / safe_name)
        return {
            "id": out_path.name,
            "symbol": bars[0].symbol,
            "bars_count": len(bars),
            "start": bars[0].timestamp.date().isoformat(),
            "end": bars[-1].timestamp.date().isoformat(),
        }

    # ---- Templates & User Strategies ----

    @app.get("/api/templates")
    def list_templates() -> list[dict[str, Any]]:
        return [tpl.model_dump() for tpl in get_starter_templates()]

    @app.get("/api/strategies")
    def list_strategies() -> list[dict[str, Any]]:
        return storage.list_strategies()

    @app.post("/api/strategies", status_code=201)
    def save_strategy(spec: StrategySpec) -> dict[str, Any]:
        saved = storage.save_strategy(spec)
        return saved.model_dump()

    @app.get("/api/strategies/{strategy_id}")
    def get_strategy(strategy_id: str) -> dict[str, Any]:
        spec = storage.get_strategy(strategy_id)
        if spec is None:
            raise HTTPException(status_code=404, detail="Strategy not found")
        return spec.model_dump()

    @app.delete("/api/strategies/{strategy_id}")
    def delete_strategy(strategy_id: str) -> dict[str, bool]:
        deleted = storage.delete_strategy(strategy_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Strategy not found")
        return {"deleted": True}

    # ---- Backtests + Phase 3 Robustness ----

    @app.post("/api/backtests", status_code=202)
    def submit_backtest(req: BacktestRequest) -> dict[str, str]:
        try:
            job_id = runner.submit(req)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"job_id": job_id, "status": "PENDING"}

    @app.get("/api/backtests")
    def list_backtests(limit: int = 25) -> list[dict[str, Any]]:
        return storage.list_jobs(limit=min(max(limit, 1), 100))

    @app.get("/api/backtests/{job_id}")
    def get_backtest(job_id: str) -> dict[str, Any]:
        job = storage.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Backtest job not found")
        return job

    # ---- Phase 4: Verified Marketplace & Learning Hub ----

    @app.get("/api/marketplace")
    def list_marketplace() -> list[dict[str, Any]]:
        return storage.list_marketplace()

    @app.post("/api/marketplace/publish", status_code=201)
    def publish_to_marketplace(req: PublishListingRequest) -> dict[str, Any]:
        return verify_and_publish_strategy(
            storage=storage,
            spec=req.spec,
            creator=req.creator,
            visibility=req.visibility,
        )

    @app.post("/api/marketplace/{listing_id}/clone")
    def clone_listing(listing_id: str) -> dict[str, Any]:
        listing = storage.get_listing(listing_id, include_protected_spec=False)
        if listing is None:
            raise HTTPException(status_code=404, detail="Marketplace listing not found")
        storage.increment_listing_clones(listing_id)
        if listing["visibility"] == "protected":
            return {
                "cloned": True,
                "visibility": "protected",
                "listing_id": listing_id,
                "strategy_name": listing["strategy_name"],
                "saved_strategy": None,
            }
        spec = storage.get_listing_spec(listing_id)
        assert spec is not None
        cloned = storage.save_strategy(
            spec.model_copy(update={"id": None, "name": f"{spec.name} (Clone)"})
        )
        return {
            "cloned": True,
            "visibility": "public",
            "listing_id": listing_id,
            "strategy_name": cloned.name,
            "saved_strategy": cloned.model_dump(),
        }

    @app.get("/api/learning/glossary")
    def learning_glossary() -> list[dict[str, str]]:
        return BEGINNER_GLOSSARY

    # ---- Phase 5: Automation Bots, Risk Guardrails & Broker Vault ----

    @app.get("/api/automation/bots")
    def list_bots() -> list[dict[str, Any]]:
        return automation.storage.list_bots()

    @app.post("/api/automation/bots", status_code=201)
    def create_bot(req: CreateBotRequest) -> dict[str, Any]:
        spec = req.strategy_spec
        if spec is None and req.listing_id is not None:
            spec = storage.get_listing_spec(req.listing_id)
        if spec is None:
            spec = STARTER_TEMPLATES[0]
        try:
            return automation.create_bot(
                name=req.name,
                symbol=req.symbol,
                spec=spec,
                mode=req.mode,
                initial_capital=req.initial_capital,
                max_daily_loss_pct=req.max_daily_loss_pct,
                max_position_pct=req.max_position_pct,
                max_orders_per_day=req.max_orders_per_day,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/automation/bots/{bot_id}/tick")
    def tick_bot(bot_id: str, req: BotTickRequest) -> dict[str, Any]:
        bot = storage.get_bot(bot_id)
        if bot is None:
            raise HTTPException(status_code=404, detail="Bot not found")
        if req.close is not None:
            o = req.open or req.close
            h = max(req.high or req.close, o, req.close)
            l = min(req.low or req.close, o, req.close)
            bar = Bar(
                timestamp=datetime.now(timezone.utc),
                symbol=bot["symbol"],
                open=o,
                high=h,
                low=l,
                close=req.close,
                volume=req.volume,
            )
            return automation.step_bot_with_bar(bot_id, bar)
        return automation.step_bot_simulated_tick(bot_id, steps=req.steps)

    @app.post("/api/automation/bots/{bot_id}/pause")
    def pause_bot(bot_id: str) -> dict[str, Any]:
        try:
            return automation.pause_bot(bot_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/automation/bots/{bot_id}/resume")
    def resume_bot(bot_id: str) -> dict[str, Any]:
        try:
            return automation.resume_bot(bot_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/automation/logs")
    def bot_logs(bot_id: Optional[str] = None, limit: int = 40) -> list[dict[str, Any]]:
        return storage.list_bot_logs(bot_id=bot_id, limit=min(max(limit, 1), 200))

    @app.post("/api/automation/kill-switch")
    def trigger_kill_switch() -> dict[str, Any]:
        return automation.trigger_kill_switch()

    @app.post("/api/automation/reset-kill-switch")
    def reset_kill_switch() -> dict[str, Any]:
        return automation.reset_kill_switch()

    @app.get("/api/brokers/credentials")
    def list_broker_credentials() -> list[dict[str, Any]]:
        return storage.list_credentials()

    @app.post("/api/brokers/credentials", status_code=201)
    def save_broker_credentials(req: BrokerCredentialRequest) -> dict[str, str]:
        return automation.save_broker_credentials(
            broker_name=req.broker_name,
            api_key=req.api_key,
            api_secret=req.api_secret,
            mode=req.mode,
        )

    return app


app = create_app()


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn
    uvicorn.run("quant_sandbox.api:app", host=host, port=port, reload=False)
