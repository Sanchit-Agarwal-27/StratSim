"""Market data loading, validation, and synthetic OHLCV generation."""

from __future__ import annotations

import csv
import io
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np

from .models import Bar


def load_bars_from_csv(
    csv_path: str | Path,
    symbol: Optional[str] = None,
) -> list[Bar]:
    """Load OHLCV bars from a CSV file and return them sorted chronologically."""
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    text = path.read_text(encoding="utf-8-sig")
    default_sym = symbol or path.stem.upper()
    return parse_bars_from_csv_text(text, symbol=symbol, default_symbol=default_sym)


def parse_bars_from_csv_text(
    csv_text: str,
    symbol: Optional[str] = None,
    default_symbol: str = "CUSTOM",
) -> list[Bar]:
    """Parse OHLCV bars from raw CSV text (supports Yahoo Finance, TradingView, Binance/CCXT exports)."""
    bars: list[Bar] = []
    reader = csv.DictReader(io.StringIO(csv_text))
    if reader.fieldnames is None:
        raise ValueError("Empty CSV content")

    col_map = {col.strip().lower(): col for col in reader.fieldnames if col}
    ts_col = (
        col_map.get("timestamp")
        or col_map.get("date")
        or col_map.get("datetime")
        or col_map.get("time")
        or col_map.get("open_time")
    )
    if ts_col is None:
        raise ValueError("CSV must contain a 'timestamp', 'date', 'datetime', or 'time' column")

    for req in ("open", "high", "low", "close"):
        if req not in col_map:
            raise ValueError(f"CSV missing required column '{req}'")

    sym_col = col_map.get("symbol") or col_map.get("ticker")
    vol_col = col_map.get("volume") or col_map.get("vol")
    fallback_sym = symbol or default_symbol

    for row in reader:
        row_sym = (row[sym_col].strip() if sym_col and row[sym_col] else fallback_sym)
        if symbol is not None and row_sym.upper() != symbol.upper():
            continue

        o_raw = (row[col_map["open"]] or "").strip()
        h_raw = (row[col_map["high"]] or "").strip()
        l_raw = (row[col_map["low"]] or "").strip()
        c_raw = (row[col_map["close"]] or "").strip()
        # Skip holiday/null rows common in financial CSV downloads
        if any(v.lower() in ("", "null", "na", "nan", "none") for v in (o_raw, h_raw, l_raw, c_raw)):
            continue

        ts_raw = (row[ts_col] or "").strip()
        if not ts_raw:
            continue

        open_p, high_p, low_p, close_p = float(o_raw), float(h_raw), float(l_raw), float(c_raw)
        if min(open_p, high_p, low_p, close_p) <= 0:
            continue

        # Guard minor rounding inconsistencies in third-party OHLC exports
        high_p = max(high_p, open_p, close_p)
        low_p = min(low_p, open_p, close_p)
        vol = 0.0
        if vol_col and row[vol_col] and row[vol_col].strip().lower() not in ("", "null", "na", "nan", "none"):
            vol = max(0.0, float(row[vol_col]))

        bars.append(
            Bar(
                timestamp=_parse_timestamp(ts_raw),
                symbol=row_sym.upper(),
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=vol,
            )
        )

    bars.sort(key=lambda b: b.timestamp)
    return bars


def save_bars_to_csv(bars: list[Bar], csv_path: str | Path) -> Path:
    """Save OHLCV bars to a CSV file."""
    path = Path(csv_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "symbol", "open", "high", "low", "close", "volume"])
        for b in bars:
            writer.writerow([
                b.timestamp.isoformat(),
                b.symbol,
                f"{b.open:.4f}",
                f"{b.high:.4f}",
                f"{b.low:.4f}",
                f"{b.close:.4f}",
                f"{b.volume:.2f}",
            ])
    return path


def generate_synthetic_bars(
    symbol: str = "DEMO",
    days: int = 365,
    start_price: float = 100.0,
    seed: int = 42,
    start_date: Optional[datetime] = None,
) -> list[Bar]:
    """Generate realistic multi-regime synthetic daily OHLCV bars for offline testing."""
    rng = np.random.default_rng(seed)
    base_dt = start_date or datetime(2024, 1, 1, 9, 30, tzinfo=timezone.utc)

    bars: list[Bar] = []
    prev_close = float(start_price)

    for i in range(days):
        # Mix gentle cyclical trend regimes with realistic daily volatility
        regime_drift = 0.0005 + 0.0012 * math.sin(2 * math.pi * i / 90.0)
        daily_ret = float(rng.normal(loc=regime_drift, scale=0.015))

        gap = float(rng.normal(loc=0.0, scale=0.003))
        open_p = max(1.0, prev_close * (1.0 + gap))
        close_p = max(1.0, prev_close * (1.0 + daily_ret))

        wick_up = abs(float(rng.normal(0.0, 0.006)))
        wick_dn = abs(float(rng.normal(0.0, 0.006)))
        high_p = max(open_p, close_p) * (1.0 + wick_up)
        low_p = max(0.5, min(open_p, close_p) * (1.0 - wick_dn))
        volume = float(rng.integers(100_000, 1_500_000))

        bars.append(
            Bar(
                timestamp=base_dt + timedelta(days=i),
                symbol=symbol.upper(),
                open=round(open_p, 4),
                high=round(high_p, 4),
                low=round(low_p, 4),
                close=round(close_p, 4),
                volume=volume,
            )
        )
        prev_close = close_p

    return bars


def _parse_timestamp(value: str) -> datetime:
    cleaned = value.strip()
    # Support UNIX epoch seconds or milliseconds
    if cleaned.isdigit():
        num = int(cleaned)
        if num > 10_000_000_000:
            return datetime.fromtimestamp(num / 1000.0, tz=timezone.utc)
        return datetime.fromtimestamp(num, tz=timezone.utc)

    cleaned = cleaned.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d-%m-%Y", "%m/%d/%Y"):
            try:
                dt = datetime.strptime(cleaned, fmt)
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"Unrecognized timestamp format: '{value}'")

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt
