{{/*
Generic microservice Deployment + Service template
Usage: Include this template with service configuration
Example: {{- include "restberus.microservice" (dict "root" . "service" $serviceConfig) }}

$serviceConfig should contain:
  - name: service name (e.g., "ts-auth-service")
  - port: exposed port (e.g., 12340)
  - mongoDb: boolean, whether service needs MongoDB
*/}}
{{- define "restberus.microservice" -}}
{{- $g := .root.Values.global }}
{{- $authOn := and $g $g.auth $g.auth.enabled (eq (toString $g.auth.targetService) (toString .service.name)) }}
{{- $captureOn := and $g $g.istio (eq (toString $g.istio.targetService) (toString .service.name)) }}
{{- $istio := default (dict) (and $g $g.istio) }}
{{- $captureProxyPort := ($istio.captureProxyPort | default 9092 | int) }}
{{- $captureDrainPort := ($istio.captureDrainPort | default 9093 | int) }}
{{- $appPort := .service.port }}
{{- if .service.ports }}{{- $appPort = (index .service.ports 0).port }}{{- end }}
---
apiVersion: v1
kind: Service
metadata:
  name: {{ .service.name }}
  labels:
    {{- include "restberus.serviceLabels" (dict "root" .root "service" .service.name) | nindent 4 }}
spec:
  type: ClusterIP
  ports:
    {{- if .service.ports }}
    {{- range .service.ports }}
    - port: {{ .port }}
      targetPort: {{ .port }}
      protocol: TCP
      name: {{ .name }}
    {{- end }}
    {{- else }}
    - port: {{ .service.port }}
      targetPort: {{ .service.port }}
      protocol: TCP
      name: http
    {{- end }}
    {{- if or $authOn $captureOn }}
    - port: {{ $captureProxyPort }}
      targetPort: {{ $captureProxyPort }}
      protocol: TCP
      name: http-capture
    {{- end }}
  selector:
    {{- include "restberus.serviceSelectorLabels" (dict "root" .root "service" .service.name) | nindent 4 }}
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .service.name }}
  labels:
    {{- include "restberus.serviceLabels" (dict "root" .root "service" .service.name) | nindent 4 }}
spec:
  replicas: {{ .service.replicas | default 1 }}
  selector:
    matchLabels:
      {{- include "restberus.serviceSelectorLabels" (dict "root" .root "service" .service.name) | nindent 6 }}
  template:
    metadata:
      labels:
        {{- include "restberus.serviceSelectorLabels" (dict "root" .root "service" .service.name) | nindent 8 }}
        {{- /* A service labeled for a provider its image cannot serve fails the run at preflight;
               one left unlabeled reports zero coverage on a run that still says it passed. Use
               hasKey, not `default`: `default` treats false as absent, so `coverageProvider: no`
               (YAML boolean) would silently inherit the global instead of opting out. */}}
        {{- $coverage := (and $g $g.coverageProvider) }}
        {{- if hasKey .service "coverageProvider" }}{{- $coverage = .service.coverageProvider }}{{- end }}
        {{- if kindIs "bool" $coverage }}
          {{- fail (printf "service %s: coverageProvider must be a provider name or \"none\", not a boolean (got %v) -- beware YAML parsing bare no/off/false as booleans" .service.name $coverage) }}
        {{- end }}
        {{- if and $coverage (ne (toString $coverage) "none") }}
        restberus/coverage-provider: {{ $coverage }}
        {{- end }}
      {{- if $captureOn }}
      annotations:
        # Keep two ports off the Istio inbound path:
        #  - the drain port: restberus scrapes it directly via the kube-apiserver pod proxy.
        #  - the capture proxy port: tool traffic lands on the mitmproxy capture sidecar
        #    directly instead of going through envoy. This stops envoy from rejecting the
        #    tool's malformed/fuzzed requests.
        traffic.sidecar.istio.io/excludeInboundPorts: "{{ $captureProxyPort }},{{ $captureDrainPort }}"
      {{- end }}
    spec:
      enableServiceLinks: false
      {{- if .service.waitForConfigServer }}
      initContainers:
        - name: wait-for-config-server
          image: busybox:1.36
          imagePullPolicy: {{ include "restberus.imagePullPolicy" .root }}
          command:
            - /bin/sh
            - -c
            - |
              for i in $(seq 1 150); do
                wget -q -O /dev/null http://config-server:8888/{{ .service.name }}/docker && exit 0
                sleep 2
              done
              exit 1
      {{- end }}
      containers:
        - name: {{ .service.name }}
          image: {{ include "restberus.image" (dict "root" .root "service" .service) }}
          imagePullPolicy: {{ include "restberus.imagePullPolicy" .root }}
          {{- if .service.command }}
          command:
            {{- range .service.command }}
            - {{ . | quote }}
            {{- end }}
          {{- end }}
          ports:
            {{- if .service.ports }}
            {{- range .service.ports }}
            - containerPort: {{ .port }}
              name: {{ .name }}
              protocol: TCP
            {{- end }}
            {{- else }}
            - containerPort: {{ .service.port }}
              name: http
              protocol: TCP
            {{- end }}
          {{- if or (not (hasKey .service "jvmConfig")) .service.jvmConfig }}
          envFrom:
            - configMapRef:
                name: {{ include "restberus.fullname" .root }}-jvm-config
          {{- end }}
          env:
            {{- if .service.mongoDb }}
            {{- $mongoHost := include "restberus.databaseName" .service.name }}
            {{- $mongoDb := "ts" }}
            {{- if .root.Values.global.sharedMongo }}
            {{- $mongoHost = "shared-mongo" }}
            {{- $mongoDb = (.service.name | replace "-" "_") }}
            {{- end }}
            - name: SPRING_DATA_MONGODB_HOST
              value: {{ $mongoHost }}
            - name: SPRING_DATA_MONGODB_PORT
              value: "27017"
            - name: SPRING_DATA_MONGODB_DATABASE
              value: {{ $mongoDb }}
            {{- end }}
            {{- range .service.env }}
            - name: {{ .name }}
              value: {{ .value | quote }}
            {{- end }}
          resources:
            {{- include "restberus.serviceResources" . | nindent 12 }}
          {{- if .service.volumeMounts }}
          volumeMounts:
            {{- toYaml .service.volumeMounts | nindent 12 }}
          {{- end }}
          {{- $healthPort := .service.port }}
          {{- if .service.ports }}
          {{- $healthPort = (index .service.ports 0).port }}
          {{- end }}
          {{- include "restberus.healthProbes" (dict "port" $healthPort "startupFailureThreshold" (.service.startupFailureThreshold | default 30)) | nindent 10 }}
        {{- if or $authOn $captureOn }}
        - name: traffic-proxy
          image: {{ if $authOn }}{{ $g.auth.image | default "ghcr.io/restberus/mitmproxy:latest" }}{{ else }}{{ $istio.captureImage | default "ghcr.io/restberus/mitmproxy:latest" }}{{ end }}
          imagePullPolicy: {{ include "restberus.imagePullPolicy" .root }}
          command:
            - mitmdump
          args:
            - -p
            - "{{ $captureProxyPort }}"
            - --mode
            {{- if $authOn }}
            - reverse:http://localhost:{{ $g.auth.apiPort }}/
            {{- else }}
            - reverse:http://localhost:{{ $appPort }}/
            {{- end }}
            {{- if $authOn }}
            - -s
            - /scripts/auth.py
            {{- end }}
            {{- if $captureOn }}
            - -s
            - /capture/capture.py
            {{- end }}
          ports:
            - containerPort: {{ $captureProxyPort }}
              name: http-capture
              protocol: TCP
            {{- if $captureOn }}
            - containerPort: {{ $captureDrainPort }}
              name: http-drain
              protocol: TCP
            {{- end }}
          {{- if $captureOn }}
          env:
            - name: CAPTURE_DRAIN_PORT
              value: "{{ $captureDrainPort }}"
            - name: CAPTURE_INJECT_TRACE
              value: "{{ $istio.captureInjectTrace | default "false" }}"
            - name: CAPTURE_MAX_BUFFER_RECORDS
              value: "{{ $istio.captureMaxBufferRecords | default 3000 }}"
            - name: CAPTURE_MAX_BODY_BYTES
              value: "{{ $istio.captureMaxBodyBytes | default 524288 }}"
          {{- end }}
          readinessProbe:
            tcpSocket:
              port: {{ $captureProxyPort }}
            initialDelaySeconds: 5
            periodSeconds: 5
          resources:
            {{- include "restberus.sidecarResources" $istio.captureResources | nindent 12 }}
          volumeMounts:
            {{- if $authOn }}
            - name: auth-addon
              mountPath: /scripts
            {{- end }}
            {{- if $captureOn }}
            - name: capture-addon
              mountPath: /capture
            {{- end }}
        {{- end }}
      {{- if or $authOn $captureOn .service.volumes }}
      volumes:
        {{- if .service.volumes }}
        {{- toYaml .service.volumes | nindent 8 }}
        {{- end }}
        {{- if $authOn }}
        - name: auth-addon
          configMap:
            name: {{ .service.name }}-auth-addon
            defaultMode: 0444
        {{- end }}
        {{- if $captureOn }}
        - name: capture-addon
          configMap:
            name: {{ .service.name }}-capture-addon
            defaultMode: 0444
        {{- end }}
      {{- end }}
{{- if $authOn }}
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: {{ .service.name }}-auth-addon
  labels:
    {{- include "restberus.serviceLabels" (dict "root" .root "service" .service.name) | nindent 4 }}
data:
  auth.py: |-
{{ .root.Files.Get ($g.auth.scriptPath | default "auth/auth.py") | indent 4 }}
{{- end }}
{{- if $captureOn }}
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: {{ .service.name }}-capture-addon
  labels:
    {{- include "restberus.serviceLabels" (dict "root" .root "service" .service.name) | nindent 4 }}
data:
  capture.py: |-
{{ .root.Files.Get "capture/capture.py" | indent 4 }}
{{- end }}
{{ end }}
