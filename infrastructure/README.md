# infrastructure/

## jacoco/

Pinned [JaCoCo](https://www.jacoco.org/jacoco/) 0.8.7 artifacts used for Java code-coverage collection:

- **`org.jacoco.agent-0.8.7-runtime.jar`** — the JaCoCo Java agent. Each Java SUT launches with
  `-javaagent:/infrastructure/jacoco/org.jacoco.agent-0.8.7-runtime.jar=...,output=tcpserver,port=12345,address=*`

- **`org.jacoco.cli-0.8.7-nodeps.jar`** — the JaCoCo command-line tool.
  RESTberus's `JacocoProvider`
  (`restberus/server/telemetry/code_coverage/jacoco.py`) `kubectl exec`s into the
  SUT pod and runs this CLI to `dump` the agent's data and `report` it as CSV,
  which is then parsed into coverage samples.

Both jars must be present at `/infrastructure/jacoco/` and the compiled classes
under `/api/classes/` in the SUT image, otherwise coverage collection yields
nothing. See `helm/README.md` for image build requirements.
