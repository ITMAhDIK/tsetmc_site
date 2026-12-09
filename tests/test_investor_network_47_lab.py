from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_investor_network_workbook_lab_is_separate_from_live_dashboard():
    page = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    lab = (ROOT / "docs" / "labs" / "investor-network-47.html").read_text(encoding="utf-8")
    module = (ROOT / "docs" / "labs" / "investor-network-47.js").read_text(encoding="utf-8")
    config = (ROOT / "docs" / "labs" / "investor-network-47-config.js").read_text(encoding="utf-8")

    assert "investor-network-47-lab" in page
    assert "./labs/investor-network-47.html" in page
    assert "investor-network.js" not in page
    assert "vis-network" not in page
    assert "tsetmc-affinity-test-data" not in page
    assert "TloombergInvestorNetwork47Page" in module
    assert "manifestUrl" in config
    assert "workbookBaseUrl" in module
    assert "resolveWorkbookNames" in module
    assert "holdings_history" in module
    assert "SELECTED_47" in module
    assert "ReactDOM.createRoot" in lab
