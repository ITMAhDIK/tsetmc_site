# Phase 1 Test Report

Status: NOT RUN at authoring time. The GitHub connector can inspect and commit source but does not execute Python, Node or PostgreSQL tests. Authored tests are not evidence of passing behavior.

Required commands:
- node --check docs/analytics.js
- node --test tests/pages/analytics.test.cjs tests/pages/analytics_phase1.test.cjs
- python -m pytest -q tests/analytics_service/test_unit.py tests/analytics_service/test_event_time.py
- python -m pytest -q tests/analytics_service/test_postgres_integration.py tests/analytics_service/test_event_time_postgres.py with a dedicated disposable Analytics PostgreSQL DB
- python scripts/manage_analytics_migrations.py --apply and --check against disposable Analytics PostgreSQL
- python -m py_compile scripts/benchmark_analytics_ingestion.py\n- python scripts/benchmark_analytics_ingestion.py --events 1000 --workers 4 against a disposable Analytics PostgreSQL DB\n- Full .github/workflows/python-tests.yml

PostgreSQL integration and performance results must be recorded only from actual CI execution. No result is PASS based only on test code.
