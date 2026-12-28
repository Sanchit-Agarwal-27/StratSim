import time
from fastapi.testclient import TestClient

from quant_sandbox.api import create_app
from quant_sandbox.cli import main as cli_main
from quant_sandbox.data import generate_synthetic_bars, save_bars_to_csv
from quant_sandbox.templates import STARTER_TEMPLATES


def test_api_end_to_end_all_phases(tmp_path):
    db_path = tmp_path / "test.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    save_bars_to_csv(generate_synthetic_bars(symbol="AAPL", days=160, seed=11), data_dir / "aapl.csv")

    app = create_app(db_path=db_path, data_dir=data_dir, vault_key_path=tmp_path / ".vault.key")
    with TestClient(app) as client:
        # Web UI & Health
        assert client.get("/").status_code == 200
        assert client.get("/static/app.js").status_code == 200
        assert client.get("/api/health").json()["status"] == "ok"

        # Upload a real-format CSV via Phase 2/Real-Data endpoint
        lines = ["Date,Open,High,Low,Close,Volume"]
        for i in range(40):
            p = 100 + i * 0.5
            lines.append(f"2024-01-{i+1:02d}" if i < 31 else f"2024-02-{i-30:02d}" + f",{p},{p+1},{p-1},{p+0.2},10000")
            # Wait: construct date cleanly
        csv_rows = ["Date,Open,High,Low,Close,Volume"]
        from datetime import date, timedelta
        d0 = date(2024, 1, 1)
        for i in range(45):
            p = 100.0 + i * 0.4
            csv_rows.append(f"{(d0 + timedelta(days=i)).isoformat()},{p},{p+1},{p-1},{p+0.3},20000")

        up_resp = client.post("/api/datasets/upload", json={
            "filename": "real_msft.csv",
            "csv_text": "\n".join(csv_rows),
            "symbol": "MSFT",
        })
        assert up_resp.status_code == 201
        assert up_resp.json()["bars_count"] == 45

        datasets = client.get("/api/datasets").json()
        assert any(d["id"] == "real_msft.csv" for d in datasets)

        # Save a custom strategy & run async backtest WITH Phase 3 robustness
        templates = client.get("/api/templates").json()
        custom_spec = templates[0].copy()
        custom_spec["id"] = None
        custom_spec["name"] = "My Custom Golden Cross"
        saved = client.post("/api/strategies", json=custom_spec).json()
        sid = saved["id"]

        bt_resp = client.post("/api/backtests", json={
            "strategy_id": sid,
            "dataset": "aapl.csv",
            "initial_capital": 20000.0,
            "include_robustness": True,
            "mc_simulations": 250,
        })
        assert bt_resp.status_code == 202
        job_id = bt_resp.json()["job_id"]

        job_data = None
        for _ in range(80):
            job_data = client.get(f"/api/backtests/{job_id}").json()
            if job_data["status"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.05)

        assert job_data is not None and job_data["status"] == "COMPLETED"
        assert job_data["result"]["robustness"] is not None
        assert "health_score" in job_data["result"]["robustness"]
        assert len(job_data["result"]["robustness"]["fan_chart"]) >= 5

        # Phase 4: Marketplace & Glossary
        listings = client.get("/api/marketplace").json()
        assert len(listings) >= 3
        protected = next(x for x in listings if x["visibility"] == "protected")
        assert protected["spec"] is None
        clone_res = client.post(f"/api/marketplace/{protected['listing_id']}/clone").json()
        assert clone_res["cloned"] is True and clone_res["saved_strategy"] is None
        assert len(client.get("/api/learning/glossary").json()) >= 5

        # Phase 5: Automation Bot, Tick, Credentials & Kill Switch
        cred_res = client.post("/api/brokers/credentials", json={
            "broker_name": "alpaca",
            "mode": "paper",
            "api_key": "PKTEST123",
            "api_secret": "SECTEST456",
        })
        assert cred_res.status_code == 201
        assert len(client.get("/api/brokers/credentials").json()) == 1

        bot = client.post("/api/automation/bots", json={
            "name": "API Bot",
            "symbol": "AAPL",
            "mode": "paper",
            "initial_capital": 10000.0,
        }).json()
        ticked = client.post(f"/api/automation/bots/{bot['bot_id']}/tick", json={"steps": 10}).json()
        assert ticked["bars_processed"] == 10

        ks = client.post("/api/automation/kill-switch").json()
        assert ks["kill_switch_active"] is True
        assert client.post("/api/automation/reset-kill-switch").json()["kill_switch_active"] is False

        # Cleanup
        assert client.delete(f"/api/strategies/{sid}").status_code == 200


def test_cli_runs_with_robustness_flag(tmp_path, capsys):
    strat_file = tmp_path / "tpl.json"
    strat_file.write_text(STARTER_TEMPLATES[0].model_dump_json(), encoding="utf-8")

    rc = cli_main([
        "--strategy", "json",
        "--strategy-file", str(strat_file),
        "--days", "160",
        "--capital", "5000",
        "--robustness",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Health Scorecard" in out
    assert "Profit Prob (MC)" in out
