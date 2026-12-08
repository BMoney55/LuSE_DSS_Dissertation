"""Repeatable seeding script for all non-Tier-1 (untrained / descriptive) LuSE stocks.

Hard invariants:
* Strictly preserves the 8 locked Tier 1 ML counters (CEC, ZANACO, SCBL, ZAMBEEF,
  CHIL, PUMA, ZSUG, ATEL) untouched as the ONLY ``ml_eligible = 1`` counters.
* Never modifies or retrains any model artifact under ``models/``.
* Step 1: Scans local ``data/*.csv`` EOD files (skipping audit/benchmark logs)
  and ingests any historical EOD rows for non-Tier-1 counters after normalizing
  historical ticker aliases.
* Step 2: Upserts metadata (including ISIN & currency) and the latest LuSE Daily
  Stock Data snapshot for all 15 non-Tier-1 snapshot counters (including USD-quoted
  ``REIZUSD``), plus keeps ``CCAF`` cleanly registered as Tier 2 descriptive-only.
* Fully idempotent: re-running against the same database upserts the exact same
  ``(ticker, trade_date)`` keys without duplicating rows or altering Tier 1 data.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src import db  # noqa: E402

SKIP_CSV_FILES: frozenset[str] = frozenset({
    "benchmark_results.csv",
    "suspect_jumps.csv",
    "unparsed_files.csv",
})

SNAPSHOT_SOURCE_FILE = "luse_daily_stock_data_snapshot"

# Historical & broker alias normalization map (normalized keys: uppercase, collapsed spaces)
TICKER_ALIAS_MAP: dict[str, str] = {
    # Tier 1 locked counters (normalized so they are cleanly recognized and skipped)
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

# Metadata for all 16 non-Tier-1 LuSE counters (15 Main/Alt-M snapshots + CCAF Quoted)
NON_ML_METADATA: tuple[dict[str, Any], ...] = (
    {
        "ticker": "AECI",
        "company_name": "AECI Mining Explosives Plc",
        "sector": "Industrials",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000284",
    },
    {
        "ticker": "BATA",
        "company_name": "Zambia Bata Shoe Company Plc",
        "sector": "Consumer Goods",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000102",
    },
    {
        "ticker": "BATZ",
        "company_name": "British American Tobacco Zambia Plc",
        "sector": "Consumer Goods",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000029",
    },
    {
        "ticker": "FARM",
        "company_name": "Real Estate Investments Zambia Plc (Preference Shares)",
        "sector": "Real Estate",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000318",
    },
    {
        "ticker": "MAFS",
        "company_name": "Madison Financial Services Company Plc",
        "sector": "Financial Services",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000391",
    },
    {
        "ticker": "NATB",
        "company_name": "National Breweries Plc",
        "sector": "Beverages",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000086",
    },
    {
        "ticker": "SHOP",
        "company_name": "Shoprite Holdings Limited",
        "sector": "Retail",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZAE000012084",
    },
    {
        "ticker": "ZABR",
        "company_name": "Zambian Breweries Plc",
        "sector": "Beverages",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000078",
    },
    {
        "ticker": "ZCCM-IH",
        "company_name": "ZCCM Investments Holdings Plc",
        "sector": "Mining & Investments",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000037",
    },
    {
        "ticker": "ZFCO",
        "company_name": "Zambia Forestry and Forest Industries Corporation Plc (ZAFFICO)",
        "sector": "Forestry & Agribusiness",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000524",
    },
    {
        "ticker": "ZMFA",
        "company_name": "Metal Fabricators of Zambia Plc (ZAMEFA)",
        "sector": "Manufacturing",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000243",
    },
    {
        "ticker": "ZMRE",
        "company_name": "Zambia Reinsurance Plc",
        "sector": "Insurance",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000326",
    },
    {
        "ticker": "REIZUSD",
        "company_name": "Real Estate Investments Zambia Plc",
        "sector": "Real Estate",
        "board_tier": "MAIN_BOARD",
        "currency": "USD",
        "isin": "ZM4000000013",
    },
    {
        "ticker": "DCZM",
        "company_name": "Dot Com Zambia Plc",
        "sector": "Technology",
        "board_tier": "ALTERNATIVE",
        "currency": "ZMW",
        "isin": "ZM0000000581",
    },
    {
        "ticker": "KLRE",
        "company_name": "Klapton Reinsurance Plc",
        "sector": "Insurance",
        "board_tier": "MAIN_BOARD",
        "currency": "ZMW",
        "isin": "ZM0000000599",
    },
    {
        "ticker": "CCAF",
        "company_name": "CEC Africa Investments Limited",
        "sector": "Energy & Investments",
        "board_tier": "QUOTED",
        "currency": "ZMW",
        "isin": None,
    },
)

ALLOWED_NON_ML_TICKERS: frozenset[str] = frozenset(item["ticker"] for item in NON_ML_METADATA)
LOCKED_SET: frozenset[str] = frozenset(db.LOCKED_TICKERS)

# Latest LuSE Daily Stock Data snapshot (15 non-Tier-1 counters; Tier 1 excluded)
LATEST_SNAPSHOT_ROWS: tuple[dict[str, Any], ...] = (
    {"ticker": "AECI", "isin": "ZM0000000284", "close": 115.00, "volume": 52, "currency": "ZMW"},
    {"ticker": "BATA", "isin": "ZM0000000102", "close": 15.00, "volume": 286, "currency": "ZMW"},
    {"ticker": "BATZ", "isin": "ZM0000000029", "close": 16.00, "volume": 560, "currency": "ZMW"},
    {"ticker": "FARM", "isin": "ZM0000000318", "close": 5.80, "volume": 0, "currency": "ZMW"},
    {"ticker": "MAFS", "isin": "ZM0000000391", "close": 1.81, "volume": 0, "currency": "ZMW"},
    {"ticker": "NATB", "isin": "ZM0000000086", "close": 2.58, "volume": 610, "currency": "ZMW"},
    {"ticker": "SHOP", "isin": "ZAE000012084", "close": 350.00, "volume": 0, "currency": "ZMW"},
    {"ticker": "ZABR", "isin": "ZM0000000078", "close": 8.00, "volume": 1084, "currency": "ZMW"},
    {"ticker": "ZCCM-IH", "isin": "ZM0000000037", "close": 150.00, "volume": 98, "currency": "ZMW"},
    {"ticker": "ZFCO", "isin": "ZM0000000524", "close": 5.46, "volume": 2092, "currency": "ZMW"},
    {"ticker": "ZMFA", "isin": "ZM0000000243", "close": 19.45, "volume": 366, "currency": "ZMW"},
    {"ticker": "ZMRE", "isin": "ZM0000000326", "close": 2.74, "volume": 63, "currency": "ZMW"},
    {"ticker": "REIZUSD", "isin": "ZM4000000013", "close": 0.11, "volume": 3801, "currency": "USD"},
    {"ticker": "DCZM", "isin": "ZM0000000581", "close": 27.46, "volume": 142, "currency": "ZMW"},
    {"ticker": "KLRE", "isin": "ZM0000000599", "close": 0.36, "volume": 114564, "currency": "ZMW"},
)


def normalize_ticker_alias(raw: Any) -> str | None:
    """Normalize raw CSV/bulletin ticker labels into canonical LuSE symbols."""
    if raw is None or pd.isna(raw):
        return None
    cleaned = re.sub(r"\s+", " ", str(raw).strip().upper())
    if not cleaned:
        return None
    return TICKER_ALIAS_MAP.get(cleaned, cleaned)


def _opt_float(val: Any) -> float | None:
    if val is None or pd.isna(val):
        return None
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _collect_csv_historical_rows(data_dir: Path) -> list[dict[str, Any]]:
    """Scan local ``data/*.csv`` EOD files and collect non-Tier-1 rows with alias normalization."""
    collected: dict[tuple[str, str], dict[str, Any]] = {}
    if not data_dir.is_dir():
        return []

    today_iso = date.today().isoformat()
    for csv_path in sorted(data_dir.glob("*.csv")):
        if csv_path.name.lower() in SKIP_CSV_FILES:
            continue
        try:
            df = pd.read_csv(csv_path, dtype=str, skipinitialspace=True)
        except Exception:
            continue
        if df.empty:
            continue

        col_map = {str(c).strip().lower(): c for c in df.columns}
        ticker_col = next((col_map[k] for k in ("ticker", "symbol", "security") if k in col_map), None)
        date_col = next((col_map[k] for k in ("trade_date", "date", "session_date") if k in col_map), None)
        close_col = next((col_map[k] for k in ("close_zmw", "close", "close_price", "price") if k in col_map), None)
        if not (ticker_col and date_col and close_col):
            continue

        vol_col = next((col_map[k] for k in ("volume", "shares", "vol") if k in col_map), None)
        turn_col = next((col_map[k] for k in ("turnover_zmw", "turnover", "value") if k in col_map), None)
        pe_col = col_map.get("pe_ratio")
        pb_col = col_map.get("pb_ratio")
        dy_col = col_map.get("div_yield")
        src_col = col_map.get("source_file")

        for row in df.itertuples(index=False):
            row_dict = row._asdict()
            norm_ticker = normalize_ticker_alias(row_dict.get(ticker_col))
            if not norm_ticker or norm_ticker in LOCKED_SET:
                continue
            if norm_ticker not in ALLOWED_NON_ML_TICKERS:
                continue

            parsed_dt = pd.to_datetime(row_dict.get(date_col), errors="coerce")
            if pd.isna(parsed_dt):
                continue
            iso_date = parsed_dt.strftime("%Y-%m-%d")
            if iso_date > today_iso:
                continue

            close_val = _opt_float(row_dict.get(close_col))
            if close_val is None or close_val <= 0.0:
                continue

            vol_raw = _opt_float(row_dict.get(vol_col)) if vol_col else 0.0
            vol_int = max(0, int(round(vol_raw))) if vol_raw is not None else 0

            turn_raw = _opt_float(row_dict.get(turn_col)) if turn_col else None
            turn_val = max(0.0, turn_raw) if turn_raw is not None else round(close_val * vol_int, 2)

            src_raw = row_dict.get(src_col) if src_col else None
            src_str = str(src_raw).strip() if (src_raw is not None and not pd.isna(src_raw) and str(src_raw).strip()) else csv_path.name

            collected[(norm_ticker, iso_date)] = {
                "ticker": norm_ticker,
                "trade_date": iso_date,
                "close_zmw": close_val,
                "volume": vol_int,
                "turnover_zmw": turn_val,
                "pe_ratio": _opt_float(row_dict.get(pe_col)) if pe_col else None,
                "pb_ratio": _opt_float(row_dict.get(pb_col)) if pb_col else None,
                "div_yield": _opt_float(row_dict.get(dy_col)) if dy_col else None,
                "source_file": src_str[:255],
            }

    return [collected[k] for k in sorted(collected)]


def _resolve_snapshot_date(conn: Any, explicit_date: str | None = None) -> str:
    if explicit_date:
        parsed = pd.to_datetime(explicit_date, format="%Y-%m-%d", errors="coerce")
        if pd.isna(parsed):
            raise ValueError(f"Invalid --snapshot-date {explicit_date!r}; expected YYYY-MM-DD.")
        return parsed.strftime("%Y-%m-%d")

    placeholders = db._placeholders(len(db.LOCKED_TICKERS))
    row = conn.execute(
        f"SELECT MAX(trade_date) FROM eod_prices WHERE ticker IN ({placeholders})",
        db.LOCKED_TICKERS,
    ).fetchone()
    if row and row[0]:
        return str(row[0])
    return date.today().isoformat()


def _upsert_eod_row(conn: Any, rec: dict[str, Any]) -> bool:
    """Upsert one EOD row; returns True if inserted, False if updated."""
    ticker = rec["ticker"]
    if ticker in LOCKED_SET:
        raise RuntimeError(f"Refusing to modify locked Tier 1 counter {ticker!r}.")
    exists = conn.execute(
        "SELECT 1 FROM eod_prices WHERE ticker = ? AND trade_date = ? LIMIT 1",
        (ticker, rec["trade_date"]),
    ).fetchone()
    if exists:
        conn.execute(
            "UPDATE eod_prices SET close_zmw = ?, volume = ?, turnover_zmw = ?, "
            "pe_ratio = COALESCE(?, pe_ratio), pb_ratio = COALESCE(?, pb_ratio), "
            "div_yield = COALESCE(?, div_yield), source_file = ? "
            "WHERE ticker = ? AND trade_date = ?",
            (
                rec["close_zmw"],
                rec["volume"],
                rec["turnover_zmw"],
                rec.get("pe_ratio"),
                rec.get("pb_ratio"),
                rec.get("div_yield"),
                rec["source_file"],
                ticker,
                rec["trade_date"],
            ),
        )
        return False
    conn.execute(
        "INSERT INTO eod_prices "
        "(ticker, trade_date, close_zmw, volume, turnover_zmw, pe_ratio, pb_ratio, div_yield, source_file) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            ticker,
            rec["trade_date"],
            rec["close_zmw"],
            rec["volume"],
            rec["turnover_zmw"],
            rec.get("pe_ratio"),
            rec.get("pb_ratio"),
            rec.get("div_yield"),
            rec["source_file"],
        ),
    )
    return True


def seed_non_ml_stocks(
    db_path: str | Path | None = None,
    data_dir: str | Path | None = None,
    snapshot_date: str | None = None,
) -> dict[str, Any]:
    """Populate Tier 2 / descriptive LuSE counters into SQLite without altering Tier 1."""
    resolved_db = db.resolve_db_path(db_path)
    resolved_data_dir = Path(data_dir).resolve() if data_dir is not None else (ROOT_DIR / "data").resolve()

    # Ensure schema (including optional isin column and Tier 1 metadata) exists atomically
    db.init_db(resolved_db)

    csv_rows = _collect_csv_historical_rows(resolved_data_dir)
    csv_inserted = csv_updated = 0
    snap_inserted = snap_updated = 0
    meta_upserted = 0

    with db._write_transaction(resolved_db) as conn:
        placeholders = db._placeholders(len(db.LOCKED_TICKERS))
        tier1_before = int(
            conn.execute(
                f"SELECT COUNT(*) FROM eod_prices WHERE ticker IN ({placeholders})",
                db.LOCKED_TICKERS,
            ).fetchone()[0]
        )

        # Upsert metadata for all non-Tier-1 counters (ml_eligible strictly 0)
        for meta in NON_ML_METADATA:
            ticker = meta["ticker"]
            if ticker in LOCKED_SET:
                continue
            conn.execute(
                "INSERT INTO ticker_metadata "
                "(ticker, company_name, sector, board_tier, currency, ml_eligible, is_active, isin) "
                "VALUES (?, ?, ?, ?, ?, 0, 1, ?) "
                "ON CONFLICT(ticker) DO UPDATE SET "
                "company_name = excluded.company_name, "
                "sector = excluded.sector, "
                "board_tier = excluded.board_tier, "
                "currency = excluded.currency, "
                "ml_eligible = 0, "
                "is_active = 1, "
                "isin = COALESCE(excluded.isin, ticker_metadata.isin)",
                (
                    ticker,
                    meta["company_name"],
                    meta["sector"],
                    meta["board_tier"],
                    meta["currency"],
                    meta["isin"],
                ),
            )
            meta_upserted += 1

        # 1. Ingest historical non-Tier-1 EOD rows discovered in local data/*.csv
        for rec in csv_rows:
            if _upsert_eod_row(conn, rec):
                csv_inserted += 1
            else:
                csv_updated += 1

        # 2. Upsert latest LuSE Daily Stock Data snapshot for the 15 non-Tier-1 counters
        eff_snapshot_date = _resolve_snapshot_date(conn, explicit_date=snapshot_date)
        for snap in LATEST_SNAPSHOT_ROWS:
            ticker = normalize_ticker_alias(snap["ticker"])
            if not ticker or ticker in LOCKED_SET:
                continue
            close_val = float(snap["close"])
            vol_int = int(snap["volume"])
            rec = {
                "ticker": ticker,
                "trade_date": eff_snapshot_date,
                "close_zmw": close_val,
                "volume": vol_int,
                "turnover_zmw": round(close_val * vol_int, 2),
                "pe_ratio": None,
                "pb_ratio": None,
                "div_yield": None,
                "source_file": SNAPSHOT_SOURCE_FILE,
            }
            if _upsert_eod_row(conn, rec):
                snap_inserted += 1
            else:
                snap_updated += 1

        # Verify Tier 1 remained strictly untouched
        tier1_after = int(
            conn.execute(
                f"SELECT COUNT(*) FROM eod_prices WHERE ticker IN ({placeholders})",
                db.LOCKED_TICKERS,
            ).fetchone()[0]
        )
        if tier1_after != tier1_before:
            raise RuntimeError(
                f"Integrity check failed: Tier 1 row count changed ({tier1_before} -> {tier1_after})."
            )
        ml_eligible_tickers = {
            row[0]
            for row in conn.execute("SELECT ticker FROM ticker_metadata WHERE ml_eligible = 1").fetchall()
        }
        if ml_eligible_tickers != LOCKED_SET:
            raise RuntimeError(
                f"Integrity check failed: ml_eligible=1 set mismatch: {sorted(ml_eligible_tickers)}"
            )

    return {
        "db_path": str(resolved_db),
        "snapshot_date": eff_snapshot_date,
        "tier1_rows_preserved": tier1_after,
        "metadata_upserted": meta_upserted,
        "csv_rows_inserted": csv_inserted,
        "csv_rows_updated": csv_updated,
        "snapshot_rows_inserted": snap_inserted,
        "snapshot_rows_updated": snap_updated,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed non-Tier-1 LuSE stocks (descriptive data only; no ML training)."
    )
    parser.add_argument("--db", type=Path, default=None, help="Path to SQLite database (default: data/luse_dss.db)")
    parser.add_argument("--data-dir", type=Path, default=None, help="Path to local CSV directory (default: data/)")
    parser.add_argument(
        "--snapshot-date",
        type=str,
        default=None,
        help="ISO YYYY-MM-DD date for latest snapshot upsert (default: latest Tier 1 trade_date).",
    )
    args = parser.parse_args()

    summary = seed_non_ml_stocks(
        db_path=args.db,
        data_dir=args.data_dir,
        snapshot_date=args.snapshot_date,
    )
    print("Seeding complete:")
    for key, val in summary.items():
        print(f"  {key}: {val}")

    with db._connect(summary["db_path"]) as conn:
        meta_df = pd.read_sql_query(
            "SELECT m.ticker, m.currency, m.ml_eligible, m.isin, "
            "COUNT(e.trade_date) AS eod_rows, MAX(e.trade_date) AS latest_date, "
            "(SELECT e2.close_zmw FROM eod_prices e2 WHERE e2.ticker = m.ticker ORDER BY e2.trade_date DESC LIMIT 1) AS latest_close, "
            "(SELECT e2.volume FROM eod_prices e2 WHERE e2.ticker = m.ticker ORDER BY e2.trade_date DESC LIMIT 1) AS latest_vol "
            "FROM ticker_metadata m "
            "LEFT JOIN eod_prices e ON e.ticker = m.ticker "
            "GROUP BY m.ticker "
            "ORDER BY m.ml_eligible DESC, m.ticker ASC",
            conn,
        )
    print("\nDatabase ticker summary (all 24 LuSE counters):")
    print(meta_df.to_string(index=False))


if __name__ == "__main__":
    main()
