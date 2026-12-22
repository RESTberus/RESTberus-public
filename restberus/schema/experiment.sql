CREATE TABLE IF NOT EXISTS experiments (
    id VARCHAR(64) PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'cancelled')),
    tools TEXT NOT NULL,       -- JSON array of tool names
    api_servers TEXT NOT NULL, -- JSON array of api server ids
    started_at INTEGER NOT NULL,
    ended_at INTEGER,
    config TEXT NOT NULL,      -- JSON of experiment config snapshot
    errors TEXT
);

CREATE INDEX IF NOT EXISTS idx_experiments_started_at ON experiments(started_at);
CREATE INDEX IF NOT EXISTS idx_experiments_name ON experiments(name);

CREATE TABLE IF NOT EXISTS experiment_runs (
    id VARCHAR(64) PRIMARY KEY,
    experiment_id VARCHAR(64) NOT NULL,
    tool_name TEXT NOT NULL,
    system_name TEXT NOT NULL,
    chart_name TEXT NOT NULL,
    namespace TEXT NOT NULL,
    repetition INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'deploying', 'running_tool', 'completed', 'failed')),
    interaction_budget INTEGER,
    service_deployment_config TEXT,         -- JSON of DeploymentConfig
    started_at INTEGER,
    ended_at INTEGER,
    errors TEXT,
    tool_execution_seed INTEGER,

    FOREIGN KEY (experiment_id) REFERENCES experiments(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_runs_experiment_id ON experiment_runs(experiment_id);
CREATE INDEX IF NOT EXISTS idx_runs_system_name ON experiment_runs(system_name);
CREATE INDEX IF NOT EXISTS idx_runs_namespace ON experiment_runs(namespace);
CREATE INDEX IF NOT EXISTS idx_runs_started_at ON experiment_runs(started_at);
CREATE INDEX IF NOT EXISTS idx_runs_status ON experiment_runs(status);
