# RESTberus

RESTberus is a Kubernetes-based infrastructure for the empirical assessment of automated REST API testing tools against microservice architectures. It deploys a system under test, runs a fuzzing or test-generation tool against it, and collects interaction, trace, coverage, and log telemetry across repetitions of the experiment.

## Repository layout

| Path | Contents |
|------|----------|
| [`restberus/`](restberus/README.md) | The orchestrator: a FastAPI server, a CLI client, tests, and Python packaging. |
| [`helm/`](helm/README.md) | Helm charts for the benchmark systems under test and their dependencies. |
| [`tools/`](tools/README.md) | The automated testing tools (deeprest, morest, restest, restler, resttestgen, schemathesis-v4) run as Kubernetes Jobs. |
| [`specs/`](specs/README.md) | OpenAPI 3.x specifications and parameter dictionaries for the benchmark services. |
| [`infrastructure/`](infrastructure/README.md) | Third-party binaries baked into the systems under test, currently the JaCoCo coverage jars. |
| [`scripts/`](scripts/) | Maintenance and analysis helpers (namespace cleanup, spec/config validation). |
| [`SETUP.md`](SETUP.md) | Full cluster prerequisite and configuration guides. |

Each directory's README documents its contract in detail.

## How it works

RESTberus follows a client-server architecture:

- `restberus-server`: a FastAPI orchestrator that drives Kubernetes namespaces, Helm releases, Istio telemetry, and tool execution jobs.
- `restberus-client`: submits experiment specifications, polls progress, and generates reports.

An experiment is the cross-product of tools × API services × repetitions. Each run executes one tool against one system under test in its own namespace, through three stages:

1. **Deployment**: create an Istio-injected namespace, deploy the Helm chart (target service, its databases/dependencies, and a mitmproxy capture sidecar), and wait on readiness gates before testing.
2. **Execution**: launch the tool as a Job (no Istio sidecar, so fuzzing payloads reach the target), feeding it the spec and a seed. The run proceeds until an interaction budget of captured HTTP requests is reached, while telemetry is polled in the background.
3. **Cleanup**: a final telemetry pull, then the namespace is torn down to free cluster resources.

## Requirements

Full prerequisites and configuration steps are in [`SETUP.md`](SETUP.md). In short, you need:

- A Kubernetes cluster, [Istio](https://istio.io/), and [Helm](https://helm.sh/).
- [uv](https://docs.astral.sh/uv/) for the Python tooling.
- The container images RESTberus deploys.

## Quick start

With the cluster ready, install the Python tooling and start the server. The plotting libraries used by `restberus-client report` ship in the default `graphs` dependency group:

```bash
cd restberus
uv sync --no-dev          # install server + CLI client
uv run restberus-server   # start the orchestrator (blocks the terminal)
```

In another terminal, check the server and launch an experiment. Here `test01` runs `resttestgen` against the `restcountries/restcountries` API for 5 repetitions with a budget of 10000 captured interactions per run:

```bash
uv run restberus-client health
uv run restberus-client start \
  --name "test01" \
  --tools "resttestgen" \
  --apis "restcountries/restcountries" \
  --interactions 10000 \
  --repetitions 5
```

## Citation

If you use RESTberus in your research, please cite the associated paper:

```bibtex
@misc{toniutti2026restberus,
  title         = {RESTberus: Trace-Aware Benchmarking of Automated REST API Testing Tools Across Microservice Dependencies},
  author        = {Toniutti, John and Baldo, Massimiliano and Miculan, Marino and Riccio, Vincenzo},
  year          = {2026},
  month         = nov,
  doi           = {10.48550/arXiv.2611.04769},
  url           = {https://arxiv.org/abs/2611.04769v1}
}
```

See [`CITATION.cff`](CITATION.cff) for machine-readable citation metadata.
