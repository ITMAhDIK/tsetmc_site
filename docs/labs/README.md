# Investor Network — isolated workbook lab

This is a deliberately isolated QA view. It does not replace the production Investor Network tab, which continues to use the live Portfolio API.

## Default source

With the default configuration, the lab loads the same 47 selected workbooks from `ITMAhDIK/tsetmc-affinity-test-data`. This preserves the original reproducible test sample.

## Pointing the lab at a larger server dataset

Edit `investor-network-47-config.js` on the server and set:

- `manifestUrl`: URL returning JSON in the form `{"workbooks":["part-001.xlsx","part-002.xlsx"]}` (or a JSON array of file names).
- `workbookBaseUrl`: directory URL from which each listed workbook can be fetched. The page appends the URL-encoded file name.
- `sectorRegistryUrl`: optional URL for the official instrument-sector registry.
- `credentials`: normally `same-origin`; use `include` only when the server intentionally requires cross-origin cookies and its CORS policy permits credentials.

Each workbook must contain a `holdings_history` sheet with the same normalized columns used by the 47-file sample, including `id_scheme`, `shareholder_id`, `symbol`, `date_gregorian` (or `date`), `data_availability_status`, `identity_status`, `shares`, `price`, `market_value`, `ownership_percent_calculated` (or `ownership_percent_reported`), `shares_change`, `change_type`, and `previous_observation_date`.

The lab reads the Excel files in the browser; it does **not** query SQLite directly. If the server's source is SQLite rather than exported workbooks, an authenticated server export/manifest endpoint must be provided before it can consume that source. For a cross-origin file host, enable narrowly scoped CORS for the dashboard origin.

## Data semantics

Cross-instrument matching continues to use `share_id` only. Co-holding does not prove a purchase, coordination, or causation. Missing disclosure is not interpreted as a sale. The temporal-leader rule is based on non-overlapping observed increase intervals, not exact transaction timestamps.
