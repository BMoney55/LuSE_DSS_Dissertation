"""Generate verified 300 DPI empirical figures for Chapter 4.

Reads strictly from verified repository artifacts:
  - ``models/model_metadata.json`` -> ``figures/fig4_1_feature_importance.png``
  - ``data/benchmark_results.csv`` -> ``figures/fig4_2_model_benchmark.png``
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parent.parent
META_PATH = ROOT / "models" / "model_metadata.json"
BENCH_PATH = ROOT / "data" / "benchmark_results.csv"
FIG_DIR = ROOT / "figures"

NAVY = "#0F172A"
TEAL = "#0D9488"
EMERALD = "#10B981"
AMBER = "#D97706"
CRIMSON = "#E11D48"
SLATE = "#64748B"
GRID_COLOR = "#E2E8F0"


def generate_fig4_1_feature_importance() -> Path:
    meta = json.loads(META_PATH.read_text(encoding="utf-8"))
    all_imp = meta["all_feature_importances"]

    # Keep all non-zero permutation importance features (13 of 22)
    rows = [r for r in all_imp if float(r["importance"]) > 0.0]
    rows.sort(key=lambda r: float(r["importance"]))  # ascending for barh (top at top)

    labels = []
    values_pct = []
    colors = []
    for r in rows:
        feat = r["feature"]
        lbl = r["plain_english_label"]
        is_ticker = feat.startswith("ticker_")
        if is_ticker:
            labels.append(f"{lbl}  [{feat}]")
            colors.append("#94A3B8")
        else:
            labels.append(f"{lbl}  [{feat}]")
            colors.append(TEAL)
        values_pct.append(float(r["importance"]) * 100.0)

    fig, ax = plt.subplots(figsize=(10.6, 6.4), dpi=300)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")

    y = np.arange(len(rows))
    bars = ax.barh(y, values_pct, height=0.66, color=colors, edgecolor="#FFFFFF", linewidth=0.6, zorder=3)

    # Highlight Top 4 continuous UI drivers visually with darker teal accent
    continuous_seen = 0
    for idx in range(len(rows) - 1, -1, -1):
        if not rows[idx]["feature"].startswith("ticker_"):
            continuous_seen += 1
            if continuous_seen <= 4:
                bars[idx].set_facecolor("#0F766E")

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9.2, color=NAVY)
    ax.set_xlabel("Normalized Validation ROC-AUC Permutation Importance (%)", fontsize=10.0, fontweight="bold", color=NAVY, labelpad=8)
    ax.set_title(
        "Production 20-Day PyTorch_GRU Feature Importance (Non-Zero Drivers, Seed = 42)",
        fontsize=11.6,
        fontweight="bold",
        color=NAVY,
        pad=14,
    )

    ax.set_xlim(0, max(values_pct) * 1.18)
    ax.grid(axis="x", linestyle="--", linewidth=0.7, color=GRID_COLOR, zorder=1)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")

    for bar, val, r in zip(bars, values_pct, rows):
        tag = ""
        if r["feature"] in ("rsi_14", "vol_20d", "price_to_ma20", "vol_ratio_60d"):
            tag = "  (UI Top 4)"
        ax.text(
            val + 0.65,
            bar.get_y() + bar.get_height() / 2.0,
            f"{val:.2f}%{tag}",
            va="center",
            ha="left",
            fontsize=8.6,
            fontweight=("bold" if tag else "normal"),
            color=(NAVY if tag else "#334155"),
            zorder=4,
        )

    top4_feats = {"rsi_14", "vol_20d", "price_to_ma20", "vol_ratio_60d"}
    top4_share = sum(float(r["importance"]) * 100.0 for r in rows if r["feature"] in top4_feats)
    other_cont_share = sum(
        float(r["importance"]) * 100.0
        for r in rows
        if not r["feature"].startswith("ticker_") and r["feature"] not in top4_feats
    )
    ticker_share = sum(float(r["importance"]) * 100.0 for r in rows if r["feature"].startswith("ticker_"))

    legend_handles = [
        Patch(facecolor="#0F766E", label=f"Top 4 Continuous Drivers (Displayed in Novice UI — {top4_share:.2f}% Share)"),
        Patch(facecolor=TEAL, label=f"Other Continuous Market / Valuation Drivers ({other_cont_share:.2f}% Share)"),
        Patch(facecolor="#94A3B8", label=f"Ticker One-Hot Controls (Excluded from Novice UI — {ticker_share:.2f}% Share)"),
    ]
    ax.legend(
        handles=legend_handles,
        loc="lower right",
        frameon=True,
        facecolor="#F8FAFC",
        edgecolor="#CBD5E1",
        fontsize=8.4,
    )

    fig.text(
        0.5,
        0.01,
        "Note: 9 remaining features (ret_5d, macd_diff_norm, zero_trade_pct_20d, roll_vol_20d_log, pe_ratio, pb_ratio, ticker_ZANACO/ZSUG/ATEL) recorded 0.00% validation permutation drop.",
        ha="center",
        fontsize=8.0,
        color=SLATE,
        style="italic",
    )

    plt.tight_layout(rect=[0, 0.035, 1, 1])
    out_path = FIG_DIR / "fig4_1_feature_importance.png"
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.14, facecolor="#FFFFFF")
    plt.close(fig)
    print(f"Saved: {out_path}")
    return out_path


def generate_fig4_2_model_benchmark() -> Path:
    df = pd.read_csv(BENCH_PATH)

    model_order = [
        "Baseline_Majority_Class",
        "Baseline_Naive_Persistence",
        "Logistic_Regression_Ridge",
        "RF_Technical_Only",
        "RF_Full_Calibrated",
        "XGBoost_Full_Calibrated",
        "PyTorch_LSTM",
        "PyTorch_GRU",
    ]
    short_names = {
        "Baseline_Majority_Class": "Majority Baseline",
        "Baseline_Naive_Persistence": "Naive Persistence",
        "Logistic_Regression_Ridge": "LogReg + Ridge",
        "RF_Technical_Only": "RF Tech-Only (19f)",
        "RF_Full_Calibrated": "RF Full Calibrated",
        "XGBoost_Full_Calibrated": "XGBoost Calibrated",
        "PyTorch_LSTM": "PyTorch LSTM",
        "PyTorch_GRU": "PyTorch GRU",
    }

    horizons = [
        (20, "Primary 20-Day Horizon (Val n = 888, Test n = 896)", "PyTorch_GRU"),
        (5, "Secondary 5-Day Horizon (Val n = 1,088, Test n = 1,096)", "XGBoost_Full_Calibrated"),
    ]
    metrics = [
        ("roc_auc", "ROC AUC (Higher is Better)", 1.0, (0.42, 0.795), 0.50, "Random (0.50)", "{:.4f}"),
        ("brier", "Brier Score (Lower is Better)", 1.0, (0.12, 0.325), 0.25, "Uninformative (0.25)", "{:.4f}"),
        ("mae", "Return MAE % (Lower is Better)", 100.0, (0.0, 22.5), None, None, "{:.2f}%"),
    ]

    fig, axes = plt.subplots(3, 2, figsize=(11.8, 11.4), dpi=300, sharey=True)
    fig.patch.set_facecolor("#FFFFFF")

    y = np.arange(len(model_order))[::-1]  # Majority at top, GRU at bottom
    bar_h = 0.36

    for col_idx, (h_days, col_title, val_winner) in enumerate(horizons):
        sub = df[df["horizon_days"] == h_days].set_index("model_name").loc[model_order]

        for row_idx, (m_key, m_title, scale, xlim, ref_val, ref_lbl, fmt) in enumerate(metrics):
            ax = axes[row_idx, col_idx]
            ax.set_facecolor("#FFFFFF")

            val_vals = sub[f"val_{m_key}"].to_numpy(dtype=float) * scale
            test_vals = sub[f"test_{m_key}"].to_numpy(dtype=float) * scale

            b_val = ax.barh(y + bar_h / 2, val_vals, height=bar_h, color=NAVY, label="Validation", zorder=3)
            b_tst = ax.barh(y - bar_h / 2, test_vals, height=bar_h, color=TEAL, label="Holdout Test", zorder=3)

            # Highlight validation winner's y-row softly
            win_pos = y[model_order.index(val_winner)]
            ax.axhspan(win_pos - 0.45, win_pos + 0.45, color="#FEF3C7", alpha=0.55, zorder=0)

            if ref_val is not None:
                ax.axvline(ref_val, color=CRIMSON, linestyle="--", linewidth=1.0, alpha=0.8, zorder=2)

            # Data labels
            span = xlim[1] - xlim[0]
            offset = span * 0.015
            for bar, v in zip(b_val, val_vals):
                ax.text(
                    v + offset,
                    bar.get_y() + bar.get_height() / 2.0,
                    fmt.format(v),
                    va="center",
                    ha="left",
                    fontsize=7.3,
                    color=NAVY,
                    zorder=4,
                )
            for bar, v in zip(b_tst, test_vals):
                ax.text(
                    v + offset,
                    bar.get_y() + bar.get_height() / 2.0,
                    fmt.format(v),
                    va="center",
                    ha="left",
                    fontsize=7.3,
                    color="#0F766E",
                    fontweight="bold",
                    zorder=4,
                )

            ax.set_xlim(xlim)
            ax.grid(axis="x", linestyle="--", linewidth=0.65, color=GRID_COLOR, zorder=1)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_color("#CBD5E1")
            ax.spines["bottom"].set_color("#CBD5E1")
            ax.tick_params(axis="x", labelsize=8.2)

            if row_idx == 0:
                ax.set_title(f"{col_title}\n(a{col_idx+1}) {m_title}", fontsize=9.8, fontweight="bold", color=NAVY, pad=8)
            else:
                panel_lbl = ["b", "c"][row_idx - 1]
                ax.set_title(f"({panel_lbl}{col_idx+1}) {m_title}", fontsize=9.4, fontweight="bold", color=NAVY, pad=6)

            if col_idx == 0:
                ax.set_yticks(y)
                ylabels = []
                for m in model_order:
                    lbl = short_names[m]
                    if m == "PyTorch_GRU":
                        lbl = f"{lbl} *"
                    ylabels.append(lbl)
                ax.set_yticklabels(ylabels, fontsize=8.8, color=NAVY)

    # Shared figure title & legend
    fig.suptitle(
        "Chronological Model Benchmark: Validation vs. Unseen Holdout Test (Core-8 LuSE Universe)",
        fontsize=12.4,
        fontweight="bold",
        color=NAVY,
        y=0.992,
    )
    legend_handles = [
        Patch(facecolor=NAVY, label="Validation Split (Model Selection & Calibration)"),
        Patch(facecolor=TEAL, label="Unseen Chronological Holdout Test"),
        Patch(facecolor="#FEF3C7", edgecolor="#F59E0B", label="Validation-Selected Horizon Winner (20d: PyTorch_GRU; 5d: XGBoost)"),
        plt.Line2D([0], [0], color=CRIMSON, linestyle="--", linewidth=1.2, label="Baseline Reference (AUC = 0.50 / Brier = 0.25)"),
    ]
    fig.legend(
        handles=legend_handles,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.962),
        ncol=2,
        frameon=True,
        facecolor="#F8FAFC",
        edgecolor="#CBD5E1",
        fontsize=8.4,
    )
    fig.text(
        0.5,
        0.008,
        "* Production deployment selected strictly on 20-day Validation ROC AUC (0.6560) with Brier tie-breaking (0.2074) — zero test-set leakage.",
        ha="center",
        fontsize=8.2,
        color=SLATE,
        style="italic",
    )

    plt.tight_layout(rect=[0, 0.025, 1, 0.915], h_pad=1.6, w_pad=1.2)
    out_path = FIG_DIR / "fig4_2_model_benchmark.png"
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.14, facecolor="#FFFFFF")
    plt.close(fig)
    print(f"Saved: {out_path}")
    return out_path


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    generate_fig4_1_feature_importance()
    generate_fig4_2_model_benchmark()
