"""5,000+ Company Directory and Real Historical OHLCV Market Data Preloader."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import requests

from .data import load_bars_from_csv, save_bars_to_csv
from .models import Bar


class CompanyDirectory:
    """Searchable directory of 10,000+ public companies loaded from SEC EDGAR JSON."""

    def __init__(self, companies_path: str | Path = "data/companies.json") -> None:
        self.companies_path = Path(companies_path)
        self._companies: list[dict[str, str]] = []
        self._by_symbol: dict[str, dict[str, str]] = {}
        self.reload()

    def reload(self) -> None:
        if not self.companies_path.exists():
            self._companies = []
            self._by_symbol = {}
            return
        raw = json.loads(self.companies_path.read_text(encoding="utf-8"))
        self._companies = [
            {"symbol": str(item["symbol"]).upper(), "name": str(item["name"])}
            for item in raw
            if item.get("symbol") and item.get("name")
        ]
        self._by_symbol = {c["symbol"]: c for c in self._companies}

    @property
    def total_count(self) -> int:
        return len(self._companies)

    def get(self, symbol: str) -> Optional[dict[str, str]]:
        return self._by_symbol.get(symbol.upper())

    def search(self, query: str = "", limit: int = 100) -> list[dict[str, str]]:
        q = query.strip().upper()
        if not q:
            return self._companies[:limit]

        exact: list[dict[str, str]] = []
        prefix: list[dict[str, str]] = []
        name_match: list[dict[str, str]] = []

        for c in self._companies:
            sym = c["symbol"]
            nm = c["name"].upper()
            if sym == q:
                exact.append(c)
            elif sym.startswith(q):
                prefix.append(c)
            elif q in sym or q in nm:
                name_match.append(c)
            if len(exact) + len(prefix) + len(name_match) >= limit * 3:
                break

        return (exact + prefix + name_match)[:limit]


def parse_yahoo_chart_payload(payload: dict[str, Any], symbol: str) -> list[Bar]:
    """Parse Yahoo Finance v8 chart JSON into split-adjusted chronological Bar objects."""
    chart = payload.get("chart", {})
    if chart.get("error"):
        desc = chart["error"].get("description") or str(chart["error"])
        raise ValueError(f"Market data error for {symbol}: {desc}")

    results = chart.get("result") or []
    if not results:
        raise ValueError(f"No historical market data returned for '{symbol}'")

    res = results[0]
    timestamps = res.get("timestamp") or []
    indicators = res.get("indicators") or {}
    quotes = (indicators.get("quote") or [{}])[0]
    adj_list = (indicators.get("adjclose") or [{}])[0].get("adjclose")

    opens = quotes.get("open") or []
    highs = quotes.get("high") or []
    lows = quotes.get("low") or []
    closes = quotes.get("close") or []
    volumes = quotes.get("volume") or []

    bars: list[Bar] = []
    sym_upper = symbol.upper()

    for idx, ts in enumerate(timestamps):
        if idx >= len(opens) or idx >= len(highs) or idx >= len(lows) or idx >= len(closes):
            continue
        o, h, l, c = opens[idx], highs[idx], lows[idx], closes[idx]
        if o is None or h is None or l is None or c is None:
            continue
        o, h, l, c = float(o), float(h), float(l), float(c)
        if min(o, h, l, c) <= 0:
            continue

        # Apply split/dividend adjustment factor when adjclose is available
        if adj_list and idx < len(adj_list) and adj_list[idx] is not None and c > 0:
            adj_c = float(adj_list[idx])
            if adj_c > 0:
                factor = adj_c / c
                o *= factor
                h *= factor
                l *= factor
                c = adj_c

        h = max(h, o, c)
        l = min(l, o, c)
        vol = float(volumes[idx]) if idx < len(volumes) and volumes[idx] is not None else 0.0

        bars.append(
            Bar(
                timestamp=datetime.fromtimestamp(int(ts), tz=timezone.utc),
                symbol=sym_upper,
                open=round(o, 4),
                high=round(h, 4),
                low=round(l, 4),
                close=round(c, 4),
                volume=max(0.0, vol),
            )
        )

    bars.sort(key=lambda b: b.timestamp)
    return bars


def fetch_yahoo_chart_json(symbol: str, range_str: str = "2y", interval: str = "1d") -> dict[str, Any]:
    """Fetch real historical OHLCV JSON from Yahoo Finance chart API."""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    params = {"range": range_str, "interval": interval}
    last_err: Optional[Exception] = None

    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{symbol}"
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=12)
            if resp.status_code == 404:
                raise ValueError(f"Symbol '{symbol}' not found on Yahoo Finance")
            resp.raise_for_status()
            return resp.json()
        except ValueError:
            raise
        except Exception as exc:
            last_err = exc

    raise ConnectionError(f"Unable to download real market data for '{symbol}': {last_err}")


def preload_company_bars(
    symbol: str,
    data_dir: str | Path = "data",
    range_str: str = "2y",
    cache_ttl_seconds: int = 21_600,
    force_refresh: bool = False,
    fetcher: Optional[Callable[[str, str, str], dict[str, Any]]] = None,
) -> tuple[list[Bar], dict[str, Any]]:
    """Preload real historical bars for a company, caching locally under data/cache/."""
    sym = symbol.strip().upper()
    safe_sym = "".join(ch for ch in sym if ch.isalnum() or ch in ("-", ".", "_"))
    cache_path = Path(data_dir) / "cache" / f"{safe_sym}_{range_str}.csv"

    if not force_refresh and cache_path.exists():
        age = time.time() - cache_path.stat().st_mtime
        if age <= cache_ttl_seconds:
            bars = load_bars_from_csv(cache_path, symbol=sym)
            if len(bars) >= 30:
                return bars, {
                    "symbol": sym,
                    "range": range_str,
                    "bars_count": len(bars),
                    "start": bars[0].timestamp.date().isoformat(),
                    "end": bars[-1].timestamp.date().isoformat(),
                    "latest_price": bars[-1].close,
                    "source": "cache",
                    "cache_file": str(cache_path),
                }

    fetch_fn = fetcher or fetch_yahoo_chart_json
    payload = fetch_fn(sym, range_str, "1d")
    bars = parse_yahoo_chart_payload(payload, sym)
    if len(bars) < 30:
        raise ValueError(f"Insufficient historical bars ({len(bars)}) returned for '{sym}'")

    save_bars_to_csv(bars, cache_path)
    return bars, {
        "symbol": sym,
        "range": range_str,
        "bars_count": len(bars),
        "start": bars[0].timestamp.date().isoformat(),
        "end": bars[-1].timestamp.date().isoformat(),
        "latest_price": bars[-1].close,
        "source": "yahoo_finance",
        "cache_file": str(cache_path),
    }
