from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_investor_relationship_service_has_independent_api_and_worker():
    dockerfile = (ROOT / "Dockerfile.investor-relationships").read_text(encoding="utf-8")
    assert "USER 10001:10001" in dockerfile
    assert "COPY investor_relationship_service" in dockerfile
    assert "instrument_sectors.json" in dockerfile

    compose = (ROOT / "docker-compose.market.production.yml").read_text(encoding="utf-8")
    assert "investor-relationships-worker:" in compose
    assert "investor-relationships-api:" in compose
    assert "investor_relationship_data:" in compose
    assert "INVESTOR_RELATIONSHIP_SOURCE_DB_PATH" in compose
    assert "INVESTOR_RELATIONSHIP_DB_PATH" in compose
    api_marker = "  investor-relationships-api:\n    image:"
    assert api_marker in compose
    api_block = compose.split(api_marker, 1)[1].split("\n  market-edge:", 1)[0]
    assert "IDENTITY_DATABASE_URL" not in api_block
    assert "investor_relationship_data:/var/lib/tloomberg/relationships:ro" in api_block

    caddy = (ROOT / "Caddyfile.market").read_text(encoding="utf-8")
    assert "@investorRelationships path" in caddy
    assert "reverse_proxy investor-relationships-api:8000" in caddy

    ownership = (ROOT / "docs/architecture/DATA_OWNERSHIP.md").read_text(encoding="utf-8")
    assert "Investor Relationship Service boundary" in ownership
    assert "investor_relationship_data" in ownership


def test_investor_relationship_frontend_is_linked_from_dashboard():
    index = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    page = (ROOT / "docs/investor-relationships.html").read_text(encoding="utf-8")
    assert "investor-relationships.html" in index
    assert "/api/v1/investor-relationships/summary" in page
    assert "دفتر کامل معاملات بورس" in page
