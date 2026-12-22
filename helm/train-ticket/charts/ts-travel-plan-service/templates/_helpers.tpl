{{/*
Expand the name of the chart.
*/}}
{{- define "restberus.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "restberus.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "restberus.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "restberus.labels" -}}
helm.sh/chart: {{ include "restberus.chart" . }}
{{ include "restberus.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "restberus.selectorLabels" -}}
app.kubernetes.io/name: {{ include "restberus.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Service-specific labels
Takes a dict with keys: root (the root context) and service (service name)
Usage: {{ include "restberus.serviceLabels" (dict "root" . "service" "ts-auth-service") }}
*/}}
{{- define "restberus.serviceLabels" -}}
{{ include "restberus.labels" .root }}
app.kubernetes.io/component: {{ .service }}
app: {{ .service }}
{{- end }}

{{/*
Service-specific selector labels
*/}}
{{- define "restberus.serviceSelectorLabels" -}}
{{ include "restberus.selectorLabels" .root }}
app.kubernetes.io/component: {{ .service }}
app: {{ .service }}
{{- end }}

{{/*
Create service name
Takes service name as argument
Usage: {{ include "restberus.serviceName" "ts-auth-service" }}
*/}}
{{- define "restberus.serviceName" -}}
{{- . }}
{{- end }}

{{/*
Create database name for a service
Takes service name and returns corresponding database name
Usage: {{ include "restberus.databaseName" "ts-auth-service" }}
*/}}
{{- define "restberus.databaseName" -}}
{{- . }}-mongo
{{- end }}

{{/*
Resource limits from docker-compose
Returns CPU and memory limits
Usage: {{ include "restberus.serviceResources" . }}
*/}}
{{- define "restberus.serviceResources" -}}
{{- if and .service .service.resources }}
{{- toYaml .service.resources }}
{{- else }}
limits:
  cpu: "1000m"
  memory: "700Mi"
requests:
  cpu: "250m"
  memory: "512Mi"
{{- end }}
{{- end }}

{{/*
Database resource limits
*/}}
{{- define "restberus.databaseResources" -}}
limits:
  cpu: "500m"
  memory: "2Gi"
requests:
  cpu: "100m"
  memory: "384Mi"
{{- end }}

{{/*
Sidecar (mitmproxy auth/capture proxy) resource limits.
*/}}
{{- define "restberus.sidecarResources" -}}
{{- if . }}
{{- toYaml . }}
{{- else }}
limits:
  cpu: "500m"
  memory: "2Gi"
requests:
  cpu: "50m"
  memory: "100Mi"
{{- end }}
{{- end }}

{{/*
Health check configuration for Spring Boot services
Takes port as argument
Usage: {{ include "restberus.healthProbes" (dict "port" 12340 "startupFailureThreshold" 30) }}
*/}}
{{- define "restberus.healthProbes" -}}
startupProbe:
  tcpSocket:
    port: {{ .port }}
  initialDelaySeconds: 8
  periodSeconds: 5
  timeoutSeconds: 10
  failureThreshold: {{ .startupFailureThreshold }}
livenessProbe:
  tcpSocket:
    port: {{ .port }}
  periodSeconds: 10
  timeoutSeconds: 10
  failureThreshold: 6
readinessProbe:
  tcpSocket:
    port: {{ .port }}
  periodSeconds: 10
  timeoutSeconds: 10
  failureThreshold: 6
{{- end }}

{{/*
MongoDB health probes
*/}}
{{- define "restberus.mongoHealthProbes" -}}
livenessProbe:
  exec:
    command:
      - mongo
      - --eval
      - "db.adminCommand('ping')"
  initialDelaySeconds: 30
  periodSeconds: 10
  timeoutSeconds: 5
  failureThreshold: 3
readinessProbe:
  exec:
    command:
      - mongo
      - --eval
      - "db.adminCommand('ping')"
  initialDelaySeconds: 5
  periodSeconds: 5
  timeoutSeconds: 3
  failureThreshold: 3
{{- end }}

{{/*
Generate image pull policy
*/}}
{{- define "restberus.imagePullPolicy" -}}
{{- .Values.global.imagePullPolicy | default "IfNotPresent" }}
{{- end }}

{{/*
Generate image name for a service
Takes a dict with keys: root (the root context) and service (the service object)
Usage: {{ include "restberus.image" (dict "root" . "service" $serviceObject) }}
*/}}
{{- define "restberus.image" -}}
{{- $registry := .root.Values.global.imageRegistry | default "ghcr.io/restberus" }}
{{- $tag := .root.Values.global.imageTag | default "latest" }}
{{- $imageName := .service.imageName | default .service.name }}
{{- if eq $registry "local" }}
{{- printf "local/%s:%s" $imageName $tag }}
{{- else }}
{{- printf "%s/%s:%s" $registry $imageName $tag }}
{{- end }}
{{- end }}

{{/*
Common environment variables for services
*/}}
{{- define "restberus.commonEnv" -}}
- name: JAVA_OPTS
  valueFrom:
    configMapKeyRef:
      name: {{ include "restberus.fullname" . }}-jvm-config
      key: jvm_opts
{{- end }}

{{/*
Generate PVC name for a service
*/}}
{{- define "restberus.pvcName" -}}
{{- printf "%s-data" . }}
{{- end }}

{{/*
Storage class name
*/}}
{{- define "restberus.storageClass" -}}
{{- .Values.global.storageClass | default "standard" }}
{{- end }}
