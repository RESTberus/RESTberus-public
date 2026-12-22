-- Generated experiment reports.
--
-- Reports are produced in the background and persisted as per-run summary rows so
-- the normalize flag can be applied cheaply at read time (raw_area / cross-run-max).
-- The parent row only tracks generation status; per-run metrics live in
-- report_run_summaries. total_runs/total_valid_runs are derived at read time.

CREATE TABLE IF NOT EXISTS experiment_reports (
    experiment_id VARCHAR(64) PRIMARY KEY,
    status TEXT NOT NULL,                    -- pending / generating / completed / failed
    error TEXT,
    computed_at INTEGER,

    FOREIGN KEY (experiment_id) REFERENCES experiments(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS report_run_summaries (
    run_id VARCHAR(64) PRIMARY KEY,
    experiment_id VARCHAR(64) NOT NULL,

    -- run identity
    tool_name TEXT NOT NULL,
    system_name TEXT NOT NULL,
    chart_name TEXT NOT NULL,
    repetition INTEGER NOT NULL,
    status TEXT NOT NULL,

    -- interactions
    interactions_count INTEGER NOT NULL,
    requests_2xx INTEGER NOT NULL,
    requests_4xx INTEGER NOT NULL,
    requests_5xx INTEGER NOT NULL,
    requests_400 INTEGER NOT NULL,
    requests_401 INTEGER NOT NULL,
    requests_403 INTEGER NOT NULL,
    requests_404 INTEGER NOT NULL,
    requests_500 INTEGER NOT NULL,
    requests_503 INTEGER NOT NULL,
    requests_504 INTEGER NOT NULL,

    -- operation coverage
    operation_coverage_count INTEGER NOT NULL,
    operation_coverage_percentage REAL NOT NULL,
    total_operations INTEGER NOT NULL,

    -- faults
    unique_faults_5xx INTEGER NOT NULL,
    downstream_unique_faults_5xx INTEGER NOT NULL,
    target_unique_faults_5xx INTEGER NOT NULL,
    hidden_unique_faults_5xx INTEGER NOT NULL DEFAULT 0,


    -- code coverage
    branch_coverage REAL,
    line_coverage REAL,
    method_coverage REAL,

    total_requests INTEGER NOT NULL,

    -- raw AUC (normalize-free)
    area_2xx REAL NOT NULL,
    area_4xx REAL NOT NULL,
    area_5xx REAL NOT NULL,
    area_400 REAL NOT NULL,
    area_401 REAL NOT NULL,
    area_403 REAL NOT NULL,
    area_404 REAL NOT NULL,
    area_500 REAL NOT NULL,
    area_503 REAL NOT NULL,
    area_504 REAL NOT NULL,
    area_unique_5xx REAL NOT NULL,
    area_downstream_unique_5xx REAL NOT NULL,
    area_target_unique_5xx REAL NOT NULL,
    area_covered_operations REAL NOT NULL,
    area_branch_coverage REAL NOT NULL,
    area_line_coverage REAL NOT NULL,
    area_method_coverage REAL NOT NULL,

    FOREIGN KEY (experiment_id) REFERENCES experiments(id) ON DELETE CASCADE,
    FOREIGN KEY (run_id) REFERENCES experiment_runs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_report_runs_experiment_id ON report_run_summaries(experiment_id);
