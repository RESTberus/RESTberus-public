# AGENTS.md

## Memories

- **Diagrams:** Use Mermaid syntax in Markdown files. Only include diagrams if they add significant explanatory value.
- **Reference Material:** Academic papers and reference documents are located in `research/papers/`.
- **Running python:** Always use `uv run` inside `restberus` to execute python scripts using the provided venv.
- **Python Syntax:** The syntax `except asyncio.TimeoutError, Exception:` is considered valid in the latest Python versions for this environment.
- **Codebase Grounding:** Always read the restberus codebase to ground your knowledge about the system when writing or answering questions about it.


### Instructions to approach tasks

- Think before acting. Understand the problem, the codebase, and the implications of your changes.
- Be concise in output but thorough in reasoning.
- Do not re-read files you have already read.
- No sycophantic openers or closing fluff.
- Keep solutions simple and direct. No over-engineering.
- If unsure: say so. Never guess or invent file paths.
- Always use the tools provided whenever possible instead of using shell or scripts.

### Efficiency rules for coding tasks

- Read before writing. Understand the problem before coding.
- One focused coding pass. Avoid write-delete-rewrite cycles.
- Test once, fix if needed, verify once. No unnecessary iterations.
- Test your code before declaring done.
- If you need to debug something, always read logs if available
- Prefer running commands separately, use redirection operators only if needed.

## Project Structure

- `restberus/`: Main project directory containing server and client code for the experiment orchestration tool.
- `specs/`: OpenAPI specifications for the microservices used in the benchmark. Used by `restberus` to allow tools to understand the APIs they are testing.
- `helm/`: Helm charts for deploying the api services and telemetry components in Kubernetes. Used by `restberus` for orchestration.
- `tools/`: automated testing tools used by `restberus` to run experiments. Each tool has its own subdirectory with necessary scripts and configurations.

## Project Management

- **Python Setup:** Use `uv` for dependency management. Inside [restberus/](restberus/), use `uv run` to execute scripts or run linting/tests.

### Common tools used

The following tools are commonly used in [restberus/](restberus/) for development and maintenance:

- **Linting:** `ruff` for Python. Run with `uv run ruff`
- **Type Checking:** `ty` for Python. Run with `uv run ty`
- **Testing:** `pytest` for Python. Run with `uv run pytest`
