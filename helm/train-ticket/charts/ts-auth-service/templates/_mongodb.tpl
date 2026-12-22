{{/*
MongoDB StatefulSet template
Usage: Include this template with service name parameter
Example: {{- include "restberus.mongodb" (dict "root" . "service" "ts-auth-service") }}
*/}}
{{- define "restberus.mongodb" -}}
---
apiVersion: v1
kind: Service
metadata:
  name: {{ include "restberus.databaseName" .service }}
  labels:
    {{- include "restberus.serviceLabels" (dict "root" .root "service" (printf "%s-mongo" .service)) | nindent 4 }}
spec:
  clusterIP: None
  ports:
    - port: 27017
      targetPort: 27017
      protocol: TCP
      name: mongodb
  selector:
    {{- include "restberus.serviceSelectorLabels" (dict "root" .root "service" (printf "%s-mongo" .service)) | nindent 4 }}
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: {{ include "restberus.databaseName" .service }}
  labels:
    {{- include "restberus.serviceLabels" (dict "root" .root "service" (printf "%s-mongo" .service)) | nindent 4 }}
spec:
  serviceName: {{ include "restberus.databaseName" .service }}
  replicas: 1
  selector:
    matchLabels:
      {{- include "restberus.serviceSelectorLabels" (dict "root" .root "service" (printf "%s-mongo" .service)) | nindent 6 }}
  template:
    metadata:
      labels:
        {{- include "restberus.serviceSelectorLabels" (dict "root" .root "service" (printf "%s-mongo" .service)) | nindent 8 }}
    spec:
      containers:
        - name: mongodb
          image: mongo:5.0.15
          imagePullPolicy: {{ include "restberus.imagePullPolicy" .root }}
          ports:
            - containerPort: 27017
              name: mongodb
              protocol: TCP
          resources:
            {{- include "restberus.databaseResources" . | nindent 12 }}
          {{- include "restberus.mongoHealthProbes" . | nindent 10 }}
          volumeMounts:
            - name: data
              mountPath: /data/db
  volumeClaimTemplates:
    - metadata:
        name: data
      spec:
        accessModes: ["ReadWriteOnce"]
        storageClassName: {{ include "restberus.storageClass" .root }}
        resources:
          requests:
            storage: 1Gi
{{ end }}
