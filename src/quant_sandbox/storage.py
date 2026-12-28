"""SQLite persistence layer for strategies, backtests, marketplace, and Phase 5 automation."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .schema import StrategySpec


class Storage:
    """Thread-safe SQLite repository for the entire Quant Sandbox platform."""

    def __init__(self, db_path: str | Path = "data/quant_sandbox.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS strategies (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT 'Custom',
                    difficulty TEXT NOT NULL DEFAULT 'Beginner',
                    spec_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS backtest_jobs (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    strategy_name TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    result_json TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS marketplace_listings (
                    listing_id TEXT PRIMARY KEY,
                    strategy_name TEXT NOT NULL,
                    creator TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    difficulty TEXT NOT NULL DEFAULT 'Beginner',
                    visibility TEXT NOT NULL DEFAULT 'public',
                    spec_json TEXT NOT NULL,
                    verified_dataset TEXT NOT NULL,
                    verified_metrics_json TEXT NOT NULL,
                    clones_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS broker_credentials (
                    cred_id TEXT PRIMARY KEY,
                    broker_name TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'paper',
                    encrypted_payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS automation_bots (
                    bot_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'paper',
                    status TEXT NOT NULL DEFAULT 'PAUSED',
                    strategy_name TEXT NOT NULL,
                    spec_json TEXT NOT NULL,
                    initial_capital REAL NOT NULL,
                    cash REAL NOT NULL,
                    position_qty REAL NOT NULL DEFAULT 0.0,
                    avg_entry_price REAL NOT NULL DEFAULT 0.0,
                    entry_commission REAL NOT NULL DEFAULT 0.0,
                    realized_pnl REAL NOT NULL DEFAULT 0.0,
                    daily_start_equity REAL NOT NULL,
                    orders_today INTEGER NOT NULL DEFAULT 0,
                    max_daily_loss_pct REAL NOT NULL DEFAULT 5.0,
                    max_position_pct REAL NOT NULL DEFAULT 95.0,
                    max_orders_per_day INTEGER NOT NULL DEFAULT 20,
                    last_price REAL NOT NULL DEFAULT 0.0,
                    bars_processed INTEGER NOT NULL DEFAULT 0,
                    last_signal TEXT NOT NULL DEFAULT 'IDLE',
                    halt_reason TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS automation_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_id TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---- Strategy CRUD ----

    def save_strategy(self, spec: StrategySpec) -> StrategySpec:
        now = datetime.now(timezone.utc).isoformat()
        sid = spec.id or f"strat_{uuid.uuid4().hex[:10]}"
        saved = spec.model_copy(update={"id": sid})
        payload = saved.model_dump_json()

        with self._lock:
            existing = self._conn.execute(
                "SELECT created_at FROM strategies WHERE id = ?", (sid,)
            ).fetchone()
            created_at = existing["created_at"] if existing else now

            self._conn.execute(
                """
                INSERT INTO strategies (id, name, description, author, difficulty, spec_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    author = excluded.author,
                    difficulty = excluded.difficulty,
                    spec_json = excluded.spec_json,
                    updated_at = excluded.updated_at
                """,
                (sid, saved.name, saved.description, saved.author, saved.difficulty, payload, created_at, now),
            )
            self._conn.commit()
        return saved

    def list_strategies(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, spec_json, created_at, updated_at FROM strategies ORDER BY updated_at DESC"
            ).fetchall()
        items = []
        for row in rows:
            spec = json.loads(row["spec_json"])
            spec["created_at"] = row["created_at"]
            spec["updated_at"] = row["updated_at"]
            items.append(spec)
        return items

    def get_strategy(self, strategy_id: str) -> Optional[StrategySpec]:
        with self._lock:
            row = self._conn.execute(
                "SELECT spec_json FROM strategies WHERE id = ?", (strategy_id,)
            ).fetchone()
        if row is None:
            return None
        return StrategySpec.model_validate_json(row["spec_json"])

    def delete_strategy(self, strategy_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM strategies WHERE id = ?", (strategy_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---- Backtest Jobs ----

    def create_job(
        self,
        strategy_name: str,
        symbol: str,
        config_dict: dict[str, Any],
    ) -> str:
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO backtest_jobs (job_id, status, strategy_name, symbol, config_json, created_at)
                VALUES (?, 'PENDING', ?, ?, ?, ?)
                """,
                (job_id, strategy_name, symbol, json.dumps(config_dict), now),
            )
            self._conn.commit()
        return job_id

    def update_job_status(
        self,
        job_id: str,
        status: str,
        result_dict: Optional[dict[str, Any]] = None,
        error_message: Optional[str] = None,
    ) -> None:
        completed_at = (
            datetime.now(timezone.utc).isoformat()
            if status in ("COMPLETED", "FAILED")
            else None
        )
        with self._lock:
            self._conn.execute(
                """
                UPDATE backtest_jobs
                SET status = ?, result_json = ?, error_message = ?, completed_at = COALESCE(?, completed_at)
                WHERE job_id = ?
                """,
                (
                    status,
                    json.dumps(result_dict) if result_dict is not None else None,
                    error_message,
                    completed_at,
                    job_id,
                ),
            )
            self._conn.commit()

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM backtest_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        if row is None:
            return None
        return {
            "job_id": row["job_id"],
            "status": row["status"],
            "strategy_name": row["strategy_name"],
            "symbol": row["symbol"],
            "config": json.loads(row["config_json"]),
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "completed_at": row["completed_at"],
        }

    def list_jobs(self, limit: int = 25) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT job_id, status, strategy_name, symbol, config_json, result_json, error_message, created_at, completed_at
                FROM backtest_jobs
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        out = []
        for row in rows:
            res = json.loads(row["result_json"]) if row["result_json"] else None
            out.append({
                "job_id": row["job_id"],
                "status": row["status"],
                "strategy_name": row["strategy_name"],
                "symbol": row["symbol"],
                "config": json.loads(row["config_json"]),
                "metrics": res["metrics"] if res else None,
                "robustness": res.get("robustness") if res else None,
                "error_message": row["error_message"],
                "created_at": row["created_at"],
                "completed_at": row["completed_at"],
            })
        return out

    # ---- Phase 4: Marketplace ----

    def save_listing(
        self,
        spec: StrategySpec,
        creator: str,
        visibility: str,
        verified_dataset: str,
        verified_metrics: dict[str, Any],
        listing_id: Optional[str] = None,
    ) -> dict[str, Any]:
        lid = listing_id or f"mkt_{uuid.uuid4().hex[:10]}"
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO marketplace_listings (
                    listing_id, strategy_name, creator, description, difficulty,
                    visibility, spec_json, verified_dataset, verified_metrics_json,
                    clones_count, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(listing_id) DO UPDATE SET
                    strategy_name = excluded.strategy_name,
                    description = excluded.description,
                    visibility = excluded.visibility,
                    spec_json = excluded.spec_json,
                    verified_metrics_json = excluded.verified_metrics_json
                """,
                (
                    lid,
                    spec.name,
                    creator,
                    spec.description,
                    spec.difficulty,
                    visibility,
                    spec.model_dump_json(),
                    verified_dataset,
                    json.dumps(verified_metrics),
                    now,
                ),
            )
            self._conn.commit()
        item = self.get_listing(lid, include_protected_spec=False)
        assert item is not None
        return item

    def list_marketplace(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM marketplace_listings ORDER BY clones_count DESC, created_at DESC"
            ).fetchall()
        return [self._row_to_listing(r, include_protected_spec=False) for r in rows]

    def get_listing(self, listing_id: str, include_protected_spec: bool = False) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM marketplace_listings WHERE listing_id = ?", (listing_id,)
            ).fetchone()
        if row is None:
            return None
        return self._row_to_listing(row, include_protected_spec=include_protected_spec)

    def get_listing_spec(self, listing_id: str) -> Optional[StrategySpec]:
        with self._lock:
            row = self._conn.execute(
                "SELECT spec_json FROM marketplace_listings WHERE listing_id = ?", (listing_id,)
            ).fetchone()
        if row is None:
            return None
        return StrategySpec.model_validate_json(row["spec_json"])

    def increment_listing_clones(self, listing_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE marketplace_listings SET clones_count = clones_count + 1 WHERE listing_id = ?",
                (listing_id,),
            )
            self._conn.commit()

    @staticmethod
    def _row_to_listing(row: sqlite3.Row, include_protected_spec: bool) -> dict[str, Any]:
        visibility = row["visibility"]
        spec_dict = json.loads(row["spec_json"])
        if visibility == "protected" and not include_protected_spec:
            spec_payload = None
        else:
            spec_payload = spec_dict
        return {
            "listing_id": row["listing_id"],
            "strategy_name": row["strategy_name"],
            "creator": row["creator"],
            "description": row["description"],
            "difficulty": row["difficulty"],
            "visibility": visibility,
            "verified_badge": True,
            "verified_dataset": row["verified_dataset"],
            "verified_metrics": json.loads(row["verified_metrics_json"]),
            "clones_count": row["clones_count"],
            "created_at": row["created_at"],
            "spec": spec_payload,
        }

    # ---- Phase 5: Credentials & Automation Bots ----

    def save_credential(self, cred_id: str, broker_name: str, mode: str, encrypted_payload: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO broker_credentials (cred_id, broker_name, mode, encrypted_payload, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(cred_id) DO UPDATE SET
                    broker_name = excluded.broker_name,
                    mode = excluded.mode,
                    encrypted_payload = excluded.encrypted_payload
                """,
                (cred_id, broker_name, mode, encrypted_payload, now),
            )
            self._conn.commit()

    def list_credentials(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT cred_id, broker_name, mode, created_at FROM broker_credentials ORDER BY created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_credential_payload(self, cred_id: str) -> Optional[str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT encrypted_payload FROM broker_credentials WHERE cred_id = ?", (cred_id,)
            ).fetchone()
        return row["encrypted_payload"] if row else None

    def create_bot(
        self,
        name: str,
        symbol: str,
        mode: str,
        spec: StrategySpec,
        initial_capital: float,
        max_daily_loss_pct: float,
        max_position_pct: float,
        max_orders_per_day: int,
    ) -> dict[str, Any]:
        bot_id = f"bot_{uuid.uuid4().hex[:10]}"
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO automation_bots (
                    bot_id, name, symbol, mode, status, strategy_name, spec_json,
                    initial_capital, cash, daily_start_equity,
                    max_daily_loss_pct, max_position_pct, max_orders_per_day,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, 'RUNNING', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bot_id, name, symbol.upper(), mode, spec.name, spec.model_dump_json(),
                    initial_capital, initial_capital, initial_capital,
                    max_daily_loss_pct, max_position_pct, max_orders_per_day,
                    now, now,
                ),
            )
            self._conn.commit()
        bot = self.get_bot(bot_id)
        assert bot is not None
        return bot

    def get_bot(self, bot_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM automation_bots WHERE bot_id = ?", (bot_id,)).fetchone()
        return self._row_to_bot(row) if row else None

    def list_bots(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM automation_bots ORDER BY created_at DESC").fetchall()
        return [self._row_to_bot(r) for r in rows]

    def update_bot_state(self, bot_id: str, **fields: Any) -> Optional[dict[str, Any]]:
        if not fields:
            return self.get_bot(bot_id)
        fields["updated_at"] = datetime.now(timezone.utc).isoformat()
        assignments = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [bot_id]
        with self._lock:
            self._conn.execute(f"UPDATE automation_bots SET {assignments} WHERE bot_id = ?", values)
            self._conn.commit()
        return self.get_bot(bot_id)

    def add_bot_log(self, bot_id: str, level: str, message: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO automation_logs (bot_id, level, message, created_at) VALUES (?, ?, ?, ?)",
                (bot_id, level, message, now),
            )
            self._conn.commit()

    def list_bot_logs(self, bot_id: Optional[str] = None, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            if bot_id:
                rows = self._conn.execute(
                    "SELECT * FROM automation_logs WHERE bot_id = ? ORDER BY id DESC LIMIT ?",
                    (bot_id, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM automation_logs ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _row_to_bot(row: sqlite3.Row) -> dict[str, Any]:
        pos_val = row["position_qty"] * (row["last_price"] or row["avg_entry_price"])
        equity = row["cash"] + pos_val
        pnl_pct = ((equity - row["initial_capital"]) / row["initial_capital"]) * 100.0 if row["initial_capital"] > 0 else 0.0
        return {
            "bot_id": row["bot_id"],
            "name": row["name"],
            "symbol": row["symbol"],
            "mode": row["mode"],
            "status": row["status"],
            "strategy_name": row["strategy_name"],
            "spec": json.loads(row["spec_json"]),
            "initial_capital": round(row["initial_capital"], 2),
            "cash": round(row["cash"], 2),
            "position_qty": round(row["position_qty"], 6),
            "avg_entry_price": round(row["avg_entry_price"], 4),
            "last_price": round(row["last_price"], 4),
            "equity": round(equity, 2),
            "total_return_pct": round(pnl_pct, 2),
            "realized_pnl": round(row["realized_pnl"], 2),
            "orders_today": row["orders_today"],
            "max_daily_loss_pct": row["max_daily_loss_pct"],
            "max_position_pct": row["max_position_pct"],
            "max_orders_per_day": row["max_orders_per_day"],
            "bars_processed": row["bars_processed"],
            "last_signal": row["last_signal"],
            "halt_reason": row["halt_reason"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
