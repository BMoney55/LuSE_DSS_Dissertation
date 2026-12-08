"""Artifact loading, feature parity, PyTorch_GRU inference, drivers, liquidity & ZMW fee math.

Implements PROTOTYPE_SPEC.md Section 3. Hard invariants:

* The 22-feature ML vector is built ONLY from ``close_zmw``, ``volume``, ``pe_ratio``,
  ``pb_ratio`` and ``div_yield``. ``corporate_financials`` columns never enter it.
* ``scaler.transform`` always receives a ``float64`` ndarray in exact ``continuous_cols`` order.
* The model is always in ``eval()`` mode, runs inside ``torch.inference_mode()``,
  and loads checkpoints safely with ``torch.load(..., map_location="cpu", weights_only=True)``.
"""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path
from typing import Any, Literal

import joblib
import numpy as np
import pandas as pd
import torch
from torch import nn

from . import db

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MODELS_DIR = ROOT_DIR / "models"

ARTIFACT_FILES: dict[str, str] = {
    "feature_list": "feature_list.json",
    "clip_bounds": "clip_bounds.json",
    "metadata": "model_metadata.json",
    "scaler": "scaler.joblib",
    "checkpoint": "best_model_sequence.pt",
}

EXPECTED_CONTINUOUS = 14
EXPECTED_PASSTHROUGH = 8
EXPECTED_FEATURES = 22
EXPECTED_SEQ_LEN = 15
LOW_HISTORY_ROWS = 60
STALE_DATA_DAYS = 7
MICRO_BUDGET_THRESHOLD_ZMW = 10.0
SETTLEMENT_NOTE = "LuSE trades settle on a T+3 cycle (3 business days after execution)."
DEFAULT_MODEL_NAME = "PyTorch_GRU"

_LOWER_IS_BETTER = ("vol_20d", "days_since_last_trade")
_VALUATION = ("pe_ratio", "pb_ratio")
_HIGHER_AND_POSITIVE = ("ret_5d", "ret_20d", "price_to_ma20", "ma5_to_ma20", "div_yield")
_HIGHER_IS_BETTER = ("macd_diff_norm", "roll_vol_20d_log")


# ---------------------------------------------------------------------------
# Model architecture (must match the Colab export exactly)
# ---------------------------------------------------------------------------
class CompactSequenceNet(nn.Module):
    def __init__(
        self,
        input_dim: int = 22,
        hidden_size: int = 32,
        dropout: float = 0.30,
        rnn_type: str = "GRU",
    ):
        super().__init__()
        rnn_cls = nn.GRU if rnn_type.upper() == "GRU" else nn.LSTM
        self.rnn = rnn_cls(
            input_size=input_dim,
            hidden_size=hidden_size,
            num_layers=1,
            batch_first=True,
        )
        self.norm = nn.LayerNorm(hidden_size)
        self.drop = nn.Dropout(dropout)
        self.cls_head = nn.Linear(hidden_size, 1)
        self.reg_head = nn.Linear(hidden_size, 1)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        out, _ = self.rnn(x)  # (batch, seq_len, hidden_size)
        last_h = self.drop(self.norm(out[:, -1, :]))
        logit = self.cls_head(last_h).squeeze(-1)
        reg = self.reg_head(last_h).squeeze(-1)
        return logit, reg


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(f"Artifact contract violation: {message}")


def _finite_float(value: Any, name: str) -> float:
    if value is None:
        raise RuntimeError(f"Artifact contract violation: '{name}' is missing.")
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Artifact contract violation: '{name}' is not numeric ({value!r}).") from exc
    if not math.isfinite(out):
        raise RuntimeError(f"Artifact contract violation: '{name}' is not finite ({out}).")
    return out


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise RuntimeError(f"{path.name} must contain a JSON object.")
    return data


def _find_key(obj: Any, key: str, depth: int = 0, max_depth: int = 6) -> Any:
    """Depth-first search for ``key`` inside nested dicts/lists (metadata layout tolerant)."""
    if depth > max_depth:
        return None
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for value in obj.values():
            found = _find_key(value, key, depth + 1, max_depth)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _find_key(value, key, depth + 1, max_depth)
            if found is not None:
                return found
    return None


def _lookup_metadata(metadata: dict, key: str) -> Any:
    best = metadata.get("best_model") if isinstance(metadata.get("best_model"), dict) else {}
    metrics = best.get("metrics") if isinstance(best.get("metrics"), dict) else {}
    for source in (
        metrics,
        best,
        metadata.get("primary_split_summary"),
        metadata.get("cost_aware_backtest_config"),
        metadata,
    ):
        if isinstance(source, dict) and key in source:
            return source[key]
    return _find_key(metadata, key)


def _optional_float(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


# ---------------------------------------------------------------------------
# 3.1 Fail-fast artifact loader
# ---------------------------------------------------------------------------
def load_artifacts(models_dir: str | Path | None = None) -> dict:
    mdir = Path(models_dir).resolve() if models_dir is not None else DEFAULT_MODELS_DIR
    paths = {name: mdir / filename for name, filename in ARTIFACT_FILES.items()}
    missing = [str(p) for p in paths.values() if not p.is_file()]
    if missing:
        raise RuntimeError("Missing model artifacts: " + ", ".join(missing))

    feature_list = _read_json(paths["feature_list"])
    clip_bounds = _read_json(paths["clip_bounds"])
    metadata = _read_json(paths["metadata"])
    scaler = joblib.load(paths["scaler"])
    ckpt = torch.load(paths["checkpoint"], map_location="cpu", weights_only=True)
    _require(isinstance(ckpt, dict) and "state_dict" in ckpt,
             "best_model_sequence.pt must be a dict checkpoint containing 'state_dict'.")

    # --- Feature order contracts -------------------------------------------------
    continuous = list(feature_list.get("continuous_features", []))
    passthrough = list(feature_list.get("passthrough_features", []))
    active = list(feature_list.get("active_features", []))
    expected_passthrough = [f"ticker_{t}" for t in db.LOCKED_TICKERS]

    _require(len(continuous) == EXPECTED_CONTINUOUS, "continuous_features must contain 14 columns.")
    _require(continuous == list(clip_bounds.get("continuous_cols", [])),
             "feature_list.continuous_features != clip_bounds.continuous_cols.")
    _require(len(passthrough) == EXPECTED_PASSTHROUGH, "passthrough_features must contain 8 columns.")
    _require(passthrough == list(clip_bounds.get("passthrough_cols", [])) == expected_passthrough,
             "passthrough_features / passthrough_cols / LOCKED_TICKERS one-hot order mismatch.")
    _require(active == continuous + passthrough and len(active) == EXPECTED_FEATURES,
             "active_features must equal continuous_features + passthrough_features (22).")
    _require(db.LOCKED_TICKERS == tuple(feature_list.get("locked_tickers", [])),
             "db.LOCKED_TICKERS != feature_list.locked_tickers.")

    # --- Scaler ------------------------------------------------------------------
    _require(int(getattr(scaler, "n_features_in_", -1)) == EXPECTED_CONTINUOUS,
             "scaler.n_features_in_ must equal 14.")
    names_in = getattr(scaler, "feature_names_in_", None)
    if names_in is not None:
        _require(list(names_in) == continuous, "scaler.feature_names_in_ order != continuous_cols.")

    # --- Checkpoint --------------------------------------------------------------
    for key in ("input_dim", "seq_len", "platt_coef", "platt_intercept"):
        _require(key in ckpt, f"checkpoint is missing '{key}'.")
    input_dim = int(ckpt["input_dim"])
    seq_len = int(ckpt["seq_len"])
    _require(input_dim == EXPECTED_FEATURES, f"checkpoint input_dim={input_dim}, expected 22.")
    _require(seq_len == int(feature_list.get("seq_len", -1)) == EXPECTED_SEQ_LEN,
             "checkpoint seq_len, feature_list seq_len and 15 must all agree.")
    platt_coef = _finite_float(ckpt["platt_coef"], "platt_coef")
    platt_intercept = _finite_float(ckpt["platt_intercept"], "platt_intercept")

    # --- Metadata ----------------------------------------------------------------
    best = metadata.get("best_model")
    _require(isinstance(best, dict) and isinstance(best.get("metrics"), dict),
             "model_metadata.best_model.metrics must be a dict.")
    val_mae = _finite_float(best["metrics"].get("val_mae"), "best_model.metrics.val_mae")

    raw_threshold = _lookup_metadata(metadata, "chosen_confidence_threshold")
    threshold = _finite_float(raw_threshold, "chosen_confidence_threshold")
    if 1.0 < threshold <= 100.0:  # tolerate a percentage-formatted export
        threshold /= 100.0
    _require(0.0 < threshold < 1.0, f"chosen_confidence_threshold={threshold} must be within (0, 1).")

    model_name = DEFAULT_MODEL_NAME
    for key in ("name", "model_name", "model"):
        if isinstance(best.get(key), str) and best[key].strip():
            model_name = best[key].strip()
            break

    # --- Clip bounds -------------------------------------------------------------
    winsor_cols = list(clip_bounds.get("winsor_cols", []))
    bounds = clip_bounds.get("winsor_bounds", {})
    medians = clip_bounds.get("train_medians", {})
    for col in continuous:
        _require(col in medians, f"train_medians is missing '{col}'.")
        _finite_float(medians[col], f"train_medians.{col}")
    for col in winsor_cols:
        _require(col in continuous, f"winsor column '{col}' is not a continuous feature.")
        _require(col in bounds, f"winsor_bounds is missing '{col}'.")
        lower = _finite_float(bounds[col].get("lower"), f"winsor_bounds.{col}.lower")
        upper = _finite_float(bounds[col].get("upper"), f"winsor_bounds.{col}.upper")
        _require(lower <= float(medians[col]) <= upper,
                 f"train_medians['{col}'] lies outside its winsor bounds.")

    # --- Model -------------------------------------------------------------------
    model = CompactSequenceNet(
        input_dim=input_dim,
        hidden_size=int(ckpt.get("hidden_size", 32)),
        dropout=float(ckpt.get("dropout", 0.30)),
        rnn_type=str(ckpt.get("rnn_type", "GRU")),
    )
    model.load_state_dict(ckpt["state_dict"], strict=True)
    model.eval()

    return {
        "feature_list": feature_list,
        "clip_bounds": clip_bounds,
        "metadata": metadata,
        "scaler": scaler,
        "model": model,
        "model_name": model_name,
        "seq_len": seq_len,
        "horizon_days": int(feature_list.get("horizon_days", 20)),
        "platt_coef": platt_coef,
        "platt_intercept": platt_intercept,
        "chosen_confidence_threshold": threshold,
        "val_mae": val_mae,
        "max_zero_trade_pct_filter": _optional_float(_lookup_metadata(metadata, "max_zero_trade_pct_filter")),
        "train_end": _lookup_metadata(metadata, "train_end"),
        "val_roc_auc": _optional_float(_lookup_metadata(metadata, "val_roc_auc")),
        "test_roc_auc": _optional_float(_lookup_metadata(metadata, "test_roc_auc")),
        "models_dir": str(mdir),
    }


# ---------------------------------------------------------------------------
# 3.2 Feature engineering (broker EOD data only)
# ---------------------------------------------------------------------------
def compute_features(
    history_df: pd.DataFrame,
    ticker: str,
    feature_config: dict,
) -> pd.DataFrame:
    required = ("trade_date", "close_zmw", "volume", "pe_ratio", "pb_ratio", "div_yield")
    missing = [c for c in required if c not in history_df.columns]
    if missing:
        raise ValueError(f"history_df is missing required columns: {missing}")
    if f"ticker_{ticker}" not in feature_config["passthrough_features"]:
        raise ValueError(f"Ticker {ticker!r} has no one-hot slot in the trained model.")

    # Only these five EOD columns may influence the ML vector.
    df = history_df.loc[:, list(required)].sort_values("trade_date").reset_index(drop=True)
    close = pd.to_numeric(df["close_zmw"], errors="coerce").astype(np.float64)
    vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).astype(np.float64)

    out = pd.DataFrame(index=df.index)
    daily_ret = close.pct_change(fill_method=None)

    out["ret_5d"] = close.pct_change(5, fill_method=None)
    out["ret_20d"] = close.pct_change(20, fill_method=None)

    ma5 = close.rolling(5, min_periods=1).mean()
    ma20 = close.rolling(20, min_periods=1).mean()
    out["price_to_ma20"] = (close / ma20.replace(0.0, np.nan)) - 1.0
    out["ma5_to_ma20"] = (ma5 / ma20.replace(0.0, np.nan)) - 1.0

    # RSI(14) with explicit flat-window handling
    delta = close.diff()
    gain = delta.clip(lower=0.0).rolling(14, min_periods=14).mean()
    loss = (-delta.clip(upper=0.0)).rolling(14, min_periods=14).mean()
    rs = gain / loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi = np.where((gain == 0.0) & (loss == 0.0), 50.0, rsi)
    rsi = np.where((loss == 0.0) & (gain > 0.0), 100.0, rsi)
    rsi = np.where((gain == 0.0) & (loss > 0.0), 0.0, rsi)
    out["rsi_14"] = pd.Series(rsi, index=df.index, dtype=np.float64)

    # Normalized MACD histogram
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal9 = macd.ewm(span=9, adjust=False).mean()
    out["macd_diff_norm"] = (macd - signal9) / close.replace(0.0, np.nan)

    # Volatility & Liquidity
    out["vol_20d"] = daily_ret.rolling(20, min_periods=2).std()
    out["zero_trade_pct_20d"] = (vol <= 0.0).astype(np.float64).rolling(20, min_periods=1).mean()

    days_since = np.zeros(len(vol), dtype=np.float64)
    counter = 0.0
    for i, v in enumerate(vol.to_numpy()):
        if v > 0.0:
            counter = 0.0
        else:
            counter += 1.0
        days_since[i] = counter
    out["days_since_last_trade"] = days_since

    roll_vol_60 = vol.rolling(60, min_periods=1).mean()
    out["vol_ratio_60d"] = (vol / roll_vol_60.replace(0.0, np.nan)).fillna(0.0)
    out["roll_vol_20d_log"] = np.log1p(vol.rolling(20, min_periods=1).mean().clip(lower=0.0))

    # Broker bulletin valuation ratios
    for col in ("pe_ratio", "pb_ratio", "div_yield"):
        out[col] = pd.to_numeric(df[col], errors="coerce").astype(np.float64)

    # Unscaled one-hot ticker passthrough columns
    for col in feature_config["passthrough_features"]:
        out[col] = 1.0 if col == f"ticker_{ticker}" else 0.0

    return out[feature_config["active_features"]]


# ---------------------------------------------------------------------------
# 3.3 Preprocessing & tensor construction
# ---------------------------------------------------------------------------
def preprocess_features(
    features_df: pd.DataFrame,
    clip_bounds: dict,
    scaler: Any,
    feature_config: dict,
) -> tuple[np.ndarray, pd.Series]:
    """Return the full ``(N, 22)`` model matrix and the latest imputed+clipped (unscaled) row."""
    continuous = list(feature_config["continuous_features"])
    passthrough = list(feature_config["passthrough_features"])
    missing = [c for c in continuous + passthrough if c not in features_df.columns]
    if missing:
        raise ValueError(f"features_df is missing columns: {missing}")
    if features_df.empty:
        raise ValueError("features_df is empty.")

    medians = clip_bounds["train_medians"]
    bounds = clip_bounds["winsor_bounds"]

    x_cont = features_df.loc[:, continuous].astype(np.float64).replace([np.inf, -np.inf], np.nan)
    for col in continuous:
        x_cont[col] = x_cont[col].fillna(float(medians[col]))
    for col in clip_bounds.get("winsor_cols", []):
        x_cont[col] = x_cont[col].clip(lower=float(bounds[col]["lower"]), upper=float(bounds[col]["upper"]))

    latest_row = x_cont.iloc[-1].copy()

    x_cont_array = x_cont.to_numpy(dtype=np.float64)  # exact continuous_cols order, float64 ndarray
    x_scaled = np.asarray(scaler.transform(x_cont_array), dtype=np.float64)
    x_pass = features_df.loc[:, passthrough].to_numpy(dtype=np.float64)
    x_all = np.hstack([x_scaled, x_pass])

    if x_all.shape[1] != len(continuous) + len(passthrough):
        raise ValueError(f"Unexpected model matrix width {x_all.shape[1]}.")
    if not np.isfinite(x_all).all():
        raise ValueError("Model matrix contains NaN/Inf after preprocessing.")
    return x_all, latest_row


def build_sequence_tensor(
    features_df: pd.DataFrame,
    clip_bounds: dict,
    scaler: Any,
    feature_config: dict,
) -> torch.Tensor:
    seq_len = int(feature_config.get("seq_len", EXPECTED_SEQ_LEN))
    if len(features_df) < seq_len:
        raise ValueError(f"At least {seq_len} rows are required; got {len(features_df)}.")
    x_all, _ = preprocess_features(features_df, clip_bounds, scaler, feature_config)
    return torch.tensor(x_all[-seq_len:], dtype=torch.float32).unsqueeze(0)


def platt_calibrate(raw_logit: float, platt_coef: float, platt_intercept: float) -> float:
    """Positive-slope Platt scaling: ``1 / (1 + exp(-(coef * logit + intercept)))``."""
    z = float(platt_coef) * float(raw_logit) + float(platt_intercept)
    z = max(-50.0, min(50.0, z))  # overflow guard
    return 1.0 / (1.0 + math.exp(-z))


# ---------------------------------------------------------------------------
# 3.4 Plain-English drivers
# ---------------------------------------------------------------------------
_NAME_KEYS = ("feature", "name", "feature_name", "column")
_VALUE_KEYS = ("importance", "mean_importance", "importance_mean", "value", "score")


def _importance_ranking(metadata: dict) -> list[tuple[str, float]]:
    raw = metadata.get("all_feature_importances")
    if raw is None:
        raw = metadata.get("top_feature_importances")
    if raw is None:
        raw = _find_key(metadata, "all_feature_importances") or _find_key(metadata, "top_feature_importances")

    pairs: list[tuple[str, float]] = []
    if isinstance(raw, dict):
        for name, value in raw.items():
            if isinstance(value, dict):
                value = next((value[k] for k in _VALUE_KEYS if k in value), None)
            score = _optional_float(value)
            pairs.append((str(name), score if score is not None else float("-inf")))
    elif isinstance(raw, list):
        for item in raw:
            name, value = None, None
            if isinstance(item, dict):
                name = next((item[k] for k in _NAME_KEYS if k in item), None)
                value = next((item[k] for k in _VALUE_KEYS if k in item), None)
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                name, value = item[0], item[1]
            if name is None:
                continue
            score = _optional_float(value)
            pairs.append((str(name), score if score is not None else float("-inf")))
    pairs.sort(key=lambda p: p[1], reverse=True)
    return pairs


def _driver_is_positive(feature: str, value: float, medians: dict) -> bool:
    if value is None or not math.isfinite(value):
        return False
    median = float(medians.get(feature, 0.0))
    if feature == "vol_ratio_60d":
        return value >= 1.0
    if feature == "zero_trade_pct_20d":
        return value <= 0.4
    if feature == "rsi_14":
        return 40.0 <= value <= 70.0
    if feature in _LOWER_IS_BETTER:
        return value <= median
    if feature in _VALUATION:
        return 0.0 < value <= median * 1.25
    if feature in _HIGHER_AND_POSITIVE:
        return value >= median and value > 0.0
    if feature in _HIGHER_IS_BETTER:
        return value >= median
    return value >= median


def extract_plain_english_drivers(
    latest_row: pd.Series,
    metadata: dict,
    feature_config: dict,
    clip_bounds: dict,
    top_n: int = 4,
) -> list[dict]:
    """Top-N continuous drivers (never ``ticker_*``) evaluated on the latest imputed+clipped row."""
    continuous = list(feature_config["continuous_features"])
    if not 1 <= int(top_n) <= len(continuous):
        raise ValueError(f"top_n must be between 1 and {len(continuous)}.")
    copy_map = feature_config.get("plain_english_drivers", {})
    medians = clip_bounds.get("train_medians", {})

    ranked = [name for name, _ in _importance_ranking(metadata) if name in continuous]
    importance_lookup = dict(_importance_ranking(metadata))
    ordered: list[str] = []
    for name in ranked + continuous:  # back-fill in feature order if importances are sparse
        if name not in ordered:
            ordered.append(name)
    selected = ordered[: int(top_n)]

    drivers: list[dict] = []
    for feature in selected:
        value = _optional_float(latest_row.get(feature))
        positive = _driver_is_positive(feature, value if value is not None else float("nan"), medians)
        copy = copy_map.get(feature, {})
        drivers.append({
            "feature": feature,
            "label": copy.get("label", feature),
            "direction": "positive" if positive else "negative",
            "is_positive": positive,
            "summary": copy.get("positive" if positive else "negative", ""),
            "explanation": copy.get("explanation", ""),
            "latest_value": value,
            "importance": _optional_float(importance_lookup.get(feature)),
        })
    return drivers


# ---------------------------------------------------------------------------
# 3.5 Session-based liquidity & dataset staleness
# ---------------------------------------------------------------------------
def evaluate_liquidity_risk(history_df: pd.DataFrame) -> dict:
    if history_df is None or history_df.empty or "volume" not in history_df.columns:
        return {
            "level": "NO_DATA",
            "badge": "NO DATA",
            "message": "No trading history is available for this counter.",
            "zero_trade_pct_20d": None,
            "sessions_since_active": None,
            "median_zero_trade_pct_250d": None,
            "window_sessions": 0,
            "partial_window": True,
        }

    df = history_df.sort_values("trade_date") if "trade_date" in history_df.columns else history_df
    vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).reset_index(drop=True)
    window = vol.tail(20)
    zero_count = int((window <= 0).sum())
    zero_trade_pct_20d = float(zero_count * 100.0 / len(window))

    active = (vol > 0).to_numpy()
    if not active.any():
        sessions_since_active = int(len(vol))
    else:
        sessions_since_active = int(len(vol) - 1 - int(np.flatnonzero(active)[-1]))

    rolling_zero = (vol <= 0).astype(np.float64).rolling(20, min_periods=1).mean() * 100.0
    median_250 = _optional_float(rolling_zero.tail(250).median())

    if zero_trade_pct_20d > 75.0 or sessions_since_active >= 10:
        level, badge = "HIGH_RISK", "HIGH LIQUIDITY RISK"
        message = "Very thin trading: you may struggle to buy or sell at the displayed price."
    elif zero_trade_pct_20d >= 40.0 or sessions_since_active >= 5:
        level, badge = "MODERATE_RISK", "MODERATE LIQUIDITY RISK"
        message = "Trading is intermittent: prices may be stale and orders may take time to fill."
    else:
        level, badge = "NORMAL", "NORMAL LIQUIDITY"
        message = "The counter has traded regularly over recent sessions."

    return {
        "level": level,
        "badge": badge,
        "message": message,
        "zero_trade_pct_20d": zero_trade_pct_20d,
        "sessions_since_active": sessions_since_active,
        "median_zero_trade_pct_250d": median_250,
        "window_sessions": int(len(window)),
        "partial_window": len(window) < 20,
    }


def compute_data_staleness(max_trade_date: Any, horizon_days: int = 20, today: date | None = None) -> dict:
    if max_trade_date is None or pd.isna(max_trade_date):
        return {"data_age_days": None, "as_of_date": None, "horizon_end_date": None,
                "is_stale": False, "horizon_days": int(horizon_days)}
    as_of = pd.Timestamp(max_trade_date).normalize()
    today = today or date.today()
    age = (today - as_of.date()).days
    horizon_end = (as_of + pd.offsets.BDay(int(horizon_days))).date()
    return {
        "data_age_days": int(age),
        "as_of_date": as_of.date(),
        "horizon_end_date": horizon_end,
        "is_stale": age > STALE_DATA_DAYS,
        "horizon_days": int(horizon_days),
    }


# ---------------------------------------------------------------------------
# 3.6 K5/K10+ ZMW whole-share fee simulator
# ---------------------------------------------------------------------------
def simulate_zmw_investment(
    budget_zmw: float,
    share_price_zmw: float,
    pred_return_pct: float,
    round_trip_fee: float = 0.035,
    *,
    return_source: Literal["model", "hypothetical"] = "model",
) -> dict:
    inputs = {
        "budget_zmw": budget_zmw,
        "share_price_zmw": share_price_zmw,
        "pred_return_pct": pred_return_pct,
        "round_trip_fee": round_trip_fee,
    }
    clean: dict[str, float] = {}
    for name, raw in inputs.items():
        if isinstance(raw, bool):
            raise ValueError(f"{name} must be a number.")
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a number.") from exc
        if not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number.")
        clean[name] = value

    budget = clean["budget_zmw"]
    price = clean["share_price_zmw"]
    ret_pct = clean["pred_return_pct"]
    fee = clean["round_trip_fee"]

    if return_source not in ("model", "hypothetical"):
        raise ValueError("return_source must be 'model' or 'hypothetical'.")
    if budget <= 0:
        raise ValueError("budget_zmw must be greater than 0.")
    if price <= 0:
        raise ValueError("share_price_zmw must be greater than 0.")
    if ret_pct <= -100.0:
        raise ValueError("pred_return_pct must be greater than -100%.")
    if return_source == "hypothetical" and not -99.0 <= ret_pct <= 200.0:
        raise ValueError("hypothetical_return_pct must be within [-99%, +200%].")
    if not 0.03 - 1e-9 <= fee <= 0.04 + 1e-9:
        raise ValueError("round_trip_fee must be between 0.03 and 0.04 (3%-4%).")
    fee = round(fee, 4)

    one_way_fee = fee / 2.0
    unit_entry_cost = price * (1.0 + one_way_fee)
    # Rounded UP to the nearest ngwee; tiny tolerance absorbs binary float noise (e.g. 1020.0000000001).
    min_required_zmw = math.ceil(unit_entry_cost * 100.0 - 1e-6) / 100.0

    whole_shares = max(0, int(math.floor(budget / unit_entry_cost + 1e-9)))
    while whole_shares > 0 and round(whole_shares * unit_entry_cost, 2) > budget + 1e-9:
        whole_shares -= 1

    breakeven_move_pct = ((1.0 + one_way_fee) / (1.0 - one_way_fee) - 1.0) * 100.0
    projected_exit_price = max(0.0, price * (1.0 + ret_pct / 100.0))
    clears_fee_hurdle = ret_pct >= breakeven_move_pct
    affordable = whole_shares > 0

    gross_entry_cost = whole_shares * price
    entry_fee = gross_entry_cost * one_way_fee
    total_spent = gross_entry_cost + entry_fee
    gross_exit_value = whole_shares * projected_exit_price
    exit_fee = gross_exit_value * one_way_fee
    net_exit_value = gross_exit_value - exit_fee
    total_fees = entry_fee + exit_fee
    net_profit = net_exit_value - total_spent
    net_return_pct = (net_profit / total_spent) * 100.0 if total_spent > 0 else 0.0

    if affordable:
        message = (f"You can afford {whole_shares:,} whole share(s) including entry fees.")
    else:
        message = (f"Budget is below the minimum cost of 1 share plus entry fees "
                   f"(K{min_required_zmw:,.2f} required).")

    return {
        "affordable": affordable,
        "whole_shares": int(whole_shares),
        "budget_zmw": round(budget, 2),
        "budget_band": "K5_MICRO" if budget < MICRO_BUDGET_THRESHOLD_ZMW else "K10_PLUS",
        "share_price_zmw": price,
        "round_trip_fee": fee,
        "one_way_fee": one_way_fee,
        "unit_entry_cost_zmw": round(unit_entry_cost, 4),
        "min_required_zmw": min_required_zmw,
        "gross_entry_cost_zmw": round(gross_entry_cost, 2),
        "entry_fee_zmw": round(entry_fee, 2),
        "total_spent_zmw": round(total_spent, 2),
        "unused_cash_zmw": max(0.0, round(budget - total_spent, 2)),
        "projected_exit_price_zmw": round(projected_exit_price, 4),
        "gross_exit_value_zmw": round(gross_exit_value, 2),
        "exit_fee_zmw": round(exit_fee, 2),
        "net_exit_value_zmw": round(net_exit_value, 2),
        "total_fees_zmw": round(total_fees, 2),
        "net_profit_zmw": round(net_profit, 2),
        "net_return_pct": round(net_return_pct, 4),
        "breakeven_move_pct": breakeven_move_pct,
        "clears_fee_hurdle": bool(clears_fee_hurdle),
        "pred_return_pct": ret_pct,
        "return_source": return_source,
        "verdict_allowed": return_source == "model",
        "message": message,
        "settlement_note": SETTLEMENT_NOTE,
    }


# ---------------------------------------------------------------------------
# Orchestration (Tier 1 only)
# ---------------------------------------------------------------------------
def run_inference(
    history_df: pd.DataFrame,
    ticker: str,
    artifacts: dict,
    global_trading_dates: pd.DatetimeIndex | None = None,
) -> dict:
    ticker = db.validate_ticker(ticker, tier=1)  # Tier 2 / invalid tickers raise ValueError
    seq_len = int(artifacts["seq_len"])
    rows = 0 if history_df is None else int(len(history_df))
    if rows < seq_len:
        return {"status": "INSUFFICIENT_HISTORY", "ticker": ticker, "rows_available": rows}

    hist = history_df.sort_values("trade_date").reset_index(drop=True)
    feature_config = artifacts["feature_list"]
    clip_bounds = artifacts["clip_bounds"]

    features = compute_features(hist, ticker, feature_config)
    x_all, latest_row = preprocess_features(features, clip_bounds, artifacts["scaler"], feature_config)
    tensor = torch.tensor(x_all[-seq_len:], dtype=torch.float32).unsqueeze(0)

    model: nn.Module = artifacts["model"]
    model.eval()
    with torch.inference_mode():
        logit, reg = model(tensor)
    raw_logit = float(logit.reshape(-1)[0].item())
    raw_reg = float(reg.reshape(-1)[0].item())

    up_prob = platt_calibrate(raw_logit, artifacts["platt_coef"], artifacts["platt_intercept"])
    pred_return_pct = raw_reg * 100.0
    band_pct = float(artifacts["val_mae"]) * 100.0
    threshold = float(artifacts["chosen_confidence_threshold"])

    liquidity = evaluate_liquidity_risk(hist)
    drivers = extract_plain_english_drivers(latest_row, artifacts["metadata"], feature_config, clip_bounds, top_n=4)
    actionable = (up_prob >= threshold) and (liquidity["level"] != "HIGH_RISK")

    trade_dates = pd.DatetimeIndex(pd.to_datetime(hist["trade_date"], errors="coerce")).dropna().normalize()
    has_date_gaps = False
    if global_trading_dates is not None and len(trade_dates):
        global_idx = pd.DatetimeIndex(pd.to_datetime(global_trading_dates, errors="coerce")).dropna().normalize()
        in_range = global_idx[(global_idx >= trade_dates.min()) & (global_idx <= trade_dates.max())]
        has_date_gaps = bool(len(in_range.difference(trade_dates)) > 0)

    low_history = rows < LOW_HISTORY_ROWS
    warnings: list[str] = []
    if low_history:
        warnings.append(
            f"Only {rows} sessions of history are available (fewer than {LOW_HISTORY_ROWS}); "
            "rolling indicators are still warming up, so treat this forecast with extra caution."
        )
    if has_date_gaps:
        warnings.append("This counter is missing some market trading dates; the 15-session window may span a gap.")

    reasons: list[str] = []
    if up_prob < threshold:
        reasons.append(f"calibrated up-probability {up_prob:.1%} is below the {threshold:.0%} confidence threshold")
    if liquidity["level"] == "HIGH_RISK":
        reasons.append("liquidity risk is HIGH")

    as_of = trade_dates.max() if len(trade_dates) else None
    close_series = pd.to_numeric(hist["close_zmw"], errors="coerce").dropna()
    return {
        "status": "OK",
        "ticker": ticker,
        "model_name": artifacts["model_name"],
        "horizon_days": int(artifacts["horizon_days"]),
        "as_of_date": as_of.date() if as_of is not None else None,
        "latest_close_zmw": float(close_series.iloc[-1]) if len(close_series) else None,
        "raw_logit": raw_logit,
        "up_probability": up_prob,
        "pred_return_pct": pred_return_pct,
        "uncertainty_band_pct": band_pct,
        "band_low_pct": pred_return_pct - band_pct,
        "band_high_pct": pred_return_pct + band_pct,
        "chosen_confidence_threshold": threshold,
        "actionable": bool(actionable),
        "not_actionable_reasons": reasons,
        "liquidity": liquidity,
        "drivers": drivers,
        "latest_feature_row": {k: float(v) for k, v in latest_row.items()},
        "low_history": low_history,
        "has_date_gaps": has_date_gaps,
        "rows_available": rows,
        "warnings": warnings,
    }
