"""SQLite data-access layer for the LuSE DSS prototype (PROTOTYPE_SPEC.md Section 2).

Safety rules enforced in this module:

* Every value that reaches SQL is bound through ``?`` placeholders. The only
  string building is (a) placeholder lists generated from a constant length and
  (b) hard-coded table/column names that never originate from user input.
* Connections are opened per call (never cached) using ``mode=rw`` so a wrong or
  missing database path fails loudly instead of silently creating an empty file.
* ``init_db()`` is atomic (single ``BEGIN IMMEDIATE`` transaction) and never
  drops, truncates, or modifies existing ``eod_prices`` rows.
"""

from __future__ import annotations

import contextlib
import math
import os
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import IO, Any, Iterator, Literal

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
MIN_MODEL_DATE = "2019-03-14"
MAX_CSV_ROWS = 5_000

GRADUATION_MIN_SESSIONS = 250
GRADUATION_ZERO_TRADE_WINDOW = 120
GRADUATION_MAX_ZERO_TRADE_SHARE = 0.60

LOCKED_TICKERS: tuple[str, ...] = (
    "CEC", "ZANACO", "SCBL", "ZAMBEEF", "CHIL", "PUMA", "ZSUG", "ATEL"
)

EXCLUDED_TICKERS: frozenset[str] = frozenset({
    "REIZ", "REIZUSD", "CCAF", "PAMODZI", "CCHZ", "FQMZ", "INVESTRUST"
})

TIER1_METADATA: tuple[tuple[str, str, str], ...] = (
    ("CEC", "Copperbelt Energy Corporation Plc", "Energy"),
    ("ZANACO", "Zambia National Commercial Bank Plc", "Banking"),
    ("SCBL", "Standard Chartered Bank Zambia Plc", "Banking"),
    ("ZAMBEEF", "Zambeef Products Plc", "Agribusiness"),
    ("CHIL", "Chilanga Cement Plc", "Manufacturing"),
    ("PUMA", "Puma Energy Zambia Plc", "Energy"),
    ("ZSUG", "Zambia Sugar Plc", "Agribusiness"),
    ("ATEL", "Airtel Networks Zambia Plc", "Telecommunications"),
)

_TICKER_PATTERN = re.compile(r"(?!.*--)[A-Z0-9](?:[A-Z0-9-]{0,10}[A-Z0-9])")
_ISO_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")

REQUIRED_EOD_COLUMNS: frozenset[str] = frozenset({
    "ticker", "trade_date", "close_zmw", "volume", "turnover_zmw",
    "pe_ratio", "pb_ratio", "div_yield", "source_file",
})
REQUIRED_TICKER_METADATA_COLUMNS: frozenset[str] = frozenset({
    "ticker", "company_name", "sector", "board_tier", "currency", "ml_eligible", "is_active",
})
REQUIRED_FINANCIALS_COLUMNS: frozenset[str] = frozenset({
    "filing_id", "ticker", "period_end_date", "published_date", "report_type",
    "revenue_zmw", "net_profit_zmw", "eps_zmw", "dps_zmw", "nav_per_share_zmw", "source_doc",
})

# Fixed, hard-coded column lists used for CSV binding (never derived from CSV headers).
FINANCIALS_COLUMNS: tuple[str, ...] = (
    "ticker", "period_end_date", "published_date", "report_type", "revenue_zmw",
    "net_profit_zmw", "eps_zmw", "dps_zmw", "nav_per_share_zmw", "source_doc",
)
EOD_COLUMNS: tuple[str, ...] = (
    "ticker", "trade_date", "close_zmw", "volume", "turnover_zmw",
    "pe_ratio", "pb_ratio", "div_yield", "source_file",
)

HISTORY_NUMERIC_COLUMNS: tuple[str, ...] = (
    "close_zmw", "volume", "turnover_zmw", "pe_ratio", "pb_ratio", "div_yield",
    "eps_zmw", "dps_zmw", "revenue_zmw", "net_profit_zmw", "nav_per_share_zmw",
)
HISTORY_DATE_COLUMNS: tuple[str, ...] = ("trade_date", "period_end_date", "published_date")

_KNOWN_TABLES: frozenset[str] = frozenset({
    "eod_prices", "ticker_metadata", "corporate_financials", "model_predictions",
    "scrape_runs", "quarantined_prices",
})

# ---------------------------------------------------------------------------
# DDL
# ---------------------------------------------------------------------------
TICKER_METADATA_DDL = """
CREATE TABLE IF NOT EXISTS ticker_metadata (
    ticker        TEXT PRIMARY KEY,
    company_name  TEXT NOT NULL,
    sector        TEXT NOT NULL,
    board_tier    TEXT NOT NULL DEFAULT 'MAIN_BOARD',
    currency      TEXT NOT NULL DEFAULT 'ZMW',
    ml_eligible   INTEGER NOT NULL DEFAULT 0,
    is_active     INTEGER NOT NULL DEFAULT 1,
    isin          TEXT
)
"""

# Only executed when eod_prices does not exist yet (no-op on the populated DB).
EOD_PRICES_DDL = """
CREATE TABLE IF NOT EXISTS eod_prices (
    price_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker        TEXT NOT NULL,
    trade_date    TEXT NOT NULL,
    close_zmw     REAL NOT NULL,
    volume        INTEGER NOT NULL DEFAULT 0,
    turnover_zmw  REAL NOT NULL DEFAULT 0.0,
    pe_ratio      REAL,
    pb_ratio      REAL,
    div_yield     REAL,
    source_file   TEXT NOT NULL,
    FOREIGN KEY (ticker) REFERENCES ticker_metadata(ticker),
    UNIQUE (ticker, trade_date)
)
"""

CORPORATE_FINANCIALS_DDL = """
CREATE TABLE IF NOT EXISTS corporate_financials (
    filing_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker            TEXT NOT NULL,
    period_end_date   TEXT NOT NULL,
    published_date    TEXT NOT NULL,
    report_type       TEXT NOT NULL,
    revenue_zmw       REAL,
    net_profit_zmw    REAL,
    eps_zmw           REAL,
    dps_zmw           REAL,
    nav_per_share_zmw REAL,
    source_doc        TEXT,
    FOREIGN KEY (ticker) REFERENCES ticker_metadata(ticker),
    UNIQUE (ticker, published_date)
)
"""

MODEL_PREDICTIONS_DDL = """
CREATE TABLE IF NOT EXISTS model_predictions (
    prediction_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT NOT NULL,
    as_of_date      TEXT NOT NULL,
    horizon_days    INTEGER NOT NULL,
    model_name      TEXT NOT NULL,
    pred_return_pct REAL NOT NULL,
    up_probability  REAL NOT NULL,
    liquidity_flag  TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    FOREIGN KEY (ticker) REFERENCES ticker_metadata(ticker)
)
"""

SCRAPE_RUNS_DDL = """
CREATE TABLE IF NOT EXISTS scrape_runs (
    run_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_date        TEXT NOT NULL,
    board_fingerprint TEXT NOT NULL,
    row_count         INTEGER NOT NULL,
    tier1_count       INTEGER NOT NULL DEFAULT 0,
    tier2_count       INTEGER NOT NULL DEFAULT 0,
    source_url        TEXT NOT NULL,
    scraped_at_utc    TEXT NOT NULL
)
"""

QUARANTINED_PRICES_DDL = """
CREATE TABLE IF NOT EXISTS quarantined_prices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_date      TEXT NOT NULL,
    ticker          TEXT NOT NULL,
    prev_trade_date TEXT NOT NULL,
    prev_close      REAL NOT NULL,
    scraped_close   REAL NOT NULL,
    pct_change      REAL NOT NULL,
    reason          TEXT NOT NULL,
    detected_at_utc TEXT NOT NULL,
    UNIQUE (ticker, trade_date, scraped_close)
)
"""

VIEW_DDL = """
CREATE VIEW v_eod_with_fundamentals AS
SELECT
    e.ticker,
    e.trade_date,
    e.close_zmw,
    e.volume,
    e.turnover_zmw,
    e.pe_ratio,
    e.pb_ratio,
    e.div_yield,
    cf.period_end_date,
    cf.published_date,
    cf.eps_zmw,
    cf.dps_zmw,
    cf.revenue_zmw,
    cf.net_profit_zmw,
    cf.nav_per_share_zmw
FROM eod_prices e
LEFT JOIN corporate_financials cf
    ON cf.filing_id = (
        SELECT cf2.filing_id
        FROM corporate_financials cf2
        WHERE cf2.ticker = e.ticker
          AND cf2.published_date <= e.trade_date
        ORDER BY cf2.published_date DESC, cf2.filing_id DESC
        LIMIT 1
    )
"""


# ---------------------------------------------------------------------------
# Paths & connections
# ---------------------------------------------------------------------------
def resolve_db_path(db_path: str | Path | None = None) -> Path:
    """Explicit argument > ``LUSE_DSS_DB`` environment variable > repo default."""
    if db_path is not None:
        return Path(db_path).resolve()
    env_override = os.environ.get("LUSE_DSS_DB")
    if env_override:
        return Path(env_override).resolve()
    return (ROOT_DIR / "data" / "luse_dss.db").resolve()


def _connect(
    db_path: str | Path | None = None,
    *,
    isolation_level: str | None = "",
    readonly: bool = False,
) -> contextlib.closing:
    """Open a fresh SQLite connection that fails loudly if the file is missing.

    Read-only callers pass ``readonly=True`` (``mode=ro``) so Streamlit sessions
    never require WAL mode or create ``.db-wal`` / ``.db-shm`` sidecar files.
    """
    path = resolve_db_path(db_path)
    mode = "ro" if readonly else "rw"
    uri = f"file:{path.as_posix()}?mode={mode}"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0, isolation_level=isolation_level)
    if not readonly:
        conn.execute("PRAGMA foreign_keys = ON;")
    return contextlib.closing(conn)


@contextlib.contextmanager
def _write_transaction(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Single explicit ``BEGIN IMMEDIATE ... COMMIT`` transaction; rolls back on any error."""
    with _connect(db_path, isolation_level=None) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")


def _placeholders(count: int) -> str:
    if count <= 0:
        raise ValueError("Placeholder count must be positive.")
    return ", ".join("?" * count)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    if table not in _KNOWN_TABLES:  # table names are internal constants only
        raise ValueError(f"Unknown table: {table!r}")
    return {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")').fetchall()}


# ---------------------------------------------------------------------------
# Ticker validation & Two-Tier routing
# ---------------------------------------------------------------------------
def validate_descriptive_ticker(ticker: str) -> str:
    """Validate ticker syntax for read-only descriptive Tier 2 access (allows USD/Quoted counters)."""
    if not isinstance(ticker, str):
        raise ValueError("Ticker must be a string.")
    stripped = ticker.strip()
    if not 0 < len(stripped) <= 12:
        raise ValueError("Ticker must be between 1 and 12 characters.")
    norm = stripped.upper()
    if not _TICKER_PATTERN.fullmatch(norm):
        raise ValueError(
            f"Ticker {norm!r} contains invalid characters (A-Z, 0-9, single '-' only, 2-12 chars)."
        )
    return norm


def validate_ticker(ticker: str, tier: Literal[1, 2] = 1) -> str:
    """Return the normalised ticker or raise ``ValueError``."""
    norm = validate_descriptive_ticker(ticker)
    if norm in EXCLUDED_TICKERS or norm.endswith("USD"):
        raise ValueError(f"Ticker {norm!r} is excluded (USD-quoted, Quoted-tier or delisted counter).")
    if tier == 1:
        if norm not in LOCKED_TICKERS:
            raise ValueError(f"Ticker {norm!r} is not one of the 8 Tier 1 ML counters.")
    elif tier != 2:
        raise ValueError("tier must be 1 or 2.")
    return norm


def get_available_tickers(
    db_path: str | Path | None = None,
    *,
    include_descriptive: bool = False,
) -> dict[str, list[str]]:
    """Return ``{"tier1": [...], "tier2": [...]}`` of active counters in ``eod_prices``.

    By default returns strictly allowed ZMW counters (excluding ``EXCLUDED_TICKERS``
    and ``*USD``). Set ``include_descriptive=True`` to also include active
    descriptive-only counters (e.g. ``REIZUSD``, ``CCAF``) in ``tier2`` for
    non-ML market visibility.
    """
    with _connect(db_path, readonly=True) as conn:
        meta = {
            row[0]: (str(row[1] or "").strip().upper(), int(row[2] or 0))
            for row in conn.execute("SELECT ticker, currency, is_active FROM ticker_metadata").fetchall()
        }
        eod_tickers = [row[0] for row in conn.execute(
            "SELECT DISTINCT ticker FROM eod_prices ORDER BY ticker ASC"
        ).fetchall()]

    tier1 = [t for t in LOCKED_TICKERS if t in meta and meta[t][0] == "ZMW" and meta[t][1] == 1]

    tier2: list[str] = []
    for raw in eod_tickers:
        if not isinstance(raw, str):
            continue
        try:
            norm = validate_descriptive_ticker(raw) if include_descriptive else validate_ticker(raw, tier=2)
        except ValueError:
            continue
        if norm != raw or norm in LOCKED_TICKERS:
            continue
        if include_descriptive:
            if norm in meta and meta[norm][1] != 1:
                continue
        else:
            if norm in meta and (meta[norm][0] != "ZMW" or meta[norm][1] != 1):
                continue
        tier2.append(norm)
    return {"tier1": tier1, "tier2": sorted(set(tier2))}


def get_ticker_metadata(
    db_path: str | Path | None = None,
    *,
    include_descriptive: bool = False,
) -> pd.DataFrame:
    """Metadata for active counters (Tier 1 and Tier 2)."""
    tiers = get_available_tickers(db_path, include_descriptive=include_descriptive)
    allowed = list(tiers["tier1"]) + list(tiers["tier2"])
    columns = ["ticker", "company_name", "sector", "board_tier", "currency", "ml_eligible", "is_active", "isin", "tier"]

    with _connect(db_path, readonly=True) as conn:
        meta_cols = _table_columns(conn, "ticker_metadata")
        has_isin = "isin" in meta_cols
        isin_expr = "isin" if has_isin else "NULL AS isin"
        if include_descriptive:
            extra_active = [
                row[0]
                for row in conn.execute(
                    "SELECT ticker FROM ticker_metadata WHERE is_active = 1 ORDER BY ticker ASC"
                ).fetchall()
            ]
            for raw in extra_active:
                if raw not in allowed:
                    try:
                        norm = validate_descriptive_ticker(raw)
                    except ValueError:
                        continue
                    if norm == raw:
                        allowed.append(norm)
        if not allowed:
            return pd.DataFrame(columns=columns)
        found = pd.read_sql_query(
            f"SELECT ticker, company_name, sector, board_tier, currency, ml_eligible, is_active, {isin_expr} "
            f"FROM ticker_metadata WHERE ticker IN ({_placeholders(len(allowed))})",
            conn,
            params=tuple(allowed),
        )
    by_ticker = {row.ticker: row for row in found.itertuples(index=False)}

    rows: list[dict[str, Any]] = []
    for t in allowed:
        rec = by_ticker.get(t)
        tier = 1 if t in LOCKED_TICKERS else 2
        rows.append({
            "ticker": t,
            "company_name": rec.company_name if rec is not None else t,
            "sector": rec.sector if rec is not None else "Unknown",
            "board_tier": rec.board_tier if rec is not None else "UNSPECIFIED",
            "currency": rec.currency if rec is not None else "ZMW",
            "ml_eligible": 1 if tier == 1 else 0,
            "is_active": int(rec.is_active) if rec is not None else 1,
            "isin": rec.isin if (rec is not None and rec.isin) else None,
            "tier": tier,
        })
    return pd.DataFrame(rows, columns=columns)


# ---------------------------------------------------------------------------
# Atomic, non-destructive schema initialisation
# ---------------------------------------------------------------------------
def init_db(db_path: str | Path | None = None) -> None:
    """Validate ``eod_prices`` and create/migrate the remaining schema atomically."""
    with _write_transaction(db_path) as conn:
        _init_schema(conn)


def _init_schema(conn: sqlite3.Connection) -> None:
    # 1. ticker_metadata first (parent table for every FK).
    conn.execute(TICKER_METADATA_DDL)
    meta_cols = _table_columns(conn, "ticker_metadata")
    if "ml_eligible" not in meta_cols:  # additive, non-destructive upgrade of an older table
        conn.execute("ALTER TABLE ticker_metadata ADD COLUMN ml_eligible INTEGER NOT NULL DEFAULT 0")
        meta_cols.add("ml_eligible")
    if "isin" not in meta_cols:  # additive, non-destructive upgrade for LuSE ISIN metadata
        conn.execute("ALTER TABLE ticker_metadata ADD COLUMN isin TEXT")
        meta_cols.add("isin")
    missing_meta = REQUIRED_TICKER_METADATA_COLUMNS - meta_cols
    if missing_meta:
        raise RuntimeError(f"ticker_metadata is missing required columns: {sorted(missing_meta)}")

    # 2. Validate existing eod_prices (created only if absent; never modified).
    conn.execute(EOD_PRICES_DDL)
    _validate_eod_prices(conn)

    # 3. Seed Tier 1 counters (existing rows untouched).
    conn.executemany(
        "INSERT OR IGNORE INTO ticker_metadata "
        "(ticker, company_name, sector, board_tier, currency, ml_eligible, is_active) "
        "VALUES (?, ?, ?, 'MAIN_BOARD', 'ZMW', 1, 1)",
        TIER1_METADATA,
    )
    conn.execute(
        f"UPDATE ticker_metadata SET ml_eligible = 1 WHERE ticker IN ({_placeholders(len(LOCKED_TICKERS))})",
        LOCKED_TICKERS,
    )

    # 4. Always drop the view first (views hold no data; a stale legacy view must never survive).
    conn.execute("DROP VIEW IF EXISTS v_eod_with_fundamentals")

    # 5. Safe corporate_financials migration.
    cf_cols = _table_columns(conn, "corporate_financials")
    if cf_cols and cf_cols != REQUIRED_FINANCIALS_COLUMNS:
        row_count = int(conn.execute("SELECT COUNT(*) FROM corporate_financials").fetchone()[0])
        if row_count == 0:
            conn.execute("DROP TABLE corporate_financials")
        else:
            raise RuntimeError("Non-empty corporate_financials table has mismatched schema.")
    conn.execute(CORPORATE_FINANCIALS_DDL)

    # 6. model_predictions, scrape_runs & quarantined_prices.
    conn.execute(MODEL_PREDICTIONS_DDL)
    conn.execute(SCRAPE_RUNS_DDL)
    conn.execute(QUARANTINED_PRICES_DDL)

    # 7. Anti-leakage view (always recreated).
    conn.execute(VIEW_DDL)


def _validate_eod_prices(conn: sqlite3.Connection) -> None:
    cols = _table_columns(conn, "eod_prices")
    missing = REQUIRED_EOD_COLUMNS - cols
    if missing:
        raise RuntimeError(f"eod_prices is missing required columns: {sorted(missing)}")

    duplicates = int(conn.execute(
        "SELECT COUNT(*) FROM ("
        " SELECT ticker, trade_date FROM eod_prices GROUP BY ticker, trade_date HAVING COUNT(*) > 1"
        ")"
    ).fetchone()[0])
    if duplicates > 0:
        raise RuntimeError(f"eod_prices contains {duplicates} duplicate (ticker, trade_date) keys.")

    bad_dates = int(conn.execute(
        "SELECT COUNT(*) FROM eod_prices "
        "WHERE trade_date IS NULL "
        "   OR trade_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
    ).fetchone()[0])
    if bad_dates > 0:
        raise RuntimeError(f"eod_prices contains {bad_dates} trade_date values that are not ISO YYYY-MM-DD.")


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------
def _normalize_min_date(min_date: str) -> str:
    if not isinstance(min_date, str) or not _ISO_DATE_PATTERN.fullmatch(min_date.strip()):
        raise ValueError("min_date must be an ISO 'YYYY-MM-DD' string.")
    min_date = min_date.strip()
    if pd.isna(pd.to_datetime(min_date, format="%Y-%m-%d", errors="coerce")):
        raise ValueError(f"min_date {min_date!r} is not a valid calendar date.")
    return min_date


def get_global_trading_dates(db_path: str | Path | None = None, min_date: str = MIN_MODEL_DATE) -> pd.DatetimeIndex:
    """Sorted unique trade dates across ``eod_prices`` on/after ``min_date``."""
    min_iso = _normalize_min_date(min_date)
    with _connect(db_path, readonly=True) as conn:
        rows = conn.execute(
            "SELECT DISTINCT trade_date FROM eod_prices WHERE trade_date >= ? ORDER BY trade_date ASC",
            (min_iso,),
        ).fetchall()
    parsed = pd.to_datetime(pd.Series([r[0] for r in rows], dtype=object), format="%Y-%m-%d", errors="coerce")
    return pd.DatetimeIndex(parsed.dropna()).unique().sort_values()


def fetch_ticker_history(
    ticker: str,
    tier: Literal[1, 2] = 1,
    db_path: str | Path | None = None,
    min_date: str = MIN_MODEL_DATE,
    *,
    allow_descriptive: bool = False,
) -> pd.DataFrame:
    """Point-in-time EOD history (with display-only fundamentals) for one validated ticker."""
    if tier == 1 or not allow_descriptive:
        norm = validate_ticker(ticker, tier=tier)
    else:
        norm = validate_descriptive_ticker(ticker)
        if norm in LOCKED_TICKERS:
            norm = validate_ticker(norm, tier=1)
    min_iso = _normalize_min_date(min_date)
    with _connect(db_path, readonly=True) as conn:
        df = pd.read_sql_query(
            "SELECT ticker, trade_date, close_zmw, volume, turnover_zmw, pe_ratio, pb_ratio, div_yield, "
            "period_end_date, published_date, eps_zmw, dps_zmw, revenue_zmw, net_profit_zmw, nav_per_share_zmw "
            "FROM v_eod_with_fundamentals WHERE ticker = ? AND trade_date >= ? ORDER BY trade_date ASC",
            conn,
            params=(norm, min_iso),
        )
    return _attach_fundamentals(df)


def _attach_fundamentals(df: pd.DataFrame) -> pd.DataFrame:
    for col in HISTORY_NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    for col in HISTORY_DATE_COLUMNS:
        df[col] = pd.to_datetime(df[col], format="%Y-%m-%d", errors="coerce")

    if df.empty:
        df["fundamentals_mode"] = pd.Series(dtype="object")
        df["live_pe"] = pd.Series(dtype="float64")
        df["live_div_yield"] = pd.Series(dtype="float64")
        df["days_since_filing"] = pd.Series(dtype="float64")
        df.attrs["fundamentals_mode"] = "NO_DATA"
        return df

    if df["published_date"].isna().all():
        mode = "BROKER_RATIOS_ONLY"
        df["live_pe"] = df["pe_ratio"]
        df["live_div_yield"] = df["div_yield"]
        df["days_since_filing"] = np.nan
    else:
        mode = "PUBLISHED_FILINGS_ACTIVE"
        with np.errstate(divide="ignore", invalid="ignore"):
            df["live_pe"] = np.where(df["eps_zmw"] > 0, df["close_zmw"] / df["eps_zmw"], df["pe_ratio"])
            df["live_div_yield"] = np.where(
                df["dps_zmw"].notna() & (df["close_zmw"] > 0),
                (df["dps_zmw"] / df["close_zmw"]) * 100.0,
                df["div_yield"],
            )
        df["days_since_filing"] = (df["trade_date"] - df["published_date"]).dt.days.astype("float64")
    df["fundamentals_mode"] = mode
    df.attrs["fundamentals_mode"] = mode
    return df


def count_corporate_financials(ticker: str | None = None, db_path: str | Path | None = None) -> int:
    with _connect(db_path, readonly=True) as conn:
        if ticker is None:
            row = conn.execute("SELECT COUNT(*) FROM corporate_financials").fetchone()
        else:
            norm = validate_ticker(ticker, tier=2)
            row = conn.execute("SELECT COUNT(*) FROM corporate_financials WHERE ticker = ?", (norm,)).fetchone()
    return int(row[0])


# ---------------------------------------------------------------------------
# ML graduation diagnostic (pure, read-only; never routes anything to the GRU)
# ---------------------------------------------------------------------------
def evaluate_ml_graduation(history_df: pd.DataFrame, ticker: str) -> dict:
    reasons: list[str] = []
    checks: list[dict[str, Any]] = []

    try:
        norm = validate_ticker(ticker, tier=2)
        checks.append({"check": "Valid ZMW counter (not excluded / not USD-quoted)", "passed": True, "detail": norm})
    except ValueError as exc:
        reason = f"'{ticker}' is not an allowed ZMW counter: {exc}"
        reasons.append(reason)
        checks.append({"check": "Valid ZMW counter (not excluded / not USD-quoted)", "passed": False, "detail": reason})

    sessions = 0
    zero_share: float | None = None
    if history_df is None or history_df.empty or "trade_date" not in history_df.columns:
        recent = pd.DataFrame(columns=["trade_date", "volume"])
    else:
        dates = pd.to_datetime(history_df["trade_date"], errors="coerce")
        mask = dates >= pd.Timestamp(MIN_MODEL_DATE)
        recent = history_df.loc[mask].assign(_d=dates[mask]).sort_values("_d")
        sessions = int(len(recent))

    if sessions >= GRADUATION_MIN_SESSIONS:
        checks.append({"check": f">= {GRADUATION_MIN_SESSIONS} sessions since {MIN_MODEL_DATE}",
                       "passed": True, "detail": f"{sessions} sessions"})
    else:
        reason = (f"Only {sessions} trading sessions since {MIN_MODEL_DATE}; at least "
                  f"{GRADUATION_MIN_SESSIONS} are needed before the counter can be considered for retraining.")
        reasons.append(reason)
        checks.append({"check": f">= {GRADUATION_MIN_SESSIONS} sessions since {MIN_MODEL_DATE}",
                       "passed": False, "detail": reason})

    if sessions == 0 or "volume" not in recent.columns:
        reason = "No trading sessions available to measure liquidity."
        reasons.append(reason)
        checks.append({"check": f"Zero-trade share over last {GRADUATION_ZERO_TRADE_WINDOW} sessions <= 60%",
                       "passed": False, "detail": reason})
    else:
        tail_vol = pd.to_numeric(recent["volume"], errors="coerce").fillna(0.0).tail(GRADUATION_ZERO_TRADE_WINDOW)
        zero_share = float((tail_vol <= 0).mean())
        if zero_share <= GRADUATION_MAX_ZERO_TRADE_SHARE:
            checks.append({"check": f"Zero-trade share over last {GRADUATION_ZERO_TRADE_WINDOW} sessions <= 60%",
                           "passed": True, "detail": f"{zero_share:.1%}"})
        else:
            reason = (f"{zero_share:.1%} of the last {len(tail_vol)} sessions had no trades "
                      f"(limit {GRADUATION_MAX_ZERO_TRADE_SHARE:.0%}); the counter is too illiquid to model reliably.")
            reasons.append(reason)
            checks.append({"check": f"Zero-trade share over last {GRADUATION_ZERO_TRADE_WINDOW} sessions <= 60%",
                           "passed": False, "detail": reason})

    return {
        "eligible": len(reasons) == 0,
        "reasons": reasons,
        "checks": checks,
        "sessions_available": sessions,
        "zero_trade_share_recent": zero_share,
    }


# ---------------------------------------------------------------------------
# Validated CSV importers
# ---------------------------------------------------------------------------
def _read_csv_capped(csv_source: str | Path | IO[bytes]) -> pd.DataFrame:
    if hasattr(csv_source, "seek"):
        csv_source.seek(0)
    source = Path(csv_source) if isinstance(csv_source, (str, Path)) else csv_source
    try:
        df = pd.read_csv(source, dtype=str, nrows=MAX_CSV_ROWS + 1, skipinitialspace=True)
    except pd.errors.EmptyDataError as exc:
        raise ValueError("CSV file is empty.") from exc
    except (pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise ValueError(f"CSV could not be parsed: {exc}") from exc
    if len(df) > MAX_CSV_ROWS:
        raise ValueError(f"CSV exceeds the {MAX_CSV_ROWS:,}-row limit.")
    if df.empty:
        raise ValueError("CSV contains no data rows.")
    df.columns = [str(c).strip().lower() for c in df.columns]
    if pd.Index(df.columns).duplicated().any():
        raise ValueError("CSV contains duplicate column headers.")
    for col in df.columns:
        stripped = df[col].map(lambda v: v.strip() if isinstance(v, str) else v).astype(object)
        df[col] = stripped.where(stripped.map(lambda v: not (isinstance(v, str) and v == "")), np.nan)
    return df


def _require_columns(df: pd.DataFrame, required: set[str], label: str) -> None:
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"{label} CSV is missing required columns: {sorted(missing)}")


def _validate_ticker_column(series: pd.Series) -> pd.Series:
    if series.isna().any():
        raise ValueError("Every row must have a ticker.")
    normalised: list[str] = []
    for i, raw in enumerate(series.tolist(), start=2):  # +2: header row + 1-based
        try:
            normalised.append(validate_ticker(raw, tier=2))
        except ValueError as exc:
            raise ValueError(f"Row {i}: {exc}") from exc
    return pd.Series(normalised, index=series.index, dtype=object)


def _normalize_iso_dates(series: pd.Series, col: str) -> pd.Series:
    if series.isna().any():
        raise ValueError(f"Column '{col}' has missing dates.")
    parsed = pd.to_datetime(series.astype(object), format="%Y-%m-%d", errors="coerce")
    if parsed.isna().any():
        examples = series[parsed.isna()].head(3).tolist()
        raise ValueError(f"Column '{col}' has unparseable dates (expected YYYY-MM-DD): {examples}")
    if (parsed.dt.date > date.today()).any():
        examples = series[parsed.dt.date > date.today()].head(3).tolist()
        raise ValueError(f"Column '{col}' contains future dates: {examples}")
    return parsed.dt.strftime("%Y-%m-%d")


def _coerce_numeric(
    df: pd.DataFrame,
    col: str,
    *,
    required: bool = False,
    min_value: float | None = None,
    strictly_positive: bool = False,
) -> None:
    if col not in df.columns:
        if required:
            raise ValueError(f"Column '{col}' is required.")
        df[col] = np.nan
        df[col] = df[col].astype("float64")
        return
    raw = df[col]
    num = pd.to_numeric(raw, errors="coerce").astype("float64")
    bad = raw.notna() & num.isna()
    if bad.any():
        raise ValueError(f"Column '{col}' has non-numeric values: {raw[bad].head(3).tolist()}")
    if np.isinf(num.to_numpy()).any():
        raise ValueError(f"Column '{col}' contains infinite values.")
    if required and num.isna().any():
        raise ValueError(f"Column '{col}' has missing values.")
    present = num.dropna()
    if min_value is not None and (present < min_value).any():
        raise ValueError(f"Column '{col}' must be >= {min_value}.")
    if strictly_positive and (present <= 0).any():
        raise ValueError(f"Column '{col}' must be > 0.")
    df[col] = num


def _clean_text_column(df: pd.DataFrame, col: str, *, default: str | None, max_len: int, required: bool = False) -> pd.Series:
    if col not in df.columns:
        if required:
            raise ValueError(f"Column '{col}' is required.")
        return pd.Series([default] * len(df), index=df.index, dtype=object)
    values = df[col].astype(object)
    if required and values.isna().any():
        raise ValueError(f"Column '{col}' has missing values.")
    values = values.where(values.notna(), default)
    too_long = values.map(lambda v: isinstance(v, str) and len(v) > max_len)
    if too_long.any():
        raise ValueError(f"Column '{col}' values must be at most {max_len} characters.")
    return values


def _reject_duplicates(df: pd.DataFrame, keys: list[str], label: str) -> None:
    dup = df.duplicated(subset=keys, keep=False)
    if dup.any():
        sample = df.loc[dup, keys].head(3).to_dict("records")
        raise ValueError(f"{label} CSV contains duplicate {tuple(keys)} rows: {sample}")


def _to_py(value: Any) -> Any:
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (bool, np.bool_)):
        return int(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (float, np.floating)):
        f = float(value)
        return None if math.isnan(f) else f
    if isinstance(value, (int, str)):
        return value
    return str(value)


def _records(df: pd.DataFrame, cols: tuple[str, ...]) -> list[tuple]:
    sub = df.loc[:, list(cols)]
    sub = sub.astype(object).where(sub.notna(), None)
    return [tuple(_to_py(v) for v in row) for row in sub.itertuples(index=False, name=None)]


def import_corporate_financials_csv(csv_source: str | Path | IO[bytes], db_path: str | Path | None = None) -> dict:
    """Validated upsert of corporate filings keyed on ``(ticker, published_date)``."""
    df = _read_csv_capped(csv_source)
    _require_columns(df, {"ticker", "period_end_date", "published_date", "report_type"}, "Corporate financials")

    df["ticker"] = _validate_ticker_column(df["ticker"])
    df["period_end_date"] = _normalize_iso_dates(df["period_end_date"], "period_end_date")
    df["published_date"] = _normalize_iso_dates(df["published_date"], "published_date")
    if (df["published_date"] < df["period_end_date"]).any():
        raise ValueError("published_date must be on or after period_end_date for every row.")

    df["report_type"] = _clean_text_column(df, "report_type", default=None, max_len=40, required=True)
    _coerce_numeric(df, "revenue_zmw", min_value=0.0)
    _coerce_numeric(df, "net_profit_zmw")
    _coerce_numeric(df, "eps_zmw")
    _coerce_numeric(df, "dps_zmw", min_value=0.0)
    _coerce_numeric(df, "nav_per_share_zmw")
    df["source_doc"] = _clean_text_column(df, "source_doc", default=None, max_len=255)
    _reject_duplicates(df, ["ticker", "published_date"], "Corporate financials")

    records = _records(df, FINANCIALS_COLUMNS)
    tickers = sorted(set(df["ticker"]))
    inserted = replaced = 0
    with _write_transaction(db_path) as conn:
        registered = {row[0] for row in conn.execute(
            f"SELECT ticker FROM ticker_metadata WHERE ticker IN ({_placeholders(len(tickers))})", tickers
        ).fetchall()}
        unregistered = [t for t in tickers if t not in registered]
        if unregistered:
            raise ValueError(
                f"Tickers not registered in ticker_metadata: {unregistered}. Import their EOD prices first."
            )
        for rec in records:
            ticker, _period, published, *_ = rec
            hit = conn.execute(
                "SELECT filing_id FROM corporate_financials WHERE ticker = ? AND published_date = ? "
                "ORDER BY filing_id DESC LIMIT 1",
                (ticker, published),
            ).fetchone()
            if hit:
                conn.execute(
                    "UPDATE corporate_financials SET period_end_date = ?, report_type = ?, revenue_zmw = ?, "
                    "net_profit_zmw = ?, eps_zmw = ?, dps_zmw = ?, nav_per_share_zmw = ?, source_doc = ? "
                    "WHERE filing_id = ?",
                    (rec[1], rec[3], rec[4], rec[5], rec[6], rec[7], rec[8], rec[9], hit[0]),
                )
                replaced += 1
            else:
                conn.execute(
                    "INSERT INTO corporate_financials (ticker, period_end_date, published_date, report_type, "
                    "revenue_zmw, net_profit_zmw, eps_zmw, dps_zmw, nav_per_share_zmw, source_doc) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    rec,
                )
                inserted += 1
    return {"inserted_rows": inserted, "replaced_rows": replaced, "tickers_updated": tickers}


def import_eod_prices_csv(csv_source: str | Path | IO[bytes], db_path: str | Path | None = None) -> dict:
    """Validated upsert of EOD rows keyed on ``(ticker, trade_date)`` (Tier 2 auto-registration)."""
    df = _read_csv_capped(csv_source)
    _require_columns(df, {"ticker", "trade_date", "close_zmw"}, "EOD")

    df["ticker"] = _validate_ticker_column(df["ticker"])
    df["trade_date"] = _normalize_iso_dates(df["trade_date"], "trade_date")
    _coerce_numeric(df, "close_zmw", required=True, strictly_positive=True)
    _coerce_numeric(df, "volume", min_value=0.0)
    df["volume"] = df["volume"].fillna(0.0)
    if (df["volume"] % 1 != 0).any():
        raise ValueError("Column 'volume' must contain whole numbers of shares.")
    df["volume"] = df["volume"].astype("int64")
    _coerce_numeric(df, "turnover_zmw", min_value=0.0)
    df["turnover_zmw"] = df["turnover_zmw"].fillna(0.0)
    for col in ("pe_ratio", "pb_ratio", "div_yield"):
        _coerce_numeric(df, col)
    df["source_file"] = _clean_text_column(df, "source_file", default="manual_csv_upload", max_len=255)
    _reject_duplicates(df, ["ticker", "trade_date"], "EOD")

    records = _records(df, EOD_COLUMNS)
    tickers = sorted(set(df["ticker"]))
    inserted = replaced = 0
    with _write_transaction(db_path) as conn:
        existing = {
            row[0]: str(row[1] or "").strip().upper()
            for row in conn.execute(
                f"SELECT ticker, currency FROM ticker_metadata WHERE ticker IN ({_placeholders(len(tickers))})",
                tickers,
            ).fetchall()
        }
        non_zmw = [t for t, ccy in existing.items() if ccy != "ZMW"]
        if non_zmw:
            raise ValueError(f"Tickers with non-ZMW currency cannot be imported: {non_zmw}")
        new_tickers = [t for t in tickers if t not in existing]
        if new_tickers:
            conn.executemany(
                "INSERT OR IGNORE INTO ticker_metadata "
                "(ticker, company_name, sector, board_tier, currency, ml_eligible, is_active) "
                "VALUES (?, ?, 'Unknown', 'UNSPECIFIED', 'ZMW', 0, 1)",
                [(t, t) for t in new_tickers],
            )
        for rec in records:
            ticker, trade_date, close, volume, turnover, pe, pb, dy, source = rec
            hit = conn.execute(
                "SELECT 1 FROM eod_prices WHERE ticker = ? AND trade_date = ? LIMIT 1", (ticker, trade_date)
            ).fetchone()
            if hit:
                conn.execute(
                    "UPDATE eod_prices SET close_zmw = ?, volume = ?, turnover_zmw = ?, pe_ratio = ?, "
                    "pb_ratio = ?, div_yield = ?, source_file = ? WHERE ticker = ? AND trade_date = ?",
                    (close, volume, turnover, pe, pb, dy, source, ticker, trade_date),
                )
                replaced += 1
            else:
                conn.execute(
                    "INSERT INTO eod_prices (ticker, trade_date, close_zmw, volume, turnover_zmw, "
                    "pe_ratio, pb_ratio, div_yield, source_file) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    rec,
                )
                inserted += 1
    return {"inserted_rows": inserted, "replaced_rows": replaced, "tickers_updated": tickers}
