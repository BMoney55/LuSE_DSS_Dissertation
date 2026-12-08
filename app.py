"""LuSE Market Snapshot & Decision Support — Multi-Page 24-Company Streamlit App.

Investor-facing multi-page daily market snapshot routed via ``st.query_params``
built on top of ``src.db`` and ``src.inference`` with no left sidebar and no
CSV upload UI. Hard invariants:

* Strictly educational decision support (non-advisory, zero PII, never uses
  literal BUY/SELL advice labels).
* Tier 1 (8 locked ZMW counters) routes to the exported ``PyTorch_GRU`` model;
  the remaining 16 LuSE counters remain strictly untrained/descriptive
  (observed history where available in SQLite, liquidity, charts, fees).
* ``@st.cache_resource`` initializes SQLite once per process and loads read-only
  model artifacts (never mutated); ``@st.cache_data`` caches DB reads,
  precomputed market snapshot inference (via ``_artifacts``), and benchmark CSVs.
* All Plotly charts and DataFrames use ``width="stretch"``.
"""

from __future__ import annotations

import math
import sqlite3
import sys
from pathlib import Path
from typing import Any, Literal

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src import db, inference  # noqa: E402

BENCHMARK_CSV_PATH = ROOT_DIR / "data" / "benchmark_results.csv"

NAV_PAGES: tuple[str, ...] = (
    "Daily Market Snapshot",
    "Company Details",
    "Compare 2 Stocks",
    "Model Benchmarks & Methodology",
)
PAGE_SLUG_TO_LABEL: dict[str, str] = {
    "snapshot": "Daily Market Snapshot",
    "company": "Company Details",
    "compare": "Compare 2 Stocks",
    "benchmarks": "Model Benchmarks & Methodology",
}
PAGE_LABEL_TO_SLUG: dict[str, str] = {label: slug for slug, label in PAGE_SLUG_TO_LABEL.items()}

TIER_FILTER_OPTIONS: tuple[str, ...] = (
    "All 24 LuSE Counters",
    "Tier 1 (ML Core)",
    "Untrained / Tier 2",
)

SIGNAL_ROW_STYLES: dict[str, str] = {
    "green": "background-color: #DCFCE7; color: #14532D;",
    "yellow": "background-color: #FEF3C7; color: #78350F;",
    "red": "background-color: #FEE2E2; color: #7F1D1D;",
}

# Deduplicated 24-security LuSE equity registry with broker/historical alias normalization
LUSE_24_REGISTRY: tuple[dict[str, Any], ...] = (
    {
        "canonical": "AECI",
        "company_name": "AECI Mining Explosives Plc",
        "sector": "Industrials",
        "board_tier": "MAIN_BOARD",
        "aliases": ("AECI", "AELZ", "AEL"),
    },
    {
        "canonical": "ATEL",
        "company_name": "Airtel Networks Zambia Plc",
        "sector": "Telecommunications",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ATEL", "AIRTEL"),
    },
    {
        "canonical": "BATA",
        "company_name": "Zambia Bata Shoe Company Plc",
        "sector": "Consumer Goods",
        "board_tier": "MAIN_BOARD",
        "aliases": ("BATA", "ZAMBATA"),
    },
    {
        "canonical": "BATZ",
        "company_name": "British American Tobacco Zambia Plc",
        "sector": "Consumer Goods",
        "board_tier": "MAIN_BOARD",
        "aliases": ("BATZ", "BAT"),
    },
    {
        "canonical": "CCAF",
        "company_name": "CEC Africa Investments Limited",
        "sector": "Energy & Investments",
        "board_tier": "QUOTED",
        "aliases": ("CCAF", "CECA"),
    },
    {
        "canonical": "CECZ",
        "company_name": "Copperbelt Energy Corporation Plc",
        "sector": "Energy",
        "board_tier": "MAIN_BOARD",
        "aliases": ("CECZ", "CEC"),
    },
    {
        "canonical": "CHIL",
        "company_name": "Chilanga Cement Plc",
        "sector": "Manufacturing",
        "board_tier": "MAIN_BOARD",
        "aliases": ("CHIL", "LAFARGE", "LAFZ", "CHILANGA"),
    },
    {
        "canonical": "DCZM",
        "company_name": "Dot Com Zambia Plc",
        "sector": "Technology",
        "board_tier": "ALTERNATIVE",
        "aliases": ("DCZM", "DOTCOM"),
    },
    {
        "canonical": "FARM",
        "company_name": "Real Estate Investments Zambia Plc (Preference Shares)",
        "sector": "Real Estate",
        "board_tier": "MAIN_BOARD",
        "aliases": ("FARM", "FARMERS"),
    },
    {
        "canonical": "KLRE",
        "company_name": "Klapton Reinsurance Plc",
        "sector": "Insurance",
        "board_tier": "MAIN_BOARD",
        "aliases": ("KLRE", "KLAPTON"),
    },
    {
        "canonical": "MAFS",
        "company_name": "Madison Financial Services Company Plc",
        "sector": "Financial Services",
        "board_tier": "MAIN_BOARD",
        "aliases": ("MAFS", "MFIN", "MADISON"),
    },
    {
        "canonical": "NATB",
        "company_name": "National Breweries Plc",
        "sector": "Beverages",
        "board_tier": "MAIN_BOARD",
        "aliases": ("NATB", "NATBRW", "NATBREW"),
    },
    {
        "canonical": "PUMA",
        "company_name": "Puma Energy Zambia Plc",
        "sector": "Energy",
        "board_tier": "MAIN_BOARD",
        "aliases": ("PUMA",),
    },
    {
        "canonical": "REIZUSD",
        "company_name": "Real Estate Investments Zambia Plc",
        "sector": "Real Estate",
        "board_tier": "MAIN_BOARD",
        "currency": "USD",
        "aliases": ("REIZUSD", "REIZ"),
    },
    {
        "canonical": "SCBL",
        "company_name": "Standard Chartered Bank Zambia Plc",
        "sector": "Banking",
        "board_tier": "MAIN_BOARD",
        "aliases": ("SCBL", "STANCHART", "SCZ"),
    },
    {
        "canonical": "SHOP",
        "company_name": "Shoprite Holdings Limited",
        "sector": "Retail",
        "board_tier": "MAIN_BOARD",
        "aliases": ("SHOP", "SHOPRT", "SHOPRITE"),
    },
    {
        "canonical": "ZABR",
        "company_name": "Zambian Breweries Plc",
        "sector": "Beverages",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ZABR", "ZAMBRW", "ZAMBREW"),
    },
    {
        "canonical": "ZCCM-IH",
        "company_name": "ZCCM Investments Holdings Plc",
        "sector": "Mining & Investments",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ZCCM-IH", "ZCCM", "ZCCMIH"),
    },
    {
        "canonical": "ZFCO",
        "company_name": "Zambia Forestry and Forest Industries Corporation Plc (ZAFFICO)",
        "sector": "Forestry & Agribusiness",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ZFCO", "ZAFFICO"),
    },
    {
        "canonical": "ZMBF",
        "company_name": "Zambeef Products Plc",
        "sector": "Agribusiness",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ZMBF", "ZAMBEEF"),
    },
    {
        "canonical": "ZMFA",
        "company_name": "Metal Fabricators of Zambia Plc (ZAMEFA)",
        "sector": "Manufacturing",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ZMFA", "ZAMEFA"),
    },
    {
        "canonical": "ZMRE",
        "company_name": "Zambia Reinsurance Plc",
        "sector": "Insurance",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ZMRE", "PRIMA", "PRIMA RE", "PRIMARE", "ZAMRE", "ZAMBIA RE"),
    },
    {
        "canonical": "ZNCO",
        "company_name": "Zambia National Commercial Bank Plc",
        "sector": "Banking",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ZNCO", "ZANACO"),
    },
    {
        "canonical": "ZSUG",
        "company_name": "Zambia Sugar Plc",
        "sector": "Agribusiness",
        "board_tier": "MAIN_BOARD",
        "aliases": ("ZSUG", "ZAMSUG", "ZAMSUGAR"),
    },
)

REGISTRY_BY_CANONICAL: dict[str, dict[str, Any]] = {
    item["canonical"]: item for item in LUSE_24_REGISTRY
}
TICKER_ALIAS_TO_CANONICAL: dict[str, str] = {
    alias.upper(): item["canonical"]
    for item in LUSE_24_REGISTRY
    for alias in item["aliases"]
}


def _normalize_canonical_ticker(ticker: str) -> str:
    norm = str(ticker).strip().upper()
    return TICKER_ALIAS_TO_CANONICAL.get(norm, norm)

DEFAULT_BUDGET_ZMW = 500.0
MIN_BUDGET_ZMW = 1.0
MAX_BUDGET_ZMW = 100000.0
DEFAULT_FEE_PCT = 3.5
MIN_FEE_PCT = 3.0
MAX_FEE_PCT = 4.0

st.set_page_config(
    page_title="LuSE Market Snapshot & Decision Support",
    layout="wide",
    initial_sidebar_state="collapsed",
)


# ---------------------------------------------------------------------------
# Cached resource & data loaders
# ---------------------------------------------------------------------------
@st.cache_resource
def _init_database(db_path_str: str) -> str:
    try:
        db.init_db(db_path_str)
    except sqlite3.OperationalError as exc:
        if "readonly" not in str(exc).lower():
            raise
    return db_path_str


@st.cache_resource
def _load_model_artifacts() -> dict[str, Any]:
    return inference.load_artifacts()


@st.cache_data(ttl=1800, max_entries=64)
def _get_global_trading_dates(db_path_str: str) -> pd.DatetimeIndex:
    return db.get_global_trading_dates(db_path=db_path_str)


def _read_bucket_history(
    db_tickers: tuple[str, ...],
    tier: Literal[1, 2],
    db_path_str: str,
) -> pd.DataFrame:
    """Safely read EOD history for a counter (or return empty frame if registry-only)."""
    if not db_tickers:
        return pd.DataFrame()
    if tier == 1:
        return db.fetch_ticker_history(ticker=db_tickers[0], tier=1, db_path=db_path_str)

    frames: list[pd.DataFrame] = []
    for db_t in db_tickers:
        try:
            df = db.fetch_ticker_history(
                ticker=db_t,
                tier=2,
                db_path=db_path_str,
                allow_descriptive=True,
            )
        except ValueError:
            continue
        if not df.empty:
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    if len(frames) == 1:
        return frames[0]
    combined = pd.concat(frames, ignore_index=True)
    if "trade_date" in combined.columns:
        combined = (
            combined.sort_values("trade_date")
            .drop_duplicates(subset=["trade_date"], keep="last")
            .reset_index(drop=True)
        )
    return combined


@st.cache_data(ttl=1800, max_entries=64)
def _fetch_entry_history(
    db_tickers: tuple[str, ...],
    tier: Literal[1, 2],
    db_path_str: str,
) -> pd.DataFrame:
    return _read_bucket_history(db_tickers=db_tickers, tier=tier, db_path_str=db_path_str)


@st.cache_data(ttl=1800, max_entries=64)
def _load_benchmark_results(csv_path_str: str) -> pd.DataFrame | None:
    path = Path(csv_path_str)
    if not path.is_file():
        return None
    return pd.read_csv(path)


def _compute_observed_ret_5d(history_df: pd.DataFrame) -> float | None:
    """Observed 5-session simple price return (decimal fraction) from close_zmw."""
    if history_df is None or history_df.empty or "close_zmw" not in history_df.columns:
        return None
    ordered = history_df.sort_values("trade_date") if "trade_date" in history_df.columns else history_df
    close = pd.to_numeric(ordered["close_zmw"], errors="coerce").dropna()
    if len(close) < 6:
        return None
    ret_5d = close.pct_change(5, fill_method=None).iloc[-1]
    if pd.isna(ret_5d):
        return None
    val = float(ret_5d)
    return val if math.isfinite(val) else None


@st.cache_data(ttl=1800, max_entries=64)
def _build_market_snapshot_base(
    db_path_str: str,
    _artifacts: dict[str, Any],
) -> list[dict[str, Any]]:
    """Merge SQLite tickers with the 24-security LuSE registry via alias normalization."""
    available = db.get_available_tickers(db_path=db_path_str, include_descriptive=True)
    meta_df = db.get_ticker_metadata(db_path=db_path_str, include_descriptive=True)
    meta_lookup = {row["ticker"]: row for row in meta_df.to_dict(orient="records")}
    global_dates = db.get_global_trading_dates(db_path=db_path_str)

    # Deduplicate by canonical security key: Tier 1 first, then Tier 2, then 24-security registry
    buckets: dict[str, dict[str, Any]] = {}
    for ticker in available["tier1"]:
        canon = _normalize_canonical_ticker(ticker)
        buckets[canon] = {
            "display_ticker": ticker,
            "tier": 1,
            "db_tickers": [ticker],
        }

    for ticker in available["tier2"]:
        canon = _normalize_canonical_ticker(ticker)
        if canon in buckets:
            # Skip aliases of already-registered Tier 1 counters so no duplicates appear
            if buckets[canon]["tier"] == 1:
                continue
            if ticker not in buckets[canon]["db_tickers"]:
                buckets[canon]["db_tickers"].append(ticker)
            if ticker == canon:
                buckets[canon]["display_ticker"] = canon
        else:
            buckets[canon] = {
                "display_ticker": ticker,
                "tier": 2,
                "db_tickers": [ticker],
            }

    for reg in LUSE_24_REGISTRY:
        canon = reg["canonical"]
        if canon not in buckets:
            buckets[canon] = {
                "display_ticker": canon,
                "tier": 2,
                "db_tickers": [],
            }

    entries: list[dict[str, Any]] = []
    for canon, bucket in buckets.items():
        ticker = str(bucket["display_ticker"])
        tier_literal: Literal[1, 2] = 1 if bucket["tier"] == 1 else 2

        db_tickers_list = list(bucket["db_tickers"])
        if len(db_tickers_list) > 1 and canon in db_tickers_list:
            db_tickers_list = [t for t in db_tickers_list if t != canon] + [canon]
        db_tickers = tuple(db_tickers_list)

        hist = _read_bucket_history(db_tickers=db_tickers, tier=tier_literal, db_path_str=db_path_str)
        liquidity = inference.evaluate_liquidity_risk(hist)

        meta: dict[str, Any] = {}
        for candidate in (ticker, *reversed(db_tickers)):
            if candidate in meta_lookup:
                meta = meta_lookup[candidate]
                break
        reg = REGISTRY_BY_CANONICAL.get(canon, {})

        db_company = str(meta.get("company_name") or "").strip()
        if db_company and db_company.upper() not in {ticker.upper(), canon.upper()}:
            company_name = db_company
        else:
            company_name = str(reg.get("company_name") or db_company or ticker)

        db_sector = str(meta.get("sector") or "").strip()
        if db_sector and db_sector.lower() != "unknown":
            sector = db_sector
        else:
            sector = str(reg.get("sector") or "Unknown")

        db_board = str(meta.get("board_tier") or "").strip()
        if db_board and db_board.upper() != "UNSPECIFIED":
            board_tier = db_board
        else:
            board_tier = str(reg.get("board_tier") or "MAIN_BOARD")

        currency = (
            str(meta.get("currency") or reg.get("currency") or "ZMW").strip().upper()
            or "ZMW"
        )
        raw_isin = meta.get("isin")
        isin = (
            str(raw_isin).strip()
            if (raw_isin is not None and not pd.isna(raw_isin) and str(raw_isin).strip())
            else None
        )

        latest_close: float | None = None
        latest_volume: int | None = None
        latest_date: str | None = None
        pe_ratio: float | None = None
        pb_ratio: float | None = None
        div_yield: float | None = None

        if not hist.empty:
            latest = hist.sort_values("trade_date").iloc[-1]
            close_raw = latest.get("close_zmw")
            if pd.notna(close_raw):
                latest_close = float(close_raw)
            vol_raw = latest.get("volume")
            if pd.notna(vol_raw):
                latest_volume = int(round(float(vol_raw)))
            latest_date = _fmt_date(latest.get("trade_date"))
            pe_raw = latest.get("pe_ratio")
            pb_raw = latest.get("pb_ratio")
            dy_raw = latest.get("div_yield")
            pe_ratio = float(pe_raw) if pd.notna(pe_raw) else None
            pb_ratio = float(pb_raw) if pd.notna(pb_raw) else None
            div_yield = float(dy_raw) if pd.notna(dy_raw) else None

        pred: dict[str, Any] | None = None
        graduation: dict[str, Any] | None = None
        ret_5d: float | None = None

        if tier_literal == 1:
            pred = inference.run_inference(
                hist,
                ticker,
                _artifacts,
                global_trading_dates=global_dates,
            )
            if pred.get("status") == "OK":
                raw_r5 = (pred.get("latest_feature_row") or {}).get("ret_5d")
                if raw_r5 is not None and pd.notna(raw_r5) and math.isfinite(float(raw_r5)):
                    ret_5d = float(raw_r5)
            if ret_5d is None:
                ret_5d = _compute_observed_ret_5d(hist)
        else:
            grad_ticker = db_tickers[-1] if db_tickers else ticker
            graduation = db.evaluate_ml_graduation(hist, grad_ticker)
            ret_5d = _compute_observed_ret_5d(hist)

        aliases = tuple(
            sorted(
                {
                    ticker.upper(),
                    canon.upper(),
                    *(str(a).upper() for a in reg.get("aliases", ())),
                    *(t.upper() for t in db_tickers),
                }
            )
        )

        entries.append(
            {
                "ticker": ticker,
                "canonical_ticker": canon,
                "aliases": aliases,
                "db_tickers": db_tickers,
                "in_db": bool(db_tickers and not hist.empty),
                "company_name": company_name,
                "sector": sector,
                "board_tier": board_tier,
                "currency": currency,
                "isin": isin,
                "tier": tier_literal,
                "sessions_count": int(len(hist)),
                "latest_date": latest_date,
                "latest_close_zmw": latest_close,
                "latest_volume": latest_volume,
                "ret_5d": ret_5d,
                "pe_ratio": pe_ratio,
                "pb_ratio": pb_ratio,
                "div_yield": div_yield,
                "liquidity": liquidity,
                "pred": pred,
                "graduation": graduation,
            }
        )
    return entries


# ---------------------------------------------------------------------------
# Formatting & helper utilities
# ---------------------------------------------------------------------------
def _fmt_zmw(value: Any, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    return f"K{float(value):,.{decimals}f}"


def _fmt_signed_zmw(value: Any, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return "—"
    v = float(value)
    if v > 0.0:
        return f"+K{v:,.{decimals}f}"
    if v < 0.0:
        return f"-K{abs(v):,.{decimals}f}"
    return f"K{0.0:,.{decimals}f}"


def _fmt_price(
    value: Any,
    currency: str = "ZMW",
    decimals: int = 2,
    na_text: str = "N/A",
) -> str:
    if value is None or pd.isna(value):
        return na_text
    if str(currency).strip().upper() == "USD":
        return f"${float(value):,.{decimals}f} USD"
    return f"K{float(value):,.{decimals}f}"


def _fmt_signed_price(
    value: Any,
    currency: str = "ZMW",
    decimals: int = 2,
) -> str:
    if value is None or pd.isna(value):
        return "—"
    if str(currency).strip().upper() == "USD":
        v = float(value)
        if v > 0.0:
            return f"+${v:,.{decimals}f} USD"
        if v < 0.0:
            return f"-${abs(v):,.{decimals}f} USD"
        return f"${0.0:,.{decimals}f} USD"
    return _fmt_signed_zmw(value, decimals=decimals)


def _compute_breakeven_pct(fee_pct: float) -> float:
    one_way = (float(fee_pct) / 100.0) / 2.0
    return ((1.0 + one_way) / (1.0 - one_way) - 1.0) * 100.0


def _fmt_num(value: Any, decimals: int = 2, suffix: str = "") -> str:
    if value is None or pd.isna(value):
        return "N/A"
    return f"{float(value):,.{decimals}f}{suffix}"


def _fmt_pct(value: Any, decimals: int = 2, signed: bool = False) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    if signed:
        return f"{float(value):+.{decimals}f}%"
    return f"{float(value):.{decimals}f}%"


def _fmt_date(value: Any) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    return pd.Timestamp(value).strftime("%Y-%m-%d")


def _fmt_driver_value(feature: str, value: float | None) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    v = float(value)
    if feature in ("ret_5d", "ret_20d", "price_to_ma20", "ma5_to_ma20"):
        return f"{v * 100.0:+.2f}%"
    if feature in ("vol_20d", "zero_trade_pct_20d"):
        return f"{v * 100.0:.1f}%"
    if feature == "div_yield":
        return f"{v:.2f}%"
    if feature in ("pe_ratio", "pb_ratio", "vol_ratio_60d"):
        return f"{v:.2f}x"
    if feature == "days_since_last_trade":
        return f"{int(round(v))} session(s)"
    if feature == "rsi_14":
        return f"{v:.1f}"
    if feature == "macd_diff_norm":
        return f"{v:+.4f}"
    return f"{v:.2f}"


def _compact_liquidity_label(liquidity: dict[str, Any]) -> str:
    level = liquidity.get("level")
    if level == "NORMAL":
        return "Normal"
    if level == "MODERATE_RISK":
        return "Moderate Risk"
    if level == "HIGH_RISK":
        return "High Risk"
    return "No Data"


def _simulate_entry_for_budget(
    entry: dict[str, Any],
    budget_zmw: float,
    fee_pct: float,
) -> dict[str, Any] | None:
    if str(entry.get("currency", "ZMW")).strip().upper() != "ZMW":
        return None
    close_val = entry.get("latest_close_zmw")
    if close_val is None or close_val <= 0.0:
        return None
    pred = entry.get("pred")
    if entry["tier"] == 1 and pred is not None and pred.get("status") == "OK":
        ret_pct = float(pred["pred_return_pct"])
        return_source: Literal["model", "hypothetical"] = "model"
    else:
        ret_pct = 0.0
        return_source = "hypothetical"
    try:
        return inference.simulate_zmw_investment(
            budget_zmw=budget_zmw,
            share_price_zmw=float(close_val),
            pred_return_pct=ret_pct,
            round_trip_fee=fee_pct / 100.0,
            return_source=return_source,
        )
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Traffic-Light Signal Logic (5-Day Momentum vs. 20-Day ML Outlook)
# ---------------------------------------------------------------------------
def _classify_signal_light(
    pred: dict[str, Any] | None,
    liquidity: dict[str, Any],
    sim: dict[str, Any] | None,
    tier: Literal[1, 2],
    fee_pct: float | None = None,
) -> dict[str, Any]:
    """Classify counter into a non-advisory traffic-light badge & multi-line explanation."""
    liq_level = str((liquidity or {}).get("level") or "NO_DATA")
    liq_badge = str((liquidity or {}).get("badge") or "NO DATA")
    zt_20d = (liquidity or {}).get("zero_trade_pct_20d")
    zt_txt = f"{float(zt_20d):.0f}% zero-trade over 20 sessions" if zt_20d is not None else "no recent volume data"
    sessions_since = (liquidity or {}).get("sessions_since_active")
    since_txt = (
        f"{int(sessions_since)} session(s) since active trade"
        if sessions_since is not None
        else "unknown recency"
    )

    if sim is not None:
        breakeven_pct: float | None = float(sim["breakeven_move_pct"])
    elif fee_pct is not None:
        breakeven_pct = _compute_breakeven_pct(fee_pct)
    else:
        breakeven_pct = None
    hurdle_txt = f"{breakeven_pct:.2f}%" if breakeven_pct is not None else "N/A"
    clears_fee_hurdle = bool(sim["clears_fee_hurdle"]) if sim is not None else False

    # 1. Untrained / Tier 2 counter — no ML prediction (red highlight)
    if tier != 1:
        explanation = (
            "The `PyTorch_GRU` model **did not train** on this LuSE security, so **no ML prediction or "
            "suggestions can be given** for this stock. This counter is included for full 24-company "
            "market visibility, observed EOD history (when loaded in SQLite), liquidity checks, and "
            "hypothetical ZMW fee simulation only.\n\n"
            f"**Liquidity & Fee Hurdle:** Liquidity is **{liq_badge}** ({zt_txt}; {since_txt}), "
            f"and the round-trip transaction fee hurdle is **{hurdle_txt}**."
        )
        return {
            "badge": "🔴 Untrained — No ML",
            "color": "red",
            "is_favourable": False,
            "ret_5d_pct": None,
            "explanation": explanation,
        }

    # Extract Tier 1 metrics when prediction succeeded
    pred_ok = pred is not None and pred.get("status") == "OK"
    ret_5d: float | None = None
    ret_5d_pct: float | None = None
    if pred_ok:
        assert pred is not None
        raw_r5 = (pred.get("latest_feature_row") or {}).get("ret_5d")
        if raw_r5 is not None and pd.notna(raw_r5) and math.isfinite(float(raw_r5)):
            ret_5d = float(raw_r5)
            ret_5d_pct = ret_5d * 100.0
    ret_5d_txt = f"{ret_5d_pct:+.2f}%" if ret_5d_pct is not None else "N/A"

    # 2. Tier 1 — High Liquidity Risk overrides outlook
    if liq_level == "HIGH_RISK":
        if pred_ok:
            assert pred is not None
            model_note = (
                f"Observed 5-day momentum is **{ret_5d_txt}**, while the 20-day `{pred['model_name']}` "
                f"point estimate is **{pred['pred_return_pct']:+.2f}%** "
                f"(up-probability **{pred['up_probability']:.1%}** vs. **{pred['chosen_confidence_threshold']:.0%}** gate; "
                f"fee hurdle **{hurdle_txt}**)."
            )
        else:
            model_note = "Insufficient trading sessions are available for a 20-day ML estimate."
        explanation = (
            f"**Liquidity Risk Override:** Trading is severely thin (**{liq_badge}** — {zt_txt}; {since_txt}). "
            "Stale closing prices and high exit risk override any short-term trend or 20-day ML forecast.\n\n"
            f"**Horizon Contrast:** {model_note}"
        )
        return {
            "badge": "🔴 High Liquidity Risk",
            "color": "red",
            "is_favourable": False,
            "ret_5d_pct": ret_5d_pct,
            "explanation": explanation,
        }

    # Fallback if Tier 1 lacks 15 sessions for sequence inference
    if not pred_ok:
        explanation = (
            "Fewer than the minimum sequence sessions are available for 20-day ML inference.\n\n"
            f"**Liquidity & Fee Hurdle:** Liquidity is **{liq_badge}** ({zt_txt}); "
            f"round-trip fee hurdle is **{hurdle_txt}**."
        )
        return {
            "badge": "⚪ Insufficient History",
            "color": "grey",
            "is_favourable": False,
            "ret_5d_pct": ret_5d_pct,
            "explanation": explanation,
        }

    assert pred is not None
    actionable = bool(pred.get("actionable", False))
    up_prob = float(pred["up_probability"])
    threshold = float(pred["chosen_confidence_threshold"])
    pred_return_pct = float(pred["pred_return_pct"])
    band_pct = float(pred["uncertainty_band_pct"])
    model_name = str(pred.get("model_name", inference.DEFAULT_MODEL_NAME))
    horizon_days = int(pred.get("horizon_days", 20))

    # 3. Tier 1 — Actionable AND clears round-trip fee hurdle
    if actionable and clears_fee_hurdle:
        explanation = (
            f"**{horizon_days}-Day ML Outlook:** `{model_name}` projects **{pred_return_pct:+.2f}%** "
            f"(±{band_pct:.2f}% validation MAE) with Platt-calibrated up-probability **{up_prob:.1%}**, "
            f"clearing the **≥{threshold:.0%}** confidence gate.\n\n"
            f"**Fee Hurdle & Liquidity:** The projected {horizon_days}-day return clears the **{hurdle_txt}** "
            f"round-trip fee breakeven under **{liq_badge}** conditions ({zt_txt}).\n\n"
            f"**5-Day Observed Momentum:** Recent 5-session price move is **{ret_5d_txt}** "
            f"(observed short-term trend; separate from the {horizon_days}-trading-day ML forecast)."
        )
        return {
            "badge": "🟢 Favourable (20d Outlook)",
            "color": "green",
            "is_favourable": True,
            "ret_5d_pct": ret_5d_pct,
            "explanation": explanation,
        }

    # 4. Tier 1 — Short-term 5-day momentum positive BUT 20-day outlook does NOT clear gate or fee hurdle
    if ret_5d is not None and ret_5d > 0.0:
        caution_reasons: list[str] = []
        if not actionable:
            caution_reasons.append(
                f"calibrated up-probability (**{up_prob:.1%}**) is below the **{threshold:.0%}** confidence gate"
            )
        if not clears_fee_hurdle:
            caution_reasons.append(
                f"projected {horizon_days}-day return (**{pred_return_pct:+.2f}%**) does not clear the "
                f"**{hurdle_txt}** round-trip fee hurdle"
            )
        reason_text = " and ".join(caution_reasons) or "20-day criteria are not met"
        explanation = (
            f"**5-Day Momentum vs. {horizon_days}-Day ML Caution:** Observed 5-session momentum is positive "
            f"(**{ret_5d_txt}**), **but** the {horizon_days}-day `{model_name}` outlook warrants caution because "
            f"{reason_text}.\n\n"
            f"**Fee Hurdle & Liquidity:** Round-trip breakeven hurdle is **{hurdle_txt}** under **{liq_badge}** "
            f"conditions ({zt_txt}). Short-term 5-day strength alone does not establish a fee-clearing 20-day move."
        )
        return {
            "badge": "🟡 5d Trend Up / 20d Caution",
            "color": "yellow",
            "is_favourable": False,
            "ret_5d_pct": ret_5d_pct,
            "explanation": explanation,
        }

    # 5. Tier 1 — Actionable probability but 20-day outlook below fee hurdle
    if actionable:
        explanation = (
            f"**{horizon_days}-Day ML Outlook vs. Fees:** Calibrated up-probability (**{up_prob:.1%}**) clears "
            f"the **≥{threshold:.0%}** confidence gate under **{liq_badge}** conditions, **but** the projected "
            f"{horizon_days}-day return (**{pred_return_pct:+.2f}%** ±{band_pct:.2f}% val MAE) falls below the "
            f"**{hurdle_txt}** round-trip fee hurdle.\n\n"
            f"**5-Day Observed Momentum:** Recent 5-session trend is **{ret_5d_txt}**. After LuSE brokerage and "
            "statutory levies, modelled upside is too narrow to break even."
        )
        return {
            "badge": "🟡 Modest 20d / Below Fees",
            "color": "yellow",
            "is_favourable": False,
            "ret_5d_pct": ret_5d_pct,
            "explanation": explanation,
        }

    # 6. Tier 1 — Otherwise (weak 20-day outlook and flat/negative 5-day trend)
    explanation = (
        f"**{horizon_days}-Day ML Outlook:** `{model_name}` calibrated up-probability (**{up_prob:.1%}**) "
        f"is below the **≥{threshold:.0%}** confidence gate, with a projected {horizon_days}-day return of "
        f"**{pred_return_pct:+.2f}%** (±{band_pct:.2f}% validation MAE).\n\n"
        f"**5-Day Momentum, Fees & Liquidity:** Observed 5-session trend is flat/negative (**{ret_5d_txt}**); "
        f"projected return is weighed against the **{hurdle_txt}** round-trip fee hurdle under **{liq_badge}** "
        f"conditions ({zt_txt})."
    )
    return {
        "badge": "🔴 Unfavourable (20d)",
        "color": "red",
        "is_favourable": False,
        "ret_5d_pct": ret_5d_pct,
        "explanation": explanation,
    }


_SIGNAL_SORT_ORDER: dict[str, int] = {
    "green": 0,
    "yellow": 1,
    "red": 2,
}


def _evaluate_entry_state(
    entry: dict[str, Any],
    budget_zmw: float,
    fee_pct: float,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    sim = _simulate_entry_for_budget(entry, budget_zmw=budget_zmw, fee_pct=fee_pct)
    signal = _classify_signal_light(
        pred=entry.get("pred"),
        liquidity=entry["liquidity"],
        sim=sim,
        tier=entry["tier"],
        fee_pct=fee_pct,
    )
    return sim, signal


def _rank_sort_key(
    item: tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]],
) -> tuple[Any, ...]:
    """Tier 1 ranked by GREEN->YELLOW->RED, pred_return_pct DESC, up_prob DESC; then Tier 2 by 5d trend DESC then alpha."""
    entry, _sim, signal = item
    ticker = str(entry["ticker"])
    if entry["tier"] == 1:
        sig_rank = _SIGNAL_SORT_ORDER.get(str(signal.get("color", "red")), 2)
        pred = entry.get("pred")
        pred_ok = pred is not None and pred.get("status") == "OK"
        if pred_ok:
            assert pred is not None
            pred_ret = float(pred["pred_return_pct"])
            up_prob = float(pred["up_probability"])
            has_pred = math.isfinite(pred_ret) and math.isfinite(up_prob)
        else:
            pred_ret = 0.0
            up_prob = 0.0
            has_pred = False
        return (
            0,
            sig_rank,
            0 if has_pred else 1,
            -pred_ret if has_pred else 0.0,
            -up_prob if has_pred else 0.0,
            0,
            0.0,
            ticker,
        )

    ret_5d = entry.get("ret_5d")
    has_ret_5d = (
        bool(entry.get("in_db"))
        and ret_5d is not None
        and not pd.isna(ret_5d)
        and math.isfinite(float(ret_5d))
    )
    ret_5d_val = float(ret_5d) if has_ret_5d else 0.0
    tier2_bucket = 0 if has_ret_5d else (1 if entry.get("in_db") else 2)
    return (
        1,
        9,
        0,
        0.0,
        0.0,
        tier2_bucket,
        -ret_5d_val if has_ret_5d else 0.0,
        ticker,
    )


def _evaluate_and_rank_entries(
    entries: list[dict[str, Any]],
    budget_zmw: float,
    fee_pct: float,
) -> list[tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]]:
    evaluated = [
        (entry, *_evaluate_entry_state(entry, budget_zmw=budget_zmw, fee_pct=fee_pct))
        for entry in entries
    ]
    evaluated.sort(key=_rank_sort_key)
    return evaluated


# ---------------------------------------------------------------------------
# URL query-param <-> session_state synchronization & callbacks
# ---------------------------------------------------------------------------
def _qp_get_str(key: str) -> str | None:
    raw = st.query_params.get(key)
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    if raw is None:
        return None
    text = str(raw).strip()
    return text if text else None


def _read_current_qp() -> tuple[str | None, str | None, str | None, str | None]:
    return (
        _qp_get_str("page"),
        _qp_get_str("ticker"),
        _qp_get_str("budget"),
        _qp_get_str("fee"),
    )


def _parse_bounded_float(
    raw: str | None,
    min_val: float,
    max_val: float,
    decimals: int,
) -> float | None:
    if raw is None:
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    clamped = max(min_val, min(max_val, val))
    return round(clamped, decimals)


def _resolve_entry_ticker(
    raw_ticker: str | None,
    entries: list[dict[str, Any]],
) -> str | None:
    if not raw_ticker:
        return None
    norm = str(raw_ticker).strip().upper()
    for entry in entries:
        if str(entry["ticker"]).upper() == norm:
            return str(entry["ticker"])
    canon = _normalize_canonical_ticker(norm)
    for entry in entries:
        if entry.get("canonical_ticker") == canon or norm in (entry.get("aliases") or ()):
            return str(entry["ticker"])
    return None


def _sync_state_from_query_params(entries: list[dict[str, Any]]) -> None:
    """Apply URL query params and pending row-click navigation before widgets instantiate."""
    current_qp = _read_current_qp()
    initialized = bool(st.session_state.get("_app_initialized", False))
    last_qp = st.session_state.get("_synced_qp")

    if (not initialized) or (current_qp != last_qp):
        qp_page, qp_ticker, qp_budget, qp_fee = current_qp

        if qp_page is not None:
            mapped_label = PAGE_SLUG_TO_LABEL.get(qp_page.lower())
            if mapped_label is not None:
                st.session_state["nav_page"] = mapped_label

        resolved_qp_ticker = _resolve_entry_ticker(qp_ticker, entries)
        if resolved_qp_ticker is not None:
            st.session_state["active_ticker"] = resolved_qp_ticker
            st.session_state["detail_ticker_selector"] = resolved_qp_ticker
            st.session_state["ticker_selector"] = resolved_qp_ticker

        parsed_budget = _parse_bounded_float(qp_budget, MIN_BUDGET_ZMW, MAX_BUDGET_ZMW, 2)
        if parsed_budget is not None:
            st.session_state["sim_budget_zmw"] = parsed_budget

        parsed_fee = _parse_bounded_float(qp_fee, MIN_FEE_PCT, MAX_FEE_PCT, 1)
        if parsed_fee is not None:
            st.session_state["sim_fee_pct"] = parsed_fee

        st.session_state["_app_initialized"] = True

    # Apply deferred single-row dataframe navigation safely before nav_page widget instantiates
    pending_ticker = st.session_state.pop("_pending_ticker", None)
    if pending_ticker is not None:
        resolved_pending = _resolve_entry_ticker(str(pending_ticker), entries)
        if resolved_pending is not None:
            st.session_state["active_ticker"] = resolved_pending
            st.session_state["detail_ticker_selector"] = resolved_pending
            st.session_state["ticker_selector"] = resolved_pending

    pending_page = st.session_state.pop("_pending_nav_page", None)
    if pending_page in NAV_PAGES:
        st.session_state["nav_page"] = pending_page

    # Ensure core nav state is valid before widgets render
    if st.session_state.get("nav_page") not in NAV_PAGES:
        st.session_state["nav_page"] = NAV_PAGES[0]

    valid_tickers = {str(e["ticker"]) for e in entries}
    if st.session_state.get("active_ticker") not in valid_tickers:
        st.session_state["active_ticker"] = None


def _extract_selected_rows(table_event: Any) -> list[int]:
    if table_event is None:
        return []
    sel = getattr(table_event, "selection", None)
    if sel is None and isinstance(table_event, dict):
        sel = table_event.get("selection")
    if sel is None:
        return []
    raw_rows = getattr(sel, "rows", None)
    if raw_rows is None and isinstance(sel, dict):
        raw_rows = sel.get("rows", [])
    if not raw_rows:
        return []
    return [int(r) for r in raw_rows]


def _write_query_params(
    page_slug: str,
    ticker: str | None,
    budget_zmw: float,
    fee_pct: float,
) -> None:
    desired: dict[str, str] = {
        "page": page_slug,
        "budget": f"{budget_zmw:.2f}",
        "fee": f"{fee_pct:.1f}",
    }
    if page_slug == "company" and ticker:
        desired["ticker"] = ticker

    current = {k: str(v) for k, v in st.query_params.items()}
    if current != desired:
        for old_key in list(st.query_params.keys()):
            if old_key not in desired:
                del st.query_params[old_key]
        for key, val in desired.items():
            if st.query_params.get(key) != val:
                st.query_params[key] = val

    st.session_state["_synced_qp"] = (
        desired.get("page"),
        desired.get("ticker"),
        desired.get("budget"),
        desired.get("fee"),
    )


def _on_snapshot_ticker_change() -> None:
    chosen = st.session_state.get("ticker_selector")
    if chosen:
        st.session_state["active_ticker"] = chosen
        st.session_state["detail_ticker_selector"] = chosen


def _on_open_company() -> None:
    chosen = st.session_state.get("ticker_selector") or st.session_state.get("active_ticker")
    if chosen:
        st.session_state["active_ticker"] = chosen
        st.session_state["detail_ticker_selector"] = chosen
    st.session_state["nav_page"] = "Company Details"


def _on_detail_ticker_change() -> None:
    chosen = st.session_state.get("detail_ticker_selector")
    if chosen:
        st.session_state["active_ticker"] = chosen
        st.session_state["ticker_selector"] = chosen


def _on_back_to_snapshot() -> None:
    st.session_state["nav_page"] = "Daily Market Snapshot"


def _on_inspect_ticker(ticker: str) -> None:
    st.session_state["active_ticker"] = ticker
    st.session_state["detail_ticker_selector"] = ticker
    st.session_state["ticker_selector"] = ticker
    st.session_state["nav_page"] = "Company Details"


# ---------------------------------------------------------------------------
# Reusable panels & charts
# ---------------------------------------------------------------------------
def _render_staleness_warning(staleness: dict[str, Any]) -> None:
    if staleness["data_age_days"] is not None and staleness["data_age_days"] > inference.STALE_DATA_DAYS:
        st.warning(
            f"**Dataset Staleness Notice:** Latest market session in the local database is "
            f"**{_fmt_date(staleness['as_of_date'])}** ({staleness['data_age_days']:,} days old). "
            f"All {staleness['horizon_days']}-session outlooks reflect market conditions as of "
            f"**{_fmt_date(staleness['as_of_date'])}** (horizon through "
            f"**{_fmt_date(staleness['horizon_end_date'])}**), not live intraday quotes."
        )


def _render_signal_banner(signal: dict[str, Any]) -> None:
    body = f"### {signal['badge']}\n\n{signal['explanation']}"
    color = signal["color"]
    if color == "green":
        st.success(body)
    elif color == "yellow":
        st.warning(body)
    elif color == "red":
        st.error(body)
    else:
        st.info(body)


def _render_liquidity_panel(liquidity: dict[str, Any]) -> None:
    level = liquidity["level"]
    badge = liquidity["badge"]
    msg = liquidity["message"]

    if level == "HIGH_RISK":
        st.error(f"**{badge}** — {msg}")
    elif level == "MODERATE_RISK":
        st.warning(f"**{badge}** — {msg}")
    elif level == "NORMAL":
        st.success(f"**{badge}** — {msg}")
    else:
        st.info(f"**{badge}** — {msg}")

    c1, c2, c3 = st.columns(3)
    window_n = liquidity.get("window_sessions", 0)
    c1.metric(
        f"Zero-Trade Share (Last {window_n} Sessions)",
        _fmt_pct(liquidity.get("zero_trade_pct_20d"), decimals=1),
    )
    sessions_since = liquidity.get("sessions_since_active")
    c2.metric(
        "Sessions Since Last Active Trade",
        "N/A" if sessions_since is None else f"{int(sessions_since):,}",
    )
    c3.metric(
        "250-Session Historical Median Zero-Trade %",
        _fmt_pct(liquidity.get("median_zero_trade_pct_250d"), decimals=1),
    )
    if liquidity.get("partial_window") and window_n > 0:
        st.caption(
            f"Note: Fewer than 20 sessions ({window_n}) are available; liquidity percentages reflect the available window."
        )


def _build_price_volume_figure(
    history_df: pd.DataFrame,
    ticker: str,
    window_choice: str,
    currency: str = "ZMW",
) -> go.Figure:
    work = history_df.copy().dropna(subset=["trade_date"]).sort_values("trade_date")
    work["ma_20"] = work["close_zmw"].rolling(20, min_periods=1).mean()

    if not work.empty and window_choice != "All":
        max_dt = work["trade_date"].max()
        offsets = {
            "6M": pd.DateOffset(months=6),
            "1Y": pd.DateOffset(years=1),
            "2Y": pd.DateOffset(years=2),
        }
        cutoff = max_dt - offsets[window_choice]
        sliced = work.loc[work["trade_date"] >= cutoff]
        view = sliced if not sliced.empty else work
    else:
        view = work

    is_usd = str(currency).strip().upper() == "USD"
    ccy_label = "USD" if is_usd else "ZMW"
    price_hover = "$%{y:,.2f} USD" if is_usd else "K%{y:,.2f}"
    trace_mode = "lines+markers" if len(view) <= 5 else "lines"

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.06,
        row_heights=[0.70, 0.30],
        subplot_titles=(
            f"{ticker} Closing Price ({ccy_label}) & 20-Session Moving Average",
            "Daily Volume (Shares)",
        ),
    )

    fig.add_trace(
        go.Scatter(
            x=view["trade_date"],
            y=view["close_zmw"],
            mode=trace_mode,
            name=f"Close ({ccy_label})",
            line={"color": "#38BDF8", "width": 2},
            marker={"size": 8, "color": "#38BDF8"},
            hovertemplate=f"Date: %{{x|%Y-%m-%d}}<br>Close: {price_hover}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    if len(view) > 1:
        fig.add_trace(
            go.Scatter(
                x=view["trade_date"],
                y=view["ma_20"],
                mode=trace_mode,
                name="20-Day MA",
                line={"color": "#F59E0B", "width": 1.6, "dash": "dash"},
                marker={"size": 6, "color": "#F59E0B"},
                hovertemplate=f"Date: %{{x|%Y-%m-%d}}<br>20d MA: {price_hover}<extra></extra>",
            ),
            row=1,
            col=1,
        )

    vol_series = view["volume"].fillna(0.0)
    bar_colors = ["#10B981" if v > 0 else "#334155" for v in vol_series]
    fig.add_trace(
        go.Bar(
            x=view["trade_date"],
            y=vol_series,
            name="Volume",
            marker_color=bar_colors,
            hovertemplate="Date: %{x|%Y-%m-%d}<br>Volume: %{y:,.0f} shares<extra></extra>",
        ),
        row=2,
        col=1,
    )

    # Merge contiguous zero-trade sessions into shaded vertical spans
    zero_mask = (vol_series <= 0.0).to_numpy()
    dates_list = view["trade_date"].to_list()
    shapes: list[dict[str, Any]] = []
    run_start: pd.Timestamp | None = None
    for idx, is_zero in enumerate(zero_mask):
        if is_zero and run_start is None:
            run_start = dates_list[idx]
        elif not is_zero and run_start is not None:
            run_end = dates_list[idx - 1]
            shapes.append(
                {
                    "type": "rect",
                    "xref": "x2",
                    "yref": "paper",
                    "x0": (run_start - pd.Timedelta(hours=12)).isoformat(),
                    "x1": (run_end + pd.Timedelta(hours=12)).isoformat(),
                    "y0": 0.0,
                    "y1": 1.0,
                    "fillcolor": "rgba(245, 158, 11, 0.16)",
                    "line": {"width": 0},
                    "layer": "below",
                }
            )
            run_start = None
    if run_start is not None and dates_list:
        run_end = dates_list[-1]
        shapes.append(
            {
                "type": "rect",
                "xref": "x2",
                "yref": "paper",
                "x0": (run_start - pd.Timedelta(hours=12)).isoformat(),
                "x1": (run_end + pd.Timedelta(hours=12)).isoformat(),
                "y0": 0.0,
                "y1": 1.0,
                "fillcolor": "rgba(245, 158, 11, 0.16)",
                "line": {"width": 0},
                "layer": "below",
            }
        )

    if shapes:
        fig.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="markers",
                marker={"size": 10, "symbol": "square", "color": "rgba(245, 158, 11, 0.40)"},
                name="Zero-Trade Session (Shaded)",
            ),
            row=1,
            col=1,
        )

    fig.update_yaxes(title_text=f"Price ({ccy_label})", gridcolor="rgba(148, 163, 184, 0.16)", row=1, col=1)
    fig.update_yaxes(title_text="Shares", gridcolor="rgba(148, 163, 184, 0.16)", row=2, col=1)
    fig.update_xaxes(title_text="Trading Date", gridcolor="rgba(148, 163, 184, 0.16)", row=2, col=1)
    fig.update_layout(
        height=480,
        margin={"l": 16, "r": 16, "t": 44, "b": 16},
        hovermode="x unified",
        paper_bgcolor="rgba(0, 0, 0, 0)",
        plot_bgcolor="rgba(19, 41, 75, 0.45)",
        font={"color": "#F1F5F9"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.05, "xanchor": "left", "x": 0.0},
        shapes=shapes,
    )
    return fig


def _build_snapshot_dataframe(
    ranked_items: list[tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]],
    budget_zmw: float,
    fee_pct: float,
) -> tuple[pd.DataFrame, list[str]]:
    columns = [
        "Stock Details",
        "Company",
        "Close Price",
        "Volume",
        "5d Trend (%)",
        "20d ML Outlook",
        "Up Prob (20d)",
        "Liquidity",
        "Shares @ Budget",
        "Est. Net P/L",
    ]
    rows: list[dict[str, Any]] = []
    row_colors: list[str] = []

    for entry, sim, signal in ranked_items:
        ticker = entry["ticker"]
        tier = entry["tier"]
        currency = str(entry.get("currency", "ZMW")).strip().upper()
        pred = entry.get("pred")
        tier1_ok = tier == 1 and pred is not None and pred.get("status") == "OK"

        ret_5d_val = entry.get("ret_5d")
        ret_5d_str = (
            f"{float(ret_5d_val) * 100.0:+.2f}%"
            if ret_5d_val is not None and not pd.isna(ret_5d_val) and math.isfinite(float(ret_5d_val))
            else "—"
        )

        if tier1_ok:
            assert pred is not None
            outlook_str = f"{float(pred['pred_return_pct']):+.2f}%"
            up_prob_str = f"{float(pred['up_probability']) * 100.0:.1f}%"
            net_pl_str = _fmt_signed_zmw(sim["net_profit_zmw"]) if sim is not None else "—"
        elif tier == 1:
            outlook_str = "—"
            up_prob_str = "—"
            net_pl_str = "—"
        else:
            outlook_str = "Untrained — No ML"
            up_prob_str = ""
            net_pl_str = "No ML Suggestion"

        detail_url = f"/?page=company&ticker={ticker}&budget={budget_zmw:.2f}&fee={fee_pct:.1f}"
        rows.append(
            {
                "Stock Details": detail_url,
                "Company": entry["company_name"],
                "Close Price": _fmt_price(entry["latest_close_zmw"], currency=currency, na_text="—"),
                "Volume": entry["latest_volume"],
                "5d Trend (%)": ret_5d_str,
                "20d ML Outlook": outlook_str,
                "Up Prob (20d)": up_prob_str,
                "Liquidity": _compact_liquidity_label(entry["liquidity"]),
                "Shares @ Budget": int(sim["whole_shares"]) if sim is not None else None,
                "Est. Net P/L": net_pl_str,
            }
        )

        sig_color = str(signal.get("color", "red"))
        if tier != 1 or sig_color not in ("green", "yellow"):
            row_colors.append("red")
        else:
            row_colors.append(sig_color)

    snap_df = pd.DataFrame(rows, columns=columns)
    for num_col in ("Volume", "Shares @ Budget"):
        snap_df[num_col] = pd.to_numeric(snap_df[num_col], errors="coerce").astype("float64")
    return snap_df, row_colors


def _style_snapshot_dataframe(
    snap_df: pd.DataFrame,
    row_colors: list[str],
) -> Any:
    """Embed row-level signal colors directly across all cells via pandas.Styler."""
    def _apply_row_style(row: pd.Series) -> list[str]:
        idx = int(row.name)
        color_key = row_colors[idx] if 0 <= idx < len(row_colors) else "red"
        css = SIGNAL_ROW_STYLES.get(color_key, SIGNAL_ROW_STYLES["red"])
        return [css] * len(row)

    return (
        snap_df.style
        .apply(_apply_row_style, axis=1)
        .format(
            {
                "Volume": "{:,.0f}",
                "Shares @ Budget": "{:,.0f}",
            },
            na_rep="—",
        )
    )


# ---------------------------------------------------------------------------
# View 1 — Daily Market Snapshot (Homepage, ?page=snapshot)
# ---------------------------------------------------------------------------
def _render_snapshot_page(
    ranked_items: list[tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]],
    budget_zmw: float,
    fee_pct: float,
    staleness: dict[str, Any],
) -> None:
    st.caption(
        "Educational 24-company LuSE market snapshot — not licensed investment advice. "
        "Click any ticker hyperlink or select a row to open its Company Details page."
    )
    _render_staleness_warning(staleness)

    if not ranked_items:
        st.info("No LuSE counters are currently available.")
        return

    all_entries = [item[0] for item in ranked_items]
    all_tickers = [e["ticker"] for e in all_entries]
    tier1_items = [item for item in ranked_items if item[0]["tier"] == 1]
    untrained_items = [item for item in ranked_items if item[0]["tier"] != 1]

    favourable_count = sum(1 for _e, _sim, sig in tier1_items if sig["is_favourable"])
    normal_liq_count = sum(1 for e in all_entries if e["liquidity"].get("level") == "NORMAL")
    in_db_count = sum(1 for e in all_entries if e.get("in_db"))

    # Top KPI strip
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "LuSE Listed Counters",
        f"{len(all_entries):,}",
        delta=f"{len(tier1_items)} Tier 1 (ML) · {len(untrained_items)} Untrained",
        delta_color="off",
    )
    k2.metric(
        "Favourable (Green) Today",
        f"{favourable_count:,}",
        delta=f"of {len(tier1_items)} Tier 1 ML counters",
        delta_color="off",
    )
    k3.metric(
        "Normal Liquidity Counters",
        f"{normal_liq_count:,}",
        delta=f"of {in_db_count} loaded in SQLite",
        delta_color="off",
    )
    k4.metric(
        "Simulated Budget",
        _fmt_zmw(budget_zmw),
        delta=f"{fee_pct:.1f}% round-trip fee",
        delta_color="off",
    )

    # Filter bar directly above the snapshot table
    flt_search, flt_tier = st.columns([1.8, 1.8])
    with flt_search:
        search_query = st.text_input(
            "Search ticker or company",
            value="",
            placeholder="Filter by ticker, alias, or company (e.g. ZANACO, ZNCO, CEC, Sugar)...",
            key="snapshot_search",
        )
    with flt_tier:
        tier_filter = st.radio(
            "Filter by tier",
            options=list(TIER_FILTER_OPTIONS),
            index=0,
            horizontal=True,
            key="snapshot_tier_filter",
        )

    # Compact embedded row-color key right above the table
    st.markdown(
        """
        <div style="display:flex;flex-wrap:wrap;gap:0.5rem;align-items:center;margin:0.2rem 0 0.55rem 0;font-size:0.84rem;">
            <span style="color:#CBD5E1;font-weight:600;">Embedded Row Signal Key:</span>
            <span style="background:#DCFCE7;color:#14532D;padding:2px 8px;border-radius:4px;font-weight:600;">Green: Favourable 20d ML (Clears Gate &amp; Fees)</span>
            <span style="background:#FEF3C7;color:#78350F;padding:2px 8px;border-radius:4px;font-weight:600;">Amber: Caution (5d Up / 20d Weak or Below Fees)</span>
            <span style="background:#FEE2E2;color:#7F1D1D;padding:2px 8px;border-radius:4px;font-weight:600;">Red: Unfavourable / High Liquidity Risk OR Untrained (No ML)</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    filtered_items = ranked_items
    if tier_filter == "Tier 1 (ML Core)":
        filtered_items = tier1_items
    elif tier_filter == "Untrained / Tier 2":
        filtered_items = untrained_items

    q = search_query.strip().lower()
    if q:
        filtered_items = [
            item
            for item in filtered_items
            if q in item[0]["ticker"].lower()
            or q in item[0]["company_name"].lower()
            or any(q in alias.lower() for alias in (item[0].get("aliases") or ()))
        ]

    snap_df, row_colors = _build_snapshot_dataframe(filtered_items, budget_zmw=budget_zmw, fee_pct=fee_pct)
    if snap_df.empty:
        st.info("No LuSE counters match the current search filter.")
    else:
        styled_df = _style_snapshot_dataframe(snap_df, row_colors)
        table_ver = int(st.session_state.get("_snapshot_table_ver", 0))
        table_key = "snapshot_table" if table_ver == 0 else f"snapshot_table_{table_ver}"
        table_event = st.dataframe(
            styled_df,
            width="stretch",
            height=min(920, 42 + 35 * len(snap_df)),
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key=table_key,
            column_config={
                "Stock Details": st.column_config.LinkColumn(
                    "Stock Details",
                    display_text=r"ticker=([A-Z0-9-]+)",
                ),
                "Volume": st.column_config.NumberColumn("Volume", format="%d"),
                "Shares @ Budget": st.column_config.NumberColumn("Shares @ Budget", format="%d"),
            },
        )
        selected_rows = _extract_selected_rows(table_event)
        if selected_rows:
            row_idx = selected_rows[0]
            if 0 <= row_idx < len(filtered_items):
                chosen_ticker = str(filtered_items[row_idx][0]["ticker"])
                st.session_state["_pending_ticker"] = chosen_ticker
                st.session_state["_pending_nav_page"] = "Company Details"
                st.session_state["_snapshot_table_ver"] = table_ver + 1
                st.rerun()

    # Persistent disclaimer directly under the Snapshot table
    st.warning(
        "**Untrained Stock & Model Coverage Disclaimer:** The `PyTorch_GRU` model was trained exclusively "
        "on the 8 Tier 1 ML counters (`CEC`, `ZANACO`, `SCBL`, `ZAMBEEF`, `CHIL`, `PUMA`, `ZSUG`, `ATEL`). "
        "For all 16 remaining LuSE companies highlighted in light red, **the model did not train on those "
        "stocks and no ML prediction or suggestions can be given** — they are listed for complete 24-company "
        "market visibility, observed EOD history (where loaded in SQLite), liquidity checks, and whole-share "
        "ZMW fee math only. Educational decision support only — not licensed investment advice under Zambia's "
        "*Securities Act No. 41 of 2016* (amended *Act No. 21 of 2022*)."
    )

    # Compact "Open Full Company Page" bar directly below the disclaimer
    active_ticker = st.session_state.get("active_ticker")
    if active_ticker not in all_tickers:
        active_ticker = all_tickers[0]
    if (
        "ticker_selector" not in st.session_state
        or st.session_state["ticker_selector"] not in all_tickers
    ):
        st.session_state["ticker_selector"] = active_ticker

    with st.container(border=True):
        st.markdown("**Open Full Company Page**")
        sel_col, btn_col = st.columns([2.2, 1.0])
        with sel_col:
            st.selectbox(
                "Select a LuSE counter",
                options=all_tickers,
                key="ticker_selector",
                on_change=_on_snapshot_ticker_change,
                label_visibility="collapsed",
            )
        with btn_col:
            st.button(
                "View Full Details",
                key="btn_open_company",
                type="primary",
                on_click=_on_open_company,
            )


# ---------------------------------------------------------------------------
# View 2 — Full Company Details Page (?page=company&ticker=CEC)
# ---------------------------------------------------------------------------
def _render_fee_breakdown_section(
    entry: dict[str, Any],
    selected_ticker: str,
    tier: Literal[1, 2],
    pred: dict[str, Any] | None,
    budget_zmw: float,
    fee_pct: float,
    heading: str,
) -> None:
    """Render the Full ZMW Whole-Share Fee Breakdown (placed in Row 1 Right)."""
    currency = str(entry.get("currency", "ZMW")).strip().upper()
    is_usd = currency == "USD"

    st.markdown(heading)
    close_val = entry.get("latest_close_zmw")
    if close_val is None or close_val <= 0.0:
        st.info("Valid closing price history is required to compute a whole-share fee breakdown.")
        return

    if is_usd:
        st.warning(
            f"**USD Currency Note:** `{selected_ticker}` trades on the LuSE in **US Dollars** "
            f"({_fmt_price(close_val, currency)}/share), whereas the top-right Budget Simulator is in "
            "**Zambian Kwacha (ZMW)**. Live ZMW/USD FX conversion is not included here — figures below "
            "illustrate whole-share fee math treating your entered amount as a nominal USD-equivalent budget; "
            "confirm prevailing ZMW/USD exchange rates with a SEC-licensed Zambian broker."
        )

    use_model_return = tier == 1 and pred is not None and pred.get("status") == "OK"
    if use_model_return:
        assert pred is not None
        sim_return_pct = float(pred["pred_return_pct"])
        return_source: Literal["model", "hypothetical"] = "model"
    else:
        return_source = "hypothetical"
        sim_return_pct = float(
            st.slider(
                "Hypothetical 20-Session Price Change (%) — User assumption — not a forecast",
                min_value=-99.0,
                max_value=200.0,
                value=5.0,
                step=1.0,
                format="%.1f%%",
                key="tier2_hyp_return",
            )
        )
        st.caption(
            "User assumption — not a forecast. Hypothetical inputs are never stored in SQLite "
            "and never generate an investment recommendation."
        )

    try:
        sim = inference.simulate_zmw_investment(
            budget_zmw=budget_zmw,
            share_price_zmw=float(close_val),
            pred_return_pct=sim_return_pct,
            round_trip_fee=fee_pct / 100.0,
            return_source=return_source,
        )
    except ValueError as exc:
        st.error(f"Simulation input error: {exc}")
        return

    fmt_amt = lambda val: _fmt_price(val, currency=currency)
    fmt_signed = lambda val: _fmt_signed_price(val, currency=currency)

    if is_usd:
        st.markdown(
            f"Illustrative USD-equivalent whole-share fee breakdown for **{selected_ticker}** using "
            f"**{fmt_amt(sim['budget_zmw'])}** (nominal equivalent of {_fmt_zmw(budget_zmw)}) at "
            f"**{fmt_amt(sim['share_price_zmw'])}**/share ({fee_pct:.1f}% round-trip fee):"
        )
    else:
        st.markdown(
            f"Whole-share fee simulation for **{selected_ticker}** using your top-right budget of "
            f"**{_fmt_zmw(sim['budget_zmw'])}** (`{sim['budget_band']}`) at "
            f"**{_fmt_zmw(sim['share_price_zmw'])}**/share ({fee_pct:.1f}% round-trip fee):"
        )

    if sim["affordable"]:
        st.success(sim["message"])
    else:
        unaffordable_msg = (
            f"Budget is below the minimum cost of 1 share plus entry fees "
            f"({fmt_amt(sim['min_required_zmw'])} required)."
            if is_usd
            else sim["message"]
        )
        st.warning(unaffordable_msg)

    if sim["verdict_allowed"]:
        if sim["clears_fee_hurdle"]:
            st.info(
                f"Projected 20-session return ({sim['pred_return_pct']:+.2f}%) clears the "
                f"**{sim['breakeven_move_pct']:.4f}%** round-trip fee breakeven hurdle."
            )
        else:
            st.warning(
                f"Projected 20-session return ({sim['pred_return_pct']:+.2f}%) does not clear the "
                f"**{sim['breakeven_move_pct']:.4f}%** round-trip fee breakeven hurdle."
            )
    else:
        st.info(
            f"Hypothetical return ({sim['pred_return_pct']:+.2f}%) compared against "
            f"**{sim['breakeven_move_pct']:.4f}%** round-trip fee breakeven "
            "(user assumption — not a forecast)."
        )

    s1, s2, s3 = st.columns(3)
    s1.metric("Whole Shares Affordable", f"{sim['whole_shares']:,}")
    s2.metric("Total Entry Spent", fmt_amt(sim["total_spent_zmw"]))
    s3.metric("Unused Cash", fmt_amt(sim["unused_cash_zmw"]))

    breakdown = pd.DataFrame(
        [
            {"Item": "Budget Band", "Value": str(sim["budget_band"])},
            {"Item": "Simulated Budget" + (" (USD-equiv.)" if is_usd else ""), "Value": fmt_amt(sim["budget_zmw"])},
            {"Item": "Entry Share Price", "Value": fmt_amt(sim["share_price_zmw"])},
            {"Item": "Min. Cost for 1 Share (incl. fee)", "Value": fmt_amt(sim["min_required_zmw"])},
            {"Item": "Round-Trip Fee Rate", "Value": f"{sim['round_trip_fee'] * 100.0:.2f}%"},
            {"Item": "Required Breakeven Move", "Value": f"{sim['breakeven_move_pct']:.4f}%"},
            {"Item": "Gross Share Cost", "Value": fmt_amt(sim["gross_entry_cost_zmw"])},
            {"Item": "Entry Transaction Fee", "Value": fmt_amt(sim["entry_fee_zmw"])},
            {"Item": "Projected Exit Share Price", "Value": fmt_amt(sim["projected_exit_price_zmw"])},
            {"Item": "Gross Exit Value", "Value": fmt_amt(sim["gross_exit_value_zmw"])},
            {"Item": "Exit Transaction Fee", "Value": fmt_amt(sim["exit_fee_zmw"])},
            {"Item": "Total Estimated Fees", "Value": fmt_amt(sim["total_fees_zmw"])},
            {"Item": "Net Exit Value", "Value": fmt_amt(sim["net_exit_value_zmw"])},
            {"Item": "Projected Net Profit / Loss", "Value": fmt_signed(sim["net_profit_zmw"])},
            {"Item": "Projected Net Return", "Value": f"{sim['net_return_pct']:+.2f}%"},
        ]
    )
    st.dataframe(breakdown, width="stretch", hide_index=True)
    st.caption(
        "Micro-budget note (K5/K10+): LuSE equities trade in whole shares only, and some Zambian "
        "stockbrokers apply a flat minimum ticket commission in addition to percentage levies "
        "(SEC, LuSE, CSD). " + sim["settlement_note"]
    )


def _render_company_details_page(
    snapshot_entries: list[dict[str, Any]],
    budget_zmw: float,
    fee_pct: float,
    artifacts: dict[str, Any],
    db_path_str: str,
    staleness: dict[str, Any],
) -> None:
    if not snapshot_entries:
        st.info("No LuSE counters are currently loaded in the local SQLite database.")
        return

    entry_by_ticker = {e["ticker"]: e for e in snapshot_entries}
    all_tickers = [e["ticker"] for e in snapshot_entries]

    active_ticker = st.session_state.get("active_ticker")
    if active_ticker not in entry_by_ticker:
        active_ticker = all_tickers[0]
        st.session_state["active_ticker"] = active_ticker

    if (
        "detail_ticker_selector" not in st.session_state
        or st.session_state["detail_ticker_selector"] not in all_tickers
    ):
        st.session_state["detail_ticker_selector"] = active_ticker

    # Top action bar: Back button + quick counter switcher
    back_col, switch_col = st.columns([1.4, 2.0])
    with back_col:
        st.button(
            "← Back to Daily Market Snapshot",
            key="btn_back_snapshot",
            on_click=_on_back_to_snapshot,
        )
    with switch_col:
        selected_ticker = st.selectbox(
            "Switch LuSE Counter",
            options=all_tickers,
            key="detail_ticker_selector",
            on_change=_on_detail_ticker_change,
        )

    entry = entry_by_ticker[selected_ticker]
    tier: Literal[1, 2] = entry["tier"]
    currency = str(entry.get("currency", "ZMW")).strip().upper()
    liquidity = entry["liquidity"]
    pred = entry.get("pred")
    graduation = entry.get("graduation")
    history_df = _fetch_entry_history(tuple(entry.get("db_tickers") or ()), tier, db_path_str)

    # Prominent Regulatory & Educational Disclaimer right at the top of Company Details
    st.info(
        "**Regulatory & Educational Disclaimer:** This application is an academic decision-support "
        "prototype for educational analysis only — it is **not** licensed buy/sell advice, a securities "
        "recommendation, or brokerage execution under Zambia's *Securities Act No. 41 of 2016* "
        "(as amended by *Act No. 21 of 2022*). Always consult a SEC-licensed Zambian stockbroker before "
        "placing any order on the Lusaka Securities Exchange (LuSE). Compliant with Zambia's "
        "*Data Protection Act No. 3 of 2021* (no user accounts required; zero personally identifiable "
        "information is collected or stored)."
    )
    _render_staleness_warning(staleness)

    st.subheader(f"{selected_ticker} — {entry['company_name']}")
    isin_part = f"ISIN: **{entry['isin']}** · " if entry.get("isin") else ""
    st.caption(
        f"Sector: **{entry['sector']}** · Board Tier: **{entry['board_tier']}** · "
        f"{isin_part}Currency: **{currency}** · "
        f"**{'Tier 1 (ML Forecast Enabled)' if tier == 1 else 'Untrained / Tier 2 (No ML Forecast)'}** · "
        f"Latest session: **{entry['latest_date'] or 'N/A'}** ({entry['sessions_count']:,} sessions loaded)"
    )

    # Prominent red warning banner on ANY untrained company's detail page
    if tier != 1:
        st.error(
            f"**Untrained Security — No ML Prediction or Suggestions:** The `PyTorch_GRU` model "
            f"**did not train** on **{selected_ticker} ({entry['company_name']})**, so **no ML prediction "
            "or suggestions can be given** for this stock. This page displays descriptive LuSE information, "
            "observed EOD history (when available in SQLite), dynamic liquidity risk, and hypothetical "
            "whole-share fee math only."
        )

    # Base simulation for Signal & Fee Hurdle card
    base_sim, signal = _evaluate_entry_state(entry, budget_zmw=budget_zmw, fee_pct=fee_pct)
    breakeven_pct = (
        float(base_sim["breakeven_move_pct"])
        if base_sim is not None
        else _compute_breakeven_pct(fee_pct)
    )

    # =========================================================================
    # ROW 1: Left = 1. Signal/Observed Summary | Right = 2. Drivers + Fee Calc
    # =========================================================================
    row1_left, row1_right = st.columns([1.05, 1.0], gap="medium")

    with row1_left:
        with st.container(border=True):
            if tier == 1:
                st.markdown("#### 1. Signal & Horizon Breakdown")
                _render_signal_banner(signal)

                if history_df.empty:
                    st.info(f"No EOD price history is available for **{selected_ticker}**.")
                else:
                    assert pred is not None
                    if pred["status"] != "OK":
                        st.warning(
                            f"Insufficient trading history for **{selected_ticker}**: "
                            f"{pred['rows_available']} session(s) available, but at least "
                            f"{artifacts['seq_len']} sessions are required for `{artifacts['model_name']}` inference."
                        )
                    else:
                        for warn_msg in pred.get("warnings", []):
                            st.warning(warn_msg)

                        threshold = float(pred["chosen_confidence_threshold"])
                        ret_5d_pct = (
                            float(entry["ret_5d"]) * 100.0
                            if entry.get("ret_5d") is not None
                            else signal.get("ret_5d_pct")
                        )

                        h1, h2 = st.columns(2)
                        h1.metric(
                            "Observed 5-Day Momentum (ret_5d)",
                            _fmt_pct(ret_5d_pct, decimals=2, signed=True),
                            delta="Recent observed move",
                            delta_color="off",
                        )
                        h2.metric(
                            f"{pred['horizon_days']}-Day {pred['model_name']} Forecast",
                            _fmt_pct(pred["pred_return_pct"], decimals=2, signed=True),
                            delta=f"±{pred['uncertainty_band_pct']:.2f}% (val MAE)",
                            delta_color="off",
                            help=(
                                f"Plausible range: {pred['band_low_pct']:+.2f}% to {pred['band_high_pct']:+.2f}% "
                                f"(±val_mae from {pred['model_name']})."
                            ),
                        )

                        h3, h4 = st.columns(2)
                        h3.metric(
                            "Platt-Calibrated Up-Probability",
                            f"{pred['up_probability']:.1%}",
                            delta=f"Gate: ≥{threshold:.0%}",
                            delta_color="normal" if pred["up_probability"] >= threshold else "off",
                        )
                        hurdle_delta = (
                            "Clears fee hurdle"
                            if (base_sim is not None and base_sim["clears_fee_hurdle"])
                            else "Below fee hurdle"
                        )
                        h4.metric(
                            f"Round-Trip Fee Hurdle ({fee_pct:.1f}%)",
                            _fmt_pct(breakeven_pct, decimals=2),
                            delta=hurdle_delta if base_sim is not None else "N/A",
                            delta_color="normal"
                            if (base_sim is not None and base_sim["clears_fee_hurdle"])
                            else "off",
                        )

                        st.caption(
                            f"**Horizon Note:** The `{pred['model_name']}` ML model forecasts the "
                            f"**{pred['horizon_days']}-trading-day horizon** "
                            f"(estimated range **{pred['band_low_pct']:+.2f}% to {pred['band_high_pct']:+.2f}%**, "
                            f"point estimate **{pred['pred_return_pct']:+.2f}%** ± **{pred['uncertainty_band_pct']:.2f}%** val MAE), "
                            "whereas the **5-day indicator (`ret_5d`)** reflects observed short-term momentum only."
                        )
                        st.progress(
                            min(1.0, max(0.0, float(pred["up_probability"]))),
                            text=(
                                f"Platt-calibrated {pred['horizon_days']}-day up-probability: "
                                f"{pred['up_probability']:.1%} (confidence gate: ≥{threshold:.0%})"
                            ),
                        )
            else:
                st.markdown("#### 1. Observed Market Summary & ML Readiness")
                if history_df.empty:
                    st.info(
                        f"No EOD price history is currently loaded in the local SQLite database for "
                        f"**{selected_ticker}** (displayed from the 24-company LuSE registry)."
                    )
                else:
                    t1, t2 = st.columns(2)
                    t1.metric(
                        f"Latest Close ({currency})",
                        _fmt_price(entry.get("latest_close_zmw"), currency=currency),
                    )
                    latest_vol = entry.get("latest_volume")
                    t2.metric(
                        "Latest Volume (Shares)",
                        "N/A" if latest_vol is None else f"{int(latest_vol):,}",
                    )

                    t3, t4 = st.columns(2)
                    t3.metric(
                        "Observed 5-Day Momentum",
                        _fmt_pct(
                            float(entry["ret_5d"]) * 100.0 if entry.get("ret_5d") is not None else None,
                            decimals=2,
                            signed=True,
                        ),
                    )
                    t4.metric(
                        f"Round-Trip Fee Hurdle ({fee_pct:.1f}%)",
                        _fmt_pct(breakeven_pct, decimals=2),
                    )

                st.markdown("**ML Graduation Readiness Checklist (Live Read-Only Diagnostic)**")
                live_grad = (
                    graduation
                    if graduation is not None
                    else db.evaluate_ml_graduation(history_df, selected_ticker)
                )
                if live_grad["eligible"]:
                    st.info(
                        f"**{selected_ticker}** currently satisfies the quantitative screening thresholds for "
                        "future offline retraining. Untrained counters are never routed directly into the live Tier 1 GRU model."
                    )
                else:
                    st.info(f"**{selected_ticker}** does not currently qualify for offline ML retraining:")

                gc1, gc2 = st.columns(2)
                gc1.metric("Sessions Available Since 2019-03-14", f"{live_grad['sessions_available']:,}")
                recent_zt = live_grad.get("zero_trade_share_recent")
                gc2.metric(
                    "Recent 120-Session Zero-Trade Share",
                    "N/A" if recent_zt is None else f"{recent_zt * 100.0:.1f}%",
                )
                check_rows = [
                    {
                        "Status": "PASS" if chk["passed"] else "FAIL",
                        "Criterion": str(chk["check"]),
                        "Observed Detail": str(chk["detail"]),
                    }
                    for chk in live_grad.get("checks", [])
                ]
                st.dataframe(pd.DataFrame(check_rows), width="stretch", hide_index=True)

    with row1_right:
        if tier == 1:
            with st.container(border=True):
                st.markdown("#### 2. Top 4 Plain-English Drivers")
                if pred is not None and pred.get("status") == "OK":
                    st.caption(
                        "Ranked by global permutation importance across continuous market indicators "
                        "(ticker IDs excluded) and evaluated on the latest imputed & winsorized session."
                    )
                    drivers = pred.get("drivers", [])
                    for row_idx in range(0, len(drivers), 2):
                        cols = st.columns(2)
                        for col_idx, driver in enumerate(drivers[row_idx : row_idx + 2]):
                            with cols[col_idx]:
                                with st.container(border=True):
                                    badge_txt = "▲ Supportive" if driver["is_positive"] else "▼ Cautionary"
                                    val_txt = _fmt_driver_value(driver["feature"], driver.get("latest_value"))
                                    st.markdown(f"**{driver['label']}** — `{badge_txt}`")
                                    if driver.get("summary"):
                                        st.write(driver["summary"])
                                    meta_parts = [f"Latest reading: **{val_txt}**"]
                                    if driver.get("explanation"):
                                        meta_parts.append(driver["explanation"])
                                    st.caption(" · ".join(meta_parts))
                else:
                    st.info("Plain-English model drivers require at least 15 sessions of Tier 1 price history.")

            with st.container(border=True):
                _render_fee_breakdown_section(
                    entry=entry,
                    selected_ticker=selected_ticker,
                    tier=tier,
                    pred=pred,
                    budget_zmw=budget_zmw,
                    fee_pct=fee_pct,
                    heading="#### Full ZMW Whole-Share Fee Breakdown",
                )
        else:
            with st.container(border=True):
                _render_fee_breakdown_section(
                    entry=entry,
                    selected_ticker=selected_ticker,
                    tier=tier,
                    pred=pred,
                    budget_zmw=budget_zmw,
                    fee_pct=fee_pct,
                    heading="#### 2. Full ZMW Whole-Share Fee Breakdown",
                )

    # =========================================================================
    # ROW 2: Full-width Interactive Dual-Panel Plotly Chart (Section 3)
    # =========================================================================
    st.divider()
    st.markdown("#### 3. Interactive Price, 20-Day MA & Volume Chart")
    if history_df.empty:
        st.info("No price history loaded to chart.")
    else:
        window_choice = st.radio(
            "Chart Horizon",
            options=["6M", "1Y", "2Y", "All"],
            index=1,
            horizontal=True,
            key="chart_window_choice",
        )
        fig = _build_price_volume_figure(
            history_df,
            selected_ticker,
            window_choice,
            currency=currency,
        )
        st.plotly_chart(fig, width="stretch")
        if len(history_df) == 1:
            st.caption(
                "Currently displaying the latest seeded LuSE Daily Stock Data snapshot (1 session). "
                "Add multi-day historical EOD CSV rows and re-run `scripts/seed_non_ml_stocks.py` "
                "to populate full time-series lines and 5-day momentum."
            )
        else:
            st.caption(
                "Amber vertical shading highlights zero-trade sessions (volume = 0 shares), "
                "where the closing price carried forward without executed trades."
            )

    # =========================================================================
    # ROW 3: Left = 4. Dynamic Liquidity Risk | Right = 5. Valuation & Filings
    # =========================================================================
    st.divider()
    row3_left, row3_right = st.columns(2, gap="medium")

    with row3_left:
        with st.container(border=True):
            st.markdown("#### 4. Dynamic Liquidity Risk Assessment")
            _render_liquidity_panel(liquidity)

    with row3_right:
        with st.container(border=True):
            st.markdown("#### 5. Broker Valuation Ratios & Point-in-Time Corporate Filings")
            if history_df.empty:
                st.info("No valuation ratios or corporate filings are available for this counter.")
            else:
                latest = history_df.sort_values("trade_date").iloc[-1]
                v1, v2 = st.columns(2)
                v1.metric(
                    f"Latest Close ({currency})",
                    _fmt_price(latest.get("close_zmw"), currency=currency),
                )
                v2.metric("Broker P/E Ratio", _fmt_num(latest.get("pe_ratio"), decimals=2, suffix="x"))

                v3, v4 = st.columns(2)
                v3.metric("Broker P/B Ratio", _fmt_num(latest.get("pb_ratio"), decimals=2, suffix="x"))
                v4.metric("Broker Dividend Yield", _fmt_pct(latest.get("div_yield"), decimals=2))

                st.caption(
                    "Point-in-time corporate filings (`published_date <= trade_date`) are display-only "
                    "informational disclosures and never enter the `PyTorch_GRU` ML feature vector."
                )
                pub_date = latest.get("published_date")
                days_since = latest.get("days_since_filing")
                if pd.isna(pub_date) or pd.isna(days_since):
                    st.info(
                        "No point-in-time corporate filings are loaded in the database for this counter "
                        "as of the latest trade date (displaying broker bulletin valuation ratios only)."
                    )
                else:
                    days_int = int(float(days_since))
                    if float(days_since) > 365.0:
                        st.warning(
                            f"Filing >365 days old ({days_int:,} days since published date {_fmt_date(pub_date)} "
                            f"as of {_fmt_date(latest.get('trade_date'))}). Treat filing-derived ratios with caution."
                        )
                    f1, f2 = st.columns(2)
                    f1.metric("Period End Date", _fmt_date(latest.get("period_end_date")))
                    f2.metric("Published Date", _fmt_date(pub_date))

                    f3, f4 = st.columns(2)
                    f3.metric("Filing Age (Days)", f"{days_int:,}")
                    f4.metric("Filing-Derived Live P/E", _fmt_num(latest.get("live_pe"), decimals=2, suffix="x"))

                    g1, g2, g3 = st.columns(3)
                    g1.metric("EPS (ZMW)", _fmt_zmw(latest.get("eps_zmw")))
                    g2.metric("DPS (ZMW)", _fmt_zmw(latest.get("dps_zmw")))
                    g3.metric("Live Div. Yield", _fmt_pct(latest.get("live_div_yield"), decimals=2))

                    g4, g5 = st.columns(2)
                    g4.metric("Revenue (ZMW)", _fmt_zmw(latest.get("revenue_zmw"), decimals=0))
                    g5.metric(
                        "Net Profit / NAV",
                        f"{_fmt_zmw(latest.get('net_profit_zmw'), decimals=0)} / {_fmt_zmw(latest.get('nav_per_share_zmw'))}",
                    )


# ---------------------------------------------------------------------------
# View 3 — Compare 2 Stocks (?page=compare)
# ---------------------------------------------------------------------------
def _summarize_entry_for_comparison(
    entry: dict[str, Any],
    budget_zmw: float,
    fee_pct: float,
) -> tuple[dict[str, str], dict[str, Any]]:
    tier = entry["tier"]
    pred = entry.get("pred")
    tier1_ok = tier == 1 and pred is not None and pred.get("status") == "OK"
    liq = entry["liquidity"]
    sim, signal = _evaluate_entry_state(entry, budget_zmw=budget_zmw, fee_pct=fee_pct)

    currency = str(entry.get("currency", "ZMW")).strip().upper()
    ret_5d_val = entry.get("ret_5d")
    ret_5d_str = f"{float(ret_5d_val) * 100.0:+.2f}%" if ret_5d_val is not None else "—"

    if sim is not None:
        shares_str = f"{sim['whole_shares']:,} (min {_fmt_zmw(sim['min_required_zmw'])})"
        breakeven_str = f"{sim['breakeven_move_pct']:.4f}%"
        unused_str = _fmt_zmw(sim["unused_cash_zmw"])
    elif currency == "USD":
        shares_str = "USD-quoted (FX required)"
        breakeven_str = f"{_compute_breakeven_pct(fee_pct):.4f}%"
        unused_str = "USD-quoted"
    else:
        shares_str = "N/A"
        breakeven_str = f"{_compute_breakeven_pct(fee_pct):.4f}%"
        unused_str = "N/A"

    if tier1_ok:
        assert pred is not None
        up_prob_str = f"{float(pred['up_probability']) * 100.0:.1f}%"
        outlook_str = f"{float(pred['pred_return_pct']):+.2f}% (±{float(pred['uncertainty_band_pct']):.2f}%)"
        net_pl_str = _fmt_signed_zmw(sim["net_profit_zmw"]) if sim is not None else "—"
        hurdle_str = ("Yes" if sim["clears_fee_hurdle"] else "No") if sim is not None else "—"
    elif tier == 1:
        up_prob_str = "—"
        outlook_str = "—"
        net_pl_str = "—"
        hurdle_str = "—"
    else:
        up_prob_str = ""
        outlook_str = "Untrained — No ML"
        net_pl_str = "No ML Suggestion"
        hurdle_str = "—"

    sessions_since = liq.get("sessions_since_active")
    summary = {
        "Company": entry["company_name"],
        "Sector": entry["sector"],
        "DSS Tier": "Tier 1 (ML Core)" if tier == 1 else "Untrained / Tier 2 (No ML)",
        "Latest Trade Date": entry["latest_date"] or "N/A",
        "Latest Close": _fmt_price(entry.get("latest_close_zmw"), currency=currency),
        "Latest Volume": "N/A" if entry.get("latest_volume") is None else f"{int(entry['latest_volume']):,}",
        "Outlook Status": signal["badge"],
        "5d Observed Trend": ret_5d_str,
        "20d ML Outlook": outlook_str,
        "Calibrated Up Prob": up_prob_str,
        f"Whole Shares @ {_fmt_zmw(budget_zmw)}": shares_str,
        "Unused Cash": unused_str,
        f"Fee Breakeven ({fee_pct:.1f}%)": breakeven_str,
        "Clears Fee Hurdle": hurdle_str,
        "Est. Net P/L": net_pl_str,
        "Liquidity Status": str(liq["badge"]),
        "Zero-Trade % (20d)": _fmt_pct(liq.get("zero_trade_pct_20d"), decimals=1),
        "Sessions Since Trade": "N/A" if sessions_since is None else f"{int(sessions_since):,}",
        "Broker P/E Ratio": _fmt_num(entry.get("pe_ratio"), decimals=2, suffix="x"),
        "Broker P/B Ratio": _fmt_num(entry.get("pb_ratio"), decimals=2, suffix="x"),
        "Broker Div. Yield": _fmt_pct(entry.get("div_yield"), decimals=2),
    }
    return summary, signal


def _render_compare_page(
    snapshot_entries: list[dict[str, Any]],
    budget_zmw: float,
    fee_pct: float,
    staleness: dict[str, Any],
) -> None:
    st.subheader("Compare 2 Stocks Side by Side")
    st.caption(
        f"Outlook status, whole-share affordability, fee breakeven, and Tier 1 net P/L use your active "
        f"top-right budget of **{_fmt_zmw(budget_zmw)}** at a **{fee_pct:.1f}%** round-trip fee. "
        "Educational comparison only — not licensed investment advice."
    )
    _render_staleness_warning(staleness)

    all_tickers = [e["ticker"] for e in snapshot_entries]
    if len(all_tickers) < 2:
        st.info("At least two allowed ZMW counters are needed for side-by-side comparison.")
        return

    entry_by_ticker = {e["ticker"]: e for e in snapshot_entries}
    col_left, col_right = st.columns(2)
    with col_left:
        ticker_a = st.selectbox(
            "Stock A",
            options=all_tickers,
            index=0,
            key="compare_ticker_a",
        )
    with col_right:
        ticker_b = st.selectbox(
            "Stock B",
            options=all_tickers,
            index=1,
            key="compare_ticker_b",
        )

    summary_a, signal_a = _summarize_entry_for_comparison(entry_by_ticker[ticker_a], budget_zmw, fee_pct)
    summary_b, signal_b = _summarize_entry_for_comparison(entry_by_ticker[ticker_b], budget_zmw, fee_pct)

    card_a, card_b = st.columns(2)
    with card_a:
        with st.container(border=True):
            st.markdown(f"**{ticker_a}** — {entry_by_ticker[ticker_a]['company_name']}")
            _render_signal_banner(signal_a)
            st.button(
                f"Open {ticker_a} Full Details",
                key="btn_compare_open_a",
                on_click=_on_inspect_ticker,
                args=(ticker_a,),
            )
    with card_b:
        with st.container(border=True):
            st.markdown(f"**{ticker_b}** — {entry_by_ticker[ticker_b]['company_name']}")
            _render_signal_banner(signal_b)
            st.button(
                f"Open {ticker_b} Full Details",
                key="btn_compare_open_b",
                on_click=_on_inspect_ticker,
                args=(ticker_b,),
            )

    col_a_label = f"{ticker_a} (A)" if ticker_a == ticker_b else ticker_a
    col_b_label = f"{ticker_b} (B)" if ticker_a == ticker_b else ticker_b
    rows = [
        {
            "Metric": metric_name,
            col_a_label: summary_a[metric_name],
            col_b_label: summary_b[metric_name],
        }
        for metric_name in summary_a
    ]
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


# ---------------------------------------------------------------------------
# View 4 — Model Benchmarks & Methodology (?page=benchmarks)
# ---------------------------------------------------------------------------
def _render_benchmarks_page(artifacts: dict[str, Any]) -> None:
    st.subheader("Model Benchmarks & Methodology")
    st.caption(
        "Transparent offline walk-forward benchmark metrics, active model configuration, and "
        "non-advisory signal methodology for the LuSE Decision Support System."
    )

    b1, b2, b3, b4 = st.columns(4)
    b1.metric("Production Model", str(artifacts["model_name"]))
    b2.metric(
        "Validation / Test ROC AUC",
        f"{_fmt_num(artifacts.get('val_roc_auc'), 4)} / {_fmt_num(artifacts.get('test_roc_auc'), 4)}",
    )
    b3.metric(
        "Validation MAE (20d Return)",
        _fmt_pct(float(artifacts["val_mae"]) * 100.0, decimals=2),
    )
    b4.metric(
        "Confidence Gate",
        f"≥{float(artifacts['chosen_confidence_threshold']):.0%}",
        delta=f"Train cutoff: {artifacts.get('train_end') or 'N/A'}",
        delta_color="off",
    )

    st.caption(
        f"Architecture: `{artifacts['model_name']}` · Sequence window: **{artifacts['seq_len']}** sessions · "
        f"Forecast horizon: **{artifacts['horizon_days']}** trading days · Locked Tier 1 ZMW universe: "
        f"{', '.join(db.LOCKED_TICKERS)}."
    )

    st.divider()
    st.markdown("#### Offline Walk-Forward Model Comparison")
    benchmark_df = _load_benchmark_results(str(BENCHMARK_CSV_PATH))
    if benchmark_df is None or benchmark_df.empty:
        st.warning(f"Benchmark table not found at `{BENCHMARK_CSV_PATH}`.")
    else:
        st.caption("Loaded live from `data/benchmark_results.csv`.")
        st.dataframe(benchmark_df, width="stretch", hide_index=True)

    st.divider()
    st.markdown("#### Decision-Support Methodology & Guardrails")
    m_left, m_right = st.columns(2)
    with m_left:
        with st.container(border=True):
            st.markdown("**24-Company LuSE Universe & Leakage Prevention**")
            st.markdown(
                "- **Tier 1 (8 ML Core Counters):** Ranked first and routed to the exported "
                "`PyTorch_GRU` multi-task network (Platt-calibrated up-probability + 20-day return estimate).\n"
                "- **Untrained / Tier 2 (16 Remaining LuSE Counters):** Displayed for full 24-company market "
                "visibility using alias normalization; the model did not train on these stocks so no ML "
                "prediction or suggestions are produced (observed history where loaded, liquidity, and ZMW fee math only).\n"
                "- **Strict Feature Isolation:** Only 14 continuous broker-EOD indicators and 8 ticker "
                "one-hot slots enter the 22-feature tensor; point-in-time corporate filings are display-only."
            )
    with m_right:
        with st.container(border=True):
            st.markdown("**Embedded Row Color & Fee Hurdle Rules**")
            st.markdown(
                "- **Light Green (`#DCFCE7`):** Tier 1 counter clears the Platt confidence gate, "
                "is not High Liquidity Risk, and its 20-day forecast clears the active round-trip fee hurdle.\n"
                "- **Light Amber (`#FEF3C7`):** Tier 1 caution — observed 5-session momentum is positive "
                "while the 20-day outlook does not clear the gate/fees, or the confidence gate is cleared "
                "but modelled 20-day return falls below round-trip fees.\n"
                "- **Light Red (`#FEE2E2`):** Tier 1 Unfavourable 20-day outlook or High Liquidity Risk "
                "override, **and** all 16 untrained LuSE companies (no ML prediction or suggestions)."
            )

    st.info(
        "**Governance & Compliance:** Strictly non-advisory academic decision support under Zambia's "
        "*Securities Act No. 41 of 2016* (amended *Act No. 21 of 2022*) and *Data Protection Act No. 3 of 2021* "
        "(zero PII collected; LuSE trades settle on a T+3 cycle)."
    )


# ---------------------------------------------------------------------------
# Main application entrypoint
# ---------------------------------------------------------------------------
def main() -> None:
    # Hide the left sidebar completely for an uncluttered investor-facing layout
    st.markdown(
        """
        <style>
            [data-testid="stSidebar"],
            [data-testid="collapsedControl"] {
                display: none !important;
            }
            .block-container {
                padding-top: 1.5rem;
                padding-bottom: 2.0rem;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    db_path_str = str(db.resolve_db_path())
    _init_database(db_path_str)
    artifacts = _load_model_artifacts()

    global_dates = _get_global_trading_dates(db_path_str)
    max_global_date = global_dates.max() if len(global_dates) else None
    staleness = inference.compute_data_staleness(
        max_global_date,
        horizon_days=int(artifacts["horizon_days"]),
    )

    # Precompute 24-company market snapshot once per DB state (cached via @st.cache_data)
    base_entries = _build_market_snapshot_base(db_path_str, _artifacts=artifacts)

    # Sync URL query params and any deferred row-click navigation before instantiating top widgets
    _sync_state_from_query_params(base_entries)

    # --- Persistent Top Navigation Banner & Top-Right Budget Simulator -------
    header_left, header_right = st.columns([2.15, 1.05])

    with header_left:
        st.title("LuSE Market Snapshot & Decision Support")
        nav_col, meta_col = st.columns([1.3, 1.7])
        with nav_col:
            nav_page = st.selectbox(
                "Navigate",
                options=list(NAV_PAGES),
                key="nav_page",
                label_visibility="collapsed",
            )
        with meta_col:
            if staleness["as_of_date"] is not None:
                st.caption(
                    f"Latest session: **{_fmt_date(staleness['as_of_date'])}** · "
                    f"{staleness['horizon_days']}-day outlook through "
                    f"**{_fmt_date(staleness['horizon_end_date'])}** · `{artifacts['model_name']}`"
                )

    with header_right:
        with st.container(border=True):
            st.markdown("**Budget Simulator**")
            budget_kwargs: dict[str, Any] = {
                "min_value": MIN_BUDGET_ZMW,
                "max_value": MAX_BUDGET_ZMW,
                "step": 50.0,
                "format": "%.2f",
                "key": "sim_budget_zmw",
            }
            if "sim_budget_zmw" not in st.session_state:
                budget_kwargs["value"] = DEFAULT_BUDGET_ZMW
            budget_zmw = float(st.number_input("Simulate Budget (ZMW)", **budget_kwargs))

            fee_kwargs: dict[str, Any] = {
                "min_value": MIN_FEE_PCT,
                "max_value": MAX_FEE_PCT,
                "step": 0.1,
                "format": "%.1f%%",
                "key": "sim_fee_pct",
            }
            if "sim_fee_pct" not in st.session_state:
                fee_kwargs["value"] = DEFAULT_FEE_PCT
            fee_pct = float(st.slider("Round-Trip Fee (%)", **fee_kwargs))

            band_text = (
                "K5 micro-budget"
                if budget_zmw < inference.MICRO_BUDGET_THRESHOLD_ZMW
                else "K10+ standard"
            )
            st.caption(f"Band: **{band_text}** · Whole shares only · T+3 settlement")

    # Rank all 24 counters dynamically under active budget & fee settings
    ranked_items = _evaluate_and_rank_entries(
        base_entries,
        budget_zmw=budget_zmw,
        fee_pct=fee_pct,
    )
    ranked_entries = [item[0] for item in ranked_items]
    ranked_tickers = [str(e["ticker"]) for e in ranked_entries]

    if ranked_tickers and st.session_state.get("active_ticker") not in ranked_tickers:
        st.session_state["active_ticker"] = ranked_tickers[0]

    # Sync active route, ticker, budget & fee back to st.query_params
    page_slug = PAGE_LABEL_TO_SLUG.get(nav_page, "snapshot")
    active_ticker = st.session_state.get("active_ticker")
    _write_query_params(
        page_slug=page_slug,
        ticker=active_ticker if isinstance(active_ticker, str) else None,
        budget_zmw=budget_zmw,
        fee_pct=fee_pct,
    )

    st.divider()

    # --- Route to Active View ------------------------------------------------
    if nav_page == "Company Details":
        _render_company_details_page(
            snapshot_entries=ranked_entries,
            budget_zmw=budget_zmw,
            fee_pct=fee_pct,
            artifacts=artifacts,
            db_path_str=db_path_str,
            staleness=staleness,
        )
    elif nav_page == "Compare 2 Stocks":
        _render_compare_page(
            snapshot_entries=ranked_entries,
            budget_zmw=budget_zmw,
            fee_pct=fee_pct,
            staleness=staleness,
        )
    elif nav_page == "Model Benchmarks & Methodology":
        _render_benchmarks_page(artifacts=artifacts)
    else:
        _render_snapshot_page(
            ranked_items=ranked_items,
            budget_zmw=budget_zmw,
            fee_pct=fee_pct,
            staleness=staleness,
        )


if __name__ == "__main__":
    main()
