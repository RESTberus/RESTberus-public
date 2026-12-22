# restberus

Orchestrator for the integration test platform. `restberus` manages the full lifecycle of integration testing experiments on Kubernetes: deploying API services, running testing tools, collecting Istio telemetry, and persisting results.

## Architecture

`restberus` follows a client-server model:

- **Server** (`restberus-server`): FastAPI orchestrator that drives Kubernetes namespaces, Helm releases, Istio telemetry, and tool execution jobs.
- **CLI Client** (`restberus-client`): Typed command-line interface that talks to the server's REST API.

## Running the Server

```bash
cd restberus
uv run restberus-server
```

The server starts on `http://localhost:8000` by default. Visit `http://localhost:8000/docs` for the interactive OpenAPI UI.

## CLI Client

Run CLI commands from the `restberus/` directory.

### Global Options

```
restberus-client [--url <server-url>] <command> [options]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--url` | `http://localhost:8000` | Restberus server URL |

### `health`

Check server liveness.

```bash
uv run restberus-client health
```

### `start`

Submit a new experiment. By default, waits for completion and streams progress.

```bash
uv run restberus-client start \
  --name "test01" \
  --tools "resttestgen" \
  --apis "restcountries/restcountries" \
  --interactions 10000 \
  --repetitions 5
```

**Options:**

| Option | Required | Default | Description |
|--------|----------|---------|-------------|
| `--name` | ✓ | - | Human-readable experiment name |
| `--tools` | ✓ | - | Comma-separated list of tool names (e.g. `restler`) |
| `--apis` | ✓ | - | Comma-separated API server selectors as `system/chart` (e.g. `restcountries/restcountries`), or `system/*` to expand all charts in a system |
| `--interactions` | | `10000` | Target interactions to capture per run (run stops once reached) |
| `--repetitions` | | `1` | Number of runs per tool × API server combination |
| `--concurrency` | | `2` | Maximum number of runs executed in parallel |
| `--async` | | `false` | Submit and return immediately without waiting |
| `--not-set-tool-seed` | | `false` | Do not pass a per-run `RANDOM_SEED` to the tools (seeds are set by default) |

The per-run wall-clock cap is server-side (`RB_TOOL_TIMEOUT_SECONDS`); there is no client timeout flag.

### `status`

Get the detailed status of an experiment, including all run results.

```bash
# JSON output (default)
uv run restberus-client status exp-20260426-123456-abc123

# Human-readable table
uv run restberus-client status exp-20260426-123456-abc123 --format table
```

### `list`

List all experiments (active and completed).

```bash
# JSON output (default)
uv run restberus-client list

# Human-readable table
uv run restberus-client list --format table
```

### `cancel`

Cancel a running experiment.

```bash
uv run restberus-client cancel exp-20260426-123456-abc123
```

### `delete`

Delete an experiment and all of its persisted data. Takes an experiment ID (name is not supported).

```bash
uv run restberus-client delete exp-20260426-123456-abc123
```

### `cleanup`

Delete the runs of an experiment that did not reach their interaction budget. Use `--dry-run` to list them without deleting.

```bash
uv run restberus-client cleanup exp-20260426-123456-abc123 --dry-run
```

### `retry`

Re-run the runs of an experiment that did not reach their interaction budget. Like `start`, it waits for completion unless `--async` is passed.

```bash
uv run restberus-client retry exp-20260426-123456-abc123
```

### `merge`

Merge one or more source experiments into a target experiment.

```bash
uv run restberus-client merge <target-id> <source-id> [<source-id> ...]
```

### `report`

Export a report directory (RESTgym-style CSVs and graphs) for an experiment.

```bash
uv run restberus-client report exp-20260426-123456-abc123 --out ./results
```

| Option | Required | Default | Description |
|--------|----------|---------|-------------|
| `--out` | ✓ | - | Output directory; a subfolder is created inside it |
| `--normalize` | | `false` | Normalize AUC values to `[0, 1]` per API |
| `--svg` | | `false` | Export graphs as SVG instead of PNG |
| `--force` | | `false` | Discard any existing report and regenerate it |

Report files follow the `yyyy-mm-dd_restberus_<run-NAME>[-type].csv` format. If the experiment has multiple repetitions, an additional `-aggregate` file with mean and variance metrics is created.

Unique 5XX faults are deduplicated with the server-side algorithm set by `RB_FAULT_DEDUP_ALGORITHM`:

| Value | Description |
|-------|-------------|
| `hybrid` (default) | `trace_payload` for faults with trace spans, `operation_only` for faults without them |
| `trace_operation` | Trace path and origin service, refined by entry-operation equality instead of response-body similarity, for faults with trace spans; `operation_only` for faults without them |
| `trace_payload` | Trace path and origin service, refined by response-body similarity. Untraced faults are matched by body similarity among themselves and never share a bucket with traced faults |
| `payload_only` | Response-body similarity only, as in RESTgym |
| `operation_only` | One unique fault per failing entry operation |

Reports are cached, so use `--force` after changing the algorithm.
