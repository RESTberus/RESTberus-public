# How to setup and run the project

## 1. Install dependencies

### Deployment dependencies

- Setup [kind](https://kind.sigs.k8s.io/docs/user/quick-start/) or any Kubernetes cluster of your choice
- Setup [istio](https://istio.io/latest/docs/setup/getting-started/), the minimal profile is recommended for this project
- Setup [helm](https://helm.sh/docs/intro/install/)

### Python dependencies

- Install [uv](https://docs.astral.sh/uv/getting-started/installation/)

## 2. Setup the project

From the `restberus` directory, run the following command:

```bash
uv sync --no-dev # Install dependencies (server + CLI client)
uv run restberus-server # Start the server, blocks the terminal
```

In another terminal, run the following command to test the server

```bash
uv run restberus-client health
```

> The plotting libraries (pandas/seaborn/matplotlib) used by `restberus-client report`
> to render comparison graphs ship in the default `graphs` dependency group, so the
> `uv sync --no-dev` above already installs them. To exclude them, run
> `uv sync --no-dev --no-group graphs`; report CSVs are still written, only the graph
> images are skipped.

## 3. Run an experiment

This will run an experiment named `test01` using the `resttestgen` tool against the `restcountries/restcountries` API, with an interactions budget of 10000 captured requests per run and 5 repetitions.

```bash
uv run restberus-client start \
  --name "test01" \
  --tools "resttestgen" \
  --apis "restcountries/restcountries" \
  --interactions 10000 \
  --repetitions 5
```

## 4. Distributed Tracing 

To enable distributed trace collection with Jaeger:

### Deploy Jaeger

Apply the official Istio Jaeger addon:

```bash
kubectl apply -f https://raw.githubusercontent.com/istio/istio/release-1.24/samples/addons/jaeger.yaml
```

### Configure Istio Tracing

Create a `Telemetry` resource to enable 100% sampling and use the OpenTelemetry provider:

```bash
kubectl apply -f - <<EOF
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: mesh-default
  namespace: istio-system
spec:
  tracing:
  - providers:
    - name: otel-tracing
    randomSamplingPercentage: 100
EOF
```

You must also configure the `otel-tracing` extension provider so that Istio knows where to send the traces (using OTLP/gRPC). Patch the `istio` ConfigMap in the `istio-system` namespace:

```bash
kubectl get cm istio -n istio-system -o yaml > istio-cm.yaml
# Edit the yaml to add under `mesh:`
# extensionProviders:
# - name: otel-tracing
#   opentelemetry:
#     service: jaeger-collector.istio-system.svc.cluster.local
#     port: 4317
kubectl apply -f istio-cm.yaml
```

## 5. Useful tips

### Jaeger reliability improvements

If during an experiment you see `Failed to query Jaeger ... 503 ServiceUnavailable (EOF)` errors in restberus, or OOMKilled events in the `jaeger` pod, the all-in-one Jaeger deployment is likely under-provisioned for the trace volume.
Patch the deployment to raise memory, persist Badger across restarts, and auto-evict old spans:

```bash
kubectl patch deployment jaeger -n istio-system --type strategic --patch-file - <<'EOF'
spec:
  template:
    spec:
      containers:
        - name: jaeger
          resources:
            limits:
              memory: 4Gi
            requests:
              cpu: 10m
              memory: 1Gi
          env:
            - name: BADGER_EPHEMERAL
              value: "false"
            - name: BADGER_SPAN_STORE_TTL # auto-evict spans older than this
              value: "2h"
          volumeMounts:
            - name: badger-data
              mountPath: /badger
      volumes:
        - name: badger-data
          emptyDir:
            sizeLimit: 10Gi
EOF
kubectl -n istio-system rollout status deploy/jaeger
```

### Istio sidecar SDS `too many open files` errors

In high concurrency scenarios (e.g. many simultaneous tool runs, each with a large interactions budget), you may encounter Envoy SDS errors like `too many open files` in the `istio-proxy` sidecar logs, and pods stuck in `Init` as the sidecar repeatedly crash-loops. These errors are not visible in RESTberus logs, but you may see timeout errors in the deployment logs.
To fix this, raise the host inotify limits:

1. Create a file `/etc/sysctl.d/99-inotify-istio.conf` with the following content:

```bash
fs.inotify.max_user_instances = 4096
fs.inotify.max_user_watches = 1048576
```

2. Apply the new limits:

```bash
sudo sysctl -p /etc/sysctl.d/99-inotify-istio.conf
```

3. Check that the new limits are in effect:

```bash
sysctl fs.inotify.max_user_instances
sysctl fs.inotify.max_user_watches
# if you don't see the new values, you may need to reboot the machine.
```

### Useful commands

- `docker exec -it kind-control-plane crictl rmi --prune` to clean up images in the kind cluster

### Increase restberus-server priority

To ensure the server remains responsive under heavy load, you can increase its priority if running outside of a container:

```bash
sudo renice -n -10 -p $(pgrep restberus-server)
```
