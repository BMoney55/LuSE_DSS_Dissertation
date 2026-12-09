"""Generate and polish Chapter 3 pre-empirical diagrams and UI wireframes (300 DPI).

Updates all Chapter 3 figures requiring cleanup so that:
- Zero raw URLs or dead local repository file paths clutter the visuals.
- Zero real Chapter 4 empirical benchmark metrics appear in Chapter 3 wireframes
  (all model metrics use ``0.XX`` / ``XX.X%`` pre-empirical placeholders).
- All diagrams use plain-English architectural labels and crisp 300 DPI layout.

Figures rendered by this script:
- ``figures/fig3_1_dsrm.png``
- ``figures/fig3_2_context.png``
- ``figures/fig3_3_dfd_level1.png``
- ``figures/fig3_5_sequence.png``
- ``figures/fig3_6_erd.png``
- ``figures/fig3_8_ui_company_details.png``
- ``figures/fig3_9_ui_compare_benchmarks.png``
"""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Polygon

ROOT = Path(__file__).resolve().parent.parent
FIG_DIR = ROOT / "figures"

# Shared cohesive palette matching existing Chapter 3 diagrams
NAVY = "#1E3A5F"
NAVY_LIGHT = "#EFF6FF"
SLATE_TEXT = "#1E293B"
MUTED_TEXT = "#475569"
BORDER_BLUE = "#334E68"
CARD_BORDER = "#CBD5E1"
BG_LIGHT = "#F8FAFC"
TBL_HDR_BG = "#E2E8F0"

TEAL = "#136F63"
TEAL_BG = "#ECFDF5"

GOLD = "#9A6700"
GOLD_DARK = "#854D0E"
GOLD_BG = "#FEFCE8"

CRIMSON = "#991B1B"
CRIMSON_BG = "#FEF2F2"

GREEN_BG = "#DCFCE7"
GREEN_BORDER = "#86EFAC"
GREEN_TEXT = "#14532D"

AMBER_BG = "#FEF3C7"
AMBER_BORDER = "#FCD34D"
AMBER_TEXT = "#78350F"

RED_BG = "#FEE2E2"
RED_BORDER = "#FCA5A5"
RED_TEXT = "#7F1D1D"

BLUE_BG = "#EFF6FF"
BLUE_BORDER = "#93C5FD"

FONT = "DejaVu Sans"


def _rbox(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fc: str = "#FFFFFF",
    ec: str = CARD_BORDER,
    lw: float = 1.0,
    pad: float = 0.04,
    r: float = 0.10,
    ls: str = "-",
    zorder: int = 2,
) -> FancyBboxPatch:
    patch = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad={pad},rounding_size={r}",
        facecolor=fc,
        edgecolor=ec,
        linewidth=lw,
        linestyle=ls,
        zorder=zorder,
    )
    ax.add_patch(patch)
    return patch


def _header_card(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    hdr_h: float,
    title: str,
    body_lines: list[str],
    *,
    hdr_color: str = NAVY,
    body_fc: str = "#F8FAFC",
    ec: str | None = None,
    title_fs: float = 9.3,
    body_fs: float = 7.9,
    body_align: str = "center",
    zorder: int = 3,
) -> None:
    ec = ec or hdr_color
    _rbox(ax, x, y, w, h, fc=body_fc, ec=ec, lw=1.4, pad=0.0, r=0.10, zorder=zorder)
    # Header rounded top bar + square bottom overlap
    _rbox(ax, x, y + h - hdr_h, w, hdr_h, fc=hdr_color, ec=hdr_color, lw=0.8, pad=0.0, r=0.10, zorder=zorder + 1)
    ax.add_patch(
        plt.Rectangle(
            (x, y + h - hdr_h),
            w,
            hdr_h * 0.45,
            facecolor=hdr_color,
            edgecolor="none",
            zorder=zorder + 1,
        )
    )
    ax.text(
        x + w / 2,
        y + h - hdr_h / 2,
        title,
        ha="center",
        va="center",
        fontsize=title_fs,
        fontweight="bold",
        color="#FFFFFF",
        family=FONT,
        zorder=zorder + 2,
    )
    body_h = h - hdr_h
    if body_lines:
        if body_align == "center":
            text_str = "\n".join(body_lines)
            ax.text(
                x + w / 2,
                y + body_h / 2,
                text_str,
                ha="center",
                va="center",
                fontsize=body_fs,
                color=SLATE_TEXT,
                family=FONT,
                linespacing=1.45,
                zorder=zorder + 2,
            )
        else:
            top_y = y + body_h - 0.16
            step = (body_h - 0.24) / max(len(body_lines), 1)
            for idx, line in enumerate(body_lines):
                ax.text(
                    x + 0.14,
                    top_y - idx * step,
                    line,
                    ha="left",
                    va="top",
                    fontsize=body_fs,
                    color=SLATE_TEXT,
                    family=FONT,
                    zorder=zorder + 2,
                )


def _arrow(
    ax,
    p1: tuple[float, float],
    p2: tuple[float, float],
    *,
    color: str = NAVY,
    lw: float = 1.6,
    ls: str = "-",
    rad: float = 0.0,
    style: str = "-|>",
    ms: float = 13,
    zorder: int = 5,
) -> None:
    arr = FancyArrowPatch(
        p1,
        p2,
        connectionstyle=f"arc3,rad={rad}",
        arrowstyle=style,
        mutation_scale=ms,
        linewidth=lw,
        linestyle=ls,
        color=color,
        zorder=zorder,
    )
    ax.add_patch(arr)


def _save(fig, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.14, facecolor="#FFFFFF")
    plt.close(fig)
    print(f"Saved 300 DPI figure: {out_path}")


# =============================================================================
# FIGURE 3.1 — DSRM Paired with Iterative Prototyping
# =============================================================================
def render_fig3_1(out_path: Path = FIG_DIR / "fig3_1_dsrm.png") -> None:
    fig, ax = plt.subplots(figsize=(12.6, 8.6), dpi=300)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 6.8)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    ax.text(
        5.0,
        6.56,
        "Design Science Research Methodology (DSRM) Paired with Iterative Prototyping",
        ha="center",
        va="center",
        fontsize=14.0,
        fontweight="bold",
        color=NAVY,
        family=FONT,
    )
    ax.text(
        5.0,
        6.30,
        "Six-stage Peffers et al. DSRM lifecycle incorporating three empirical prototyping iterations and evaluation feedback",
        ha="center",
        va="center",
        fontsize=9.2,
        color=MUTED_TEXT,
        family=FONT,
    )

    # Top row: Stage 1 & Stage 2
    _header_card(
        ax,
        0.35,
        4.95,
        4.30,
        1.12,
        0.36,
        "Stage 1: Problem Identification & Motivation",
        [
            "LuSE thin trading & 61.94%–88.85% zero-return sessions;",
            "novice financial literacy, fee & behavioural barriers;",
            "broker bulletin & local investor workflow review",
        ],
        hdr_color=NAVY,
        body_fc=NAVY_LIGHT,
    )
    _header_card(
        ax,
        5.35,
        4.95,
        4.30,
        1.12,
        0.36,
        "Stage 2: Objectives & Requirements Definition",
        [
            "5 paired Objectives & Research Questions;",
            "5-dimension feasibility & cost-benefit study;",
            "functional (FR-01–FR-08) & quality rules (NFR-01–NFR-06)",
        ],
        hdr_color=NAVY,
        body_fc=NAVY_LIGHT,
    )
    _arrow(ax, (4.70, 5.51), (5.30, 5.51), color=SLATE_TEXT, lw=1.8)

    # Middle dashed container: Stage 3
    _rbox(ax, 0.35, 2.22, 9.30, 2.26, fc="#F5FBF9", ec=TEAL, lw=1.6, pad=0.0, r=0.14, ls="--", zorder=1)
    ax.text(
        0.55,
        4.28,
        "Stage 3: Design & Development — Iterative Prototyping Core",
        ha="left",
        va="center",
        fontsize=10.2,
        fontweight="bold",
        color=TEAL,
        family=FONT,
        zorder=2,
    )

    _header_card(
        ax,
        0.55,
        2.44,
        2.74,
        1.64,
        0.35,
        "Iteration 1: Data & Storage",
        [
            "1,028 of 1,030 broker PDFs parsed;",
            "Two-Tier 24-company registry",
            "(8 Tier 1 ML + 16 Tier 2 descriptive);",
            "normalized 6-table SQLite database",
            "& point-in-time disclosure view",
        ],
        hdr_color=TEAL,
        body_fc="#FFFFFF",
        title_fs=8.8,
        body_fs=7.6,
    )
    _header_card(
        ax,
        3.63,
        2.44,
        2.74,
        1.64,
        0.35,
        "Iteration 2: Offline Model Bench",
        [
            "22 market & company inputs;",
            "inside-training 2%/98% outlier capping;",
            "embargoed chronological splits;",
            "5-family bake-off across 5d & 20d;",
            "20-day GRU sequence model export",
        ],
        hdr_color=TEAL,
        body_fc="#FFFFFF",
        title_fs=8.8,
        body_fs=7.6,
    )
    _header_card(
        ax,
        6.71,
        2.44,
        2.74,
        1.64,
        0.35,
        "Iteration 3: Web UI & Daily Sync",
        [
            "Data access, prediction engine &",
            "4-screen browser interface;",
            "plain-English drivers & fee calculator;",
            "weekday LuSE sync (30% jump guard);",
            "automated verification test suite",
        ],
        hdr_color=TEAL,
        body_fc="#FFFFFF",
        title_fs=8.8,
        body_fs=7.6,
    )
    _arrow(ax, (3.32, 3.26), (3.59, 3.26), color=TEAL, lw=1.7, ms=12)
    _arrow(ax, (6.40, 3.26), (6.67, 3.26), color=TEAL, lw=1.7, ms=12)

    # Down arrow Stage 2 -> Stage 3
    _arrow(ax, (7.50, 4.92), (7.50, 4.52), color=SLATE_TEXT, lw=1.8)

    # Bottom row: Stage 4, Stage 5, Stage 6
    _header_card(
        ax,
        0.35,
        0.35,
        2.85,
        1.22,
        0.35,
        "Stage 4: Demonstration",
        [
            "End-to-end Daily Market Snapshot,",
            "Company Details, Compare & Benchmarks",
            "across all 24 Tier 1 & Tier 2 shares",
        ],
        hdr_color=NAVY,
        body_fc=NAVY_LIGHT,
        title_fs=8.9,
        body_fs=7.7,
    )
    _header_card(
        ax,
        3.575,
        0.35,
        2.85,
        1.22,
        0.35,
        "Stage 5: Rigorous Evaluation",
        [
            "After-fee backtest (~3.5% local fees),",
            "automated software & safety tests,",
            "& Nielsen usability walkthroughs",
        ],
        hdr_color=GOLD,
        body_fc=GOLD_BG,
        title_fs=8.9,
        body_fs=7.7,
    )
    _header_card(
        ax,
        6.80,
        0.35,
        2.85,
        1.22,
        0.35,
        "Stage 6: Communication",
        [
            "Plain-English design blueprint,",
            "candid empirical results, limitations,",
            "& recommendations (Chapters 1–5)",
        ],
        hdr_color=NAVY,
        body_fc=NAVY_LIGHT,
        title_fs=8.9,
        body_fs=7.7,
    )

    _arrow(ax, (1.78, 2.20), (1.78, 1.61), color=SLATE_TEXT, lw=1.8)
    _arrow(ax, (3.24, 0.96), (3.54, 0.96), color=SLATE_TEXT, lw=1.8)
    _arrow(ax, (6.46, 0.96), (6.76, 0.96), color=SLATE_TEXT, lw=1.8)

    # Dashed feedback loop Stage 5 -> Stage 3
    _arrow(ax, (5.00, 1.60), (5.00, 2.19), color=GOLD, lw=1.8, ls="--")
    _rbox(ax, 5.20, 1.72, 2.48, 0.36, fc="#FFFFFF", ec=CARD_BORDER, lw=0.9, pad=0.02, r=0.06, zorder=4)
    ax.text(
        6.44,
        1.90,
        "Iterative feedback: refine features,\nsafeguards, thresholds, or screen clarity",
        ha="center",
        va="center",
        fontsize=7.3,
        fontweight="bold",
        color=SLATE_TEXT,
        family=FONT,
        zorder=5,
    )

    _save(fig, out_path)


# =============================================================================
# FIGURE 3.2 — Context Diagram (Zero Raw URLs, Zero Dead File Links)
# =============================================================================
def render_fig3_2(out_path: Path = FIG_DIR / "fig3_2_context.png") -> None:
    fig, ax = plt.subplots(figsize=(12.8, 7.9), dpi=300)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 6.2)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    ax.text(
        5.0,
        5.96,
        "Context Diagram (Level 0) — LuSE Decision Support System",
        ha="center",
        va="center",
        fontsize=14.0,
        fontweight="bold",
        color=NAVY,
        family=FONT,
    )
    ax.text(
        5.0,
        5.71,
        "Public cloud web prototype, automated weekday LuSE market-table sync, and zero-personal-data boundary",
        ha="center",
        va="center",
        fontsize=9.1,
        color=MUTED_TEXT,
        family=FONT,
    )

    # Central Process 0
    _rbox(ax, 3.55, 1.88, 2.90, 2.38, fc=NAVY_LIGHT, ec=NAVY, lw=2.2, pad=0.0, r=0.16, zorder=2)
    _rbox(ax, 4.38, 3.92, 1.24, 0.24, fc=NAVY, ec=NAVY, lw=0.6, pad=0.0, r=0.06, zorder=3)
    ax.text(5.00, 4.04, "PROCESS 0", ha="center", va="center", fontsize=8.0, fontweight="bold", color="#FFFFFF", family=FONT, zorder=4)
    ax.text(5.00, 3.55, "LuSE Decision\nSupport System", ha="center", va="center", fontsize=12.2, fontweight="bold", color=NAVY, family=FONT, linespacing=1.18, zorder=4)
    ax.text(
        5.00,
        2.56,
        "Hosted on Streamlit Community Cloud\n(Public Prototype URL — see Appendix A)\nMulti-Page Web UI + Read-Only SQLite\n24-Company Two-Tier Universe · Zero-PII\nNon-Advisory Educational Tool (HTTPS)",
        ha="center",
        va="center",
        fontsize=7.6,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.45,
        zorder=4,
    )

    # Left External Entity: Novice Retail Investor
    _header_card(
        ax,
        0.25,
        2.44,
        2.28,
        1.36,
        0.34,
        "Novice Retail Investor",
        [
            "Desktop / Mobile Browser",
            "(Zero-Login HTTPS Session)",
            "",
            "Evaluates 8 Tier 1 ML &",
            "16 Tier 2 LuSE Counters",
        ],
        hdr_color=GOLD,
        body_fc=GOLD_BG,
        title_fs=8.9,
        body_fs=7.6,
    )

    # Top-Right External Entity: LuSE Public Market Data & Archives
    _header_card(
        ax,
        7.38,
        4.20,
        2.38,
        1.22,
        0.40,
        "LuSE Public Daily Table\n& Broker / Company Archives",
        [
            "Public Daily Stock Table (Appendix A)",
            "1,028 Parsed Broker PDF Bulletins",
            "Display-Only Company Disclosures",
        ],
        hdr_color=GOLD,
        body_fc=GOLD_BG,
        title_fs=8.2,
        body_fs=7.5,
    )

    # Mid-Right External Entity: Automated Weekday Sync
    _header_card(
        ax,
        7.38,
        2.50,
        2.38,
        1.24,
        0.40,
        "Automated Weekday\nMarket-Update Job",
        [
            "Runs Weekdays 17:15 CAT (Post-Close)",
            "Duplicate-Board Digital Fingerprint",
            "±30% Single-Day Jump Quarantine",
            "Clean Database Commit on Changes",
        ],
        hdr_color=CRIMSON,
        body_fc=CRIMSON_BG,
        title_fs=8.2,
        body_fs=7.4,
    )

    # Bottom-Right External Entity: Developer / Offline Cloud Training
    _header_card(
        ax,
        7.38,
        0.82,
        2.38,
        1.22,
        0.40,
        "Developer & Offline\nCloud Training Pipeline",
        [
            "22-Input Feature Engineering,",
            "Chronological 5-Family Bake-Off,",
            "Tier 2 Seeding & Automated Tests",
        ],
        hdr_color=TEAL,
        body_fc=TEAL_BG,
        title_fs=8.2,
        body_fs=7.5,
    )

    # Arrows + Label Callouts
    # Investor -> System
    _arrow(ax, (1.42, 3.83), (3.52, 3.60), color=NAVY, lw=1.7, rad=-0.16)
    _rbox(ax, 0.45, 4.24, 2.72, 0.56, fc="#FFFFFF", ec=CARD_BORDER, lw=0.95, pad=0.02, r=0.07, zorder=4)
    ax.text(
        1.81,
        4.52,
        "HTTPS: screen choice, search/tier filter,\nselected share (24 counters), budget\n(K1–K100,000), & fee rate (3.0%–4.0%)",
        ha="center",
        va="center",
        fontsize=7.3,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.35,
        zorder=5,
    )

    # System -> Investor
    _arrow(ax, (3.52, 2.52), (1.42, 2.38), color=NAVY, lw=1.7, rad=-0.16)
    _rbox(ax, 0.36, 1.00, 2.86, 0.72, fc="#FFFFFF", ec=CARD_BORDER, lw=0.95, pad=0.02, r=0.07, zorder=4)
    ax.text(
        1.79,
        1.36,
        "24-company Snapshot (colour-coded rows),\n20-day outlook & 4 plain-English drivers,\nTier 2 prices & USD tag, liquidity alerts,\nwhole-share Kwacha fee table & disclaimers",
        ha="center",
        va="center",
        fontsize=7.3,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.35,
        zorder=5,
    )

    # LuSE Archives -> System (historical bulletins)
    _arrow(ax, (7.35, 4.82), (5.82, 4.28), color=GOLD, lw=1.7, rad=0.14)
    _rbox(ax, 4.22, 4.74, 2.78, 0.42, fc="#FFFFFF", ec=CARD_BORDER, lw=0.95, pad=0.02, r=0.07, zorder=4)
    ax.text(
        5.61,
        4.95,
        "Archived broker PDFs (1,028 parsed),\nTier 2 snapshots & display-only filings",
        ha="center",
        va="center",
        fontsize=7.3,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.3,
        zorder=5,
    )

    # LuSE Public Table -> Automated Sync Job
    _arrow(ax, (8.57, 4.18), (8.57, 3.77), color=GOLD, lw=1.7)
    _rbox(ax, 6.55, 3.88, 1.84, 0.24, fc="#FFFFFF", ec=GOLD, lw=1.0, pad=0.02, r=0.06, zorder=4)
    ax.text(7.47, 4.00, "Daily Public Table (HTML)", ha="center", va="center", fontsize=7.2, fontweight="bold", color=GOLD_DARK, family=FONT, zorder=5)

    # Automated Sync Job -> System
    _arrow(ax, (7.35, 3.12), (6.48, 3.12), color=CRIMSON, lw=1.9)
    _rbox(ax, 6.54, 2.66, 0.76, 0.34, fc="#FFFFFF", ec=CRIMSON, lw=1.0, pad=0.02, r=0.05, zorder=4)
    ax.text(6.92, 2.83, "Clean DB\nupdate", ha="center", va="center", fontsize=7.0, fontweight="bold", color=CRIMSON, family=FONT, linespacing=1.18, zorder=5)

    # System -> Offline Pipeline (audited Tier 1 panel)
    _arrow(ax, (6.48, 2.28), (7.36, 1.98), color=TEAL, lw=1.7, rad=-0.10)
    # Offline Pipeline -> System (trained artifacts)
    _arrow(ax, (7.35, 1.12), (4.70, 1.85), color=TEAL, lw=1.7, rad=-0.20)
    _rbox(ax, 5.55, 1.62, 1.72, 0.34, fc="#FFFFFF", ec=CARD_BORDER, lw=0.95, pad=0.02, r=0.06, zorder=4)
    ax.text(
        6.41,
        1.79,
        "Audited Tier 1 EOD panel\n(8,176 continuous rows)",
        ha="center",
        va="center",
        fontsize=6.9,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.25,
        zorder=5,
    )
    _rbox(ax, 3.60, 0.56, 3.46, 0.48, fc="#FFFFFF", ec=TEAL, lw=1.05, pad=0.02, r=0.07, zorder=4)
    ax.text(
        5.33,
        0.80,
        "Trained GRU model weights (safe weight-only),\nscaling & 2%/98% capping rules, feature map,\nactive model metadata & benchmark results",
        ha="center",
        va="center",
        fontsize=7.1,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.28,
        zorder=5,
    )

    # Bottom Boundary Invariant bar
    _rbox(ax, 0.25, 0.12, 9.50, 0.26, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.95, pad=0.02, r=0.06, zorder=2)
    ax.text(
        5.00,
        0.25,
        "Boundary Invariant: Zero brokerage execution gateways · Zero personal accounts (Data Protection Act 2021) · Non-Advisory Tool (Securities Act 2016/2022)",
        ha="center",
        va="center",
        fontsize=6.9,
        fontweight="bold",
        color=NAVY,
        family=FONT,
        zorder=3,
    )

    _save(fig, out_path)


# =============================================================================
# FIGURE 3.3 — Level 1 Data Flow Diagram (Zero Raw URLs, Zero Dead File Links)
# =============================================================================
def render_fig3_3(out_path: Path = FIG_DIR / "fig3_3_dfd_level1.png") -> None:
    fig, ax = plt.subplots(figsize=(12.8, 9.3), dpi=300)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 7.3)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    ax.text(
        5.0,
        7.08,
        "Level 1 Data Flow Diagram (DFD) — LuSE Decision Support System",
        ha="center",
        va="center",
        fontsize=14.0,
        fontweight="bold",
        color=NAVY,
        family=FONT,
    )
    ax.text(
        5.0,
        6.83,
        "Historical audit, automated weekday LuSE update with integrity gate, offline cloud training, and Two-Tier web serving",
        ha="center",
        va="center",
        fontsize=9.0,
        color=MUTED_TEXT,
        family=FONT,
    )

    # Top Dashed Box: Offline Ingestion, Automated Sync & Cloud Training
    _rbox(ax, 0.22, 4.30, 9.56, 2.34, fc="#F7FBF9", ec=TEAL, lw=1.4, pad=0.0, r=0.12, ls="--", zorder=1)
    ax.text(
        0.38,
        6.50,
        "OFFLINE HISTORICAL AUDIT, AUTOMATED WEEKDAY MARKET SYNC & OFFLINE MODEL BENCHMARKING",
        ha="left",
        va="center",
        fontsize=8.2,
        fontweight="bold",
        color=TEAL,
        family=FONT,
        zorder=2,
    )

    # External Source 1: Broker & Company Archives
    _header_card(
        ax,
        0.38,
        5.78,
        2.56,
        0.56,
        0.26,
        "External Source: Broker Archives",
        ["1,030 Archived PDFs & Display Filings"],
        hdr_color=GOLD,
        body_fc=GOLD_BG,
        title_fs=7.6,
        body_fs=7.3,
    )
    # External Source 2: LuSE Public Daily Table
    _header_card(
        ax,
        3.18,
        5.78,
        3.48,
        0.56,
        0.26,
        "External Source: LuSE Public Daily Table",
        ["Public Exchange Table (see Appendix A · Weekdays 17:15 CAT)"],
        hdr_color=GOLD,
        body_fc=GOLD_BG,
        title_fs=7.6,
        body_fs=7.2,
    )

    # P1: Historical Audit & Tier 2 Seeder
    _header_card(
        ax,
        0.38,
        4.44,
        2.56,
        1.10,
        0.27,
        "P1: Historical Audit & Tier 2 Seeding",
        [
            "• Parse 1,028 of 1,030 broker PDFs",
            "• Normalize renamed ticker codes",
            "• Lock 8 Tier 1 + seed 16 Tier 2 shares",
            "• Record company ISIN & USD tag",
        ],
        hdr_color=TEAL,
        body_fc="#FFFFFF",
        title_fs=7.8,
        body_fs=7.2,
        body_align="left",
    )
    # P2: Automated Weekday Market Sync & Integrity Gate
    _header_card(
        ax,
        3.18,
        4.44,
        3.48,
        1.10,
        0.27,
        "P2: Weekday Market Sync & Integrity Gate",
        [
            "• Read daily columns by position; map dashes to 0",
            "• Tag USD-quoted share; hash board to skip holidays",
            "• Quarantine >±30% single-day jumps automatically",
            "• Save clean updates and flush database journal",
        ],
        hdr_color=CRIMSON,
        body_fc="#FFFFFF",
        title_fs=7.8,
        body_fs=7.2,
        body_align="left",
    )
    # P3: Offline Cloud Model Benchmarking
    _header_card(
        ax,
        6.90,
        4.44,
        2.72,
        1.90,
        0.28,
        "P3: Offline Cloud Model Bench",
        [
            "Free Cloud GPU Training:",
            "• 22 inputs (14 market + 8 company)",
            "• Company filings strictly excluded",
            "• Embargoed 70/15/15 time splits",
            "• Inside-train 2%/98% capping & scaling",
            "• 5-family bake-off across 5d & 20d",
            "• Export 20-day GRU & benchmark table",
        ],
        hdr_color=TEAL,
        body_fc="#FFFFFF",
        title_fs=7.8,
        body_fs=7.1,
        body_align="left",
    )

    _arrow(ax, (1.66, 5.76), (1.66, 5.56), color=GOLD, lw=1.6, ms=11)
    _arrow(ax, (4.92, 5.76), (4.92, 5.56), color=CRIMSON, lw=1.6, ms=11)

    # Middle Layer: Data Stores D1 & D2 (open-ended DFD store styling)
    # D1: Normalized SQLite Database
    ax.add_patch(plt.Rectangle((0.38, 2.86), 5.38, 0.96, facecolor=GOLD_BG, edgecolor="none", zorder=2))
    ax.add_patch(plt.Rectangle((0.38, 2.86), 0.44, 0.96, facecolor=GOLD, edgecolor="none", zorder=3))
    ax.plot([0.38, 5.76], [3.82, 3.82], color=GOLD, lw=1.6, zorder=3)
    ax.plot([0.38, 5.76], [2.86, 2.86], color=GOLD, lw=1.6, zorder=3)
    ax.text(0.60, 3.34, "D1", ha="center", va="center", fontsize=10.5, fontweight="bold", color="#FFFFFF", family=FONT, zorder=4)
    ax.text(0.92, 3.65, "Normalized Local SQLite Database (Single File)", ha="left", va="center", fontsize=8.8, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(
        0.92,
        3.22,
        "6 tables: Company Metadata (24), Daily Prices, Corporate Filings,\nModel Predictions, Daily Sync Ledger, Quarantined Prices\nVirtual View: Point-in-time join (filing released on or before trade date)",
        ha="left",
        va="center",
        fontsize=7.2,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.35,
        zorder=4,
    )

    # D2: Model & Benchmark Store
    ax.add_patch(plt.Rectangle((6.02, 2.86), 3.60, 0.96, facecolor=GOLD_BG, edgecolor="none", zorder=2))
    ax.add_patch(plt.Rectangle((6.02, 2.86), 0.44, 0.96, facecolor=GOLD, edgecolor="none", zorder=3))
    ax.plot([6.02, 9.62], [3.82, 3.82], color=GOLD, lw=1.6, zorder=3)
    ax.plot([6.02, 9.62], [2.86, 2.86], color=GOLD, lw=1.6, zorder=3)
    ax.text(6.24, 3.34, "D2", ha="center", va="center", fontsize=10.5, fontweight="bold", color="#FFFFFF", family=FONT, zorder=4)
    ax.text(6.56, 3.65, "Trained Model & Benchmark Store", ha="left", va="center", fontsize=8.8, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(
        6.56,
        3.22,
        "Exported 20-day GRU weights (safe weight-only),\ntraining medians & 2%/98% capping bounds,\nfeature scaler, metadata & benchmark table",
        ha="left",
        va="center",
        fontsize=7.2,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.35,
        zorder=4,
    )

    # Arrows between P1/P2/P3 and D1/D2 with crisp badges
    _arrow(ax, (1.66, 4.42), (1.66, 3.85), color=TEAL, lw=1.6, ms=11)
    _rbox(ax, 0.44, 3.98, 2.40, 0.24, fc="#FFFFFF", ec=TEAL, lw=0.9, pad=0.01, r=0.05, zorder=5)
    ax.text(1.64, 4.10, "Audited 8 Tier 1 + 16 Tier 2 rows", ha="center", va="center", fontsize=7.1, color=SLATE_TEXT, family=FONT, zorder=6)

    _arrow(ax, (4.35, 4.42), (4.35, 3.85), color=CRIMSON, lw=1.6, ms=11)
    _rbox(ax, 3.04, 3.98, 2.60, 0.24, fc="#FFFFFF", ec=CRIMSON, lw=0.9, pad=0.01, r=0.05, zorder=5)
    ax.text(4.34, 4.10, "Clean prices, sync hash & ±30% quarantine", ha="center", va="center", fontsize=7.0, color=CRIMSON, family=FONT, zorder=6)

    # D1 -> P3 (8,176-row panel)
    _arrow(ax, (5.58, 3.85), (7.15, 4.42), color=TEAL, lw=1.6, ms=11)
    _rbox(ax, 5.76, 3.98, 1.72, 0.24, fc="#FFFFFF", ec=TEAL, lw=0.9, pad=0.01, r=0.05, zorder=5)
    ax.text(6.62, 4.10, "8,176-row Tier 1 panel", ha="center", va="center", fontsize=7.0, color=SLATE_TEXT, family=FONT, zorder=6)

    # P3 -> D2
    _arrow(ax, (8.48, 4.42), (8.48, 3.85), color=TEAL, lw=1.6, ms=11)
    _rbox(ax, 7.62, 3.98, 1.94, 0.24, fc="#FFFFFF", ec=TEAL, lw=0.9, pad=0.01, r=0.05, zorder=5)
    ax.text(8.59, 4.10, "Locked GRU & benchmark files", ha="center", va="center", fontsize=7.0, color=SLATE_TEXT, family=FONT, zorder=6)

    # Bottom Dashed Box: Online Runtime Serving
    _rbox(ax, 0.22, 0.24, 9.56, 2.02, fc="#F5F8FC", ec=NAVY, lw=1.4, pad=0.0, r=0.12, ls="--", zorder=1)
    ax.text(
        9.62,
        2.10,
        "ONLINE RUNTIME SERVING — PUBLIC CLOUD HOSTING · HTTPS · ZERO PERSONAL DATA",
        ha="right",
        va="center",
        fontsize=8.1,
        fontweight="bold",
        color=NAVY,
        family=FONT,
        zorder=2,
    )

    # P4: Two-Tier Routing, Safe Inference & Liquidity Engine
    _header_card(
        ax,
        0.38,
        0.42,
        3.50,
        1.50,
        0.28,
        "P4: Two-Tier Routing, Inference & Liquidity",
        [
            "Read-Only Data Layer & Prediction Engine:",
            "• Safe weight-only model loading on startup",
            "• Tier 1 (8): 15-day GRU + Platt odds + 4 drivers",
            "• Tier 2 (16): Observed prices, USD label,",
            "  ML readiness check & liquidity (no forecast)",
        ],
        hdr_color=NAVY,
        body_fc="#FFFFFF",
        title_fs=8.0,
        body_fs=7.2,
        body_align="left",
    )

    # P5: Multi-Page Web Interface & Fee Calculator
    _header_card(
        ax,
        4.66,
        0.42,
        3.04,
        1.50,
        0.28,
        "P5: Multi-Page Web UI & Fee Engine",
        [
            "Public Cloud Browser App (Bounded Cache):",
            "• 24-company Snapshot (colour-coded rows)",
            "• Full-width sequential Company Details",
            "• Whole-share fee calculator (3%–4%, T+3)",
            "• Compare 2 Stocks, Benchmarks & disclaimers",
        ],
        hdr_color=NAVY,
        body_fc="#FFFFFF",
        title_fs=8.0,
        body_fs=7.2,
        body_align="left",
    )

    # External Entity: Novice Retail Investor
    _header_card(
        ax,
        8.38,
        0.54,
        1.24,
        1.30,
        0.38,
        "Novice Retail\nInvestor",
        [
            "HTTPS Desktop /",
            "Mobile Browser",
            "(Zero-Login)",
        ],
        hdr_color=GOLD,
        body_fc=GOLD_BG,
        title_fs=7.8,
        body_fs=7.2,
    )

    # D1 -> P4 (Read-only)
    _arrow(ax, (1.66, 2.84), (1.66, 1.96), color=NAVY, lw=1.6, ms=11)
    _rbox(ax, 0.42, 2.38, 2.52, 0.32, fc="#FFFFFF", ec=CARD_BORDER, lw=0.95, pad=0.01, r=0.05, zorder=5)
    ax.text(1.68, 2.54, "Read-only point-in-time history\n(display filings; broker ratio fallback)", ha="center", va="center", fontsize=6.9, color=SLATE_TEXT, family=FONT, linespacing=1.22, zorder=6)

    # D2 -> P4 (Safe artifacts)
    ax.plot([7.20, 7.20, 3.25], [2.84, 2.54, 2.54], color=CRIMSON, lw=1.6, zorder=4)
    _arrow(ax, (3.25, 2.54), (3.25, 1.96), color=CRIMSON, lw=1.6, ms=11)
    _rbox(ax, 3.85, 2.38, 3.04, 0.32, fc="#FFFFFF", ec=CRIMSON, lw=0.95, pad=0.01, r=0.05, zorder=5)
    ax.text(5.37, 2.54, "Weight-only GRU model, scaling/capping\nbounds, metadata & benchmark table", ha="center", va="center", fontsize=6.9, color=CRIMSON, family=FONT, linespacing=1.22, zorder=6)

    # P5 <-> P4
    _arrow(ax, (4.63, 1.44), (3.91, 1.44), color=NAVY, lw=1.6, ms=11)
    _rbox(ax, 3.94, 1.54, 0.68, 0.28, fc="#FFFFFF", ec=CARD_BORDER, lw=0.85, pad=0.01, r=0.04, zorder=5)
    ax.text(4.28, 1.68, "Validated\nrequest", ha="center", va="center", fontsize=6.6, color=SLATE_TEXT, family=FONT, linespacing=1.15, zorder=6)

    _arrow(ax, (3.91, 0.90), (4.63, 0.90), color=NAVY, lw=1.6, ms=11)
    _rbox(ax, 3.92, 0.44, 0.72, 0.38, fc="#FFFFFF", ec=CARD_BORDER, lw=0.85, pad=0.01, r=0.04, zorder=5)
    ax.text(4.28, 0.63, "Outlook,\ndrivers &\nliquidity", ha="center", va="center", fontsize=6.5, color=SLATE_TEXT, family=FONT, linespacing=1.15, zorder=6)

    # Investor <-> P5
    _arrow(ax, (8.36, 1.44), (7.73, 1.44), color=GOLD, lw=1.6, ms=11)
    _rbox(ax, 7.75, 1.54, 0.60, 0.34, fc="#FFFFFF", ec=CARD_BORDER, lw=0.85, pad=0.01, r=0.04, zorder=5)
    ax.text(8.05, 1.71, "Screen,\nshare &\nbudget", ha="center", va="center", fontsize=6.5, color=SLATE_TEXT, family=FONT, linespacing=1.15, zorder=6)

    _arrow(ax, (7.73, 0.90), (8.36, 0.90), color=GOLD, lw=1.6, ms=11)
    _rbox(ax, 7.75, 0.44, 0.60, 0.36, fc="#FFFFFF", ec=CARD_BORDER, lw=0.85, pad=0.01, r=0.04, zorder=5)
    ax.text(8.05, 0.62, "4 views,\nalerts &\nnotices", ha="center", va="center", fontsize=6.5, color=SLATE_TEXT, family=FONT, linespacing=1.15, zorder=6)

    _save(fig, out_path)


# =============================================================================
# FIGURE 3.5 — UML Sequence Diagram (Clean Architectural Labels, Zero Overlaps)
# =============================================================================
def render_fig3_5(out_path: Path = FIG_DIR / "fig3_5_sequence.png") -> None:
    fig, ax = plt.subplots(figsize=(12.8, 9.6), dpi=300)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 7.8)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    ax.text(
        5.0,
        7.58,
        "UML Sequence Diagram — Runtime Startup and Two-Tier Ticker Lookup",
        ha="center",
        va="center",
        fontsize=13.8,
        fontweight="bold",
        color=NAVY,
        family=FONT,
    )
    ax.text(
        5.0,
        7.33,
        "Safe weight-only startup loading, read-only point-in-time data fetch, Tier 1 vs. Tier 2 routing, and sequential screen rendering",
        ha="center",
        va="center",
        fontsize=8.9,
        color=MUTED_TEXT,
        family=FONT,
    )

    # 5 Participant lifelines
    xs = [1.05, 2.95, 4.90, 6.85, 8.85]
    parts = [
        ("Novice Investor\n(HTTPS Browser)", GOLD, GOLD_BG),
        ("Multi-Page Web\nInterface", NAVY, NAVY_LIGHT),
        ("Data Access\nLayer", TEAL, TEAL_BG),
        ("SQLite\nDatabase", GOLD, GOLD_BG),
        ("Prediction &\nRisk Engine", NAVY, NAVY_LIGHT),
    ]
    pw, ph = 1.62, 0.44
    top_y, bot_y = 6.72, 0.24

    for x, (lbl, ec, fc) in zip(xs, parts):
        ax.plot([x, x], [bot_y + ph, top_y], color="#94A3B8", lw=1.1, ls="--", zorder=1)
        _rbox(ax, x - pw / 2, top_y, pw, ph, fc=fc, ec=ec, lw=1.4, pad=0.0, r=0.08, zorder=3)
        ax.text(x, top_y + ph / 2, lbl, ha="center", va="center", fontsize=8.0, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)
        _rbox(ax, x - pw / 2, bot_y, pw, ph, fc=fc, ec=ec, lw=1.4, pad=0.0, r=0.08, zorder=3)
        ax.text(x, bot_y + ph / 2, lbl, ha="center", va="center", fontsize=8.0, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)

    # Startup dashed frame (y = 5.95..6.54)
    _rbox(ax, 2.52, 5.95, 6.80, 0.58, fc="#FEF2F2", ec=CRIMSON, lw=1.2, pad=0.0, r=0.08, ls="--", zorder=2)
    ax.text(2.68, 6.40, "STARTUP (Cached Once Per Process — Safe Model Loading)", ha="left", va="center", fontsize=7.6, fontweight="bold", color=CRIMSON, family=FONT, zorder=3)
    # Activation bar on Engine for startup
    ax.add_patch(plt.Rectangle((xs[4] - 0.06, 6.02), 0.12, 0.44, facecolor="#FFFFFF", edgecolor=CRIMSON, lw=1.1, zorder=4))
    _arrow(ax, (xs[1] + 0.06, 6.14), (xs[4] - 0.08, 6.14), color=CRIMSON, lw=1.6, ms=11)
    ax.text((xs[1] + xs[4]) / 2, 6.24, "0. Load GRU weights (weight-only mode) & verify 22-input contract", ha="center", va="center", fontsize=7.4, fontweight="bold", color=CRIMSON, family=FONT, zorder=5)

    # Main UI activation bar
    ax.add_patch(plt.Rectangle((xs[1] - 0.06, 1.32), 0.12, 4.48, facecolor=NAVY_LIGHT, edgecolor=NAVY, lw=1.1, zorder=4))

    # Step 1: Investor -> UI
    _arrow(ax, (xs[0], 5.66), (xs[1] - 0.08, 5.66), color=NAVY, lw=1.5, ms=11)
    ax.text((xs[0] + xs[1]) / 2, 5.79, "1. Open Snapshot or\nclick a company share", ha="center", va="center", fontsize=7.3, color=SLATE_TEXT, family=FONT, zorder=5)

    # Step 2: UI self-call
    ax.plot([xs[1] + 0.06, xs[1] + 0.36, xs[1] + 0.36], [5.46, 5.46, 5.26], color=NAVY, lw=1.4, zorder=4)
    _arrow(ax, (xs[1] + 0.36, 5.26), (xs[1] + 0.08, 5.26), color=NAVY, lw=1.4, ms=10)
    ax.text(xs[1] + 0.44, 5.36, "2. Validate budget (K1–K100,000), fee (3%–4%) & check bounded cache", ha="left", va="center", fontsize=7.3, color=SLATE_TEXT, family=FONT, zorder=5)

    # Step 3-6: DB Fetch (generously spaced, zero overlaps)
    ax.add_patch(plt.Rectangle((xs[2] - 0.06, 4.30), 0.12, 0.78, facecolor=TEAL_BG, edgecolor=TEAL, lw=1.1, zorder=4))
    ax.add_patch(plt.Rectangle((xs[3] - 0.06, 4.46), 0.12, 0.42, facecolor=GOLD_BG, edgecolor=GOLD, lw=1.1, zorder=4))

    _arrow(ax, (xs[1] + 0.06, 5.02), (xs[2] - 0.08, 5.02), color=TEAL, lw=1.5, ms=11)
    ax.text((xs[1] + xs[2]) / 2, 5.12, "3. Request validated ticker history", ha="center", va="center", fontsize=7.3, color=SLATE_TEXT, family=FONT, zorder=5)

    _arrow(ax, (xs[2] + 0.06, 4.82), (xs[3] - 0.08, 4.82), color=GOLD, lw=1.5, ms=11)
    ax.text((xs[2] + xs[3]) / 2, 4.92, "4. Read-only point-in-time query", ha="center", va="center", fontsize=7.2, color=SLATE_TEXT, family=FONT, zorder=5)

    _arrow(ax, (xs[3] - 0.08, 4.54), (xs[2] + 0.06, 4.54), color=GOLD, lw=1.4, ls="--", ms=10)
    ax.text((xs[2] + xs[3]) / 2, 4.64, "5. Daily quotes, ratios & metadata", ha="center", va="center", fontsize=7.1, style="italic", color=SLATE_TEXT, family=FONT, zorder=5)

    _arrow(ax, (xs[2] - 0.08, 4.34), (xs[1] + 0.06, 4.34), color=TEAL, lw=1.4, ls="--", ms=10)
    ax.text((xs[1] + xs[2]) / 2, 4.44, "6. Clean history table & tier flag", ha="center", va="center", fontsize=7.1, style="italic", color=SLATE_TEXT, family=FONT, zorder=5)

    # ALT / ELSE Frame (y = 2.02..4.22)
    _rbox(ax, 2.34, 2.94, 7.26, 1.28, fc="#F0F7FF", ec=NAVY, lw=1.3, pad=0.0, r=0.05, zorder=2)
    _rbox(ax, 2.34, 2.02, 7.26, 0.92, fc="#FFFBEB", ec=NAVY, lw=1.3, pad=0.0, r=0.05, zorder=2)
    ax.add_patch(plt.Rectangle((2.34, 4.00), 0.50, 0.22, facecolor=NAVY, edgecolor="none", zorder=3))
    ax.text(2.59, 4.11, "alt", ha="center", va="center", fontsize=7.6, fontweight="bold", color="#FFFFFF", family=FONT, zorder=4)
    ax.text(2.94, 4.11, "[Tier 1 Counter: 8 Locked ZMW Machine-Learning Core Shares]", ha="left", va="center", fontsize=7.8, fontweight="bold", color=NAVY, family=FONT, zorder=4)

    # Tier 1 activation bar on Engine
    ax.add_patch(plt.Rectangle((xs[4] - 0.06, 3.02), 0.12, 0.88, facecolor=NAVY_LIGHT, edgecolor=NAVY, lw=1.1, zorder=4))
    _arrow(ax, (xs[1] + 0.06, 3.84), (xs[4] - 0.08, 3.84), color=NAVY, lw=1.5, ms=11)
    ax.text((xs[1] + xs[4]) / 2, 3.93, "7a. Run 20-day GRU forecast, probability calibration & liquidity check", ha="center", va="center", fontsize=7.2, color=SLATE_TEXT, family=FONT, zorder=5)

    # Self steps inside Engine (generous spacing cleanly above arrow 11a)
    ax.text(xs[4] - 0.16, 3.66, "8a. Build 14 market + 8 company inputs (filings excluded)", ha="right", va="center", fontsize=6.9, color=SLATE_TEXT, family=FONT, zorder=5)
    ax.text(xs[4] - 0.16, 3.49, "9a. Fill gaps, cap 2%/98% extremes, standardize 15-session window", ha="right", va="center", fontsize=6.9, color=SLATE_TEXT, family=FONT, zorder=5)
    ax.text(xs[4] - 0.16, 3.32, "10a. Run GRU (evaluation mode), Platt calibration & top 4 plain drivers", ha="right", va="center", fontsize=6.9, color=SLATE_TEXT, family=FONT, zorder=5)

    _arrow(ax, (xs[4] - 0.08, 3.04), (xs[1] + 0.06, 3.04), color=NAVY, lw=1.4, ls="--", ms=10)
    ax.text((xs[1] + xs[4]) / 2 - 0.25, 3.14, "11a. 20d outlook, uncertainty range, up-odds, 4 drivers & liquidity badge", ha="center", va="center", fontsize=6.9, style="italic", color=SLATE_TEXT, family=FONT, zorder=5)

    # ELSE branch (Tier 2)
    ax.add_patch(plt.Rectangle((2.34, 2.72), 0.50, 0.22, facecolor=GOLD, edgecolor="none", zorder=3))
    ax.text(2.59, 2.83, "else", ha="center", va="center", fontsize=7.6, fontweight="bold", color="#FFFFFF", family=FONT, zorder=4)
    ax.text(2.94, 2.83, "[Tier 2 Counter: 16 Descriptive-Only Shares — Machine-Learning Forecast Withheld]", ha="left", va="center", fontsize=7.8, fontweight="bold", color=GOLD_DARK, family=FONT, zorder=4)

    ax.add_patch(plt.Rectangle((xs[2] - 0.06, 2.48), 0.12, 0.18, facecolor=TEAL_BG, edgecolor=TEAL, lw=1.1, zorder=4))
    ax.add_patch(plt.Rectangle((xs[4] - 0.06, 2.12), 0.12, 0.30, facecolor=GOLD_BG, edgecolor=GOLD, lw=1.1, zorder=4))

    _arrow(ax, (xs[1] + 0.06, 2.57), (xs[2] - 0.08, 2.57), color=TEAL, lw=1.5, ms=11)
    ax.text(xs[1] + 0.14, 2.65, "7b. Run read-only ML readiness check", ha="left", va="center", fontsize=6.9, color=SLATE_TEXT, family=FONT, zorder=5)

    _arrow(ax, (xs[1] + 0.06, 2.34), (xs[4] - 0.08, 2.34), color=GOLD, lw=1.5, ms=11)
    ax.text((xs[2] + xs[4]) / 2, 2.43, "8b. Evaluate session-based liquidity risk (zero-trade share & idle sessions)", ha="center", va="center", fontsize=7.1, color=SLATE_TEXT, family=FONT, zorder=5)

    _arrow(ax, (xs[4] - 0.08, 2.12), (xs[1] + 0.06, 2.12), color=GOLD, lw=1.4, ls="--", ms=10)
    ax.text((xs[2] + xs[4]) / 2, 2.21, "9b. Readiness checklist, liquidity badge & USD tag (REIZUSD) — no ML forecast", ha="center", va="center", fontsize=7.0, style="italic", color=SLATE_TEXT, family=FONT, zorder=5)

    # Steps 12-13: Fee Simulator
    ax.add_patch(plt.Rectangle((xs[4] - 0.06, 1.48), 0.12, 0.38, facecolor=NAVY_LIGHT, edgecolor=NAVY, lw=1.1, zorder=4))
    _arrow(ax, (xs[1] + 0.06, 1.80), (xs[4] - 0.08, 1.80), color=NAVY, lw=1.5, ms=11)
    ax.text((xs[1] + xs[4]) / 2, 1.90, "12. Simulate whole-share Kwacha purchase & local fees (model or user assumption)", ha="center", va="center", fontsize=7.3, color=SLATE_TEXT, family=FONT, zorder=5)

    _arrow(ax, (xs[4] - 0.08, 1.52), (xs[1] + 0.06, 1.52), color=NAVY, lw=1.4, ls="--", ms=10)
    ax.text((xs[1] + xs[4]) / 2, 1.62, "13. 15-row fee breakdown (minimum 1-share cost, breakeven %, net profit/loss, T+3 note)", ha="center", va="center", fontsize=7.2, style="italic", color=SLATE_TEXT, family=FONT, zorder=5)

    # Step 14: Render back to Investor
    _arrow(ax, (xs[1] - 0.08, 1.34), (xs[0], 1.34), color=NAVY, lw=1.5, ls="--", ms=11)
    _rbox(ax, 0.42, 0.84, 9.16, 0.38, fc=NAVY_LIGHT, ec=NAVY, lw=1.1, pad=0.02, r=0.07, zorder=4)
    ax.text(
        5.00,
        1.03,
        "14. Render full-width sequential Company Details rows:\n(1) Signal / Readiness  →  (2) 4-Column Plain Drivers (Tier 1)  →  (3) Fee Breakdown  →  (4) Chart  →  (5) Liquidity  →  (6) Ratios, Filings & Disclaimer",
        ha="center",
        va="center",
        fontsize=7.3,
        fontweight="bold",
        color=NAVY,
        family=FONT,
        linespacing=1.3,
        zorder=5,
    )

    _save(fig, out_path)


# =============================================================================
# FIGURE 3.6 — Entity Relationship Diagram (Zero File Paths, Zero Raw SQL)
# =============================================================================
def _erd_table(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    rows: list[tuple[str, str, str, str]],
    footer: str,
    *,
    hdr_color: str = NAVY,
) -> None:
    hdr_h = 0.28
    ftr_h = 0.24
    _rbox(ax, x, y, w, h, fc="#FFFFFF", ec=hdr_color, lw=1.5, pad=0.0, r=0.08, zorder=2)
    _rbox(ax, x, y + h - hdr_h, w, hdr_h, fc=hdr_color, ec=hdr_color, lw=0.6, pad=0.0, r=0.08, zorder=3)
    ax.add_patch(plt.Rectangle((x, y + h - hdr_h), w, hdr_h * 0.45, facecolor=hdr_color, edgecolor="none", zorder=3))
    ax.text(x + w / 2, y + h - hdr_h / 2, title, ha="center", va="center", fontsize=8.4, fontweight="bold", color="#FFFFFF", family=FONT, zorder=4)

    # Footer bar
    ax.plot([x + 0.02, x + w - 0.02], [y + ftr_h, y + ftr_h], color=CARD_BORDER, lw=0.9, zorder=3)
    ax.text(x + w / 2, y + ftr_h / 2, footer, ha="center", va="center", fontsize=6.7, fontweight="bold", color=hdr_color, family=FONT, zorder=4)

    body_top = y + h - hdr_h - 0.06
    body_h = h - hdr_h - ftr_h - 0.10
    step = body_h / max(len(rows), 1)
    for idx, (key_tag, col_name, dtype, note) in enumerate(rows):
        ry = body_top - idx * step - step / 2
        if key_tag:
            badge_fc = NAVY_LIGHT if key_tag == "PK" else GOLD_BG
            badge_tc = NAVY if key_tag == "PK" else GOLD_DARK
            _rbox(ax, x + 0.07, ry - 0.065, 0.28, 0.13, fc=badge_fc, ec="none", pad=0.0, r=0.02, zorder=3)
            ax.text(x + 0.21, ry, key_tag, ha="center", va="center", fontsize=6.4, fontweight="bold", color=badge_tc, family=FONT, zorder=4)
        ax.text(
            x + 0.40,
            ry,
            col_name,
            ha="left",
            va="center",
            fontsize=7.0,
            fontweight=("bold" if key_tag else "normal"),
            color=SLATE_TEXT,
            family=FONT,
            zorder=4,
        )
        ax.text(x + w * 0.56, ry, dtype, ha="center", va="center", fontsize=6.5, color=MUTED_TEXT, family=FONT, zorder=4)
        ax.text(x + w - 0.08, ry, note, ha="right", va="center", fontsize=6.4, color=MUTED_TEXT, family=FONT, zorder=4)


def _crows_foot_down(ax, x: float, y: float, color: str) -> None:
    # Crow's foot + circle (0..many) pointing down into entity top border at (x, y)
    ax.plot([x, x - 0.09], [y + 0.14, y], color=color, lw=1.3, zorder=5)
    ax.plot([x, x], [y + 0.14, y], color=color, lw=1.3, zorder=5)
    ax.plot([x, x + 0.09], [y + 0.14, y], color=color, lw=1.3, zorder=5)
    ax.add_patch(Circle((x, y + 0.19), 0.045, facecolor="#FFFFFF", edgecolor=color, lw=1.2, zorder=6))


def _one_bar_down(ax, x: float, y: float, color: str) -> None:
    ax.plot([x - 0.08, x + 0.08], [y - 0.07, y - 0.07], color=color, lw=1.3, zorder=5)
    ax.plot([x - 0.08, x + 0.08], [y - 0.13, y - 0.13], color=color, lw=1.3, zorder=5)


def render_fig3_6(out_path: Path = FIG_DIR / "fig3_6_erd.png") -> None:
    fig, ax = plt.subplots(figsize=(12.8, 9.6), dpi=300)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 7.6)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    ax.text(
        5.0,
        7.36,
        "Entity Relationship Diagram (ERD) — Normalized LuSE DSS SQLite Database",
        ha="center",
        va="center",
        fontsize=13.8,
        fontweight="bold",
        color=NAVY,
        family=FONT,
    )
    ax.text(
        5.0,
        7.12,
        "Third Normal Form (3NF) schema across all six relational tables plus the point-in-time disclosure view",
        ha="center",
        va="center",
        fontsize=9.0,
        color=MUTED_TEXT,
        family=FONT,
    )

    # Parent entity: TICKER_METADATA
    _erd_table(
        ax,
        3.25,
        5.22,
        3.50,
        1.72,
        "TICKER_METADATA",
        [
            ("PK", "ticker", "TEXT", "24 active LuSE"),
            ("", "company_name", "TEXT", "Required"),
            ("", "sector", "TEXT", "Required"),
            ("", "board_tier", "TEXT", "Main / Alt-M / Quoted"),
            ("", "currency", "TEXT", "ZMW or USD"),
            ("", "ml_eligible", "INTEGER", "1=T1 (8), 0=T2 (16)"),
            ("", "is_active", "INTEGER", "Active listing flag"),
            ("", "isin", "TEXT", "Official LuSE ISIN"),
        ],
        "Parent registry governing Two-Tier 24-counter routing (FR-01)",
        hdr_color=NAVY,
    )

    # Three child entities
    _erd_table(
        ax,
        0.26,
        2.56,
        2.98,
        2.06,
        "EOD_PRICES",
        [
            ("PK", "price_id", "INTEGER", "Auto-ID"),
            ("FK", "ticker", "TEXT", "Unique pair #1"),
            ("", "trade_date", "TEXT", "ISO · UQ #2"),
            ("", "close_zmw", "REAL", "Must be > 0"),
            ("", "volume", "INTEGER", "Default 0 (>= 0)"),
            ("", "turnover_zmw", "REAL", "Default 0.0 (>= 0)"),
            ("", "pe_ratio", "REAL", "Broker ratio"),
            ("", "pb_ratio", "REAL", "Broker ratio"),
            ("", "div_yield", "REAL", "Broker ratio"),
            ("", "source_file", "TEXT", "Data provenance"),
        ],
        "One unique closing record per ticker per date",
        hdr_color=NAVY,
    )

    _erd_table(
        ax,
        3.51,
        2.44,
        2.98,
        2.18,
        "CORPORATE_FINANCIALS",
        [
            ("PK", "filing_id", "INTEGER", "Tie-breaker ID"),
            ("FK", "ticker", "TEXT", "Unique pair #1"),
            ("", "period_end_date", "TEXT", "Period end"),
            ("", "published_date", "TEXT", "Release · UQ #2"),
            ("", "report_type", "TEXT", "Annual / Interim"),
            ("", "revenue_zmw", "REAL", "Optional"),
            ("", "net_profit_zmw", "REAL", "Optional"),
            ("", "eps_zmw", "REAL", "Optional"),
            ("", "dps_zmw", "REAL", "Optional"),
            ("", "nav_per_share_zmw", "REAL", "Optional"),
            ("", "source_doc", "TEXT", "SENS filing tag"),
        ],
        "Unique per (ticker, published_date) · Display-only",
        hdr_color=TEAL,
    )

    _erd_table(
        ax,
        6.76,
        2.68,
        2.98,
        1.94,
        "MODEL_PREDICTIONS",
        [
            ("PK", "prediction_id", "INTEGER", "Auto-ID"),
            ("FK", "ticker", "TEXT", "Required"),
            ("", "as_of_date", "TEXT", "Forecast date"),
            ("", "horizon_days", "INTEGER", "20-day target"),
            ("", "model_name", "TEXT", "GRU sequence net"),
            ("", "pred_return_pct", "REAL", "Expected % move"),
            ("", "up_probability", "REAL", "Calibrated odds"),
            ("", "liquidity_flag", "TEXT", "Norm / Mod / High"),
            ("", "created_at", "TEXT", "UTC timestamp"),
        ],
        "Optional Tier 1 forecast audit log (Zero-PII)",
        hdr_color=GOLD,
    )

    # Relationships from TICKER_METADATA -> 3 children
    # Left (EOD_PRICES)
    ax.plot([4.05, 4.05, 1.75, 1.75], [5.22, 4.92, 4.92, 4.76], color=NAVY, lw=1.4, zorder=4)
    _one_bar_down(ax, 4.05, 5.22, NAVY)
    _crows_foot_down(ax, 1.75, 4.62, NAVY)
    _rbox(ax, 2.08, 4.82, 1.66, 0.20, fc="#FFFFFF", ec=NAVY, lw=0.9, pad=0.01, r=0.04, zorder=5)
    ax.text(2.91, 4.92, "1 : 0..*  has daily quotes", ha="center", va="center", fontsize=6.8, fontweight="bold", color=NAVY, family=FONT, zorder=6)

    # Middle (CORPORATE_FINANCIALS)
    ax.plot([5.00, 5.00], [5.22, 4.76], color=TEAL, lw=1.4, zorder=4)
    _one_bar_down(ax, 5.00, 5.22, TEAL)
    _crows_foot_down(ax, 5.00, 4.62, TEAL)
    _rbox(ax, 4.18, 4.82, 1.64, 0.20, fc="#FFFFFF", ec=TEAL, lw=0.9, pad=0.01, r=0.04, zorder=5)
    ax.text(5.00, 4.92, "1 : 0..*  publishes filings", ha="center", va="center", fontsize=6.8, fontweight="bold", color=TEAL, family=FONT, zorder=6)

    # Right (MODEL_PREDICTIONS)
    ax.plot([5.95, 5.95, 8.25, 8.25], [5.22, 4.92, 4.92, 4.76], color=GOLD, lw=1.4, zorder=4)
    _one_bar_down(ax, 5.95, 5.22, GOLD)
    _crows_foot_down(ax, 8.25, 4.62, GOLD)
    _rbox(ax, 6.26, 4.82, 1.70, 0.20, fc="#FFFFFF", ec=GOLD, lw=0.9, pad=0.01, r=0.04, zorder=5)
    ax.text(7.11, 4.92, "1 : 0..*  receives Tier 1", ha="center", va="center", fontsize=6.8, fontweight="bold", color=GOLD_DARK, family=FONT, zorder=6)

    # Bottom dashed container: Automated Weekday Sync & Integrity Audit Tables
    _rbox(ax, 0.26, 0.58, 9.48, 1.72, fc="#FFF9F9", ec=CRIMSON, lw=1.3, pad=0.0, r=0.10, ls="--", zorder=1)
    ax.text(
        0.42,
        2.17,
        "AUTOMATED WEEKDAY MARKET-UPDATE & INTEGRITY AUDIT TABLES",
        ha="left",
        va="center",
        fontsize=8.0,
        fontweight="bold",
        color=CRIMSON,
        family=FONT,
        zorder=2,
    )

    _erd_table(
        ax,
        0.44,
        0.68,
        4.32,
        1.38,
        "SCRAPE_RUNS",
        [
            ("PK", "run_id", "INTEGER", "Auto-ID"),
            ("", "trade_date", "TEXT", "Africa/Lusaka date"),
            ("", "board_fingerprint", "TEXT", "SHA-256 duplicate guard"),
            ("", "row_count", "INTEGER", "Parsed counter count"),
            ("", "tier1_count / tier2_count", "INTEGER", "Tier row totals"),
            ("", "source_url / scraped_at_utc", "TEXT", "Source & UTC timestamp"),
        ],
        "Unchanged-board duplicate prevention ledger (FR-01)",
        hdr_color=NAVY,
    )

    _erd_table(
        ax,
        5.04,
        0.68,
        4.52,
        1.38,
        "QUARANTINED_PRICES",
        [
            ("PK", "id", "INTEGER", "Auto-ID"),
            ("", "trade_date / ticker", "TEXT", "Unique triple #1 & #2"),
            ("", "prev_trade_date / prev_close", "TEXT / REAL", "Prior clean quote"),
            ("", "scraped_close", "REAL", "Unique triple #3"),
            ("", "pct_change", "REAL", "Exceeds ±30% limit"),
            ("", "reason / detected_at_utc", "TEXT", "Audit cause & UTC time"),
        ],
        "Isolates anomalous >±30% single-day price jumps automatically",
        hdr_color=CRIMSON,
    )

    # Bottom Point-in-Time Virtual View bar (plain English — zero raw SQL)
    _rbox(ax, 0.26, 0.14, 9.48, 0.30, fc=NAVY_LIGHT, ec=NAVY, lw=1.05, pad=0.01, r=0.06, zorder=2)
    ax.text(
        5.00,
        0.29,
        "Point-in-Time Virtual View: Pairs each daily price strictly with the latest company disclosure released on or before that trading date (tie-broken by filing ID)",
        ha="center",
        va="center",
        fontsize=7.3,
        fontweight="bold",
        color=NAVY,
        family=FONT,
        zorder=3,
    )

    _save(fig, out_path)


# =============================================================================
# FIGURE 3.8 — UI Wireframe: Screen 2 Full Company Details (Pre-Empirical)
# =============================================================================
def render_fig3_8(out_path: Path = FIG_DIR / "fig3_8_ui_company_details.png") -> None:
    fig, ax = plt.subplots(figsize=(13.2, 12.2), dpi=300)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 9.2)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    # Outer browser window
    _rbox(ax, 0.14, 0.14, 9.72, 8.92, fc="#FFFFFF", ec=NAVY, lw=1.8, pad=0.04, r=0.14, zorder=1)

    # Navy title bar
    _rbox(ax, 0.14, 8.64, 9.72, 0.42, fc=NAVY, ec=NAVY, lw=1.2, pad=0.04, r=0.14, zorder=2)
    ax.add_patch(plt.Rectangle((0.10, 8.60), 9.80, 0.18, facecolor=NAVY, edgecolor="none", zorder=2))
    for cx in (0.35, 0.51, 0.67):
        ax.add_patch(Circle((cx, 8.85), 0.048, facecolor="#64748B", edgecolor="none", zorder=3))
    ax.text(
        5.12,
        8.85,
        "WIREFRAME — Screen 2: Full Company Details (Full-Width Sequential Rows)",
        ha="center",
        va="center",
        fontsize=10.6,
        fontweight="bold",
        color="#FFFFFF",
        family=FONT,
        zorder=3,
    )

    # Top action strip
    _rbox(ax, 0.34, 8.16, 2.26, 0.28, fc=BG_LIGHT, ec=NAVY, lw=1.0, pad=0.02, r=0.07, zorder=3)
    ax.text(1.47, 8.30, "← Back to Daily Market Snapshot", ha="center", va="center", fontsize=8.0, fontweight="bold", color=NAVY, family=FONT, zorder=4)

    ax.text(2.74, 8.30, "Switch Counter:", ha="left", va="center", fontsize=8.0, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)
    _rbox(ax, 3.88, 8.16, 2.66, 0.28, fc=BG_LIGHT, ec=NAVY, lw=1.0, pad=0.02, r=0.07, zorder=3)
    ax.text(4.02, 8.30, "CEC (all 24 LuSE counters)", ha="left", va="center", fontsize=8.0, color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(6.42, 8.30, "▼", ha="right", va="center", fontsize=7.8, color=NAVY, family=FONT, zorder=4)

    _rbox(ax, 6.72, 8.16, 2.94, 0.28, fc=BG_LIGHT, ec=NAVY, lw=1.0, pad=0.02, r=0.07, zorder=3)
    ax.text(8.19, 8.30, "Active Budget: K500.00 | Fee: 3.5% (T+3)", ha="center", va="center", fontsize=8.0, fontweight="bold", color=NAVY, family=FONT, zorder=4)

    # Statutory disclaimer banner
    _rbox(ax, 0.34, 7.66, 9.32, 0.38, fc=BLUE_BG, ec=BLUE_BORDER, lw=1.0, pad=0.02, r=0.07, zorder=3)
    ax.text(
        5.00,
        7.85,
        "Regulatory & Educational Disclaimer: Academic decision-support prototype only — NOT licensed buy/sell advice under Zambia's Securities Act (2016/2022).\nCompliant with Zambia's Data Protection Act No. 3 of 2021 (zero user accounts; zero personal data stored). [Tier 2 adds prominent red Untrained banner]",
        ha="center",
        va="center",
        fontsize=7.3,
        color=NAVY,
        family=FONT,
        linespacing=1.32,
        zorder=4,
    )

    # Company Heading
    ax.text(0.36, 7.42, "CEC — Copperbelt Energy Corporation Plc", ha="left", va="center", fontsize=11.4, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(
        0.36,
        7.23,
        "Sector: Energy · Board: Main Board · ISIN: ZM0000000136 · Currency: ZMW · Tier 1 (ML Forecast Enabled) · Latest session: YYYY-MM-DD",
        ha="left",
        va="center",
        fontsize=7.5,
        color=MUTED_TEXT,
        family=FONT,
        zorder=4,
    )

    # ROW 1 — Signal & Horizon Breakdown (Pre-Empirical Placeholders)
    _rbox(ax, 0.34, 5.98, 9.32, 1.12, fc="#FFFFFF", ec=NAVY, lw=1.2, pad=0.03, r=0.09, zorder=2)
    ax.text(0.48, 6.96, "1. Signal & Horizon Breakdown  (Full-Width Row 1 · Tier 2 renders '1. Observed Market Summary & ML Readiness')", ha="left", va="center", fontsize=8.6, fontweight="bold", color=NAVY, family=FONT, zorder=3)
    _rbox(ax, 0.48, 6.60, 9.04, 0.24, fc=GREEN_BG, ec=GREEN_BORDER, lw=1.0, pad=0.02, r=0.06, zorder=3)
    ax.text(5.00, 6.72, "Favourable (20d Outlook) — GRU model projects +X.XX% (±XX.X% validation MAE), clearing ≥XX% gate & 3.56% fee hurdle (NORMAL LIQUIDITY)", ha="center", va="center", fontsize=7.6, fontweight="bold", color=GREEN_TEXT, family=FONT, zorder=4)

    kpi_r1 = [
        "Latest Close: KXX.XX  (Fee hurdle: 3.56%)",
        "20d ML Outlook: +X.XX%  (±XX.X% MAE · Clears)",
        "5d Trend: +X.XX%  (Recent 5-session move)",
    ]
    for idx, txt in enumerate(kpi_r1):
        kx = 0.48 + idx * 3.06
        _rbox(ax, kx, 6.26, 2.92, 0.24, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.9, pad=0.02, r=0.06, zorder=3)
        ax.text(kx + 1.46, 6.38, txt, ha="center", va="center", fontsize=7.5, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)

    # Progress bar
    _rbox(ax, 0.48, 6.06, 9.04, 0.11, fc="#E2E8F0", ec="none", pad=0.0, r=0.04, zorder=3)
    _rbox(ax, 0.48, 6.06, 5.45, 0.11, fc=TEAL, ec="none", pad=0.0, r=0.04, zorder=4)
    ax.plot([5.02, 5.02], [6.03, 6.20], color=CRIMSON, lw=1.8, zorder=5)
    ax.text(9.46, 6.115, "Calibrated Up-Prob: XX.X% (Gate ≥XX%)", ha="right", va="center", fontsize=7.3, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=5)

    # ROW 2 — Top 4 Plain-English Drivers (4-Column Horizontal Strip)
    _rbox(ax, 0.34, 4.78, 9.32, 1.06, fc="#FFFFFF", ec=NAVY, lw=1.2, pad=0.03, r=0.09, zorder=2)
    ax.text(0.48, 5.71, "2. Top 4 Plain-English Drivers  (Full-Width Row 2 · Single 4-Column Horizontal Strip · Continuous Market Indicators Only — No SHAP Plots)", ha="left", va="center", fontsize=8.4, fontweight="bold", color=NAVY, family=FONT, zorder=3)

    drivers = [
        ("Buying vs. Selling (14d)", "▲ Supportive", GREEN_TEXT, "Healthy buying demand\nwithout looking overheated.\nLatest: XX.X"),
        ("Price Stability (20d)", "▲ Supportive", GREEN_TEXT, "Daily price swings have\nbeen calm over past month.\nLatest: X.X%"),
        ("Price vs. 20-Day Avg", "▲ Supportive", GREEN_TEXT, "Trading above its recent\nmonthly average price.\nLatest: +X.XX%"),
        ("Volume vs. Typical", "▼ Cautionary", CRIMSON, "Trading volume quieter\nthan 60-day average.\nLatest: X.XXx"),
    ]
    dw = 2.16
    dgap = 0.133
    for idx, (title, tag, tcol, desc) in enumerate(drivers):
        dx = 0.48 + idx * (dw + dgap)
        _rbox(ax, dx, 4.86, dw, 0.72, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.95, pad=0.02, r=0.06, zorder=3)
        ax.text(dx + 0.08, 5.48, title, ha="left", va="center", fontsize=7.5, fontweight="bold", color=NAVY, family=FONT, zorder=4)
        ax.text(dx + 0.08, 5.33, tag, ha="left", va="center", fontsize=7.2, fontweight="bold", color=tcol, family=FONT, zorder=4)
        ax.text(dx + 0.08, 5.06, desc, ha="left", va="center", fontsize=6.9, color=SLATE_TEXT, family=FONT, linespacing=1.28, zorder=4)

    # ROW 3 — Full ZMW Whole-Share Fee Breakdown
    _rbox(ax, 0.34, 3.24, 9.32, 1.40, fc="#FFFFFF", ec=NAVY, lw=1.2, pad=0.03, r=0.09, zorder=2)
    ax.text(0.48, 4.51, "3. Full ZMW Whole-Share Fee Breakdown  (Full-Width Row 3 — Above Chart & Liquidity · USD Warning on REIZUSD · Tier 2 Slider)", ha="left", va="center", fontsize=8.4, fontweight="bold", color=NAVY, family=FONT, zorder=3)

    _rbox(ax, 0.48, 4.19, 4.44, 0.22, fc=GREEN_BG, ec=GREEN_BORDER, lw=0.9, pad=0.02, r=0.05, zorder=3)
    ax.text(2.70, 4.30, "You can afford XX whole share(s) including entry fees.", ha="center", va="center", fontsize=7.4, fontweight="bold", color=GREEN_TEXT, family=FONT, zorder=4)
    _rbox(ax, 5.08, 4.19, 4.44, 0.22, fc=BLUE_BG, ec=BLUE_BORDER, lw=0.9, pad=0.02, r=0.05, zorder=3)
    ax.text(7.30, 4.30, "Projected 20d return (+X.XX%) clears 3.5623% round-trip breakeven hurdle.", ha="center", va="center", fontsize=7.4, fontweight="bold", color=NAVY, family=FONT, zorder=4)

    for idx, txt in enumerate(["Whole Shares:  XX", "Min. 1 Share:  KXX.XX", "Unused Cash:  KXX.XX"]):
        fx = 0.48 + idx * 3.06
        _rbox(ax, fx, 3.88, 2.92, 0.22, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.9, pad=0.02, r=0.05, zorder=3)
        ax.text(fx + 1.46, 3.99, txt, ha="center", va="center", fontsize=7.5, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)

    _rbox(ax, 0.48, 3.32, 9.04, 0.48, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.9, pad=0.02, r=0.06, zorder=3)
    ax.text(
        0.60,
        3.56,
        "15-Row Whole-Share Breakdown Table:\n• Budget Band: K10+ Standard  |  Entry Price: KXX.XX  |  Round-Trip Fee: 3.50%  |  Breakeven Hurdle: 3.5623%\n• Gross Entry: KXXX.XX  |  Entry Fee: KX.XX  |  Total Spent: KXXX.XX  |  Projected Exit, Exit Fee, Net P/L (±KXX.XX) & T+3 Settlement Note",
        ha="left",
        va="center",
        fontsize=7.0,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.32,
        zorder=4,
    )

    # ROW 4 — Price, 20-Day MA & Volume Chart
    _rbox(ax, 0.34, 1.98, 9.32, 1.12, fc="#FFFFFF", ec=NAVY, lw=1.2, pad=0.03, r=0.09, zorder=2)
    ax.text(0.48, 2.97, "4. Price, 20-Day MA & Volume Chart  (Full-Width Row 4 · Dual-Panel Interactive Chart · USD-Aware on REIZUSD)", ha="left", va="center", fontsize=8.4, fontweight="bold", color=NAVY, family=FONT, zorder=3)
    for idx, lbl in enumerate(["6M", "1Y", "2Y", "All"]):
        bx = 7.72 + idx * 0.46
        active = lbl == "1Y"
        _rbox(ax, bx, 2.89, 0.38, 0.16, fc=(NAVY if active else BG_LIGHT), ec=NAVY, lw=0.9, pad=0.01, r=0.04, zorder=3)
        ax.text(bx + 0.19, 2.97, lbl, ha="center", va="center", fontsize=7.0, fontweight="bold", color=("#FFFFFF" if active else NAVY), family=FONT, zorder=4)

    # Mini dual-panel wireframe plot
    _rbox(ax, 0.62, 2.06, 8.90, 0.76, fc="#FFFFFF", ec=CARD_BORDER, lw=0.9, pad=0.0, r=0.04, zorder=3)
    # Zero-trade amber shading strips
    ax.add_patch(plt.Rectangle((2.05, 2.07), 0.78, 0.74, facecolor=AMBER_BG, alpha=0.75, edgecolor="none", zorder=3))
    ax.add_patch(plt.Rectangle((5.25, 2.07), 0.85, 0.74, facecolor=AMBER_BG, alpha=0.75, edgecolor="none", zorder=3))
    ax.plot([0.62, 9.52], [2.42, 2.42], color=CARD_BORDER, lw=0.8, zorder=4)
    # Price & MA lines
    px = [0.75, 1.5, 2.05, 2.83, 3.8, 4.8, 5.25, 6.10, 7.2, 8.3, 9.38]
    py = [2.52, 2.58, 2.60, 2.60, 2.67, 2.69, 2.69, 2.69, 2.66, 2.63, 2.61]
    my = [2.50, 2.54, 2.57, 2.59, 2.62, 2.65, 2.66, 2.67, 2.65, 2.64, 2.62]
    ax.plot(px, py, color="#0284C7", lw=1.9, zorder=5)
    ax.plot(px, my, color="#D97706", lw=1.4, ls="--", zorder=5)
    ax.text(0.72, 2.75, "— Close (ZMW/USD)   -- 20d MA   ■ Shaded = Zero-Trade Sessions", ha="left", va="center", fontsize=6.7, color=MUTED_TEXT, family=FONT, zorder=5)
    ax.text(0.49, 2.60, "Price", ha="center", va="center", fontsize=6.8, color=MUTED_TEXT, family=FONT, zorder=4)
    ax.text(0.49, 2.24, "Vol.", ha="center", va="center", fontsize=6.8, color=MUTED_TEXT, family=FONT, zorder=4)
    # Volume bars (gaps inside zero-trade strips)
    vol_bars = [
        (0.82, 0.14), (1.02, 0.24), (1.24, 0.17), (1.46, 0.28), (1.68, 0.12), (1.90, 0.20),
        (2.96, 0.18), (3.18, 0.26), (3.40, 0.15), (3.62, 0.22), (3.84, 0.19), (4.06, 0.29),
        (4.28, 0.16), (4.50, 0.23), (4.72, 0.14), (4.94, 0.21), (5.12, 0.15),
        (6.24, 0.16), (6.46, 0.24), (6.68, 0.19), (6.90, 0.27), (7.12, 0.15), (7.34, 0.22),
        (7.56, 0.25), (7.78, 0.18), (8.00, 0.21), (8.22, 0.14), (8.44, 0.26), (8.66, 0.19), (8.88, 0.24), (9.10, 0.28), (9.32, 0.22),
    ]
    for vx, vh in vol_bars:
        ax.add_patch(plt.Rectangle((vx, 2.08), 0.10, vh, facecolor="#10B981", edgecolor="none", zorder=5))

    # ROW 5 — Dynamic Liquidity Risk Assessment
    _rbox(ax, 0.34, 1.14, 9.32, 0.70, fc="#FFFFFF", ec=GOLD, lw=1.2, pad=0.03, r=0.09, zorder=2)
    ax.text(0.48, 1.72, "5. Dynamic Liquidity Risk Assessment  (Full-Width Row 5 · Overrides Actionable Tier 1 ML Signals on High Risk)", ha="left", va="center", fontsize=8.4, fontweight="bold", color=GOLD_DARK, family=FONT, zorder=3)
    liq_cards = [
        ("Status Badge", "NORMAL / MODERATE / HIGH RISK"),
        ("Zero-Trade (Last 20 Sessions)", "XX.X%  (≥40% Mod / >75% High)"),
        ("Sessions Idle | 250-Session Median", "X sessions (≥5 / ≥10)  |  XX.X%"),
    ]
    for idx, (l1, l2) in enumerate(liq_cards):
        lx = 0.48 + idx * 3.06
        _rbox(ax, lx, 1.22, 2.92, 0.38, fc=GOLD_BG, ec=AMBER_BORDER, lw=0.95, pad=0.02, r=0.06, zorder=3)
        ax.text(lx + 1.46, 1.48, l1, ha="center", va="center", fontsize=7.3, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)
        ax.text(lx + 1.46, 1.31, l2, ha="center", va="center", fontsize=7.1, fontweight="bold", color=GOLD_DARK, family=FONT, zorder=4)

    # ROW 6 — Valuation Ratios & Published Corporate Filings
    _rbox(ax, 0.34, 0.28, 9.32, 0.72, fc="#FFFFFF", ec=NAVY, lw=1.2, pad=0.03, r=0.09, zorder=2)
    ax.text(0.48, 0.87, "6. Valuation Ratios & Published Corporate Filings  (Full-Width Row 6 · Display-Only Point-in-Time Join, Excluded from ML)", ha="left", va="center", fontsize=8.4, fontweight="bold", color=NAVY, family=FONT, zorder=3)

    val_cards = [("Broker P/E", "X.XXx"), ("Broker P/B", "X.XXx"), ("Broker Div. Yield", "X.XX%")]
    for idx, (v1, v2) in enumerate(val_cards):
        vx = 0.48 + idx * 1.62
        _rbox(ax, vx, 0.36, 1.48, 0.40, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.95, pad=0.02, r=0.06, zorder=3)
        ax.text(vx + 0.74, 0.64, v1, ha="center", va="center", fontsize=7.2, color=MUTED_TEXT, family=FONT, zorder=4)
        ax.text(vx + 0.74, 0.47, v2, ha="center", va="center", fontsize=8.2, fontweight="bold", color=NAVY, family=FONT, zorder=4)

    _rbox(ax, 5.36, 0.36, 4.16, 0.40, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.95, pad=0.02, r=0.06, zorder=3)
    ax.text(
        7.44,
        0.56,
        "Display-Only Point-in-Time Filings (released on or before trade date):\nEPS, DPS, Live P/E, Live Yield, Revenue, Net Profit, Net Asset Value\nFlags filings >365 days old · Clean broker-ratio fallback when 0 filings loaded",
        ha="center",
        va="center",
        fontsize=6.7,
        color=SLATE_TEXT,
        family=FONT,
        linespacing=1.28,
        zorder=4,
    )

    _save(fig, out_path)


# =============================================================================
# FIGURE 3.9 — UI Wireframe: Screen 3 Compare 2 Stocks & Model Benchmarks
# =============================================================================
def render_fig3_9(out_path: Path = FIG_DIR / "fig3_9_ui_compare_benchmarks.png") -> None:
    fig, ax = plt.subplots(figsize=(13.2, 9.9), dpi=300)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 7.5)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    # Outer browser window frame
    _rbox(ax, 0.14, 0.16, 9.72, 7.18, fc="#FFFFFF", ec=NAVY, lw=1.8, pad=0.04, r=0.14, zorder=1)

    # Top navy title bar
    title_bar = FancyBboxPatch(
        (0.14, 6.92),
        9.72,
        0.42,
        boxstyle="round,pad=0.04,rounding_size=0.14",
        facecolor=NAVY,
        edgecolor=NAVY,
        linewidth=1.2,
        zorder=2,
    )
    ax.add_patch(title_bar)
    ax.add_patch(plt.Rectangle((0.10, 6.88), 9.80, 0.18, facecolor=NAVY, edgecolor="none", zorder=2))

    for cx in (0.35, 0.51, 0.67):
        ax.add_patch(Circle((cx, 7.13), 0.048, facecolor="#64748B", edgecolor="none", zorder=3))

    ax.text(
        5.12,
        7.13,
        "WIREFRAME — Screen 3: Compare 2 Stocks & Model Benchmarks (Pre-Empirical Placeholders)",
        ha="center",
        va="center",
        fontsize=10.4,
        fontweight="bold",
        color="#FFFFFF",
        family=FONT,
        zorder=3,
    )

    # PANEL A — Compare 2 Stocks Side by Side
    _rbox(ax, 0.34, 3.66, 9.32, 3.04, fc="#FFFFFF", ec=BORDER_BLUE, lw=1.35, pad=0.05, r=0.10, zorder=2)

    ax.text(0.46, 6.56, "Panel A — Compare 2 Stocks Side by Side (All 24 LuSE Counters)", ha="left", va="center", fontsize=9.4, fontweight="bold", color=NAVY, family=FONT, zorder=3)
    ax.text(9.54, 6.56, "Active budget: K500.00 @ 3.5% fee · Educational only", ha="right", va="center", fontsize=8.0, color=MUTED_TEXT, family=FONT, zorder=3)

    _rbox(ax, 0.48, 6.13, 4.34, 0.25, fc=BG_LIGHT, ec=NAVY, lw=1.0, pad=0.03, r=0.07, zorder=3)
    ax.text(0.62, 6.255, "Stock A:  CEC — Copperbelt Energy Corp. (Tier 1 ML)", ha="left", va="center", fontsize=8.1, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(4.68, 6.255, "▼", ha="right", va="center", fontsize=8.0, color=NAVY, zorder=4)

    _rbox(ax, 5.18, 6.13, 4.34, 0.25, fc=BG_LIGHT, ec=NAVY, lw=1.0, pad=0.03, r=0.07, zorder=3)
    ax.text(5.32, 6.255, "Stock B:  AECI — AECI Mining Explosives (Untrained / Tier 2)", ha="left", va="center", fontsize=8.1, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(9.38, 6.255, "▼", ha="right", va="center", fontsize=8.0, color=NAVY, zorder=4)

    # Stock A Card
    _rbox(ax, 0.48, 5.14, 4.34, 0.84, fc=GREEN_BG, ec=GREEN_BORDER, lw=1.15, pad=0.04, r=0.08, zorder=3)
    ax.text(0.60, 5.86, "CEC — Favourable (20d Outlook)", ha="left", va="center", fontsize=9.0, fontweight="bold", color=GREEN_TEXT, family=FONT, zorder=4)
    ax.text(0.60, 5.65, "20d GRU: +X.XX% (±XX.X% val MAE) · Calibrated Up-Prob: XX.X%", ha="left", va="center", fontsize=7.8, color=GREEN_TEXT, family=FONT, zorder=4)
    ax.text(0.60, 5.48, "5d Trend: +X.XX% · Liquidity: NORMAL LIQUIDITY", ha="left", va="center", fontsize=7.8, color=GREEN_TEXT, family=FONT, zorder=4)
    _rbox(ax, 0.62, 5.20, 1.92, 0.18, fc="#FFFFFF", ec=NAVY, lw=1.0, pad=0.025, r=0.06, zorder=4)
    ax.text(1.58, 5.29, "Open CEC Full Details →", ha="center", va="center", fontsize=7.8, fontweight="bold", color=NAVY, family=FONT, zorder=5)

    # Stock B Card
    _rbox(ax, 5.18, 5.14, 4.34, 0.84, fc=RED_BG, ec=RED_BORDER, lw=1.15, pad=0.04, r=0.08, zorder=3)
    ax.text(5.30, 5.86, "AECI — Untrained — No ML", ha="left", va="center", fontsize=9.0, fontweight="bold", color=RED_TEXT, family=FONT, zorder=4)
    ax.text(5.30, 5.65, "Model did not train on this stock — no ML prediction or suggestions.", ha="left", va="center", fontsize=7.8, color=RED_TEXT, family=FONT, zorder=4)
    ax.text(5.30, 5.48, "Descriptive history, liquidity check & hypothetical fee math only.", ha="left", va="center", fontsize=7.8, color=RED_TEXT, family=FONT, zorder=4)
    _rbox(ax, 5.32, 5.20, 1.98, 0.18, fc="#FFFFFF", ec=NAVY, lw=1.0, pad=0.025, r=0.06, zorder=4)
    ax.text(6.31, 5.29, "Open AECI Full Details →", ha="center", va="center", fontsize=7.8, fontweight="bold", color=NAVY, family=FONT, zorder=5)

    # Side-by-Side 21-Row Metric Table Preview
    _rbox(ax, 0.48, 3.75, 9.04, 1.24, fc="#FFFFFF", ec=CARD_BORDER, lw=0.95, pad=0.03, r=0.07, zorder=3)
    ax.add_patch(plt.Rectangle((0.45, 4.77), 9.10, 0.24, facecolor=TBL_HDR_BG, edgecolor="none", zorder=3))
    headers_a = [
        (0.56, "Structured 21-Row Side-by-Side Metric Table (Preview)"),
        (4.82, "CEC (Tier 1)"),
        (7.08, "AECI (Tier 2 — Populated)"),
    ]
    for hx, htxt in headers_a:
        ax.text(hx, 4.89, htxt, ha="left", va="center", fontsize=8.0, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)

    rows_a = [
        ("DSS Tier & Latest Trade Date", "Tier 1 (ML Core) · YYYY-MM-DD", "Untrained / Tier 2 (No ML) · YYYY-MM-DD", True),
        ("Latest Close & Volume (USD-formatted on REIZUSD)", "KXX.XX / X,XXX shares", "KXX.XX / XX shares (REIZUSD: $X.XX USD)", False),
        ("20d ML Outlook & Calibrated Up Prob", "+X.XX% (±XX.X%) / XX.X%", "Untrained — No ML / (blank)", True),
        ("Whole Shares @ K500 / Breakeven / Est. Net P/L", "XX shares | 3.5623% | ±KXX.XX", "X shares | 3.5623% | No ML Suggestion", True),
        ("Liquidity Status / Zero-Trade (20d) / Broker P/E", "NORMAL | XX.X% | X.XXx", "NORMAL | XX.X% | N/A", False),
    ]
    for r_idx, (c1, c2, c3, red_c3) in enumerate(rows_a):
        ry = 4.64 - r_idx * 0.21
        if r_idx % 2 == 1:
            ax.add_patch(plt.Rectangle((0.46, ry - 0.10), 9.08, 0.20, facecolor="#F8FAFC", edgecolor="none", zorder=3))
        ax.text(0.56, ry, c1, ha="left", va="center", fontsize=7.7, color=SLATE_TEXT, family=FONT, zorder=4)
        ax.text(4.82, ry, c2, ha="left", va="center", fontsize=7.7, color=SLATE_TEXT, family=FONT, zorder=4)
        ax.text(7.08, ry, c3, ha="left", va="center", fontsize=7.7, color=(RED_TEXT if red_c3 else SLATE_TEXT), family=FONT, zorder=4)

    # PANEL B — Model Benchmarks & Methodology (Strictly Pre-Empirical)
    _rbox(ax, 0.34, 0.34, 9.32, 3.12, fc="#FFFFFF", ec=BORDER_BLUE, lw=1.35, pad=0.05, r=0.10, zorder=2)

    ax.text(0.46, 3.35, "Panel B — Model Benchmarks & Methodology (Pre-Empirical Wireframe)", ha="left", va="center", fontsize=9.4, fontweight="bold", color=NAVY, family=FONT, zorder=3)
    ax.text(9.54, 3.35, "Source: Offline Benchmark Table & Active Model Metadata", ha="right", va="center", fontsize=7.6, color=MUTED_TEXT, family=FONT, zorder=3)

    kpi_cards = [
        ("Production Model", "Selected Winner", "15-session window · 22 inputs"),
        ("Val / Test ROC AUC", "0.XX / 0.XX", "20-day primary horizon"),
        ("Validation MAE (20d)", "XX.X%", "Uncertainty band (±val MAE)"),
        ("Confidence Gate", "≥XX%", "Tuned strictly on validation split"),
    ]
    card_w = 2.13
    gap = 0.17
    for idx, (lbl, val, sub) in enumerate(kpi_cards):
        cx = 0.48 + idx * (card_w + gap)
        _rbox(ax, cx, 2.71, card_w, 0.48, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.95, pad=0.03, r=0.07, zorder=3)
        ax.text(cx + 0.08, 3.10, lbl, ha="left", va="center", fontsize=7.6, color=MUTED_TEXT, family=FONT, zorder=4)
        ax.text(cx + 0.08, 2.93, val, ha="left", va="center", fontsize=10.2, fontweight="bold", color=NAVY, family=FONT, zorder=4)
        ax.text(cx + 0.08, 2.76, sub, ha="left", va="center", fontsize=7.1, color=MUTED_TEXT, family=FONT, zorder=4)

    _rbox(ax, 0.48, 0.88, 5.62, 1.68, fc="#FFFFFF", ec=CARD_BORDER, lw=0.95, pad=0.03, r=0.07, zorder=3)
    ax.text(0.58, 2.45, "Offline Walk-Forward Model Comparison (20d — Placeholder Wireframe)", ha="left", va="center", fontsize=8.3, fontweight="bold", color=NAVY, family=FONT, zorder=4)
    ax.add_patch(plt.Rectangle((0.46, 2.16), 5.66, 0.21, facecolor=TBL_HDR_BG, edgecolor="none", zorder=3))
    col_x = [0.58, 2.86, 3.44, 4.08, 4.74, 5.42]
    col_hdrs = ["Model Family", "Horiz.", "Val AUC", "Test AUC", "Val Brier", "Net (3.5%)"]
    for cx, ch in zip(col_x, col_hdrs):
        ax.text(cx, 2.265, ch, ha="left", va="center", fontsize=7.5, fontweight="bold", color=SLATE_TEXT, family=FONT, zorder=4)

    bench_rows = [
        ("Majority Class / Persistence", "20d", "0.XX", "0.XX", "0.XX", "XX.X%", False),
        ("Logistic Regression (Ridge)", "20d", "0.XX", "0.XX", "0.XX", "XX.X%", False),
        ("Random Forest (Price-Only)", "20d", "0.XX", "0.XX", "0.XX", "XX.X%", False),
        ("Random Forest (Full Calibrated)", "20d", "0.XX", "0.XX", "0.XX", "XX.X%", False),
        ("XGBoost (Full Calibrated)", "20d", "0.XX", "0.XX", "0.XX", "XX.X%", False),
        ("Compact LSTM Sequence Net", "20d", "0.XX", "0.XX", "0.XX", "XX.X%", False),
        ("Compact GRU Sequence Net", "20d", "0.XX", "0.XX", "0.XX", "XX.X%", True),
    ]
    for r_idx, (*vals, is_hi) in enumerate(bench_rows):
        ry = 2.04 - r_idx * 0.18
        if is_hi:
            ax.add_patch(plt.Rectangle((0.46, ry - 0.085), 5.66, 0.175, facecolor=BLUE_BG, edgecolor="none", zorder=3))
        elif r_idx % 2 == 1:
            ax.add_patch(plt.Rectangle((0.46, ry - 0.085), 5.66, 0.175, facecolor="#F8FAFC", edgecolor="none", zorder=3))
        for cx, v in zip(col_x, vals):
            ax.text(cx, ry, v, ha="left", va="center", fontsize=7.3, fontweight=("bold" if is_hi else "normal"), color=(NAVY if is_hi else SLATE_TEXT), family=FONT, zorder=4)

    _rbox(ax, 6.26, 1.77, 3.26, 0.79, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.95, pad=0.03, r=0.07, zorder=3)
    ax.text(6.36, 2.45, "24-Company Universe & Data Guardrails", ha="left", va="center", fontsize=8.2, fontweight="bold", color=NAVY, family=FONT, zorder=4)
    ax.text(6.36, 2.23, "• Tier 1 (8 ML): Locked 22-input GRU (safe weight load).", ha="left", va="center", fontsize=7.1, color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(6.36, 2.04, "• Tier 2 (16): Descriptive history, liquidity & fee math.", ha="left", va="center", fontsize=7.1, color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(6.36, 1.85, "• Weekday Sync: Duplicate hash & ±30% jump guard.", ha="left", va="center", fontsize=7.1, color=SLATE_TEXT, family=FONT, zorder=4)

    _rbox(ax, 6.26, 0.88, 3.26, 0.76, fc=BG_LIGHT, ec=CARD_BORDER, lw=0.95, pad=0.03, r=0.07, zorder=3)
    ax.text(6.36, 1.53, "Embedded Row Color & Fee Hurdle Rules", ha="left", va="center", fontsize=8.2, fontweight="bold", color=NAVY, family=FONT, zorder=4)
    ax.text(6.36, 1.32, "• Green (#DCFCE7): Tier 1 clears gate & fee hurdle.", ha="left", va="center", fontsize=7.1, color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(6.36, 1.13, "• Amber (#FEF3C7): Tier 1 5d up / 20d weak or < fees.", ha="left", va="center", fontsize=7.1, color=SLATE_TEXT, family=FONT, zorder=4)
    ax.text(6.36, 0.94, "• Red (#FEE2E2): Tier 1 High Risk/Weak OR all 16 Tier 2.", ha="left", va="center", fontsize=7.1, color=SLATE_TEXT, family=FONT, zorder=4)

    _rbox(ax, 0.48, 0.41, 9.04, 0.34, fc=BLUE_BG, ec=BLUE_BORDER, lw=0.95, pad=0.03, r=0.07, zorder=3)
    ax.text(5.00, 0.64, "Governance & Compliance: Strictly non-advisory academic decision support under Zambia's Securities Act No. 41 of 2016 (amended Act No. 21 of 2022)", ha="center", va="center", fontsize=7.5, fontweight="bold", color=NAVY, family=FONT, zorder=4)
    ax.text(5.00, 0.48, "and Data Protection Act No. 3 of 2021 (zero personal data collected or stored · LuSE trades settle on a T+3 cycle).", ha="center", va="center", fontsize=7.5, fontweight="bold", color=NAVY, family=FONT, zorder=4)

    _save(fig, out_path)


def render_all() -> None:
    render_fig3_1()
    render_fig3_2()
    render_fig3_3()
    render_fig3_5()
    render_fig3_6()
    render_fig3_8()
    render_fig3_9()


if __name__ == "__main__":
    render_all()
