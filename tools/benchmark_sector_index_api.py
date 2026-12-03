"""Concurrent HTTP benchmark over a real Sector Index SQLite database."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
from pathlib import Path

import httpx
import psutil

from sector_index_service import api
from sector_index_service.observability import DB_QUERIES


def percentile(values, p):
    ordered = sorted(values)
    if not ordered:
        return None
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * p)))
    return ordered[index]


async def run_benchmark(args):
    os.environ["APP_ENV"] = "test"
    api.DB_PATH = str(Path(args.database).resolve())
    api.app.dependency_overrides[api.current_user] = lambda: {
        "permissions": ["analytics.read"], "roles": ["benchmark"]
    }
    transport = httpx.ASGITransport(app=api.app)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://sector-index-benchmark"
        ) as client:
            listing = await client.get("/api/v1/sector-indices?limit=100")
            listing.raise_for_status()
            rows = listing.json()["data"]
            if not rows:
                raise RuntimeError("real-data benchmark database contains no published indices")
            code = rows[0]["sector_code"]
            paths = [
                "/api/v1/sector-indices?limit=100",
                f"/api/v1/sector-indices/{code}",
                f"/api/v1/sector-indices/{code}/history?limit=5000",
            ]
            for n in range(min(20, args.requests)):
                response = await client.get(paths[n % len(paths)])
                response.raise_for_status()

            queries_before = DB_QUERIES._value.get()
            process = psutil.Process()
            memory_before = process.memory_info().rss
            latencies = []
            statuses = []
            endpoint_results = {path: [] for path in paths}
            semaphore = asyncio.Semaphore(args.concurrency)
            started = time.perf_counter()

            async def request_one(index):
                async with semaphore:
                    t0 = time.perf_counter()
                    path = paths[index % len(paths)]
                    response = await client.get(path)
                    return path, time.perf_counter() - t0, response.status_code

            results = await asyncio.gather(
                *(request_one(index) for index in range(args.requests))
            )
            elapsed = time.perf_counter() - started
            for path, duration, status in results:
                latencies.append(duration)
                statuses.append(status)
                endpoint_results[path].append(duration)
            memory_after = process.memory_info().rss
            query_count = int(DB_QUERIES._value.get() - queries_before)
            failures = [status for status in statuses if status != 200]
            report = {
                "dataset_database": str(Path(args.database).resolve()),
                "requests": args.requests,
                "concurrency": args.concurrency,
                "successful_requests": args.requests - len(failures),
                "failed_statuses": failures,
                "latency_ms": {
                    "p50": round(percentile(latencies, .50) * 1000, 3),
                    "p95": round(percentile(latencies, .95) * 1000, 3),
                    "p99": round(percentile(latencies, .99) * 1000, 3),
                    "mean": round(statistics.mean(latencies) * 1000, 3),
                },
                "endpoint_latency_ms": {
                    path: {
                        "requests": len(values),
                        "p50": round(percentile(values, .50) * 1000, 3),
                        "p95": round(percentile(values, .95) * 1000, 3),
                        "p99": round(percentile(values, .99) * 1000, 3),
                    }
                    for path, values in endpoint_results.items()
                },
                "sql_query_count": query_count,
                "sql_queries_per_request": round(query_count / max(1, args.requests), 3),
                "throughput_requests_per_second": round(args.requests / max(elapsed, 1e-9), 3),
                "elapsed_seconds": round(elapsed, 3),
                "rss_mb_before": round(memory_before / 1024**2, 2),
                "rss_mb_after": round(memory_after / 1024**2, 2),
                "rss_delta_mb": round((memory_after - memory_before) / 1024**2, 2),
            }
            Path(args.output).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report, indent=2))
            if failures:
                raise SystemExit(1)
    finally:
        api.app.dependency_overrides.clear()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", required=True)
    parser.add_argument("--requests", type=int, default=300)
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.requests < 1 or args.concurrency < 1:
        raise SystemExit("requests and concurrency must be positive")
    asyncio.run(run_benchmark(args))


if __name__ == "__main__":
    main()
