PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS service_metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS network_runs(
 run_id TEXT PRIMARY KEY,schema_version INTEGER NOT NULL,service_version TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('building','completed')),created_at TEXT NOT NULL,
 source_graph_type TEXT NOT NULL,source_graph_version TEXT NOT NULL,feature_run_id TEXT NOT NULL,
 classification_run_id TEXT,phase5_validation_id TEXT NOT NULL,source_fingerprint TEXT NOT NULL,
 node_count INTEGER NOT NULL,edge_count INTEGER NOT NULL,metadata_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS network_nodes(
 run_id TEXT NOT NULL,graph_type TEXT NOT NULL CHECK(graph_type IN ('co_investment_overlap','event_affinity')),
 investor_key TEXT NOT NULL,id_scheme TEXT NOT NULL,shareholder_id INTEGER NOT NULL,
 display_name TEXT,shareholder_type TEXT,capital_tier_code TEXT NOT NULL DEFAULT 'unknown',
 capital_tier_label_fa TEXT NOT NULL DEFAULT 'نامشخص',capital_reference_value_rial REAL,
 capital_percentile_rank REAL,capital_classification_reason TEXT,
 observed_company_count INTEGER NOT NULL DEFAULT 0,observed_date_count INTEGER NOT NULL DEFAULT 0,
 identity_confidence_mean REAL NOT NULL DEFAULT 0,community_id TEXT,
 PRIMARY KEY(run_id,graph_type,investor_key),FOREIGN KEY(run_id) REFERENCES network_runs(run_id));
CREATE INDEX IF NOT EXISTS idx_network_nodes_tier ON network_nodes(run_id,graph_type,capital_tier_code);
CREATE TABLE IF NOT EXISTS network_edges(
 run_id TEXT NOT NULL,graph_type TEXT NOT NULL CHECK(graph_type IN ('co_investment_overlap','event_affinity')),
 investor_a TEXT NOT NULL,investor_b TEXT NOT NULL,score REAL NOT NULL CHECK(score>=0 AND score<=100),
 score_semantics TEXT NOT NULL,confidence REAL NOT NULL,identity_confidence REAL NOT NULL,
 common_company_count INTEGER NOT NULL DEFAULT 0,shared_observation_dates INTEGER NOT NULL DEFAULT 0,
 overlap_start_date TEXT,overlap_end_date TEXT,evidence_json TEXT NOT NULL DEFAULT '[]',
 PRIMARY KEY(run_id,graph_type,investor_a,investor_b),CHECK(investor_a<investor_b),
 FOREIGN KEY(run_id,graph_type,investor_a) REFERENCES network_nodes(run_id,graph_type,investor_key),
 FOREIGN KEY(run_id,graph_type,investor_b) REFERENCES network_nodes(run_id,graph_type,investor_key));
CREATE INDEX IF NOT EXISTS idx_network_edges_score ON network_edges(run_id,graph_type,score DESC);
CREATE INDEX IF NOT EXISTS idx_network_edges_a ON network_edges(run_id,graph_type,investor_a,score DESC);
CREATE INDEX IF NOT EXISTS idx_network_edges_b ON network_edges(run_id,graph_type,investor_b,score DESC);
CREATE TABLE IF NOT EXISTS network_communities(
 run_id TEXT NOT NULL,graph_type TEXT NOT NULL,community_id TEXT NOT NULL,member_count INTEGER NOT NULL,
 edge_count INTEGER NOT NULL,members_json TEXT NOT NULL,PRIMARY KEY(run_id,graph_type,community_id),
 FOREIGN KEY(run_id) REFERENCES network_runs(run_id));
