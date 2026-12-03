"""HTTP/API load benchmark over a real Sector Index SQLite database."""
from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock, local
from pathlib import Path

import psutil
from fastapi.testclient import TestClient

from sector_index_service import api
from sector_index_service.observability import DB_QUERIES


def percentile(values, p):
    ordered = sorted(values)
    if not ordered:
        return None
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * p)))
    return ordered[index]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", required=True)
    parser.add_argument("--requests", type=int, default=300)
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.requests < 1 or args.concurrency < 1:
        raise SystemExit("requests and concurrency must be positive")
    os.environ["APP_ENV"] = "test"
    api.DB_PATH = str(Path(args.database).resolve())
    api.app.dependency_overrides[api.current_user] = lambda: {
        "permissions": ["analytics.read"], "roles": ["benchmark"]
    }
    client = TestClient(api.app)
    try:
        listing = client.get("/api/v1/sector-indices?limit=100")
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
            response = client.get(paths[n % len(paths)])
            response.raise_for_status()

        query_counter = DB_QUERIES
        queries_before = query_counter._value.get()
        process = psutil.Process()
        memory_before = process.memory_info().rss
        latencies = []
        failures = []
        started = time.perf_counter()

        thread_state = local()
        client_lock = Lock()
        thread_clients = []

        def request_one(index):
            worker_client = getattr(thread_state, "client", None)
            if worker_client is None:
                worker_client = TestClient(api.app)
                thread_state.client = worker_client
                with client_lock:
                    thread_clients.append(worker_client)
            t0 = time.perf_counter()
            response = worker_client.get(paths[index % len(paths)])
            return time.perf_counter() - t0, response.status_code

        with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            futures = [pool.submit(request_one, i) for i in range(args.requests)]
            for future in futures:
                duration, status = future.result()
                latencies.append(duration)
                if status != 200:
                    failures.append(status)
        for worker_client in thread_clients:
            worker_client.close()
        elapsed = time.perf_counter() - started
        memory_after = process.memory_info().rss
        query_count = int(query_counter._value.get() - queries_before)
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


if __name__ == "__main__":
    main()
