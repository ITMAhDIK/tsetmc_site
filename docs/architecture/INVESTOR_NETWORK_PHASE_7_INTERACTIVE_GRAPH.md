# Investor Network — Phase 7 Interactive Graph

**Status:** Implemented on \`fix/backend-stabilization\`; not merged or deployed.

## User experience

The static GitHub Pages document \`docs/investor-network.html\` loads the independent Phase 6 API and renders the selected graph with Cytoscape.js 3.30.4.

- Investor nodes are colored by capital tier (1 / 2 / 3; unknown is neutral).
- Node size uses \`capital_reference_value_rial\` with logarithmic scaling to keep outliers from swallowing the graph. This is the Phase 3 classifier's reference value, not a claim that the UI has a complete current market value for every investor. Missing values use the minimum size.
- Edge width is mapped to the Phase 4/legacy evidence score (0–100). The score is an evidence-strength index, not a probability.
- Multi-member connected components are rendered as Cytoscape compound parent nodes. They are graph partitions, not social communities.
- Clicking a node loads the Phase 6 investor detail and connections endpoints.
- Search works against the graph's loaded node set; an exact stable \`share_id:N\` or \`holder_id:N\` can also be requested directly from the API.
- Filters include capital tier, sector, company/instrument, observation date range, minimum evidence score, and a Tier-1-only large-investor mode.
- The graph edge limit is configurable (1,000–20,000). A truncated response is disclosed rather than silently presented as complete.

## Filter semantics and limitations

- Tier filtering keeps edges whose two endpoints both belong to the selected tier. The large-investor toggle is Tier 1 only.
- Sector/company filters inspect explicit Phase 4 edge evidence (\`sector_codes\`, \`company_key\`, \`instrument_codes\`). They do not infer missing sector or company evidence from names.
- Date filtering uses explicit shared observation dates when present, otherwise the edge's documented overlap interval.
- Sector/company filters are disabled for \`event_affinity\`, whose legacy schema does not provide equivalent company/sector evidence. The two graph types remain separate.
- Search by name is limited to the currently fetched graph node set; it is not a new identity-resolution mechanism and never merges investors by name.
- The API currently returns edge evidence with the graph. The UI limits the initial graph to 3,000 edges by default and exposes higher limits only when the user explicitly requests them. For much larger production networks, the next scaling step should be server-side indexed filtering/pagination and evidence-on-demand rather than raising the browser payload without measurement.

## Rendering strategy

Cytoscape.js was selected for the interactive canvas, drag/pan/zoom, compound cluster containers, and event model.

- Up to 450 visible nodes: built-in \`cose\` force-directed layout.
- Above 450 visible nodes: built-in \`concentric\` layout based on degree to avoid expensive force-layout iteration on large sets.
- The layout threshold is a conservative performance guard, not a claim of a completed benchmark on production-scale data. Browser performance must be measured against representative 1k/5k/20k graph fixtures before increasing defaults.
- The UI is responsive and includes a textual investor/neighbor detail panel so graph interpretation does not depend only on color or canvas labels.

## API configuration

When the page is served by the same origin as the API, it uses relative URLs. For local development on another static server, it falls back to \`http://127.0.0.1:8000\`.

For a separately hosted frontend, set the \`content\` value of:

\`\`\`html
<meta name="tloomberg-network-api-base" content="https://YOUR-API-HOST">
\`\`\`

The API host must allow the exact HTTPS frontend origin in its CORS configuration. Do not put credentials or secrets in this public HTML file.

## Local verification

From the repository root:

\`\`\`powershell
python -m pip install -r requirements-investor-network.txt
python -m uvicorn investor_network_service.api:app --host 127.0.0.1 --port 8000
\`\`\`

Serve the \`docs\` directory with a local static server and open \`investor-network.html\`. The API must have a completed active Phase 6 snapshot.

Run the graph core unit tests:

\`\`\`bash
node --test tests/frontend/investor-network.test.cjs
\`\`\`

The test suite checks tier color mapping, capital-size scaling, score/tier/sector/company/date filtering, selected-node retention, cluster/edge element construction, and the large-graph layout switch. A headless Cytoscape benchmark also runs force layout at 100 nodes and concentric layout at 1,000 and 5,000 nodes (with approximately twice as many edges), recording layout duration in CI. This validates the graph model/layout engine, not browser canvas paint or end-to-end network latency.

## Release gate

Phase 7 does not change Phase 6 storage, ownership, or source databases. No merge or deployment is part of this phase. Before release, run the browser against representative synthetic graphs at 100, 1,000, 5,000, and 20,000 nodes/edges, record load and interaction latency, and tune the edge cap/layout threshold from measured results.
