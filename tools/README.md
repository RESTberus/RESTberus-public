# Tools Directory Guide

This directory contains REST API testing tools that are orchestrated by restberus to execute test-generation and fuzzing campaigns against deployed microservices.

## 1. How restberus discovers and runs tools

Tools are discovered dynamically from:

- `tools/<tool_name>/`

Each tool directory must contain:

- `config.json`: Tool metadata (image, wrapper)
- `wrapper.sh`: Shell script that orchestrates the tool execution

At runtime, restberus:

1. Loads the tool configuration from `config.json`.
2. Creates a Kubernetes Job in the target namespace.
3. Mounts the wrapper script and inputs (OpenAPI spec, dictionary) as ConfigMaps.
4. Executes the wrapper script inside the tool container.
5. Collects logs from the Job.

## 2. Tool directory structure

Create this structure for a new tool:

```text
tools/
  <tool_name>/
    config.json
    wrapper.sh
```

## 3. Required files

### 3.1 config.json

JSON file that specifies the tool container image and wrapper entry point.

Minimum structure:

```json
{
  "image": "ghcr.io/your-org/your-tool:latest",
  "wrapper": "wrapper.sh"
}
```

Fields:

- `image` (required): Full container image URI for the tool. Must be available in the Kubernetes cluster or is publicly accessible.
- `wrapper` (optional): Path to the wrapper script relative to the tool directory. Defaults to `wrapper.sh`.
- `env` (optional): Object of static environment variables for the tool container. Values must be strings.

### 3.2 wrapper.sh

Executable shell script that orchestrates the tool execution. The script is invoked as the command for the Kubernetes Job.

#### Environment contract

The wrapper script receives these environment variables:

- `TARGET_URL`: In-cluster URL of the target API service (e.g., `http://my-service:8080`)
- `INTERACTION_BUDGET`: Number of captured interactions after which restberus stops the run (e.g., `10000`)
- `TIME_BUDGET_SECONDS`: Wall-clock cap for the tool in seconds, from the server's `RB_TOOL_TIMEOUT_SECONDS` (default `14400`)
- `TIME_BUDGET`: The same cap in minutes
- `RANDOM_SEED`: Seed for the run (omitted when the experiment is started with `--not-set-tool-seed`)

Static variables from the tool's `config.json` `env` are also set; the values above take precedence over them.

#### Input files (mounted via ConfigMaps)

The wrapper script has access to these files:

- `/app/spec.json`: OpenAPI specification in JSON format. Always present.
- `/app/dictionary.json`: Optional parameter dictionary (only if provided in run request).
- `/app/run.sh`: The wrapper script itself

#### Output expectations

The wrapper script should:

1. Read `/app/spec.json` to understand the API.
2. Optionally read `/app/dictionary.json` for test parameter values.
3. Use the environment variables above for configuration, `TARGET_URL` in particular.
4. Run the tool against the target API continuously; restberus stops the Job once `INTERACTION_BUDGET` interactions are captured, or when `TIME_BUDGET_SECONDS` expires.
5. Write logs and results to stdout/stderr.

Logs are captured by Kubernetes and saved by restberus as gzip files under `data/logs/` (up to 5 GiB per container).

## 4. Common pitfalls

- **Missing config.json**: Tool will not be discovered.
- **Invalid JSON in config.json**: Tool load fails with parse error.
- **Missing wrapper.sh**: Tool fails at runtime.
- **Wrapper not executable**: Job fails to start.
- **Wrapper doesn't read `/app/spec.json`**: Tool may not function correctly.
- **Wrapper outputs nothing**: Logs will be empty, making debugging difficult.
- **Wrapper ignores `TARGET_URL`**: Tool may attempt to use default/hardcoded URL and fail.

## 5. Existing tools

Good references in this repository:

- `tools/deeprest/`: DeepREST, deep reinforcement learning test generator
- `tools/morest/`: MoREST, property-graph-guided test generator
- `tools/restest/`: RESTest, constraint-based test generator
- `tools/restler/`: RESTler, grammar-based fuzzer
- `tools/resttestgen/`: RestTestGen, operation-dependency-graph test generator
- `tools/schemathesis-v4/`: Schemathesis v4, property-based tester
