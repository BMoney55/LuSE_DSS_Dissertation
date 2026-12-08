"""Automated LuSE Daily Stock Data EOD scraper & SQLite upserter.

Targets ``https://luse.co.zm/market-data/`` (override via ``--url`` or
``LUSE_MARKET_URL``, or ``--html-file`` for offline testing) and parses
``<table id="tablepress-3">`` strictly by positional cell index
(``column-1``..``column-11``, ignoring untitled ``column-12`` and header
markup quirks such as LuSE's malformed ``<span <strong="">`` tag in column 5).

Key safeguards:
* Normalizes broker/exchange aliases to canonical ``src/db.py`` keys
  (``CECZ -> CEC``, ``ZNCO -> ZANACO``, ``ZMBF -> ZAMBEEF``, ``AELZ -> AECI``,
  ``LAFARGE -> CHIL``, ``PRIMA -> ZMRE``, ``ZCCM -> ZCCM-IH``).
* Converts ``-`` in Trades, Volume Traded, and Value Traded to ``0`` / ``0.0``
  (never ``NULL``) so zero-trade liquidity metrics remain accurate.
* Tags ``REIZUSD`` and any ticker ending in ``USD`` with ``currency="USD"``.
* Deduplicates unchanged boards (weekends / Zambian public holidays) via a
  SHA-256 fingerprint stored in ``scrape_runs``.
* Quarantines anomalous single-day price jumps exceeding ±30% (configurable via
  ``--max-jump-pct`` / ``LUSE_MAX_JUMP_PCT``, overrideable via ``--allow-jumps``)
  into ``quarantined_prices`` without blocking valid tickers in the same scrape.
* Uses ``Africa/Lusaka`` (CAT, UTC+2) as the trading date.
* Enables SQLite WAL during writes and executes ``PRAGMA wal_checkpoint(TRUNCATE);``
  followed by ``PRAGMA journal_mode=DELETE;`` right before closing so
  ``data/luse_dss.db`` commits cleanly to Git with zero ``.db-wal`` / ``.db-shm``
  sidecar files.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import math
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
from bs4 import BeautifulSoup

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src import db  # noqa: E402

DEFAULT_MARKET_URL = "https://luse.co.zm/market-data/"
TABLE_ID = "tablepress-3"
SOURCE_FILE_TAG = "luse_market_data_scraper"
DEFAULT_MAX_JUMP_PCT = 0.30
QUARANTINED_PRICES_DDL = db.QUARANTINED_PRICES_DDL

# Positional 0-based indices for TablePress columns column-1..column-11
# (untitled column-12 and beyond are intentionally ignored; headers are never trusted)
COL_TICKER = 0       # column-1: Security / Ticker
COL_ISIN = 1         # column-2: ISIN
COL_PREV_CLOSE = 2   # column-3: Previous Close / Bid Vol
COL_OPEN = 3         # column-4: Open / Bid
COL_CLOSE = 4        # column-5: Market / Closing Price (header has malformed <span <strong="">)
COL_CHANGE = 5       # column-6: Price Change / Offer
COL_BID = 6          # column-7: Bid / Offer Vol
COL_OFFER = 7        # column-8: Offer / VWAP
COL_TRADES = 8       # column-9: Trades
COL_VOLUME = 9       # column-10: Volume Traded
COL_VALUE = 10       # column-11: Value Traded (Turnover)
REQUIRED_CELL_COUNT = 11

TICKER_ALIAS_MAP: dict[str, str] = {
    # Tier 1 locked ML counters
    "CEC": "CEC",
    "CECZ": "CEC",
    "ZANACO": "ZANACO",
    "ZNCO": "ZANACO",
    "SCBL": "SCBL",
    "STANCHART": "SCBL",
    "SCZ": "SCBL",
    "ZAMBEEF": "ZAMBEEF",
    "ZMBF": "ZAMBEEF",
    "CHIL": "CHIL",
    "LAFARGE": "CHIL",
    "LAFZ": "CHIL",
    "CHILANGA": "CHIL",
    "PUMA": "PUMA",
    "ATEL": "ATEL",
    "AIRTEL": "ATEL",
    "ZSUG": "ZSUG",
    "ZAMSUG": "ZSUG",
    "ZAMSUGAR": "ZSUG",
    # Non-Tier-1 (Tier 2 / descriptive-only) counters
    "AECI": "AECI",
    "AELZ": "AECI",
    "AEL": "AECI",
    "BATA": "BATA",
    "ZAMBATA": "BATA",
    "BATZ": "BATZ",
    "BAT": "BATZ",
    "FARM": "FARM",
    "FARMERS": "FARM",
    "MAFS": "MAFS",
    "MFIN": "MAFS",
    "MADISON": "MAFS",
    "NATB": "NATB",
    "NATBRW": "NATB",
    "NATBREW": "NATB",
    "SHOP": "SHOP",
    "SHOPRT": "SHOP",
    "SHOPRITE": "SHOP",
    "ZABR": "ZABR",
    "ZAMBRW": "ZABR",
    "ZAMBREW": "ZABR",
    "ZCCM-IH": "ZCCM-IH",
    "ZCCM": "ZCCM-IH",
    "ZCCMIH": "ZCCM-IH",
    "ZFCO": "ZFCO",
    "ZAFFICO": "ZFCO",
    "ZMFA": "ZMFA",
    "ZAMEFA": "ZMFA",
    "ZMRE": "ZMRE",
    "PRIMA": "ZMRE",
    "PRIMA RE": "ZMRE",
    "PRIMARE": "ZMRE",
    "ZAMRE": "ZMRE",
    "ZAMBIA RE": "ZMRE",
    "REIZUSD": "REIZUSD",
    "REIZ": "REIZUSD",
    "DCZM": "DCZM",
    "DOTCOM": "DCZM",
    "KLRE": "KLRE",
    "KLAPTON": "KLRE",
    "CCAF": "CCAF",
    "CECA": "CCAF",
}

DEFAULT_TIER2_METADATA: dict[str, tuple[str, str, str]] = {
    "AECI": ("AECI Mining Explosives Plc", "Industrials", "MAIN_BOARD"),
    "BATA": ("Zambia Bata Shoe Company Plc", "Consumer Goods", "MAIN_BOARD"),
    "BATZ": ("British American Tobacco Zambia Plc", "Consumer Goods", "MAIN_BOARD"),
    "FARM": ("Real Estate Investments Zambia Plc (Preference Shares)", "Real Estate", "MAIN_BOARD"),
    "MAFS": ("Madison Financial Services Company Plc", "Financial Services", "MAIN_BOARD"),
    "NATB": ("National Breweries Plc", "Beverages", "MAIN_BOARD"),
    "SHOP": ("Shoprite Holdings Limited", "Retail", "MAIN_BOARD"),
    "ZABR": ("Zambian Breweries Plc", "Beverages", "MAIN_BOARD"),
    "ZCCM-IH": ("ZCCM Investments Holdings Plc", "Mining & Investments", "MAIN_BOARD"),
    "ZFCO": ("Zambia Forestry and Forest Industries Corporation Plc (ZAFFICO)", "Forestry & Agribusiness", "MAIN_BOARD"),
    "ZMFA": ("Metal Fabricators of Zambia Plc (ZAMEFA)", "Manufacturing", "MAIN_BOARD"),
    "ZMRE": ("Zambia Reinsurance Plc", "Insurance", "MAIN_BOARD"),
    "REIZUSD": ("Real Estate Investments Zambia Plc", "Real Estate", "MAIN_BOARD"),
    "DCZM": ("Dot Com Zambia Plc", "Technology", "ALTERNATIVE"),
    "KLRE": ("Klapton Reinsurance Plc", "Insurance", "MAIN_BOARD"),
    "CCAF": ("CEC Africa Investments Limited", "Energy & Investments", "QUOTED"),
}

LOCKED_SET: frozenset[str] = frozenset(db.LOCKED_TICKERS)
_DASH_TOKENS: frozenset[str] = frozenset({"", "-", "—", "–", "N/A", "NA", "NIL"})
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{10}$")

logger = logging.getLogger("luse_eod_scraper")


def get_lusaka_trade_date() -> str:
    """Return today's ISO YYYY-MM-DD date in Africa/Lusaka (CAT, UTC+2)."""
    try:
        tz: Any = ZoneInfo("Africa/Lusaka")
    except ZoneInfoNotFoundError:
        tz = timezone(timedelta(hours=2))
    return datetime.now(tz).strftime("%Y-%m-%d")


def normalize_ticker(raw: str) -> str:
    """Normalize a raw LuSE ticker label to canonical ``src/db.py`` form."""
    cleaned = re.sub(r"\s+", " ", str(raw or "").strip().upper())
    return TICKER_ALIAS_MAP.get(cleaned, cleaned)


def infer_currency(ticker: str) -> str:
    """Tag ``REIZUSD`` and any ticker ending in ``USD`` as USD; otherwise ZMW."""
    norm = str(ticker or "").strip().upper()
    return "USD" if (norm == "REIZUSD" or norm.endswith("USD")) else "ZMW"


def _clean_numeric_text(raw: str) -> str:
    text = str(raw or "").strip()
    text = re.sub(r"^(?:ZMW|USD|K|\$)\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*(?:ZMW|USD)$", "", text, flags=re.IGNORECASE)
    return text.replace(",", "").replace(" ", "").strip()


def _parse_positive_float(raw: str) -> float | None:
    cleaned = _clean_numeric_text(raw)
    if cleaned.upper() in _DASH_TOKENS:
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(val) or val <= 0.0:
        return None
    return val


def _parse_nonneg_int_dash_zero(raw: str) -> int:
    cleaned = _clean_numeric_text(raw)
    if cleaned.upper() in _DASH_TOKENS:
        return 0
    try:
        val = float(cleaned)
    except ValueError:
        return 0
    if not math.isfinite(val) or val < 0.0:
        return 0
    return int(round(val))


def _parse_nonneg_float_dash_zero(raw: str) -> float:
    cleaned = _clean_numeric_text(raw)
    if cleaned.upper() in _DASH_TOKENS:
        return 0.0
    try:
        val = float(cleaned)
    except ValueError:
        return 0.0
    if not math.isfinite(val) or val < 0.0:
        return 0.0
    return float(val)


def fetch_market_html(url: str, timeout: int = 30) -> str:
    """Fetch HTML from the LuSE market-data page."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    if resp.status_code == 403 and "cloudflare" in resp.headers.get("Server", "").lower():
        raise RuntimeError(
            f"HTTP 403 from Cloudflare anti-bot protection at {url}. "
            "Use an unblocked HTML source via --url / LUSE_MARKET_URL or --html-file."
        )
    resp.raise_for_status()
    return resp.text


def _extract_row_cells(tr: Any) -> list[str]:
    """Extract cell strings strictly by column-1..column-11 position (ignoring column-12+)."""
    tds = tr.find_all("td", recursive=False)
    if not tds:
        tds = tr.find_all("td")
    if not tds:
        return []

    by_class: dict[int, str] = {}
    for td in tds:
        classes = td.get("class") or []
        for cls in classes:
            m = re.fullmatch(r"column-(\d+)", str(cls).strip())
            if m:
                col_num = int(m.group(1))
                if 1 <= col_num <= REQUIRED_CELL_COUNT:
                    by_class[col_num - 1] = td.get_text(" ", strip=True)
                break

    if len(by_class) >= REQUIRED_CELL_COUNT:
        return [by_class[i] for i in range(REQUIRED_CELL_COUNT)]

    # Strict positional slice [0:11]; untitled column-12+ is always discarded
    return [td.get_text(" ", strip=True) for td in tds[:REQUIRED_CELL_COUNT]]


def parse_luse_table_html(html: str) -> list[dict[str, Any]]:
    """Parse ``<table id="tablepress-3">`` strictly by cell index ``column-1``..``column-11``."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", id=TABLE_ID)
    if table is None:
        raise ValueError(f"Could not locate <table id={TABLE_ID!r}> in HTML document.")

    tbody = table.find("tbody")
    rows = tbody.find_all("tr") if tbody is not None else table.find_all("tr")

    parsed: dict[str, dict[str, Any]] = {}
    for tr in rows:
        # Skip header-only rows if tbody was absent
        if tr.find("th") is not None and tr.find("td") is None:
            continue

        cells = _extract_row_cells(tr)
        if not cells or all(not c.strip() for c in cells):
            continue
        if len(cells) < REQUIRED_CELL_COUNT:
            continue

        raw_ticker = cells[COL_TICKER].strip()
        if not raw_ticker or raw_ticker.upper() in _DASH_TOKENS:
            continue

        ticker = normalize_ticker(raw_ticker)
        try:
            ticker = db.validate_descriptive_ticker(ticker)
        except ValueError:
            logger.warning("Skipping unrecognized ticker cell value: %r", raw_ticker)
            continue

        close_price = _parse_positive_float(cells[COL_CLOSE])
        if close_price is None:
            # Fallback to previous close only if market/close cell is blank/dash
            close_price = _parse_positive_float(cells[COL_PREV_CLOSE])
        if close_price is None:
            logger.warning("Skipping ticker %s due to missing/invalid close price: %r", ticker, cells[COL_CLOSE])
            continue

        raw_isin = cells[COL_ISIN].strip().upper()
        isin = raw_isin if _ISIN_RE.fullmatch(raw_isin) else None

        trades = _parse_nonneg_int_dash_zero(cells[COL_TRADES])
        volume = _parse_nonneg_int_dash_zero(cells[COL_VOLUME])
        turnover = _parse_nonneg_float_dash_zero(cells[COL_VALUE])
        if turnover == 0.0 and volume > 0:
            turnover = round(close_price * volume, 2)

        currency = infer_currency(ticker)
        tier = 1 if ticker in LOCKED_SET else 2

        parsed[ticker] = {
            "ticker": ticker,
            "raw_ticker": raw_ticker,
            "isin": isin,
            "close_zmw": close_price,
            "trades": trades,
            "volume": volume,
            "turnover_zmw": turnover,
            "currency": currency,
            "tier": tier,
        }

    return [parsed[t] for t in sorted(parsed)]


def compute_board_fingerprint(records: list[dict[str, Any]]) -> str:
    """Compute a deterministic SHA-256 fingerprint of sorted ``(ticker, close_zmw, volume)``."""
    canonical_lines = [
        f"{rec['ticker']}|{float(rec['close_zmw']):.6f}|{int(rec['volume'])}"
        for rec in sorted(records, key=lambda r: r["ticker"])
    ]
    payload = "\n".join(canonical_lines).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _flush_wal_to_delete_mode(conn: sqlite3.Connection) -> None:
    """Flush WAL frames cleanly into the main DB file and switch to DELETE journal mode."""
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    conn.execute("PRAGMA journal_mode=DELETE;")


def resolve_max_jump_pct(max_jump_pct: float | None = None) -> float:
    """Resolve max single-day relative price jump threshold (arg/CLI > LUSE_MAX_JUMP_PCT > 0.30)."""
    if max_jump_pct is not None:
        val = float(max_jump_pct)
    else:
        raw_env = os.environ.get("LUSE_MAX_JUMP_PCT")
        if raw_env is not None and raw_env.strip() != "":
            try:
                val = float(raw_env.strip())
            except ValueError as exc:
                raise ValueError(
                    f"LUSE_MAX_JUMP_PCT must be a positive finite float; got {raw_env!r}."
                ) from exc
        else:
            val = DEFAULT_MAX_JUMP_PCT
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"max_jump_pct must be a positive finite float; got {val!r}.")
    return val


def _format_jump_reason(max_jump_pct: float) -> str:
    """Build a deterministic quarantine reason tag for the configured jump limit."""
    pct = max_jump_pct * 100.0
    if abs(pct - round(pct)) < 1e-9:
        pct_label = str(int(round(pct)))
    else:
        pct_label = f"{pct:g}"
    return f"ANOMALOUS_SINGLE_DAY_JUMP_EXCEEDS_{pct_label}PCT"


def _check_and_quarantine_jump(
    conn: sqlite3.Connection,
    *,
    ticker: str,
    trade_date: str,
    scraped_close: float,
    max_jump_pct: float,
    allow_jumps: bool,
    detected_at_utc: str,
) -> bool:
    """Return True if ``scraped_close`` exceeds ``max_jump_pct`` vs prior close and is quarantined."""
    prev_row = conn.execute(
        "SELECT trade_date, close_zmw FROM eod_prices "
        "WHERE ticker = ? AND trade_date < ? "
        "ORDER BY trade_date DESC LIMIT 1",
        (ticker, trade_date),
    ).fetchone()
    if prev_row is None:
        return False

    prev_trade_date = str(prev_row[0])
    prev_close = float(prev_row[1])
    if not math.isfinite(prev_close) or prev_close <= 0.0:
        return False

    rel_change = (scraped_close - prev_close) / prev_close
    if abs(rel_change) <= max_jump_pct + 1e-12:
        return False

    pct_change = round(rel_change * 100.0, 4)
    if allow_jumps:
        logger.info(
            "Allowing price jump for %s on %s via --allow-jumps: %.4f -> %.4f (%+.2f%% vs %s)",
            ticker,
            trade_date,
            prev_close,
            scraped_close,
            pct_change,
            prev_trade_date,
        )
        return False

    reason = _format_jump_reason(max_jump_pct)
    conn.execute(
        "INSERT INTO quarantined_prices "
        "(trade_date, ticker, prev_trade_date, prev_close, scraped_close, pct_change, reason, detected_at_utc) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(ticker, trade_date, scraped_close) DO NOTHING",
        (
            trade_date,
            ticker,
            prev_trade_date,
            prev_close,
            scraped_close,
            pct_change,
            reason,
            detected_at_utc,
        ),
    )
    logger.warning(
        "Quarantined anomalous price for %s on %s: scraped %.4f vs prior close %.4f (%s) "
        "[%+.2f%%, exceeds +/-%.1f%% limit] (%s)",
        ticker,
        trade_date,
        scraped_close,
        prev_close,
        prev_trade_date,
        pct_change,
        max_jump_pct * 100.0,
        reason,
    )
    return True


def ingest_snapshot(
    records: list[dict[str, Any]],
    *,
    db_path: str | Path | None = None,
    trade_date: str | None = None,
    source_url: str = DEFAULT_MARKET_URL,
    dry_run: bool = False,
    max_jump_pct: float | None = None,
    allow_jumps: bool = False,
) -> dict[str, Any]:
    """Ingest parsed LuSE EOD records into SQLite with SHA-256 dedup & price-jump quarantine."""
    if not records:
        raise ValueError("No valid LuSE equity rows were parsed from the board.")

    eff_date = trade_date or get_lusaka_trade_date()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", eff_date):
        raise ValueError(f"trade_date must be YYYY-MM-DD; got {eff_date!r}.")

    eff_max_jump_pct = resolve_max_jump_pct(max_jump_pct)
    fingerprint = compute_board_fingerprint(records)
    tier1_records = [r for r in records if r["ticker"] in LOCKED_SET]
    tier2_records = [r for r in records if r["ticker"] not in LOCKED_SET]

    if dry_run:
        logger.info(
            "DRY RUN — parsed %d rows (Tier 1: %d, Tier 2: %d), trade_date=%s, fingerprint=%s",
            len(records),
            len(tier1_records),
            len(tier2_records),
            eff_date,
            fingerprint[:16],
        )
        return {
            "status": "DRY_RUN",
            "skipped": False,
            "trade_date": eff_date,
            "board_fingerprint": fingerprint,
            "row_count": len(records),
            "tier1_count": len(tier1_records),
            "tier2_count": len(tier2_records),
            "inserted_rows": 0,
            "updated_rows": 0,
            "quarantined_rows": 0,
            "quarantined_tickers": [],
        }

    resolved_db = db.resolve_db_path(db_path)

    # Check latest stored fingerprint read-only first so unchanged boards leave the
    # SQLite file bit-for-bit untouched (clean `git diff --quiet` on weekends/holidays).
    # Bypass unchanged-board short-circuit only when --allow-jumps is explicitly requested
    # so a previously quarantined corporate action on the same board can be ingested.
    if not allow_jumps:
        with db._connect(resolved_db, readonly=True) as ro_conn:
            has_runs = ro_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'scrape_runs' LIMIT 1"
            ).fetchone()
            if has_runs is not None:
                last_row = ro_conn.execute(
                    "SELECT board_fingerprint FROM scrape_runs ORDER BY run_id DESC LIMIT 1"
                ).fetchone()
                if last_row is not None and str(last_row[0]) == fingerprint:
                    logger.info("Board unchanged — skipping duplicate insert")
                    return {
                        "status": "SKIPPED_UNCHANGED",
                        "skipped": True,
                        "trade_date": eff_date,
                        "board_fingerprint": fingerprint,
                        "row_count": len(records),
                        "tier1_count": len(tier1_records),
                        "tier2_count": len(tier2_records),
                        "inserted_rows": 0,
                        "updated_rows": 0,
                        "quarantined_rows": 0,
                        "quarantined_tickers": [],
                    }

    db.init_db(resolved_db)

    uri = f"file:{resolved_db.as_posix()}?mode=rw"
    conn = sqlite3.connect(uri, uri=True, timeout=15.0, isolation_level=None)
    wrote_changes = False
    inserted = 0
    updated = 0
    quarantined = 0
    quarantined_tickers: list[str] = []
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(db.SCRAPE_RUNS_DDL)
        conn.execute(QUARANTINED_PRICES_DDL)

        if not allow_jumps:
            last_row = conn.execute(
                "SELECT board_fingerprint FROM scrape_runs ORDER BY run_id DESC LIMIT 1"
            ).fetchone()
            if last_row is not None and str(last_row[0]) == fingerprint:
                logger.info("Board unchanged — skipping duplicate insert")
                return {
                    "status": "SKIPPED_UNCHANGED",
                    "skipped": True,
                    "trade_date": eff_date,
                    "board_fingerprint": fingerprint,
                    "row_count": len(records),
                    "tier1_count": len(tier1_records),
                    "tier2_count": len(tier2_records),
                    "inserted_rows": 0,
                    "updated_rows": 0,
                    "quarantined_rows": 0,
                    "quarantined_tickers": [],
                }

        conn.execute("BEGIN IMMEDIATE")
        try:
            now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            # Upsert Tier 1 locked counters (preserving ml_eligible = 1)
            for rec in tier1_records:
                if _check_and_quarantine_jump(
                    conn,
                    ticker=rec["ticker"],
                    trade_date=eff_date,
                    scraped_close=float(rec["close_zmw"]),
                    max_jump_pct=eff_max_jump_pct,
                    allow_jumps=allow_jumps,
                    detected_at_utc=now_utc,
                ):
                    quarantined += 1
                    quarantined_tickers.append(rec["ticker"])
                    continue

                if rec.get("isin"):
                    conn.execute(
                        "UPDATE ticker_metadata SET isin = COALESCE(?, isin) WHERE ticker = ?",
                        (rec["isin"], rec["ticker"]),
                    )
                hit = conn.execute(
                    "SELECT 1 FROM eod_prices WHERE ticker = ? AND trade_date = ? LIMIT 1",
                    (rec["ticker"], eff_date),
                ).fetchone()
                if hit:
                    conn.execute(
                        "UPDATE eod_prices SET close_zmw = ?, volume = ?, turnover_zmw = ?, source_file = ? "
                        "WHERE ticker = ? AND trade_date = ?",
                        (
                            float(rec["close_zmw"]),
                            int(rec["volume"]),
                            float(rec["turnover_zmw"]),
                            SOURCE_FILE_TAG,
                            rec["ticker"],
                            eff_date,
                        ),
                    )
                    updated += 1
                else:
                    conn.execute(
                        "INSERT INTO eod_prices "
                        "(ticker, trade_date, close_zmw, volume, turnover_zmw, pe_ratio, pb_ratio, div_yield, source_file) "
                        "VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, ?)",
                        (
                            rec["ticker"],
                            eff_date,
                            float(rec["close_zmw"]),
                            int(rec["volume"]),
                            float(rec["turnover_zmw"]),
                            SOURCE_FILE_TAG,
                        ),
                    )
                    inserted += 1

            # Upsert Tier 2 / descriptive-only counters (ml_eligible strictly 0)
            for rec in tier2_records:
                ticker = rec["ticker"]
                if _check_and_quarantine_jump(
                    conn,
                    ticker=ticker,
                    trade_date=eff_date,
                    scraped_close=float(rec["close_zmw"]),
                    max_jump_pct=eff_max_jump_pct,
                    allow_jumps=allow_jumps,
                    detected_at_utc=now_utc,
                ):
                    quarantined += 1
                    quarantined_tickers.append(ticker)
                    continue

                default_name, default_sector, default_board = DEFAULT_TIER2_METADATA.get(
                    ticker, (ticker, "Unknown", "MAIN_BOARD")
                )
                conn.execute(
                    "INSERT INTO ticker_metadata "
                    "(ticker, company_name, sector, board_tier, currency, ml_eligible, is_active, isin) "
                    "VALUES (?, ?, ?, ?, ?, 0, 1, ?) "
                    "ON CONFLICT(ticker) DO UPDATE SET "
                    "currency = excluded.currency, "
                    "ml_eligible = 0, "
                    "is_active = 1, "
                    "isin = COALESCE(excluded.isin, ticker_metadata.isin)",
                    (
                        ticker,
                        default_name,
                        default_sector,
                        default_board,
                        rec["currency"],
                        rec.get("isin"),
                    ),
                )
                hit = conn.execute(
                    "SELECT 1 FROM eod_prices WHERE ticker = ? AND trade_date = ? LIMIT 1",
                    (ticker, eff_date),
                ).fetchone()
                if hit:
                    conn.execute(
                        "UPDATE eod_prices SET close_zmw = ?, volume = ?, turnover_zmw = ?, source_file = ? "
                        "WHERE ticker = ? AND trade_date = ?",
                        (
                            float(rec["close_zmw"]),
                            int(rec["volume"]),
                            float(rec["turnover_zmw"]),
                            SOURCE_FILE_TAG,
                            ticker,
                            eff_date,
                        ),
                    )
                    updated += 1
                else:
                    conn.execute(
                        "INSERT INTO eod_prices "
                        "(ticker, trade_date, close_zmw, volume, turnover_zmw, pe_ratio, pb_ratio, div_yield, source_file) "
                        "VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, ?)",
                        (
                            ticker,
                            eff_date,
                            float(rec["close_zmw"]),
                            int(rec["volume"]),
                            float(rec["turnover_zmw"]),
                            SOURCE_FILE_TAG,
                        ),
                    )
                    inserted += 1

            conn.execute(
                "INSERT INTO scrape_runs "
                "(trade_date, board_fingerprint, row_count, tier1_count, tier2_count, source_url, scraped_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    eff_date,
                    fingerprint,
                    len(records),
                    len(tier1_records),
                    len(tier2_records),
                    source_url,
                    now_utc,
                ),
            )
            conn.execute("COMMIT")
            wrote_changes = True
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        # Flush WAL cleanly back into the main .db file so Git commits never leave .db-wal/.db-shm sidecars
        try:
            _flush_wal_to_delete_mode(conn)
        finally:
            conn.close()

    if wrote_changes:
        logger.info(
            "Ingested LuSE EOD snapshot for %s: %d rows (%d inserted, %d updated, %d quarantined; Tier 1=%d, Tier 2=%d)",
            eff_date,
            len(records),
            inserted,
            updated,
            quarantined,
            len(tier1_records),
            len(tier2_records),
        )
    return {
        "status": "INGESTED",
        "skipped": False,
        "trade_date": eff_date,
        "board_fingerprint": fingerprint,
        "row_count": len(records),
        "tier1_count": len(tier1_records),
        "tier2_count": len(tier2_records),
        "inserted_rows": inserted,
        "updated_rows": updated,
        "quarantined_rows": quarantined,
        "quarantined_tickers": quarantined_tickers,
    }


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Scrape LuSE Daily Stock Data (<table id='tablepress-3'>) and upsert into SQLite."
    )
    parser.add_argument(
        "--url",
        type=str,
        default=None,
        help="Override market data URL (defaults to LUSE_MARKET_URL env var or https://luse.co.zm/market-data/).",
    )
    parser.add_argument(
        "--html-file",
        type=Path,
        default=None,
        help="Local HTML file for offline parsing/testing instead of HTTP fetch.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to SQLite database (default: LUSE_DSS_DB env var or data/luse_dss.db).",
    )
    parser.add_argument(
        "--trade-date",
        type=str,
        default=None,
        help="Optional ISO YYYY-MM-DD trade date override (default: today in Africa/Lusaka CAT).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and parse the board without modifying SQLite.",
    )
    parser.add_argument(
        "--max-jump-pct",
        type=float,
        default=None,
        help=(
            "Max allowed single-day relative price move as a fraction before quarantining "
            "(default: LUSE_MAX_JUMP_PCT env var or 0.30 for +/-30%%)."
        ),
    )
    parser.add_argument(
        "--allow-jumps",
        action="store_true",
        help="Allow price moves exceeding --max-jump-pct (use for verified stock splits or corporate actions).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="HTTP request timeout in seconds (default: 30).",
    )
    args = parser.parse_args(argv)

    source_url = args.url or os.environ.get("LUSE_MARKET_URL") or DEFAULT_MARKET_URL
    if args.html_file is not None:
        html = Path(args.html_file).read_text(encoding="utf-8")
        source_label = str(Path(args.html_file).resolve())
    else:
        html = fetch_market_html(source_url, timeout=args.timeout)
        source_label = source_url

    records = parse_luse_table_html(html)
    result = ingest_snapshot(
        records,
        db_path=args.db,
        trade_date=args.trade_date,
        source_url=source_label,
        dry_run=bool(args.dry_run),
        max_jump_pct=args.max_jump_pct,
        allow_jumps=bool(args.allow_jumps),
    )
    logger.info("Scraper finished with status=%s", result["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
