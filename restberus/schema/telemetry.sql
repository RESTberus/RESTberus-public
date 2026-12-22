CREATE TABLE IF NOT EXISTS traffic_entries (
    id INTEGER PRIMARY KEY,  -- sqlite ROWID alias, auto-incrementing
    run_id VARCHAR(64) NOT NULL,
    service_name TEXT NOT NULL,
    timestamp REAL NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    status INTEGER NOT NULL,
    request_id TEXT NOT NULL UNIQUE,
    res_body BLOB NOT NULL,
    FOREIGN KEY (run_id) REFERENCES experiment_runs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_traffic_run_time ON traffic_entries(run_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_traffic_run_request_id ON traffic_entries(run_id, request_id);


CREATE TABLE IF NOT EXISTS coverage_samples (
    id INTEGER PRIMARY KEY,  -- sqlite ROWID alias, auto-incrementing
    run_id VARCHAR(64) NOT NULL,
    service_name TEXT NOT NULL,
    timestamp REAL NOT NULL,
    covered_branches INTEGER,
    missed_branches INTEGER,
    covered_lines INTEGER,
    missed_lines INTEGER,
    covered_methods INTEGER,
    missed_methods INTEGER,
    FOREIGN KEY (run_id) REFERENCES experiment_runs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_coverage_run_time ON coverage_samples(run_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_coverage_run_service ON coverage_samples(run_id, service_name);


CREATE TABLE IF NOT EXISTS trace_spans (
    id INTEGER PRIMARY KEY, -- sqlite ROWID alias, auto-incrementing
    run_id VARCHAR(64) NOT NULL,
    request_id TEXT,
    trace_id TEXT NOT NULL,
    span_id TEXT,
    parent_span_id TEXT,
    service_name TEXT NOT NULL,
    kind TEXT CHECK (kind IN ('client', 'server', 'producer', 'consumer', 'internal')),
    status_code INTEGER,
    method TEXT,
    path TEXT,
    start_time_us INTEGER NOT NULL,
    duration_us INTEGER NOT NULL,
    peer_ip TEXT,
    FOREIGN KEY (run_id) REFERENCES experiment_runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, trace_id, span_id)
);
CREATE INDEX IF NOT EXISTS idx_trace_spans_service ON trace_spans(run_id, service_name);
CREATE INDEX IF NOT EXISTS idx_trace_spans_request_id ON trace_spans(run_id, request_id);
