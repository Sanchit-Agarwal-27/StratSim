import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi.testclient import TestClient

from quant_sandbox.api import create_app
from quant_sandbox.market_universe import CompanyDirectory, preload_company_bars


def _fake_yahoo_payload(days: int = 80, start_price: float = 150.0):
    base = datetime(2025, 1, 1, 14, 30, tzinfo=timezone.utc)
    timestamps = []
    opens, highs, lows, closes, adj, vols = [], [], [], [], [], []
    p = start_price
    for i in range(days):
        timestamps.append(int((base + timedelta(days=i)).timestamp()))
        o = p
        c = p * (1.003 if i % 3 != 0 else 0.996)
        h = max(o, c) * 1.01
        l = min(o, c) * 0.99
        opens.append(o)
        highs.append(h)
        lows.append(l)
        closes.append(c)
        adj.append(c)
        vols.append(1_000_000)
        p = c
    return {
        "chart": {
            "result": [
                {
                    "timestamp": timestamps,
                    "indicators": {
                        "quote": [{"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}],
                        "adjclose": [{"adjclose": adj}],
                    },
                }
            ],
            "error": None,
        }
    }


def test_bundled_company_directory_has_over_5000_companies():
    companies_path = Path(__file__).resolve().parents[1] / "data" / "companies.json"
    directory = CompanyDirectory(companies_path)
    assert directory.total_count >= 5000

    aapl = directory.search("Apple", limit=10)
    assert any(c["symbol"] == "AAPL" for c in aapl)

    exact = directory.search("NVDA", limit=5)
    assert exact[0]["symbol"] == "NVDA"


def test_preload_company_bars_caches_and_reuses_csv(tmp_path):
    calls = 0

    def fake_fetch(symbol, range_str, interval):
        nonlocal calls
        calls += 1
        return _fake_yahoo_payload(days=60)

    bars1, meta1 = preload_company_bars("AAPL", data_dir=tmp_path, range_str="2y", fetcher=fake_fetch)
    assert len(bars1) == 60
    assert meta1["source"] == "yahoo_finance"
    assert calls == 1

    # Second call within TTL hits local cache without calling fetcher again
    bars2, meta2 = preload_company_bars("AAPL", data_dir=tmp_path, range_str="2y", fetcher=fake_fetch)
    assert len(bars2) == 60
    assert meta2["source"] == "cache"
    assert calls == 1


def test_api_company_menu_preload_and_future_profit_loss_prediction(tmp_path):
    db_path = tmp_path / "test.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    def fake_fetch(symbol, range_str, interval):
        return _fake_yahoo_payload(days=120, start_price=200.0)

    app = create_app(
        db_path=db_path,
        data_dir=data_dir,
        vault_key_path=tmp_path / ".vault.key",
        market_fetcher=fake_fetch,
    )
    with TestClient(app) as client:
        # 5,000+ company search API
        comp_resp = client.get("/api/companies?q=AAPL&limit=20").json()
        assert comp_resp["total_count"] >= 5000
        assert comp_resp["items"][0]["symbol"] == "AAPL"

        # Preload endpoint (including 10y range)
        pre_resp = client.post("/api/companies/AAPL/preload?range=10y")
        assert pre_resp.status_code == 200
        pre_data = pre_resp.json()
        assert pre_data["symbol"] == "AAPL"
        assert pre_data["range"] == "10y"
        assert pre_data["bars_count"] == 120

        # Run backtest against preloaded company
        tpl = client.get("/api/templates").json()[0]
        bt = client.post("/api/backtests", json={
            "strategy_spec": tpl,
            "company_symbol": "AAPL",
            "market_range": "10y",
            "initial_capital": 10_000.0,
            "include_robustness": True,
            "mc_simulations": 250,
        })
        assert bt.status_code == 202
        job_id = bt.json()["job_id"]

        job = None
        for _ in range(60):
            job = client.get(f"/api/backtests/{job_id}").json()
            if job["status"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.05)

        assert job is not None and job["status"] == "COMPLETED"
        rob = job["result"]["robustness"]
        metrics = job["result"]["metrics"]
        assert job["result"]["symbol"] == "AAPL"
        assert "buy_hold_return_pct" in metrics
        assert "alpha_vs_buy_hold_pct" in metrics
        assert "buy_hold_equity" in job["result"]["equity_curve"][0]
        assert rob["prob_positive_return_pct"] + rob["prob_loss_return_pct"] == 100.0
        assert "prediction_summary" in rob and "AAPL" in rob["prediction_summary"]
