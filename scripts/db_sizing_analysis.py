"""Phase 1 (T-103): Empirical Python benchmark and storage sizing model for Core Database selection.

All numbers produced here come either from:
1. Actual local benchmark measurements on this machine (SQLite vs DuckDB + Parquet), or
2. Explicit scenario modeling formulas computed deterministically in Python.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd


def run_local_engine_benchmark(num_symbols: int = 100, trading_days: int = 1000) -> dict[str, Any]:
    """Benchmark actual disk footprint and analytical query speed on this machine."""
    total_rows = num_symbols * trading_days
    rng = np.random.default_rng(42)

    symbol_ids = np.repeat(np.arange(1, num_symbols + 1, dtype=np.int32), trading_days)
    day_offsets = np.tile(np.arange(trading_days, dtype=np.int32), num_symbols)
    close_prices = rng.integers(1_000, 150_000, size=total_rows, dtype=np.int64)
    volumes = rng.integers(10_000, 50_000_000, size=total_rows, dtype=np.int64)
    eps_est = rng.normal(loc=1500.0, scale=400.0, size=total_rows).round(2)

    df = pd.DataFrame(
        {
            "symbol_id": symbol_ids,
            "day_index": day_offsets,
            "close_price": close_prices,
            "volume": volumes,
            "eps_est": eps_est,
        }
    )

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        sqlite_path = tmp_path / "bench.db"
        duckdb_path = tmp_path / "bench.duckdb"
        parquet_path = tmp_path / "bench.parquet"

        # 1. SQLite write + indexed analytical query
        t0 = time.perf_counter()
        conn = sqlite3.connect(sqlite_path)
        try:
            df.to_sql("market_daily", conn, if_exists="replace", index=False)
            conn.execute("CREATE INDEX idx_sym_day ON market_daily(symbol_id, day_index);")
            conn.commit()
            sqlite_write_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            t1 = time.perf_counter()
            cur = conn.execute(
                """
                SELECT symbol_id,
                       AVG(close_price) AS avg_close,
                       SUM(volume) AS total_vol,
                       AVG(close_price / NULLIF(eps_est, 0)) AS avg_pe
                FROM market_daily
                GROUP BY symbol_id
                ORDER BY avg_pe ASC
                """
            )
            sqlite_rows_out = len(cur.fetchall())
            sqlite_query_ms = round((time.perf_counter() - t1) * 1000.0, 2)
        finally:
            conn.close()
        sqlite_bytes = sqlite_path.stat().st_size

        # 2. DuckDB write + analytical query
        t2 = time.perf_counter()
        dcon = duckdb.connect(str(duckdb_path))
        try:
            dcon.execute("CREATE TABLE market_daily AS SELECT * FROM df")
            duckdb_write_ms = round((time.perf_counter() - t2) * 1000.0, 2)

            t3 = time.perf_counter()
            res = dcon.execute(
                """
                SELECT symbol_id,
                       AVG(close_price) AS avg_close,
                       SUM(volume) AS total_vol,
                       AVG(close_price / NULLIF(eps_est, 0)) AS avg_pe
                FROM market_daily
                GROUP BY symbol_id
                ORDER BY avg_pe ASC
                """
            ).fetchall()
            duckdb_rows_out = len(res)
            duckdb_query_ms = round((time.perf_counter() - t3) * 1000.0, 2)

            dcon.execute(f"COPY market_daily TO '{parquet_path.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        finally:
            dcon.close()
        duckdb_bytes = duckdb_path.stat().st_size
        parquet_bytes = parquet_path.stat().st_size

    return {
        "benchmark_rows": total_rows,
        "num_symbols": num_symbols,
        "trading_days": trading_days,
        "sqlite": {
            "write_and_index_ms": sqlite_write_ms,
            "analytical_query_ms": sqlite_query_ms,
            "disk_mb": round(sqlite_bytes / (1024 * 1024), 3),
            "bytes_per_row": round(sqlite_bytes / total_rows, 2),
            "groups_returned": sqlite_rows_out,
        },
        "duckdb": {
            "write_ms": duckdb_write_ms,
            "analytical_query_ms": duckdb_query_ms,
            "disk_mb": round(duckdb_bytes / (1024 * 1024), 3),
            "bytes_per_row": round(duckdb_bytes / total_rows, 2),
            "groups_returned": duckdb_rows_out,
        },
        "parquet_zstd": {
            "disk_mb": round(parquet_bytes / (1024 * 1024), 3),
            "bytes_per_row": round(parquet_bytes / total_rows, 2),
        },
        "duckdb_speedup_vs_sqlite": round(sqlite_query_ms / duckdb_query_ms, 2) if duckdb_query_ms > 0 else None,
        "parquet_compression_vs_sqlite": round(sqlite_bytes / parquet_bytes, 2) if parquet_bytes > 0 else None,
    }


def compute_storage_scenarios(bench: dict[str, Any]) -> list[dict[str, Any]]:
    """Project 5-year and 10-year row counts and disk usage using measured bytes/row."""
    sqlite_bpr = bench["sqlite"]["bytes_per_row"]
    parquet_bpr = bench["parquet_zstd"]["bytes_per_row"]

    # Explicit scenario input parameters (clearly labeled as modeling assumptions)
    scenarios = [
        {
            "name": "Scenario_A_Focused_Watchlist",
            "symbols": 120,
            "years": 5,
            "trading_days_per_year": 240,
            "intraday_snapshots_per_day": 0,
            "monthly_items_per_symbol_per_year": 12 * 15,
            "financial_items_per_symbol_per_year": 4 * 80,
            "news_items_per_day": 150,
            "backtest_runs_per_year": 24,
        },
        {
            "name": "Scenario_B_Full_TSE_IFB_5Y",
            "symbols": 750,
            "years": 5,
            "trading_days_per_year": 240,
            "intraday_snapshots_per_day": 42,  # 5-min snapshots across 210 trading minutes
            "monthly_items_per_symbol_per_year": 12 * 20,
            "financial_items_per_symbol_per_year": 4 * 100,
            "news_items_per_day": 500,
            "backtest_runs_per_year": 60,
        },
        {
            "name": "Scenario_C_Full_TSE_IFB_10Y_Heavy",
            "symbols": 1000,
            "years": 10,
            "trading_days_per_year": 240,
            "intraday_snapshots_per_day": 210,  # 1-min snapshots across 210 trading minutes
            "monthly_items_per_symbol_per_year": 12 * 25,
            "financial_items_per_symbol_per_year": 4 * 120,
            "news_items_per_day": 1000,
            "backtest_runs_per_year": 120,
        },
    ]

    results = []
    for s in scenarios:
        daily_rows = s["symbols"] * s["years"] * s["trading_days_per_year"]
        intraday_rows = (
            s["symbols"] * s["years"] * s["trading_days_per_year"] * s["intraday_snapshots_per_day"]
        )
        monthly_rows = s["symbols"] * s["years"] * s["monthly_items_per_symbol_per_year"]
        financial_rows = s["symbols"] * s["years"] * s["financial_items_per_symbol_per_year"]
        news_rows = s["years"] * 365 * s["news_items_per_day"]
        backtest_rows = s["symbols"] * s["years"] * 12 * s["backtest_runs_per_year"]

        # Text-heavy news rows modeled at 1500 bytes/row raw, 450 bytes/row ZSTD
        structured_rows = daily_rows + intraday_rows + monthly_rows + financial_rows + backtest_rows
        oltp_core_rows = monthly_rows + financial_rows + news_rows

        sqlite_structured_gb = (structured_rows * sqlite_bpr) / (1024**3)
        sqlite_news_gb = (news_rows * 1500) / (1024**3)
        total_sqlite_only_gb = round(sqlite_structured_gb + sqlite_news_gb, 3)

        parquet_structured_gb = (structured_rows * parquet_bpr) / (1024**3)
        parquet_news_gb = (news_rows * 450) / (1024**3)
        total_hybrid_lakehouse_gb = round(parquet_structured_gb + parquet_news_gb, 3)

        results.append(
            {
                "scenario": s["name"],
                "assumptions": s,
                "row_counts": {
                    "daily_ohlcv": daily_rows,
                    "intraday_snapshots": intraday_rows,
                    "monthly_codal_items": monthly_rows,
                    "financial_statement_items": financial_rows,
                    "news_and_macro": news_rows,
                    "backtest_outputs": backtest_rows,
                    "total_rows": structured_rows + news_rows,
                    "oltp_core_rows": oltp_core_rows,
                },
                "estimated_disk_gb": {
                    "pure_sqlite_gb": total_sqlite_only_gb,
                    "hybrid_duckdb_parquet_gb": total_hybrid_lakehouse_gb,
                },
            }
        )
    return results


def main() -> None:
    bench = run_local_engine_benchmark()
    scenarios = compute_storage_scenarios(bench)
    output = {
        "computed_by": "python",
        "local_benchmark": bench,
        "storage_scenarios": scenarios,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
