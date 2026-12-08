# LuSE EOD & Fundamentals Dataset Summary (Chapters 3 & 4 Reference)

*Generated automatically by `scripts/build_dataset.py` on 2026-12-05 12:44:22*

## 1. Ingestion & Coverage Overview

| Metric | Value |
| :--- | ---: |
| Total PDF Bulletins Scanned (`data/sbz_daily_data/`) | 1,030 |
| Successfully Parsed PDF Bulletins | 1,028 |
| Unparsed / Quarantined PDFs (`data/unparsed_files.csv`) | 2 |
| Unique Parsed Trading Days (All Counters) | 1,023 |
| Full Raw Date Range | 2018-08-29 to 2026-02-23 |
| Total Deduplicated EOD Rows (All Parsed Counters) | 23,655 |
| Locked ZMW Main Board Universe Size | 8 counters |
| Locked Universe Trading Days | 1,023 (2018-08-29 to 2026-02-23) |
| Locked Universe EOD Rows (`data/luse_eod_clean.csv`) | 8,184 |
| Flagged Price Jumps >15% (All / Locked Universe) | 206 / 111 |
| Populated Corporate Financials Filings Loaded | 0 |

## 2. Locked Liquid ZMW Main Board Universe

**Selected Counters (8):** `CEC`, `ZANACO`, `SCBL`, `ZAMBEEF`, `CHIL`, `PUMA`, `ZSUG`, `ATEL`

## 3. Per-Ticker Liquidity Ranking (Eligible ZMW Main Board Counters)

| Rank | Selected | Ticker | First Date | Last Date | Days | Active Days (Vol>0) | Active % | Zero-Return % | Median Active Turnover (ZMW) | Total Turnover (ZMW) | Jumps >15% |
| :---: | :---: | :--- | :---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | **YES** | `CEC` | 2018-08-29 | 2026-02-23 | 1,023 | 864 | 84.46% | 61.94% | 50,034.15 | 1,291,026,957.87 | 13 |
| 2 | **YES** | `ZANACO` | 2018-08-29 | 2026-02-23 | 1,023 | 692 | 67.64% | 76.22% | 25,086.15 | 271,525,820.93 | 17 |
| 3 | **YES** | `SCBL` | 2018-08-29 | 2026-02-23 | 1,023 | 672 | 65.69% | 77.30% | 6,132.95 | 72,325,869.73 | 17 |
| 4 | **YES** | `ZAMBEEF` | 2018-08-29 | 2026-02-23 | 1,023 | 623 | 60.90% | 81.60% | 5,288.00 | 38,197,255.18 | 11 |
| 5 | **YES** | `CHIL` | 2018-08-29 | 2026-02-23 | 1,023 | 603 | 58.94% | 80.23% | 11,572.46 | 2,266,351,192.57 | 24 |
| 6 | **YES** | `PUMA` | 2018-08-29 | 2026-02-23 | 1,023 | 474 | 46.33% | 86.50% | 3,302.06 | 28,783,927.92 | 8 |
| 7 | **YES** | `ZSUG` | 2018-08-29 | 2026-02-23 | 1,023 | 426 | 41.64% | 88.85% | 9,231.45 | 108,130,332.20 | 14 |
| 8 | **YES** | `ATEL` | 2018-08-29 | 2026-02-23 | 1,023 | 412 | 40.27% | 88.26% | 30,493.50 | 288,737,460.10 | 7 |
| 9 | NO | `AECI` | 2018-08-29 | 2026-02-23 | 1,023 | 367 | 35.87% | 93.54% | 4,200.00 | 22,346,389.20 | 11 |
| 10 | NO | `ZAMBREW` | 2018-08-29 | 2026-02-23 | 1,023 | 349 | 34.12% | 94.72% | 1,490.40 | 357,337,642.73 | 4 |
| 11 | NO | `BATZ` | 2018-08-29 | 2026-02-23 | 1,023 | 195 | 19.06% | 92.56% | 6,652.80 | 90,120,486.90 | 6 |
| 12 | NO | `BATA` | 2018-08-29 | 2026-02-23 | 1,023 | 213 | 20.82% | 94.72% | 1,000.00 | 15,041,256.70 | 5 |
| 13 | NO | `ZAFFICO` | 2020-05-19 | 2026-02-23 | 861 | 233 | 27.06% | 95.00% | 1,506.00 | 8,316,772.50 | 1 |
| 14 | NO | `ZAMEFA` | 2018-08-29 | 2026-02-23 | 1,023 | 175 | 17.11% | 94.62% | 3,600.00 | 4,420,218.50 | 8 |
| 15 | NO | `ZCCM-IH` | 2018-08-29 | 2026-02-23 | 1,023 | 190 | 18.57% | 95.50% | 5,716.00 | 27,757,742.20 | 9 |
| 16 | NO | `MADISON` | 2018-08-29 | 2026-02-23 | 1,023 | 182 | 17.79% | 98.04% | 220.10 | 25,463,856.70 | 1 |
| 17 | NO | `NATBREW` | 2018-08-29 | 2026-02-23 | 1,023 | 140 | 13.69% | 97.55% | 387.95 | 386,599.70 | 7 |
| 18 | NO | `ZMRE` | 2018-08-29 | 2026-02-23 | 1,023 | 96 | 9.38% | 99.12% | 299.70 | 13,300,956.60 | 1 |
| 19 | NO | `SHOPRITE` | 2018-08-29 | 2026-02-23 | 1,023 | 75 | 7.33% | 98.43% | 4,240.00 | 26,920,748.60 | 4 |

## 4. Excluded Counters Audit Log

| Ticker | Latest Tier | First Date | Last Date | Observed Days | Exclusion Reason |
| :--- | :--- | :---: | :---: | ---: | :--- |
| `CCAF` | QUOTED | 2018-08-29 | 2026-02-23 | 1,023 | Quoted Tier (non-Main Board) |
| `CCHZ` | MAIN_BOARD | 2018-08-29 | 2021-02-09 | 265 | Delisted or inactive (last seen 2021-02-09, 1840d before dataset end) |
| `DCZM` | ALTERNATIVE_MARKET | 2025-12-29 | 2026-02-23 | 33 | Alternative Market listing |
| `FQMZ` | MAIN_BOARD | 2018-08-29 | 2022-04-29 | 418 | Delisted or inactive (last seen 2022-04-29, 1396d before dataset end) |
| `INVESTRUST` | MAIN_BOARD | 2018-08-29 | 2024-07-09 | 774 | Delisted or inactive (last seen 2024-07-09, 594d before dataset end) |
| `PAMODZI` | QUOTED | 2018-08-29 | 2026-02-23 | 1,023 | Quoted Tier (non-Main Board) |
| `REIZ` | MAIN_BOARD | 2018-08-29 | 2024-11-01 | 815 | USD-quoted counter (excluded from ZMW universe) |
| `REIZUSD` | MAIN_BOARD | 2024-11-05 | 2025-01-07 | 29 | USD-quoted counter (excluded from ZMW universe) |

## 5. Data Integrity & Zero-Lookahead Safeguards

- **Ticker Rename Normalization:** Historical SBZ labels mapped deterministically (e.g., `AELZ` -> `AECI`, `LAFARGE` / `CHILANGA` -> `CHIL`, `PRIMA RE` / `ZAMBIA RE` -> `ZMRE`).
- **Primary Key Enforcement:** `UNIQUE(ticker, trade_date)` enforced in both pandas deduplication and SQLite `eod_prices`.
- **Raw Price Preservation:** All consecutive-observation price moves exceeding ±15% are logged to `data/suspect_jumps.csv` for manual stock-split or bonus-issue verification without altering raw closing prices.
- **Zero Look-Ahead Bias:** Corporate financial disclosures in `corporate_financials` join onto daily prices via SQLite view `v_eod_with_fundamentals` strictly where `published_date <= trade_date`.
