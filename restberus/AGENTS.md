# restberus

- This tool will be used to deploy and manage the integration test platform.
- It is responsible for:
    - Deploying the testing services in a namespace
    - Run the specified tools against the deployed services
    - Collecting the metrics from the network traffic, services logs, and tools
    - Cleaning up the namespace
    - Processing the metrics to generate a report

## Project structure

- It is based on client-server architecture.
- **Client**: Located in `restberus/client/`. Entry point is `restberus.client.app:main`.
- **Server**: Located in `restberus/server/`. Entry point is `restberus.server.app:main`.
    - **API**: Endpoints defined in `restberus/server/api/`.
    - **Orchestration**: Logic is split into feature packages under `restberus/server/`:
      `deployment/` (Helm + K8s), `experiment/`, `run/`, `tools/`, `telemetry/`, `persistence/`.
- **Configuration**: Managed in `restberus/server/config.py`.

## Good practices

- Follow the existing code style.
- Use type hints wherever possible, while also keeping the code clean and not taking shortcuts.
- Docstrings should be useful and not state the obvious. Also, they should follow the Google docstring format.

## Running tests

```bash
cd restberus
uv run pytest                       # full suite
uv run pytest -m unit               # only pure unit tests
uv run pytest -m integration        # only multi-collaborator tests
uv run pytest -m "not db"           # skip tests that hit SQLite
```

Test markers are registered in `pyproject.toml` (`unit`, `integration`, `db`, `slow`).

### Coverage

```bash
cd restberus
uv run pytest --cov=restberus --cov-branch --cov-report=term-missing
```

## Smoke Testing

To verify the full orchestration flow (deployment, tool execution, and result collection):

1. **Start the server**:
   ```bash
   cd restberus
   uv run restberus-server
   ```
2. **Run a smoke test experiment** (in a separate terminal):
   ```bash
   cd restberus
   uv run restberus-client start \
     --name "smoke-test" \
     --tools "resttestgen" \
     --apis "restcountries/restcountries" \
     --interactions 1000
   ```
   The per-run wall-clock cap is server-side (`RB_TOOL_TIMEOUT_SECONDS`), not a CLI flag.
3. **Verify results**:
   - Check the CLI output for completion status.
   - Use `uv run restberus-client status <exp-id>` to see metrics.

## Bad practises

- Using `from __future__ import annotations`
- Using `# type: ignore`
- Using cast or Any to bypass type checking
