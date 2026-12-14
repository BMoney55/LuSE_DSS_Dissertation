"""Automated verification suite for the LuSE DSS prototype (PROTOTYPE_SPEC.md Section 5).

Covers:
1. Anti-leakage & view integrity (same-day match, tie-breaking, exact EOD row-count parity)
2. Legacy migration & validation (view replacement, 0-row migration, non-empty RuntimeError)
3. Two-Tier routing & ticker validation
4. ML graduation diagnostic edge cases
5. Preprocessing alignment & corporate-filings tensor invariance
6. Deterministic GRU inference & Platt calibration math
7. Plain-English drivers (exact top_n, zero ticker_* leakage, positive/negative copy)
8. Session-based liquidity boundary checks
9. K5/K10+ ZMW whole-share fee math & finiteness checks
10. Validated CSV importers (corporate_financials & eod_prices via io.BytesIO)
11. Optional Colab parity test (skipped cleanly if models/parity_fixture.csv is absent)
12. Streamlit AppTest smoke test against an isolated temporary DB copy
13. Non-ML seeding script idempotency, alias normalization & Tier 1 lock
14. Offline LuSE EOD scraper tests (#tablepress-3, dedup, WAL flush, dry-run)
15. Integrity & supply-chain security controls (price-jump quarantine & safe PyTorch deserialization)
"""

from __future__ import annotations

import io
import math
import shutil
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import torch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import db, inference  # noqa: E402

REAL_DB = ROOT / "data" / "luse_dss.db"
MODELS_DIR = ROOT / "models"
PARITY_PATH = MODELS_DIR / "parity_fixture.csv"


# ---------------------------------------------------------------------------
# Fixtures & helpers
# ---------------------------------------------------------------------------
@pytest.fixture
def tmp_db(tmp_path: Path) -> Path:
    dst = tmp_path / "luse_dss_test.db"
    shutil.copy2(REAL_DB, dst)
    db.init_db(dst)
    return dst


@pytest.fixture(scope="module")
def artifacts() -> dict:
    return inference.load_artifacts(MODELS_DIR)


@pytest.fixture
def app_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import streamlit as st

    dst = tmp_path / "luse_dss_app_smoke.db"
    shutil.copy2(REAL_DB, dst)
    monkeypatch.setenv("LUSE_DSS_DB", str(dst))
    st.cache_data.clear()
    st.cache_resource.clear()
    yield dst
    st.cache_data.clear()
    st.cache_resource.clear()


def _create_base_eod_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE eod_prices (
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
                UNIQUE (ticker, trade_date)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO eod_prices
            (ticker, trade_date, close_zmw, volume, turnover_zmw, pe_ratio, pb_ratio, div_yield, source_file)
            VALUES ('CEC', '2024-01-02', 10.50, 1000, 10500.0, 8.2, 1.4, 5.1, 'seed.csv')
            """
        )
        conn.commit()
    finally:
        conn.close()


def _make_volume_history(volumes: list[float], start: str = "2024-01-01") -> pd.DataFrame:
    dates = pd.bdate_range(start=start, periods=len(volumes))
    return pd.DataFrame(
        {
            "trade_date": dates,
            "close_zmw": np.full(len(volumes), 10.0, dtype=np.float64),
            "volume": np.asarray(volumes, dtype=np.float64),
        }
    )


# ---------------------------------------------------------------------------
# 1. Anti-leakage & view integrity
# ---------------------------------------------------------------------------
def test_anti_leakage_and_view_integrity(tmp_path: Path) -> None:
    dst = tmp_path / "luse_leakage.db"
    shutil.copy2(REAL_DB, dst)

    with sqlite3.connect(dst) as conn:
        pre_eod_count = conn.execute("SELECT COUNT(*) FROM eod_prices").fetchone()[0]

    db.init_db(dst)

    with sqlite3.connect(dst) as conn:
        post_eod_count = conn.execute("SELECT COUNT(*) FROM eod_prices").fetchone()[0]
        meta_rows = conn.execute(
            "SELECT ticker, ml_eligible FROM ticker_metadata ORDER BY ticker"
        ).fetchall()
    assert post_eod_count == pre_eod_count
    assert {r[0] for r in meta_rows if r[1] == 1} == set(db.LOCKED_TICKERS)

    hist_before = db.fetch_ticker_history("CEC", tier=1, db_path=dst)
    assert not hist_before.empty
    assert hist_before.attrs["fundamentals_mode"] == "BROKER_RATIOS_ONLY"
    assert hist_before["published_date"].isna().all()
    assert hist_before["days_since_filing"].isna().all()
    expected_rows = len(hist_before)

    d1 = hist_before["trade_date"].iloc[50].strftime("%Y-%m-%d")
    d2 = hist_before["trade_date"].iloc[150].strftime("%Y-%m-%d")
    d3 = hist_before["trade_date"].iloc[250].strftime("%Y-%m-%d")

    csv_payload = io.BytesIO(
        (
            "ticker,period_end_date,published_date,report_type,revenue_zmw,net_profit_zmw,eps_zmw,dps_zmw,nav_per_share_zmw,source_doc\n"
            f"CEC,{d1},{d2},FY,1000000,200000,2.00,0.50,8.00,fy_a.pdf\n"
            f"CEC,{d2},{d3},HY,1200000,260000,2.50,0.60,9.00,hy_b.pdf\n"
        ).encode("utf-8")
    )
    res = db.import_corporate_financials_csv(csv_payload, db_path=dst)
    assert res == {"inserted_rows": 2, "replaced_rows": 0, "tickers_updated": ["CEC"]}

    hist_after = db.fetch_ticker_history("CEC", tier=1, db_path=dst)
    assert len(hist_after) == expected_rows
    assert hist_after.attrs["fundamentals_mode"] == "PUBLISHED_FILINGS_ACTIVE"

    d2_ts = pd.Timestamp(d2)
    d3_ts = pd.Timestamp(d3)

    before_d2 = hist_after.loc[hist_after["trade_date"] < d2_ts]
    assert before_d2["published_date"].isna().all()

    same_day = hist_after.loc[hist_after["trade_date"] == d2_ts]
    assert len(same_day) == 1
    assert same_day["published_date"].iloc[0] == d2_ts
    assert same_day["eps_zmw"].iloc[0] == pytest.approx(2.00)
    assert same_day["days_since_filing"].iloc[0] == pytest.approx(0.0)

    mid_slice = hist_after.loc[(hist_after["trade_date"] > d2_ts) & (hist_after["trade_date"] < d3_ts)]
    assert (mid_slice["published_date"] == d2_ts).all()
    assert (mid_slice["eps_zmw"] == 2.00).all()

    after_d3 = hist_after.loc[hist_after["trade_date"] >= d3_ts]
    assert (after_d3["published_date"] == d3_ts).all()
    assert (after_d3["eps_zmw"] == 2.50).all()


def test_view_tie_breaking_prevents_row_multiplication(tmp_path: Path) -> None:
    """Even if a legacy corporate_financials table lacks UNIQUE(ticker, published_date),
    the view must return strictly one row per EOD session (highest filing_id wins)."""
    scratch = tmp_path / "tie_break.db"
    _create_base_eod_db(scratch)

    with sqlite3.connect(scratch) as conn:
        conn.execute(
            """
            CREATE TABLE corporate_financials (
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
                source_doc        TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO corporate_financials
            (ticker, period_end_date, published_date, report_type, eps_zmw, source_doc)
            VALUES
                ('CEC', '2023-12-31', '2024-01-02', 'FY', 1.11, 'first.pdf'),
                ('CEC', '2023-12-31', '2024-01-02', 'FY', 2.22, 'revised.pdf')
            """
        )
        conn.commit()

    db.init_db(scratch)
    hist = db.fetch_ticker_history("CEC", tier=1, db_path=scratch)
    assert len(hist) == 1
    assert hist["eps_zmw"].iloc[0] == pytest.approx(2.22)


# ---------------------------------------------------------------------------
# 2. Legacy migration & validation
# ---------------------------------------------------------------------------
def test_legacy_view_and_empty_financials_migration(tmp_path: Path) -> None:
    scratch = tmp_path / "legacy_empty.db"
    _create_base_eod_db(scratch)

    with sqlite3.connect(scratch) as conn:
        conn.execute(
            "CREATE TABLE corporate_financials (id INTEGER PRIMARY KEY, ticker TEXT, legacy_val REAL)"
        )
        conn.execute("CREATE VIEW v_eod_with_fundamentals AS SELECT ticker FROM eod_prices")
        conn.commit()

    db.init_db(scratch)

    with sqlite3.connect(scratch) as conn:
        cf_cols = {row[1] for row in conn.execute("PRAGMA table_info(corporate_financials)").fetchall()}
        view_cols = {row[1] for row in conn.execute("PRAGMA table_info(v_eod_with_fundamentals)").fetchall()}
    assert cf_cols == db.REQUIRED_FINANCIALS_COLUMNS
    assert {"ticker", "trade_date", "eps_zmw", "published_date", "nav_per_share_zmw"}.issubset(view_cols)


def test_non_empty_mismatched_financials_raises_without_modifying_data(tmp_path: Path) -> None:
    scratch = tmp_path / "legacy_nonempty.db"
    _create_base_eod_db(scratch)

    with sqlite3.connect(scratch) as conn:
        conn.execute(
            "CREATE TABLE corporate_financials (id INTEGER PRIMARY KEY, ticker TEXT, legacy_val REAL)"
        )
        conn.execute("INSERT INTO corporate_financials (id, ticker, legacy_val) VALUES (1, 'CEC', 99.5)")
        conn.commit()

    with pytest.raises(RuntimeError, match="Non-empty corporate_financials"):
        db.init_db(scratch)

    with sqlite3.connect(scratch) as conn:
        rows = conn.execute("SELECT id, ticker, legacy_val FROM corporate_financials").fetchall()
    assert rows == [(1, "CEC", 99.5)]


def test_missing_db_fails_loudly(tmp_path: Path) -> None:
    missing = tmp_path / "never_created.db"
    with pytest.raises(sqlite3.OperationalError):
        db.init_db(missing)
    assert not missing.exists()


# ---------------------------------------------------------------------------
# 3. Two-Tier routing & ticker validation
# ---------------------------------------------------------------------------
def test_two_tier_ticker_validation(tmp_db: Path) -> None:
    for ticker in db.LOCKED_TICKERS:
        assert db.validate_ticker(ticker, tier=1) == ticker
        assert db.validate_ticker(f"  {ticker.lower()}  ", tier=1) == ticker

    assert db.validate_ticker("dczm", tier=2) == "DCZM"
    with pytest.raises(ValueError):
        db.validate_ticker("DCZM", tier=1)

    bad_tickers = [
        *db.EXCLUDED_TICKERS,
        "REIZUSD",
        "TESTUSD",
        "CEC'; DROP TABLE eod_prices;--",
        "CEC OR 1=1",
        "",
        "   ",
        "A",
        "ABCDEFGHIJKLM",
    ]
    for bad in bad_tickers:
        with pytest.raises(ValueError):
            db.validate_ticker(bad, tier=1)
        with pytest.raises(ValueError):
            db.validate_ticker(bad, tier=2)

    with pytest.raises(ValueError):
        db.validate_ticker(12345, tier=2)  # type: ignore[arg-type]

    avail = db.get_available_tickers(tmp_db)
    assert avail["tier1"] == list(db.LOCKED_TICKERS)


# ---------------------------------------------------------------------------
# 4. ML graduation gate
# ---------------------------------------------------------------------------
def test_ml_graduation_edge_cases(tmp_db: Path, artifacts: dict) -> None:
    res_empty = db.evaluate_ml_graduation(pd.DataFrame(), "DCZM")
    assert res_empty["eligible"] is False
    assert res_empty["sessions_available"] == 0
    assert len(res_empty["reasons"]) >= 2

    df_249 = _make_volume_history([100.0] * 249, start="2020-01-01")
    res_249 = db.evaluate_ml_graduation(df_249, "DCZM")
    assert res_249["eligible"] is False
    assert res_249["sessions_available"] == 249

    # Exactly 250 sessions and exactly 60.0% zero-trade in trailing 120 (72 / 120) -> eligible
    vols_60 = [100.0] * 130 + [0.0] * 72 + [100.0] * 48
    df_60 = _make_volume_history(vols_60, start="2020-01-01")
    res_60 = db.evaluate_ml_graduation(df_60, "DCZM")
    assert res_60["eligible"] is True
    assert res_60["reasons"] == []

    # 73 / 120 = 60.83% > 60% -> ineligible
    vols_61 = [100.0] * 130 + [0.0] * 73 + [100.0] * 47
    df_61 = _make_volume_history(vols_61, start="2020-01-01")
    res_61 = db.evaluate_ml_graduation(df_61, "DCZM")
    assert res_61["eligible"] is False
    assert any("illiquid" in r.lower() or "limit" in r.lower() for r in res_61["reasons"])

    # USD ticker always rejected even with abundant liquid sessions
    res_usd = db.evaluate_ml_graduation(df_60, "REIZUSD")
    assert res_usd["eligible"] is False

    # Tier 2 ticker must never route into run_inference()
    with pytest.raises(ValueError):
        inference.run_inference(df_60, "DCZM", artifacts)


# ---------------------------------------------------------------------------
# 5. Preprocessing & corporate-filings invariance
# ---------------------------------------------------------------------------
def test_preprocessing_and_filings_invariance(tmp_db: Path, artifacts: dict) -> None:
    fl = artifacts["feature_list"]
    cb = artifacts["clip_bounds"]
    scaler = artifacts["scaler"]

    assert len(fl["continuous_features"]) == 14
    assert len(fl["passthrough_features"]) == 8
    assert len(fl["active_features"]) == 22
    assert fl["continuous_features"] == cb["continuous_cols"]
    assert scaler.n_features_in_ == 14

    hist_clean = db.fetch_ticker_history("CEC", tier=1, db_path=tmp_db)
    feat_clean = inference.compute_features(hist_clean, "CEC", fl)
    tensor_clean = inference.build_sequence_tensor(feat_clean, cb, scaler, fl)
    assert tuple(tensor_clean.shape) == (1, 15, 22)
    assert tensor_clean.dtype == torch.float32
    assert torch.isfinite(tensor_clean).all()

    # Load corporate filings for CEC and verify tensor is bit-for-bit identical
    d_pub = hist_clean["trade_date"].iloc[-30].strftime("%Y-%m-%d")
    d_end = hist_clean["trade_date"].iloc[-60].strftime("%Y-%m-%d")
    csv_payload = io.BytesIO(
        (
            "ticker,period_end_date,published_date,report_type,revenue_zmw,net_profit_zmw,eps_zmw,dps_zmw,nav_per_share_zmw,source_doc\n"
            f"CEC,{d_end},{d_pub},FY,999999999,500000000,50.0,10.0,120.0,huge_filing.pdf\n"
        ).encode("utf-8")
    )
    db.import_corporate_financials_csv(csv_payload, db_path=tmp_db)

    hist_with_filings = db.fetch_ticker_history("CEC", tier=1, db_path=tmp_db)
    assert hist_with_filings.attrs["fundamentals_mode"] == "PUBLISHED_FILINGS_ACTIVE"
    assert hist_with_filings["eps_zmw"].notna().any()

    feat_with_filings = inference.compute_features(hist_with_filings, "CEC", fl)
    tensor_with_filings = inference.build_sequence_tensor(feat_with_filings, cb, scaler, fl)
    assert torch.equal(tensor_clean, tensor_with_filings)


# ---------------------------------------------------------------------------
# 6. Deterministic inference & Platt math
# ---------------------------------------------------------------------------
def test_deterministic_inference_and_platt_math(tmp_db: Path, artifacts: dict) -> None:
    assert inference.platt_calibrate(raw_logit=0.25, platt_coef=2.0, platt_intercept=-0.5) == pytest.approx(
        0.5, abs=1e-12
    )
    assert inference.platt_calibrate(1.0, 1.5, -0.2) > inference.platt_calibrate(-1.0, 1.5, -0.2)

    hist = db.fetch_ticker_history("CEC", tier=1, db_path=tmp_db)
    global_dates = db.get_global_trading_dates(db_path=tmp_db)

    res1 = inference.run_inference(hist, "CEC", artifacts, global_trading_dates=global_dates)
    res2 = inference.run_inference(hist, "CEC", artifacts, global_trading_dates=global_dates)

    assert res1["status"] == "OK"
    assert not artifacts["model"].training
    assert res1["raw_logit"] == res2["raw_logit"]
    assert res1["up_probability"] == res2["up_probability"]
    assert res1["pred_return_pct"] == res2["pred_return_pct"]
    assert res1["actionable"] == res2["actionable"]
    assert 0.0 <= res1["up_probability"] <= 1.0

    # Insufficient history (<15 rows)
    res_short = inference.run_inference(hist.tail(10), "CEC", artifacts)
    assert res_short == {"status": "INSUFFICIENT_HISTORY", "ticker": "CEC", "rows_available": 10}

    # Low history (15-59 rows)
    res_low = inference.run_inference(hist.tail(30), "CEC", artifacts)
    assert res_low["status"] == "OK"
    assert res_low["low_history"] is True
    assert len(res_low["warnings"]) >= 1


# ---------------------------------------------------------------------------
# 7. Plain-English drivers
# ---------------------------------------------------------------------------
def test_plain_english_drivers(tmp_db: Path, artifacts: dict) -> None:
    hist = db.fetch_ticker_history("CEC", tier=1, db_path=tmp_db)
    fl = artifacts["feature_list"]
    cb = artifacts["clip_bounds"]

    feats = inference.compute_features(hist, "CEC", fl)
    _, latest_row = inference.preprocess_features(feats, cb, artifacts["scaler"], fl)

    drivers_4 = inference.extract_plain_english_drivers(latest_row, artifacts["metadata"], fl, cb, top_n=4)
    assert len(drivers_4) == 4
    copy_map = fl["plain_english_drivers"]
    for d in drivers_4:
        assert not d["feature"].startswith("ticker_")
        assert d["feature"] in fl["continuous_features"]
        assert d["direction"] in ("positive", "negative")
        assert d["summary"] == copy_map[d["feature"]][d["direction"]]
        assert len(d["summary"]) > 0

    drivers_6 = inference.extract_plain_english_drivers(latest_row, artifacts["metadata"], fl, cb, top_n=6)
    assert len(drivers_6) == 6

    # Handles both dict[str, float] and list[dict] importance formats without ticker_* leakage
    dict_meta = {"all_feature_importances": {"ticker_CEC": 9.9, "ret_20d": 0.5, "rsi_14": 0.4}}
    list_meta = {
        "all_feature_importances": [
            {"feature": "ticker_CEC", "importance": 9.9},
            {"feature": "ret_20d", "importance": 0.5},
            {"feature": "rsi_14", "importance": 0.4},
        ]
    }
    d_from_dict = inference.extract_plain_english_drivers(latest_row, dict_meta, fl, cb, top_n=4)
    d_from_list = inference.extract_plain_english_drivers(latest_row, list_meta, fl, cb, top_n=4)
    assert [d["feature"] for d in d_from_dict[:2]] == ["ret_20d", "rsi_14"]
    assert [d["feature"] for d in d_from_list[:2]] == ["ret_20d", "rsi_14"]


# ---------------------------------------------------------------------------
# 8. Liquidity boundaries
# ---------------------------------------------------------------------------
def test_liquidity_boundaries() -> None:
    empty_liq = inference.evaluate_liquidity_risk(pd.DataFrame())
    assert empty_liq["level"] == "NO_DATA"
    assert empty_liq["zero_trade_pct_20d"] is None

    # 15/20 zero-trade (75.0%), active on last session -> MODERATE_RISK
    vols_15 = [0.0] * 20
    for idx in (3, 7, 11, 15, 19):
        vols_15[idx] = 100.0
    liq_15 = inference.evaluate_liquidity_risk(_make_volume_history(vols_15))
    assert liq_15["zero_trade_pct_20d"] == pytest.approx(75.0)
    assert liq_15["sessions_since_active"] == 0
    assert liq_15["level"] == "MODERATE_RISK"

    # 16/20 zero-trade (80.0%), active on last session -> HIGH_RISK
    vols_16 = [0.0] * 20
    for idx in (4, 9, 14, 19):
        vols_16[idx] = 100.0
    liq_16 = inference.evaluate_liquidity_risk(_make_volume_history(vols_16))
    assert liq_16["zero_trade_pct_20d"] == pytest.approx(80.0)
    assert liq_16["level"] == "HIGH_RISK"

    # 7/20 zero-trade (35.0%), active on last session -> NORMAL
    vols_7 = [100.0] * 20
    for idx in (0, 2, 4, 6, 8, 10, 12):
        vols_7[idx] = 0.0
    liq_7 = inference.evaluate_liquidity_risk(_make_volume_history(vols_7))
    assert liq_7["zero_trade_pct_20d"] == pytest.approx(35.0)
    assert liq_7["level"] == "NORMAL"

    # 8/20 zero-trade (40.0%), active on last session -> MODERATE_RISK
    vols_8 = [100.0] * 20
    for idx in (0, 2, 4, 6, 8, 10, 12, 14):
        vols_8[idx] = 0.0
    liq_8 = inference.evaluate_liquidity_risk(_make_volume_history(vols_8))
    assert liq_8["zero_trade_pct_20d"] == pytest.approx(40.0)
    assert liq_8["level"] == "MODERATE_RISK"

    # Consecutive trailing zero-trade sessions thresholds (5 -> MODERATE, 10 -> HIGH)
    liq_streak_5 = inference.evaluate_liquidity_risk(_make_volume_history([100.0] * 15 + [0.0] * 5))
    assert liq_streak_5["sessions_since_active"] == 5
    assert liq_streak_5["level"] == "MODERATE_RISK"

    liq_streak_10 = inference.evaluate_liquidity_risk(_make_volume_history([100.0] * 10 + [0.0] * 10))
    assert liq_streak_10["sessions_since_active"] == 10
    assert liq_streak_10["level"] == "HIGH_RISK"


# ---------------------------------------------------------------------------
# 9. K5/K10+ ZMW fee math
# ---------------------------------------------------------------------------
def test_zmw_fee_math() -> None:
    sim_k10 = inference.simulate_zmw_investment(
        budget_zmw=10.0,
        share_price_zmw=2.0,
        pred_return_pct=10.0,
        round_trip_fee=0.035,
    )
    assert sim_k10["breakeven_move_pct"] == pytest.approx(3.5623, abs=1e-4)
    assert sim_k10["budget_band"] == "K10_PLUS"
    assert sim_k10["affordable"] is True
    assert sim_k10["whole_shares"] == 4
    assert sim_k10["total_spent_zmw"] <= 10.0
    assert sim_k10["unused_cash_zmw"] >= 0.0
    assert sim_k10["clears_fee_hurdle"] is True
    assert "T+3" in sim_k10["settlement_note"]

    # Micro-budget bands: K5.00 and K9.99
    sim_k5 = inference.simulate_zmw_investment(5.0, 2.0, 5.0, 0.035)
    sim_k999 = inference.simulate_zmw_investment(9.99, 2.0, 5.0, 0.035)
    assert sim_k5["budget_band"] == "K5_MICRO"
    assert sim_k999["budget_band"] == "K5_MICRO"
    assert sim_k5["whole_shares"] == 2
    assert sim_k999["whole_shares"] == 4

    # Budget below 1 share must return exact same dict keys
    sim_unaffordable = inference.simulate_zmw_investment(5.0, 20.0, 10.0, 0.035)
    assert sim_unaffordable["affordable"] is False
    assert sim_unaffordable["whole_shares"] == 0
    assert sim_unaffordable["total_spent_zmw"] == 0.0
    assert sim_unaffordable["unused_cash_zmw"] == pytest.approx(5.0)
    assert sim_unaffordable["min_required_zmw"] == pytest.approx(20.35)
    assert set(sim_unaffordable.keys()) == set(sim_k10.keys())

    # Non-finite rejection
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError):
            inference.simulate_zmw_investment(bad, 2.0, 5.0, 0.035)
        with pytest.raises(ValueError):
            inference.simulate_zmw_investment(10.0, bad, 5.0, 0.035)
        with pytest.raises(ValueError):
            inference.simulate_zmw_investment(10.0, 2.0, bad, 0.035)
        with pytest.raises(ValueError):
            inference.simulate_zmw_investment(10.0, 2.0, 5.0, bad)

    # Fee bounds and hypothetical bounds
    with pytest.raises(ValueError):
        inference.simulate_zmw_investment(10.0, 2.0, 5.0, 0.02)
    with pytest.raises(ValueError):
        inference.simulate_zmw_investment(10.0, 2.0, 250.0, 0.035, return_source="hypothetical")
    sim_hyp = inference.simulate_zmw_investment(10.0, 2.0, 15.0, 0.035, return_source="hypothetical")
    assert sim_hyp["verdict_allowed"] is False
    assert math.isfinite(sim_hyp["net_profit_zmw"])


# ---------------------------------------------------------------------------
# 10. Validated CSV importers
# ---------------------------------------------------------------------------
def test_csv_importers_financials_and_eod(tmp_db: Path) -> None:
    future_iso = (date.today() + timedelta(days=30)).isoformat()

    # Corporate financials: insert, then upsert (1 replace + 1 insert)
    fin_csv_1 = io.BytesIO(
        b"ticker,period_end_date,published_date,report_type,revenue_zmw,net_profit_zmw,eps_zmw,dps_zmw,nav_per_share_zmw,source_doc\n"
        b"CEC,2022-12-31,2023-03-15,FY,1000000,200000,1.50,0.40,7.50,cec_2022.pdf\n"
        b"ZANACO,2022-12-31,2023-03-20,FY,2000000,450000,0.85,0.20,3.10,zanaco_2022.pdf\n"
    )
    res_fin_1 = db.import_corporate_financials_csv(fin_csv_1, db_path=tmp_db)
    assert res_fin_1 == {"inserted_rows": 2, "replaced_rows": 0, "tickers_updated": ["CEC", "ZANACO"]}

    fin_csv_2 = io.BytesIO(
        b"ticker,period_end_date,published_date,report_type,revenue_zmw,net_profit_zmw,eps_zmw,dps_zmw,nav_per_share_zmw,source_doc\n"
        b"CEC,2022-12-31,2023-03-15,FY,1050000,210000,1.60,0.45,7.80,cec_2022_rev.pdf\n"
        b"CEC,2023-06-30,2023-09-01,HY,550000,115000,0.88,0.22,8.10,cec_2023_hy.pdf\n"
    )
    res_fin_2 = db.import_corporate_financials_csv(fin_csv_2, db_path=tmp_db)
    assert res_fin_2 == {"inserted_rows": 1, "replaced_rows": 1, "tickers_updated": ["CEC"]}

    # Reject future date in financials
    fin_future = io.BytesIO(
        f"ticker,period_end_date,published_date,report_type\nCEC,2024-12-31,{future_iso},FY\n".encode("utf-8")
    )
    with pytest.raises(ValueError, match="future"):
        db.import_corporate_financials_csv(fin_future, db_path=tmp_db)

    # Reject duplicate (ticker, published_date) within CSV
    fin_dup = io.BytesIO(
        b"ticker,period_end_date,published_date,report_type\n"
        b"CEC,2023-12-31,2024-03-15,FY\n"
        b"CEC,2023-12-31,2024-03-15,FY\n"
    )
    with pytest.raises(ValueError, match="duplicate"):
        db.import_corporate_financials_csv(fin_dup, db_path=tmp_db)

    # EOD prices: Tier 2 auto-registration (DCZM) + upsert counts
    eod_csv_1 = io.BytesIO(
        b"ticker,trade_date,close_zmw,volume,turnover_zmw,pe_ratio,pb_ratio,div_yield,source_file\n"
        b"DCZM,2024-01-02,1.25,500,625.0,6.5,1.1,3.2,dczm_test.csv\n"
        b"DCZM,2024-01-03,1.30,0,0.0,6.8,1.1,3.1,dczm_test.csv\n"
    )
    res_eod_1 = db.import_eod_prices_csv(eod_csv_1, db_path=tmp_db)
    assert res_eod_1 == {"inserted_rows": 2, "replaced_rows": 0, "tickers_updated": ["DCZM"]}
    assert "DCZM" in db.get_available_tickers(tmp_db)["tier2"]
    assert "DCZM" not in db.get_available_tickers(tmp_db)["tier1"]

    eod_csv_2 = io.BytesIO(
        b"ticker,trade_date,close_zmw,volume\n"
        b"DCZM,2024-01-03,1.32,100\n"
        b"DCZM,2024-01-04,1.35,200\n"
    )
    res_eod_2 = db.import_eod_prices_csv(eod_csv_2, db_path=tmp_db)
    assert res_eod_2 == {"inserted_rows": 1, "replaced_rows": 1, "tickers_updated": ["DCZM"]}

    # Reject future trade_date, duplicate key, and USD ticker in EOD
    eod_future = io.BytesIO(
        f"ticker,trade_date,close_zmw\nDCZM,{future_iso},1.50\n".encode("utf-8")
    )
    with pytest.raises(ValueError, match="future"):
        db.import_eod_prices_csv(eod_future, db_path=tmp_db)

    eod_dup = io.BytesIO(
        b"ticker,trade_date,close_zmw\nDCZM,2024-01-05,1.40\nDCZM,2024-01-05,1.41\n"
    )
    with pytest.raises(ValueError, match="duplicate"):
        db.import_eod_prices_csv(eod_dup, db_path=tmp_db)

    eod_usd = io.BytesIO(b"ticker,trade_date,close_zmw\nREIZUSD,2024-01-05,0.50\n")
    with pytest.raises(ValueError):
        db.import_eod_prices_csv(eod_usd, db_path=tmp_db)


# ---------------------------------------------------------------------------
# 11. Optional Colab parity test
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not PARITY_PATH.exists(), reason="models/parity_fixture.csv not present")
def test_colab_parity(tmp_db: Path, artifacts: dict) -> None:
    fixture = pd.read_csv(PARITY_PATH)
    assert not fixture.empty

    fl = artifacts["feature_list"]
    cb = artifacts["clip_bounds"]
    scaler = artifacts["scaler"]

    if "ticker" in fixture.columns and ("up_probability" in fixture.columns or "pred_return_pct" in fixture.columns):
        date_col = "as_of_date" if "as_of_date" in fixture.columns else "trade_date"
        for row in fixture.itertuples(index=False):
            hist = db.fetch_ticker_history(row.ticker, tier=1, db_path=tmp_db)
            if hasattr(row, date_col) and pd.notna(getattr(row, date_col)):
                cutoff = pd.Timestamp(getattr(row, date_col))
                hist = hist.loc[hist["trade_date"] <= cutoff]
            pred = inference.run_inference(hist, row.ticker, artifacts)
            assert pred["status"] == "OK"
            if "up_probability" in fixture.columns:
                assert np.allclose(pred["up_probability"], float(row.up_probability), atol=1e-6)
            if "pred_return_pct" in fixture.columns:
                assert np.allclose(pred["pred_return_pct"], float(row.pred_return_pct), atol=1e-6)
    else:
        active = fl["active_features"]
        assert set(active).issubset(fixture.columns)
        ticker = str(fixture["ticker"].iloc[0])
        hist = db.fetch_ticker_history(ticker, tier=1, db_path=tmp_db)
        feats = inference.compute_features(hist, ticker, fl)
        x_all, _ = inference.preprocess_features(feats, cb, scaler, fl)
        expected = fixture.loc[:, active].to_numpy(dtype=np.float64)
        assert np.allclose(x_all[-len(expected) :], expected, atol=1e-6)


# ---------------------------------------------------------------------------
# 12. Streamlit AppTest smoke test
# ---------------------------------------------------------------------------
def test_app_smoke(app_env: Path) -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(ROOT / "app.py", default_timeout=120)
    at.run()

    assert not at.exception
    assert at.selectbox(key="nav_page").value == "Daily Market Snapshot"
    assert len(at.dataframe) >= 1

    snapshot_df = at.dataframe[0].value
    assert not snapshot_df.empty
    assert len(snapshot_df) == 24
    assert "Stock Details" in snapshot_df.columns
    assert "Signal Light" not in snapshot_df.columns

    # Verify the 8 Tier 1 ML counters are ranked first ahead of the 16 untrained counters
    first_8_tickers = [
        str(url).split("ticker=")[1].split("&")[0]
        for url in snapshot_df["Stock Details"].iloc[:8]
    ]
    assert set(first_8_tickers) == set(db.LOCKED_TICKERS)

    # Verify Tier 2 rows strictly withhold ML outputs and show populated snapshot prices
    tier2_rows = snapshot_df.iloc[8:].copy()
    assert len(tier2_rows) == 16
    assert (tier2_rows["20d ML Outlook"] == "Untrained — No ML").all()
    assert (tier2_rows["Up Prob (20d)"] == "").all()
    assert (tier2_rows["Est. Net P/L"] == "No ML Suggestion").all()

    tier2_by_ticker = {
        str(row["Stock Details"]).split("ticker=")[1].split("&")[0]: row
        for _, row in tier2_rows.iterrows()
    }
    assert tier2_by_ticker["AECI"]["Close Price"] == "K115.00"
    assert tier2_by_ticker["ZCCM-IH"]["Close Price"] == "K150.00"
    assert tier2_by_ticker["REIZUSD"]["Close Price"] == "$0.11 USD"
    assert tier2_by_ticker["KLRE"]["Close Price"] == "K0.36"
    for expected_populated in (
        "AECI", "BATA", "BATZ", "FARM", "MAFS", "NATB", "SHOP",
        "ZABR", "ZCCM-IH", "ZFCO", "ZMFA", "ZMRE", "REIZUSD", "DCZM", "KLRE",
    ):
        assert tier2_by_ticker[expected_populated]["Close Price"] not in ("N/A", "—", "")

    # Verify all 24 deduplicated LuSE companies appear in ticker_selector
    ticker_sb = at.selectbox(key="ticker_selector")
    assert len(ticker_sb.options) == 24
    assert len(set(ticker_sb.options)) == 24
    for tier1_ticker in db.LOCKED_TICKERS:
        assert tier1_ticker in ticker_sb.options

    # Verify persistent untrained-stock disclaimer directly under the Snapshot table
    snapshot_warnings = "\n".join(el.value for el in at.warning)
    assert "did not train" in snapshot_warnings.lower()
    assert "no ml prediction" in snapshot_warnings.lower()

    # Update top-right Budget Simulator to K5.00 (micro-budget)
    at.number_input(key="sim_budget_zmw").set_value(5.00).run()
    assert not at.exception
    assert at.number_input(key="sim_budget_zmw").value == pytest.approx(5.00)
    rendered_k5 = "\n".join(
        [el.value for el in at.markdown]
        + [el.value for el in at.metric]
        + [el.value for el in at.caption]
    )
    assert "K5.00" in rendered_k5

    # Update top-right Budget Simulator to K100,000.00 (max cap)
    at.number_input(key="sim_budget_zmw").set_value(100000.00).run()
    assert not at.exception
    assert at.number_input(key="sim_budget_zmw").value == pytest.approx(100000.00)
    rendered_k100k = "\n".join(
        [el.value for el in at.markdown]
        + [el.value for el in at.metric]
        + [el.value for el in at.caption]
    )
    assert "K100,000.00" in rendered_k100k

    # Select ZANACO and navigate to the Company Details page via btn_open_company
    ticker_sb = at.selectbox(key="ticker_selector")
    assert "ZANACO" in ticker_sb.options
    ticker_sb.select("ZANACO").run()
    assert not at.exception
    at.button(key="btn_open_company").click().run()
    assert not at.exception
    assert at.selectbox(key="nav_page").value == "Company Details"
    assert at.selectbox(key="detail_ticker_selector").value == "ZANACO"

    company_text = "\n".join(
        [el.value for el in at.info]
        + [el.value for el in at.warning]
        + [el.value for el in at.markdown]
        + [el.value for el in at.caption]
        + [el.value for el in at.subheader]
    )
    assert "Securities Act" in company_text
    assert "Data Protection Act" in company_text
    assert "ZANACO" in company_text

    # Verify Company Details full-width stacked layout headings (1.-6., no duplicate liquidity heading) & widget keys
    company_md = [el.value for el in at.markdown]
    assert any("#### 1. Signal & Horizon Breakdown" in m for m in company_md)
    assert any("#### 2. Top 4 Plain-English Drivers" in m for m in company_md)
    assert any("#### 3. Full ZMW Whole-Share Fee Breakdown" in m for m in company_md)
    assert any("#### 4. Price, 20-Day MA & Volume Chart" in m for m in company_md)
    assert any("#### 5. Dynamic Liquidity Risk Assessment" in m for m in company_md)
    assert any("#### 6. Valuation Ratios & Published Corporate Filings" in m for m in company_md)
    assert not any(m.strip() == "#### Dynamic Liquidity Risk Assessment" for m in company_md)
    assert at.radio(key="chart_window_choice").value == "1Y"

    # Open a populated Tier 2 counter (AECI) and verify populated price, disclaimer, and tier2_hyp_return key
    detail_sb = at.selectbox(key="detail_ticker_selector")
    untrained_options = [t for t in detail_sb.options if t not in db.LOCKED_TICKERS]
    assert len(untrained_options) == 16
    assert "AECI" in untrained_options
    detail_sb.select("AECI").run()
    assert not at.exception
    assert at.selectbox(key="detail_ticker_selector").value == "AECI"

    untrained_errors = "\n".join(el.value for el in at.error)
    assert "did not train" in untrained_errors.lower()
    assert "no ml prediction" in untrained_errors.lower()
    aeci_text = "\n".join(
        [el.value for el in at.markdown]
        + [str(el.value) for el in at.metric]
        + [el.value for el in at.caption]
    )
    assert "K115.00" in aeci_text
    assert at.slider(key="tier2_hyp_return").value == pytest.approx(5.0)
    aeci_md = [el.value for el in at.markdown]
    assert any("#### 1. Observed Market Summary & ML Readiness" in m for m in aeci_md)
    assert any("#### 2. Full ZMW Whole-Share Fee Breakdown" in m for m in aeci_md)
    assert any("#### 3. Price, 20-Day MA & Volume Chart" in m for m in aeci_md)
    assert any("#### 4. Dynamic Liquidity Risk Assessment" in m for m in aeci_md)
    assert any("#### 5. Valuation Ratios & Published Corporate Filings" in m for m in aeci_md)
    assert not any(m.strip() == "#### Dynamic Liquidity Risk Assessment" for m in aeci_md)

    # Verify USD-quoted counter REIZUSD opens cleanly with USD price label, currency note, and untrained disclaimer
    assert "REIZUSD" in at.selectbox(key="detail_ticker_selector").options
    at.selectbox(key="detail_ticker_selector").select("REIZUSD").run()
    assert not at.exception
    assert at.selectbox(key="detail_ticker_selector").value == "REIZUSD"
    reiz_errors = "\n".join(el.value for el in at.error)
    assert "did not train" in reiz_errors.lower()
    assert "no ml prediction" in reiz_errors.lower()
    reiz_text = "\n".join(
        [el.value for el in at.markdown]
        + [str(el.value) for el in at.metric]
        + [el.value for el in at.warning]
    )
    assert "$0.11 USD" in reiz_text
    assert "USD" in "\n".join(el.value for el in at.warning)

    # Verify hyphenated counter ZCCM-IH opens cleanly with populated price and untrained disclaimer
    assert "ZCCM-IH" in at.selectbox(key="detail_ticker_selector").options
    at.selectbox(key="detail_ticker_selector").select("ZCCM-IH").run()
    assert not at.exception
    assert at.selectbox(key="detail_ticker_selector").value == "ZCCM-IH"
    zccm_metrics = "\n".join(str(el.value) for el in at.metric)
    assert "K150.00" in zccm_metrics

    # Navigate via nav_page to Model Benchmarks & Methodology
    nav_sb = at.selectbox(key="nav_page")
    assert "Model Benchmarks & Methodology" in nav_sb.options
    nav_sb.select("Model Benchmarks & Methodology").run()
    assert not at.exception
    assert at.selectbox(key="nav_page").value == "Model Benchmarks & Methodology"
    bench_text = "\n".join(
        [el.value for el in at.subheader]
        + [el.value for el in at.markdown]
        + [el.value for el in at.metric]
        + [el.value for el in at.caption]
    )
    assert "Model Benchmarks & Methodology" in bench_text


# ---------------------------------------------------------------------------
# 13. Non-ML seeding script idempotency, alias normalization & Tier 1 lock
# ---------------------------------------------------------------------------
def test_seed_non_ml_stocks_idempotent_and_aliases(tmp_path: Path) -> None:
    from scripts.seed_non_ml_stocks import seed_non_ml_stocks

    dst = tmp_path / "luse_seed_test.db"
    shutil.copy2(REAL_DB, dst)

    csv_dir = tmp_path / "csv_data"
    csv_dir.mkdir()
    # Include historical aliases for both Tier 1 (must be skipped) and Tier 2 (must be normalized)
    (csv_dir / "historical_sample.csv").write_text(
        "ticker,trade_date,close_zmw,volume,turnover_zmw,source_file\n"
        "AELZ,2026-02-20,112.50,40,4500.0,sbz_sample.csv\n"
        "PRIMA RE,2026-02-20,2.70,100,270.0,sbz_sample.csv\n"
        "ZCCM,2026-02-20,148.00,10,1480.0,sbz_sample.csv\n"
        "CECZ,2026-02-20,999.99,999999,999999.0,must_ignore_tier1.csv\n"
        "ZNCO,2026-02-20,999.99,999999,999999.0,must_ignore_tier1.csv\n"
        "ZMBF,2026-02-20,999.99,999999,999999.0,must_ignore_tier1.csv\n"
        "LAFARGE,2026-02-20,999.99,999999,999999.0,must_ignore_tier1.csv\n",
        encoding="utf-8",
    )

    with sqlite3.connect(dst) as conn:
        pre_cec = conn.execute(
            "SELECT trade_date, close_zmw FROM eod_prices WHERE ticker = 'CEC' ORDER BY trade_date"
        ).fetchall()

    res1 = seed_non_ml_stocks(db_path=dst, data_dir=csv_dir)
    assert res1["csv_rows_inserted"] == 3
    assert res1["snapshot_rows_inserted"] + res1["snapshot_rows_updated"] == 15

    # Re-run: strictly idempotent (zero new inserts)
    res2 = seed_non_ml_stocks(db_path=dst, data_dir=csv_dir)
    assert res2["csv_rows_inserted"] == 0
    assert res2["csv_rows_updated"] == 3
    assert res2["snapshot_rows_inserted"] == 0
    assert res2["snapshot_rows_updated"] == 15

    with sqlite3.connect(dst) as conn:
        post_cec = conn.execute(
            "SELECT trade_date, close_zmw FROM eod_prices WHERE ticker = 'CEC' ORDER BY trade_date"
        ).fetchall()
        assert post_cec == pre_cec  # Tier 1 untouched despite CECZ in CSV

        ml_eligible = {
            r[0] for r in conn.execute("SELECT ticker FROM ticker_metadata WHERE ml_eligible = 1").fetchall()
        }
        assert ml_eligible == set(db.LOCKED_TICKERS)

        # Aliases normalized cleanly
        aeci_hist = db.fetch_ticker_history("AECI", tier=2, db_path=dst)
        assert len(aeci_hist) >= 2
        assert 112.50 in aeci_hist["close_zmw"].tolist()
        assert 115.00 in aeci_hist["close_zmw"].tolist()

        zmre_hist = db.fetch_ticker_history("ZMRE", tier=2, db_path=dst)
        assert 2.70 in zmre_hist["close_zmw"].tolist()

        zccm_hist = db.fetch_ticker_history("ZCCM-IH", tier=2, db_path=dst)
        assert 148.00 in zccm_hist["close_zmw"].tolist()
        assert 150.00 in zccm_hist["close_zmw"].tolist()

        reiz_hist = db.fetch_ticker_history("REIZUSD", tier=2, db_path=dst, allow_descriptive=True)
        assert reiz_hist["close_zmw"].iloc[-1] == pytest.approx(0.11)
        reiz_ccy = conn.execute(
            "SELECT currency, isin, ml_eligible FROM ticker_metadata WHERE ticker = 'REIZUSD'"
        ).fetchone()
        assert reiz_ccy == ("USD", "ZM4000000013", 0)


# ---------------------------------------------------------------------------
# 14. Offline LuSE EOD scraper tests (#tablepress-3, dedup, WAL flush, dry-run)
# ---------------------------------------------------------------------------
_SAMPLE_TABLEPRESS_HTML = """
<!DOCTYPE html>
<html>
<body>
<table id="tablepress-3" class="tablepress tablepress-id-3">
  <thead>
    <tr class="row-1 odd">
      <th class="column-1"><span style="color:#FFFFFF;"><strong>Security</strong></span></th>
      <th class="column-2"><span style="color:#FFFFFF;"><strong>ISIN code</strong></span></th>
      <th class="column-3"><span style="color:#FFFFFF;"><strong>Closing Price (ZMW)</strong></span></th>
      <th class="column-4"><span style="color:#FFFFFF;"><strong>Price Change</strong></span></th>
      <th class="column-5"><span <strong="" style="color:#FFFFFF;"> Trades </span></th>
      <th class="column-6"><span style="color:#FFFFFF;"><strong>Volume Traded</strong></span></th>
      <th class="column-7"><span style="color:#FFFFFF;"><strong>Value Traded (ZMW)</strong></span></th>
      <th class="column-8"><span style="color:#FFFFFF;"><strong>Best Bid Price</strong></span></th>
      <th class="column-9"><span style="color:#FFFFFF;"><strong>Best Bid Quantity</strong></span></th>
      <th class="column-10"><span style="color:#FFFFFF;"><strong>Best Ask Price</strong></span></th>
      <th class="column-11"><span style="color:#FFFFFF;"><strong>Best Ask Quantity</strong></span></th>
      <td class="column-12"></td>
    </tr>
  </thead>
  <tbody class="row-hover">
    <tr class="row-2 even">
      <td class="column-1">CECZ</td>
      <td class="column-2">ZM0000000136</td>
      <td class="column-3">19.10</td>
      <td class="column-4">0.70</td>
      <td class="column-5">12</td>
      <td class="column-6">8,500</td>
      <td class="column-7">162,350.00</td>
      <td class="column-8">19.00</td>
      <td class="column-9">55</td>
      <td class="column-10">19.20</td>
      <td class="column-11">39,820</td>
      <td class="column-12">ignored-extra</td>
    </tr>
    <tr class="row-3 odd">
      <td class="column-1">ZNCO</td>
      <td class="column-2">ZM0000000250</td>
      <td class="column-3">9.05</td>
      <td class="column-4">0.25</td>
      <td class="column-5">5</td>
      <td class="column-6">3,200</td>
      <td class="column-7">28,960.00</td>
      <td class="column-8">9.00</td>
      <td class="column-9">13</td>
      <td class="column-10">9.10</td>
      <td class="column-11">184,020</td>
      <td class="column-12"></td>
    </tr>
    <tr class="row-4 even">
      <td class="column-1">ZMBF</td>
      <td class="column-2">ZM0000000201</td>
      <td class="column-3">2.20</td>
      <td class="column-4">0.10</td>
      <td class="column-5">3</td>
      <td class="column-6">10,000</td>
      <td class="column-7">22,000.00</td>
      <td class="column-8">2.15</td>
      <td class="column-9">18</td>
      <td class="column-10">2.25</td>
      <td class="column-11">1,760,781</td>
      <td class="column-12"></td>
    </tr>
    <tr class="row-5 odd">
      <td class="column-1">AELZ</td>
      <td class="column-2">ZM0000000284</td>
      <td class="column-3">116.50</td>
      <td class="column-4">1.50</td>
      <td class="column-5">2</td>
      <td class="column-6">75</td>
      <td class="column-7">8,737.50</td>
      <td class="column-8">115.00</td>
      <td class="column-9">20</td>
      <td class="column-10">117.00</td>
      <td class="column-11">892</td>
      <td class="column-12"></td>
    </tr>
    <tr class="row-6 even">
      <td class="column-1">LAFARGE</td>
      <td class="column-2">ZM0000000011</td>
      <td class="column-3">81.00</td>
      <td class="column-4">1.00</td>
      <td class="column-5">1</td>
      <td class="column-6">500</td>
      <td class="column-7">40,500.00</td>
      <td class="column-8">80.00</td>
      <td class="column-9">21</td>
      <td class="column-10">82.00</td>
      <td class="column-11">53,420</td>
      <td class="column-12"></td>
    </tr>
    <tr class="row-7 odd">
      <td class="column-1">PRIMA</td>
      <td class="column-2">ZM0000000326</td>
      <td class="column-3">2.80</td>
      <td class="column-4">0.06</td>
      <td class="column-5">-</td>
      <td class="column-6">-</td>
      <td class="column-7">-</td>
      <td class="column-8">2.75</td>
      <td class="column-9">4</td>
      <td class="column-10">2.85</td>
      <td class="column-11">5</td>
      <td class="column-12"></td>
    </tr>
    <tr class="row-8 even">
      <td class="column-1">FARM</td>
      <td class="column-2">ZM0000000318</td>
      <td class="column-3">5.80</td>
      <td class="column-4">0.00</td>
      <td class="column-5">-</td>
      <td class="column-6">-</td>
      <td class="column-7">-</td>
      <td class="column-8">-</td>
      <td class="column-9">-</td>
      <td class="column-10">-</td>
      <td class="column-11">-</td>
      <td class="column-12"></td>
    </tr>
    <tr class="row-9 odd">
      <td class="column-1">REIZUSD</td>
      <td class="column-2">ZM4000000013</td>
      <td class="column-3">0.12</td>
      <td class="column-4">0.01</td>
      <td class="column-5">4</td>
      <td class="column-6">4,100</td>
      <td class="column-7">492.00</td>
      <td class="column-8">0.11</td>
      <td class="column-9">11,779</td>
      <td class="column-10">0.13</td>
      <td class="column-11">25,993</td>
      <td class="column-12"></td>
    </tr>
    <tr class="row-25 odd">
      <td class="column-1"></td>
      <td class="column-2"></td>
      <td class="column-3"></td>
      <td class="column-4"></td>
      <td class="column-5"></td>
      <td class="column-6"></td>
      <td class="column-7"></td>
      <td class="column-8"></td>
      <td class="column-9"></td>
      <td class="column-10"></td>
      <td class="column-11"></td>
      <td class="column-12"></td>
    </tr>
  </tbody>
</table>
</body>
</html>
"""


def test_luse_scraper_parse_dedup_wal_flush_and_dry_run(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging
    from scripts import scrape_luse_eod

    # 1. Verify HTML parsing strictly by cell index, normalization, dash->0, USD tagging, and blank row skip
    records = scrape_luse_eod.parse_luse_table_html(_SAMPLE_TABLEPRESS_HTML)
    by_ticker = {r["ticker"]: r for r in records}

    # Trailing blank row-25 skipped; exactly 8 valid rows parsed
    assert set(by_ticker.keys()) == {
        "CEC", "ZANACO", "ZAMBEEF", "AECI", "CHIL", "ZMRE", "FARM", "REIZUSD"
    }
    assert by_ticker["CEC"]["close_zmw"] == pytest.approx(19.10)
    assert by_ticker["CEC"]["trades"] == 12
    assert by_ticker["CEC"]["volume"] == 8500
    assert by_ticker["CEC"]["turnover_zmw"] == pytest.approx(162350.00)
    assert by_ticker["CEC"]["tier"] == 1
    assert by_ticker["ZANACO"]["close_zmw"] == pytest.approx(9.05)
    assert by_ticker["ZANACO"]["trades"] == 5
    assert by_ticker["ZAMBEEF"]["close_zmw"] == pytest.approx(2.20)
    assert by_ticker["AECI"]["close_zmw"] == pytest.approx(116.50)
    assert by_ticker["CHIL"]["close_zmw"] == pytest.approx(81.00)
    assert by_ticker["ZMRE"]["close_zmw"] == pytest.approx(2.80)

    # Dash '-' in Trades, Volume Traded, and Value Traded converts to 0 (not None)
    assert by_ticker["FARM"]["trades"] == 0
    assert by_ticker["FARM"]["volume"] == 0
    assert by_ticker["FARM"]["turnover_zmw"] == pytest.approx(0.0)
    assert by_ticker["ZMRE"]["trades"] == 0
    assert by_ticker["ZMRE"]["volume"] == 0
    assert by_ticker["ZMRE"]["turnover_zmw"] == pytest.approx(0.0)

    # REIZUSD and any *USD ticker tagged as USD; others ZMW
    assert by_ticker["REIZUSD"]["currency"] == "USD"
    assert scrape_luse_eod.infer_currency("BONDUSD") == "USD"
    assert by_ticker["CEC"]["currency"] == "ZMW"
    assert by_ticker["FARM"]["currency"] == "ZMW"

    # 2. Prepare isolated DB copy + offline HTML file
    dst = tmp_path / "luse_scraper_test.db"
    shutil.copy2(REAL_DB, dst)
    with sqlite3.connect(dst) as conn:
        has_runs = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'scrape_runs' LIMIT 1"
        ).fetchone()
        pre_runs = conn.execute("SELECT COUNT(*) FROM scrape_runs").fetchone()[0] if has_runs else 0
    html_file = tmp_path / "luse_board.html"
    html_file.write_text(_SAMPLE_TABLEPRESS_HTML, encoding="utf-8")

    # --dry-run must NOT modify the SQLite file
    pre_bytes = dst.read_bytes()
    rc_dry = scrape_luse_eod.main(
        ["--html-file", str(html_file), "--db", str(dst), "--trade-date", "2026-03-02", "--dry-run"]
    )
    assert rc_dry == 0
    assert dst.read_bytes() == pre_bytes

    # 3. First real ingestion writes rows, stores fingerprint, and flushes WAL -> DELETE with zero sidecars
    rc_first = scrape_luse_eod.main(
        ["--html-file", str(html_file), "--db", str(dst), "--trade-date", "2026-03-02"]
    )
    assert rc_first == 0
    assert not Path(f"{dst}-wal").exists()
    assert not Path(f"{dst}-shm").exists()

    with sqlite3.connect(dst) as conn:
        jmode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(jmode).lower() == "delete"

        runs_count_1 = conn.execute("SELECT COUNT(*) FROM scrape_runs").fetchone()[0]
        assert runs_count_1 == pre_runs + 1

        cec_row = conn.execute(
            "SELECT close_zmw, volume, turnover_zmw FROM eod_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-02'"
        ).fetchone()
        assert cec_row == (pytest.approx(19.10), 8500, pytest.approx(162350.0))

        farm_row = conn.execute(
            "SELECT close_zmw, volume, turnover_zmw FROM eod_prices WHERE ticker = 'FARM' AND trade_date = '2026-03-02'"
        ).fetchone()
        assert farm_row == (pytest.approx(5.80), 0, pytest.approx(0.0))

        reiz_meta = conn.execute(
            "SELECT currency, ml_eligible FROM ticker_metadata WHERE ticker = 'REIZUSD'"
        ).fetchone()
        assert reiz_meta == ("USD", 0)

        ml_eligible = {
            r[0] for r in conn.execute("SELECT ticker FROM ticker_metadata WHERE ml_eligible = 1").fetchall()
        }
        assert ml_eligible == set(db.LOCKED_TICKERS)

    # 4. Second run with identical board fingerprint must skip duplicate insert & leave DB bit-for-bit untouched
    post_first_bytes = dst.read_bytes()
    with caplog.at_level(logging.INFO, logger="luse_eod_scraper"):
        rc_second = scrape_luse_eod.main(
            ["--html-file", str(html_file), "--db", str(dst), "--trade-date", "2026-03-03"]
        )
    assert rc_second == 0
    assert any("Board unchanged — skipping duplicate insert" in rec.getMessage() for rec in caplog.records)
    assert dst.read_bytes() == post_first_bytes
    assert not Path(f"{dst}-wal").exists()
    assert not Path(f"{dst}-shm").exists()

    with sqlite3.connect(dst) as conn:
        assert conn.execute("SELECT COUNT(*) FROM scrape_runs").fetchone()[0] == pre_runs + 1
        assert (
            conn.execute("SELECT COUNT(*) FROM eod_prices WHERE trade_date = '2026-03-03'").fetchone()[0]
            == 0
        )


def test_luse_scraper_real_html_and_header_shift_guard() -> None:
    """Verify real data/latest_luse.html mapping and fail-closed header-shift detection."""
    from scripts import scrape_luse_eod

    # 1. Parse real LuSE HTML snapshot if present in data/
    latest_html_path = ROOT / "data" / "latest_luse.html"
    if latest_html_path.exists():
        records = scrape_luse_eod.parse_luse_table_html(latest_html_path.read_text(encoding="utf-8"))
        by_ticker = {r["ticker"]: r for r in records}
        assert len(by_ticker) == 23
        assert by_ticker["CEC"]["close_zmw"] == pytest.approx(12.58)
        assert by_ticker["CEC"]["trades"] == 220
        assert by_ticker["CEC"]["volume"] == 182546
        assert by_ticker["ATEL"]["close_zmw"] == pytest.approx(222.00)
        assert by_ticker["ATEL"]["trades"] == 82
        assert by_ticker["ATEL"]["volume"] == 6337
        assert by_ticker["ZANACO"]["close_zmw"] == pytest.approx(8.47)
        assert by_ticker["ZANACO"]["volume"] == 7074
        assert by_ticker["SCBL"]["close_zmw"] == pytest.approx(1.17)
        assert by_ticker["SCBL"]["volume"] == 12459
        assert by_ticker["ZAMBEEF"]["close_zmw"] == pytest.approx(1.60)
        assert by_ticker["ZAMBEEF"]["volume"] == 22594
        assert by_ticker["ZSUG"]["close_zmw"] == pytest.approx(66.96)
        assert by_ticker["ZSUG"]["volume"] == 2236

    # 2. Swapped Trades into Closing Price column MUST fail closed with ValueError
    swapped_html = _SAMPLE_TABLEPRESS_HTML.replace(
        '<th class="column-3"><span style="color:#FFFFFF;"><strong>Closing Price (ZMW)</strong></span></th>',
        '<th class="column-3"><span style="color:#FFFFFF;"><strong>Trades</strong></span></th>',
    ).replace(
        '<th class="column-5"><span <strong="" style="color:#FFFFFF;"> Trades </span></th>',
        '<th class="column-5"><span style="color:#FFFFFF;"><strong>Closing Price (ZMW)</strong></span></th>',
    )
    with pytest.raises(ValueError, match="Header layout shift detected"):
        scrape_luse_eod.parse_luse_table_html(swapped_html)

    # 3. Shifted legacy layout (Previous/Open/Market Price at col 5, Trades at col 9) MUST fail closed
    shifted_legacy_html = """
    <html><body><table id="tablepress-3">
      <thead><tr>
        <th class="column-1">Security</th><th class="column-2">ISIN</th>
        <th class="column-3">Previous</th><th class="column-4">Open</th>
        <th class="column-5">Market Price</th><th class="column-6">Change</th>
        <th class="column-7">Bid</th><th class="column-8">Offer</th>
        <th class="column-9">Trades</th><th class="column-10">Volume Traded</th>
        <th class="column-11">Value Traded</th>
      </tr></thead>
      <tbody><tr>
        <td class="column-1">CECZ</td><td class="column-2">ZM0000000136</td>
        <td class="column-3">12.58</td><td class="column-4">-1.3</td>
        <td class="column-5">220</td><td class="column-6">182546</td>
        <td class="column-7">2300650.41</td><td class="column-8">12</td>
        <td class="column-9">55</td><td class="column-10">12.5</td>
        <td class="column-11">39820</td>
      </tr></tbody>
    </table></body></html>
    """
    with pytest.raises(ValueError, match="Header layout shift detected"):
        scrape_luse_eod.parse_luse_table_html(shifted_legacy_html)

    # 4. Missing <thead> / header row MUST fail closed
    headless_html = """
    <html><body><table id="tablepress-3"><tbody><tr>
      <td class="column-1">CECZ</td><td class="column-2">ZM0000000136</td>
      <td class="column-3">12.58</td><td class="column-4">-1.3</td>
      <td class="column-5">220</td><td class="column-6">182546</td>
      <td class="column-7">2300650.41</td>
    </tr></tbody></table></body></html>
    """
    with pytest.raises(ValueError, match="header row"):
        scrape_luse_eod.parse_luse_table_html(headless_html)

    # 5. Malformed column-5 header yielding empty text ONLY at COL_TRADES still parses safely
    blank_trades_header_html = _SAMPLE_TABLEPRESS_HTML.replace(
        '<th class="column-5"><span <strong="" style="color:#FFFFFF;"> Trades </span></th>',
        '<th class="column-5"><span <strong=""></span></th>',
    )
    recs = scrape_luse_eod.parse_luse_table_html(blank_trades_header_html)
    cec_rec = next(r for r in recs if r["ticker"] == "CEC")
    assert cec_rec["close_zmw"] == pytest.approx(19.10)
    assert cec_rec["trades"] == 12
    assert cec_rec["volume"] == 8500


# ---------------------------------------------------------------------------
# 15. Integrity & supply-chain security controls
# ---------------------------------------------------------------------------
def _build_tablepress_html(
    rows: list[tuple[str, str, float, float, int, int, float]],
) -> str:
    """Build a minimal offline ``#tablepress-3`` HTML table matching LuSE's real column layout.

    Each tuple is ``(ticker, isin, prev_close, close_price, trades, volume, turnover)``.
    """
    body_rows: list[str] = []
    for idx, (ticker, isin, prev_close, close_price, trades, volume, turnover) in enumerate(rows, start=2):
        change = close_price - prev_close
        tr_class = "even" if idx % 2 == 0 else "odd"
        body_rows.append(
            f'    <tr class="row-{idx} {tr_class}">\n'
            f'      <td class="column-1">{ticker}</td>\n'
            f'      <td class="column-2">{isin}</td>\n'
            f'      <td class="column-3">{close_price:.2f}</td>\n'
            f'      <td class="column-4">{change:.2f}</td>\n'
            f'      <td class="column-5">{trades}</td>\n'
            f'      <td class="column-6">{volume:,}</td>\n'
            f'      <td class="column-7">{turnover:,.2f}</td>\n'
            f'      <td class="column-8">{close_price:.2f}</td>\n'
            f'      <td class="column-9">10</td>\n'
            f'      <td class="column-10">{close_price:.2f}</td>\n'
            f'      <td class="column-11">100</td>\n'
            f'      <td class="column-12"></td>\n'
            f"    </tr>"
        )
    return (
        '<!DOCTYPE html><html><body><table id="tablepress-3" class="tablepress tablepress-id-3">'
        '<thead><tr class="row-1 odd">'
        '<th class="column-1"><span style="color:#FFFFFF;"><strong>Security</strong></span></th>'
        '<th class="column-2"><span style="color:#FFFFFF;"><strong>ISIN code</strong></span></th>'
        '<th class="column-3"><span style="color:#FFFFFF;"><strong>Closing Price (ZMW)</strong></span></th>'
        '<th class="column-4"><span style="color:#FFFFFF;"><strong>Price Change</strong></span></th>'
        '<th class="column-5"><span <strong="" style="color:#FFFFFF;"> Trades </span></th>'
        '<th class="column-6"><span style="color:#FFFFFF;"><strong>Volume Traded</strong></span></th>'
        '<th class="column-7"><span style="color:#FFFFFF;"><strong>Value Traded (ZMW)</strong></span></th>'
        '<th class="column-8"><span style="color:#FFFFFF;"><strong>Best Bid Price</strong></span></th>'
        '<th class="column-9"><span style="color:#FFFFFF;"><strong>Best Bid Quantity</strong></span></th>'
        '<th class="column-10"><span style="color:#FFFFFF;"><strong>Best Ask Price</strong></span></th>'
        '<th class="column-11"><span style="color:#FFFFFF;"><strong>Best Ask Quantity</strong></span></th>'
        '<td class="column-12"></td>'
        '</tr></thead><tbody class="row-hover">\n'
        + "\n".join(body_rows)
        + "\n  </tbody></table></body></html>"
    )


def test_scraper_normal_move_passes_without_quarantine(tmp_path: Path) -> None:
    """Valid single-day price move (+5%) and tickers with no prior history ingest cleanly."""
    from scripts import scrape_luse_eod

    dst = tmp_path / "luse_normal_move.db"
    shutil.copy2(REAL_DB, dst)

    # Prior closes on 2026-02-23 in REAL_DB: CEC=18.47, AECI=115.00; NEWCO has no prior history
    cec_plus_5 = round(18.47 * 1.05, 2)     # 19.39 (+4.98%)
    aeci_plus_5 = round(115.00 * 1.05, 2)   # 120.75 (+5.00%)
    html = _build_tablepress_html([
        ("CECZ", "ZM0000000136", 18.47, cec_plus_5, 6, 4000, cec_plus_5 * 4000),
        ("AELZ", "ZM0000000284", 115.00, aeci_plus_5, 2, 100, aeci_plus_5 * 100),
        ("NEWCO", "ZM0000000999", 10.00, 25.00, 1, 50, 1250.00),
    ])
    records = scrape_luse_eod.parse_luse_table_html(html)
    res = scrape_luse_eod.ingest_snapshot(records, db_path=dst, trade_date="2026-03-02")

    assert res["status"] == "INGESTED"
    assert res["inserted_rows"] == 3
    assert res["quarantined_rows"] == 0
    assert res["quarantined_tickers"] == []
    assert not Path(f"{dst}-wal").exists()
    assert not Path(f"{dst}-shm").exists()

    with sqlite3.connect(dst) as conn:
        assert str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower() == "delete"
        assert conn.execute("SELECT COUNT(*) FROM quarantined_prices").fetchone()[0] == 0

        cec_close = conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-02'"
        ).fetchone()
        aeci_close = conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'AECI' AND trade_date = '2026-03-02'"
        ).fetchone()
        newco_close = conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'NEWCO' AND trade_date = '2026-03-02'"
        ).fetchone()
        assert cec_close == (pytest.approx(cec_plus_5),)
        assert aeci_close == (pytest.approx(aeci_plus_5),)
        assert newco_close == (pytest.approx(25.00),)


def test_scraper_anomalous_jump_quarantined_without_blocking_valid_tickers(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Simulated typo/poisoned jump (222.00 -> 2220.00, +900%) is quarantined without blocking valid rows."""
    import logging
    from scripts import scrape_luse_eod

    dst = tmp_path / "luse_quarantine.db"
    shutil.copy2(REAL_DB, dst)
    db.init_db(dst)

    # Seed exact prior close 222.00 for CEC on 2026-03-01 to simulate missing-decimal typo 222.00 -> 2220.00
    with sqlite3.connect(dst) as conn:
        conn.execute(
            "INSERT INTO eod_prices (ticker, trade_date, close_zmw, volume, turnover_zmw, source_file) "
            "VALUES ('CEC', '2026-03-01', 222.00, 100, 22200.0, 'test_seed')"
        )
        conn.commit()

    # Mix poisoned Tier 1 (+900%) and Tier 2 (-90% drop from 115.00 -> 11.50) with valid Tier 1 & Tier 2 rows
    html = _build_tablepress_html([
        ("CECZ", "ZM0000000136", 222.00, 2220.00, 10, 500, 1110000.00),  # +900% -> QUARANTINE
        ("ZNCO", "ZM0000000250", 8.84, 9.10, 4, 2000, 18200.00),         # +2.94% -> PASS
        ("AELZ", "ZM0000000284", 115.00, 11.50, 2, 100, 1150.00),        # -90%   -> QUARANTINE
        ("FARM", "ZM0000000318", 5.80, 5.95, 1, 200, 1190.00),           # +2.59% -> PASS
    ])
    records = scrape_luse_eod.parse_luse_table_html(html)

    with caplog.at_level(logging.WARNING, logger="luse_eod_scraper"):
        res = scrape_luse_eod.ingest_snapshot(records, db_path=dst, trade_date="2026-03-02")

    assert res["status"] == "INGESTED"
    assert res["inserted_rows"] == 2
    assert res["quarantined_rows"] == 2
    assert set(res["quarantined_tickers"]) == {"CEC", "AECI"}
    assert not Path(f"{dst}-wal").exists()
    assert not Path(f"{dst}-shm").exists()

    # Warning logs emitted for GitHub Actions visibility
    warn_msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("CEC" in m and "2220.0000" in m for m in warn_msgs)
    assert any("AECI" in m and "11.5000" in m for m in warn_msgs)

    with sqlite3.connect(dst) as conn:
        assert str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower() == "delete"

        # Poisoned rows blocked from live eod_prices
        assert conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-02'"
        ).fetchone() is None
        assert conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'AECI' AND trade_date = '2026-03-02'"
        ).fetchone() is None

        # Valid rows in the exact same HTML snapshot ingested normally
        assert conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'ZANACO' AND trade_date = '2026-03-02'"
        ).fetchone() == (pytest.approx(9.10),)
        assert conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'FARM' AND trade_date = '2026-03-02'"
        ).fetchone() == (pytest.approx(5.95),)

        # Quarantine table stores full audit trail
        q_rows = {
            row[1]: row
            for row in conn.execute(
                "SELECT trade_date, ticker, prev_trade_date, prev_close, scraped_close, pct_change, reason, detected_at_utc "
                "FROM quarantined_prices"
            ).fetchall()
        }
        assert set(q_rows.keys()) == {"CEC", "AECI"}
        cec_q = q_rows["CEC"]
        assert cec_q[0] == "2026-03-02"
        assert cec_q[2] == "2026-03-01"
        assert cec_q[3] == pytest.approx(222.00)
        assert cec_q[4] == pytest.approx(2220.00)
        assert cec_q[5] == pytest.approx(900.0)
        assert cec_q[6] == "ANOMALOUS_SINGLE_DAY_JUMP_EXCEEDS_30PCT"
        assert cec_q[7].endswith("Z")

        aeci_q = q_rows["AECI"]
        assert aeci_q[2] == "2026-02-23"
        assert aeci_q[3] == pytest.approx(115.00)
        assert aeci_q[4] == pytest.approx(11.50)
        assert aeci_q[5] == pytest.approx(-90.0)
        assert aeci_q[6] == "ANOMALOUS_SINGLE_DAY_JUMP_EXCEEDS_30PCT"

    # Re-ingesting a modified board that still carries the same poisoned CEC row must not violate UNIQUE constraint
    html_retry = _build_tablepress_html([
        ("CECZ", "ZM0000000136", 222.00, 2220.00, 10, 500, 1110000.00),
        ("ZNCO", "ZM0000000250", 8.84, 9.15, 5, 2500, 22875.00),
    ])
    res_retry = scrape_luse_eod.ingest_snapshot(
        scrape_luse_eod.parse_luse_table_html(html_retry),
        db_path=dst,
        trade_date="2026-03-02",
    )
    assert res_retry["status"] == "INGESTED"
    assert res_retry["quarantined_rows"] == 1
    assert res_retry["updated_rows"] == 1
    with sqlite3.connect(dst) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM quarantined_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-02'"
        ).fetchone()[0] == 1


def test_scraper_allow_jumps_override_and_threshold_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """allow_jumps=True / --allow-jumps permits verified >30% moves; env/CLI thresholds work."""
    from scripts import scrape_luse_eod

    dst = tmp_path / "luse_override.db"
    shutil.copy2(REAL_DB, dst)

    # 1. Direct Python API: allow_jumps=True permits a verified +50% move (CEC 18.47 -> 27.71)
    cec_plus_50 = round(18.47 * 1.50, 2)
    html_override = _build_tablepress_html([
        ("CECZ", "ZM0000000136", 18.47, cec_plus_50, 8, 3000, cec_plus_50 * 3000),
    ])
    res_allow = scrape_luse_eod.ingest_snapshot(
        scrape_luse_eod.parse_luse_table_html(html_override),
        db_path=dst,
        trade_date="2026-03-02",
        allow_jumps=True,
    )
    assert res_allow["status"] == "INGESTED"
    assert res_allow["inserted_rows"] == 1
    assert res_allow["quarantined_rows"] == 0
    with sqlite3.connect(dst) as conn:
        assert conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-02'"
        ).fetchone() == (pytest.approx(cec_plus_50),)
        assert conn.execute("SELECT COUNT(*) FROM quarantined_prices").fetchone()[0] == 0

    # 2. CLI two-step workflow: verified 2-for-1 split (-50%) quarantined first, then ingested via --allow-jumps
    split_price = round(cec_plus_50 * 0.50, 2)
    split_html_file = tmp_path / "split_board.html"
    split_html_file.write_text(
        _build_tablepress_html([
            ("CECZ", "ZM0000000136", cec_plus_50, split_price, 12, 6000, split_price * 6000),
        ]),
        encoding="utf-8",
    )
    rc_blocked = scrape_luse_eod.main(
        ["--html-file", str(split_html_file), "--db", str(dst), "--trade-date", "2026-03-03"]
    )
    assert rc_blocked == 0
    with sqlite3.connect(dst) as conn:
        assert conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-03'"
        ).fetchone() is None
        assert conn.execute(
            "SELECT COUNT(*) FROM quarantined_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-03'"
        ).fetchone()[0] == 1

    # Re-run exact same HTML with --allow-jumps: bypasses unchanged-board skip & ingests split cleanly
    rc_allowed = scrape_luse_eod.main(
        ["--html-file", str(split_html_file), "--db", str(dst), "--trade-date", "2026-03-03", "--allow-jumps"]
    )
    assert rc_allowed == 0
    with sqlite3.connect(dst) as conn:
        assert conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-03'"
        ).fetchone() == (pytest.approx(split_price),)

    # 3. Verify LUSE_MAX_JUMP_PCT env var and --max-jump-pct CLI precedence
    monkeypatch.setenv("LUSE_MAX_JUMP_PCT", "0.10")
    cec_plus_15 = round(split_price * 1.15, 2)
    env_html_file = tmp_path / "env_thresh.html"
    env_html_file.write_text(
        _build_tablepress_html([
            ("CECZ", "ZM0000000136", split_price, cec_plus_15, 3, 500, cec_plus_15 * 500),
        ]),
        encoding="utf-8",
    )
    res_env = scrape_luse_eod.ingest_snapshot(
        scrape_luse_eod.parse_luse_table_html(env_html_file.read_text(encoding="utf-8")),
        db_path=dst,
        trade_date="2026-03-04",
    )
    assert res_env["quarantined_rows"] == 1
    with sqlite3.connect(dst) as conn:
        reason = conn.execute(
            "SELECT reason FROM quarantined_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-04'"
        ).fetchone()[0]
        assert reason == "ANOMALOUS_SINGLE_DAY_JUMP_EXCEEDS_10PCT"

    # CLI --max-jump-pct 0.20 (without --allow-jumps) overrides LUSE_MAX_JUMP_PCT=0.10 and accepts +15%
    cli_thresh_html = tmp_path / "cli_thresh.html"
    cli_thresh_html.write_text(
        _build_tablepress_html([
            ("CECZ", "ZM0000000136", split_price, cec_plus_15, 4, 600, cec_plus_15 * 600),
        ]),
        encoding="utf-8",
    )
    rc_cli_thresh = scrape_luse_eod.main(
        [
            "--html-file", str(cli_thresh_html),
            "--db", str(dst),
            "--trade-date", "2026-03-05",
            "--max-jump-pct", "0.20",
        ]
    )
    assert rc_cli_thresh == 0
    with sqlite3.connect(dst) as conn:
        assert conn.execute(
            "SELECT close_zmw FROM eod_prices WHERE ticker = 'CEC' AND trade_date = '2026-03-05'"
        ).fetchone() == (pytest.approx(cec_plus_15),)

    # Direct Python API max_jump_pct=0.20 also overrides LUSE_MAX_JUMP_PCT=0.10 cleanly
    cec_plus_15_next = round(cec_plus_15 * 1.15, 2)
    res_arg = scrape_luse_eod.ingest_snapshot(
        scrape_luse_eod.parse_luse_table_html(
            _build_tablepress_html([
                ("CECZ", "ZM0000000136", cec_plus_15, cec_plus_15_next, 3, 500, cec_plus_15_next * 500),
            ])
        ),
        db_path=dst,
        trade_date="2026-03-06",
        max_jump_pct=0.20,
    )
    assert res_arg["quarantined_rows"] == 0
    assert res_arg["inserted_rows"] == 1


class _UntrustedPicklePayload:
    """Synthetic OWASP A08 gadget used to verify weights_only=True rejects arbitrary pickle execution."""

    executed = False

    @classmethod
    def trigger(cls) -> dict:
        cls.executed = True
        return {}

    def __reduce__(self):
        return (self.__class__.trigger, ())


def test_safe_pytorch_checkpoint_deserialization(
    tmp_db: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Confirm inference.load_artifacts enforces torch.load(..., weights_only=True) with no unsafe fallback."""
    real_torch_load = torch.load
    recorded_calls: list[dict] = []

    def spy_torch_load(*args, **kwargs):
        recorded_calls.append({"args": args, "kwargs": dict(kwargs)})
        return real_torch_load(*args, **kwargs)

    monkeypatch.setattr(inference.torch, "load", spy_torch_load)

    loaded = inference.load_artifacts(MODELS_DIR)

    # Strictly one torch.load call with map_location="cpu" and weights_only=True (no unsafe fallback)
    assert len(recorded_calls) == 1
    call_kwargs = recorded_calls[0]["kwargs"]
    assert call_kwargs.get("map_location") == "cpu"
    assert call_kwargs.get("weights_only") is True

    # Real checkpoint runs inference cleanly and produces valid calibrated probabilities & returns
    hist = db.fetch_ticker_history("CEC", tier=1, db_path=tmp_db)
    pred = inference.run_inference(hist, "CEC", loaded)
    assert pred["status"] == "OK"
    assert math.isfinite(pred["raw_logit"])
    assert math.isfinite(pred["up_probability"])
    assert 0.0 <= pred["up_probability"] <= 1.0
    assert math.isfinite(pred["pred_return_pct"])
    expected_prob = inference.platt_calibrate(
        pred["raw_logit"], loaded["platt_coef"], loaded["platt_intercept"]
    )
    assert pred["up_probability"] == pytest.approx(expected_prob, abs=1e-12)

    # Verify untrusted pickle payload is rejected under weights_only=True without executing __reduce__
    _UntrustedPicklePayload.executed = False
    poisoned_pt = tmp_path / "poisoned_checkpoint.pt"
    torch.save({"payload": _UntrustedPicklePayload()}, poisoned_pt)
    with pytest.raises(Exception):
        real_torch_load(poisoned_pt, map_location="cpu", weights_only=True)
    assert _UntrustedPicklePayload.executed is False
