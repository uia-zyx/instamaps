{{- define "instamaps.fullname" -}}
{{- .Release.Name | trunc 40 | trimSuffix "-" -}}
{{- end -}}
{{- define "instamaps.commonLabels" -}}
app.kubernetes.io/name: instamaps
app.kubernetes.io/instance: {{ .Release.Name | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service | quote }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | quote }}
{{- end -}}
{{- define "instamaps.selector" -}}
app.kubernetes.io/name: instamaps
app.kubernetes.io/instance: {{ .root.Release.Name | quote }}
app.kubernetes.io/component: {{ .component | quote }}
{{- end -}}
{{- define "instamaps.mediaClaim" -}}
{{- default (printf "%s-media" (include "instamaps.fullname" .)) .Values.media.existingClaim -}}
{{- end -}}
{{- define "instamaps.image" -}}
{{- if .digest -}}
{{- printf "%s@%s" .repository .digest -}}
{{- else -}}
{{- printf "%s:%s" .repository .tag -}}
{{- end -}}
{{- end -}}
{{- define "instamaps.kafkaServer" -}}
{{- if .Values.development.enabled -}}
{{- printf "%s-kafka:9092" (include "instamaps.fullname" .) -}}
{{- else -}}
{{- required "external.kafkaBootstrapServers must be set" .Values.external.kafkaBootstrapServers -}}
{{- end -}}
{{- end -}}
{{- define "instamaps.scrapeAnnotations" -}}
{{- if .root.Values.monitoring.scrapeAnnotations }}
prometheus.io/scrape: "true"
prometheus.io/path: /metrics
prometheus.io/port: {{ .port | quote }}
{{- else }}
{}
{{- end }}
{{- end -}}
{{- define "instamaps.appSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
runAsNonRoot: true
capabilities:
  drop: [ALL]
seccompProfile:
  type: RuntimeDefault
{{- end -}}
{{- define "instamaps.workerEnv" -}}
{{- $root := .root -}}
- name: DATABASE_URL
  valueFrom:
    secretKeyRef:
      name: {{ $root.Values.existingSecretName | quote }}
      key: {{ $root.Values.secretKeys.databaseUrl | quote }}
{{- if ne .component "publisher" }}
- name: CELERY_BROKER_URL
  valueFrom:
    secretKeyRef:
      name: {{ $root.Values.existingSecretName | quote }}
      key: {{ $root.Values.secretKeys.celeryBrokerUrl | quote }}
{{- end }}
{{- if ne .component "worker" }}
- name: KAFKA_BOOTSTRAP_SERVERS
  value: {{ include "instamaps.kafkaServer" $root | quote }}
- name: KAFKA_TOPIC
  value: {{ $root.Values.external.kafkaTopic | quote }}
- name: KAFKA_SECURITY_PROTOCOL
  value: {{ ternary "PLAINTEXT" $root.Values.external.kafkaSecurityProtocol $root.Values.development.enabled | quote }}
{{- if and (not $root.Values.development.enabled) (eq $root.Values.external.kafkaSecurityProtocol "SASL_SSL") }}
- name: KAFKA_SASL_MECHANISM
  value: {{ $root.Values.external.kafkaSaslMechanism | quote }}
- name: KAFKA_SASL_USERNAME
  valueFrom:
    secretKeyRef:
      name: {{ $root.Values.existingSecretName | quote }}
      key: {{ $root.Values.secretKeys.kafkaSaslUsername | quote }}
- name: KAFKA_SASL_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ $root.Values.existingSecretName | quote }}
      key: {{ $root.Values.secretKeys.kafkaSaslPassword | quote }}
{{- end }}
{{- if and (not $root.Values.development.enabled) $root.Values.external.kafkaCASecretName }}
- name: KAFKA_SSL_CA_LOCATION
  value: /etc/instamaps-kafka-ca/ca.crt
{{- end }}
{{- end }}
{{- if eq .component "worker" }}
- name: MEDIA_DIR
  value: /data/media
{{- end }}
{{- end -}}

{{- define "instamaps.traceEnv" -}}
{{- if .root.Values.tracing.enabled }}
- name: OTEL_TRACES_ENABLED
  value: "1"
- name: OTEL_EXPORTER_OTLP_ENDPOINT
  value: {{ .root.Values.tracing.otlpEndpoint | quote }}
- name: OTEL_EXPORTER_OTLP_PROTOCOL
  value: http/protobuf
- name: OTEL_SERVICE_NAME
  value: {{ printf "instamaps-%s" .service | quote }}
- name: OTEL_TRACES_SAMPLER
  value: {{ .root.Values.tracing.sampler | quote }}
- name: OTEL_TRACES_SAMPLER_ARG
  value: {{ .root.Values.tracing.samplerArg | quote }}
{{- end }}
{{- end -}}


{{- define "instamaps.mediaEnv" -}}
- name: MEDIA_DEFAULT_STORE
  value: {{ .Values.media.defaultStore | quote }}
- name: MEDIA_STORES_JSON
  value: {{ toJson .Values.media.stores | quote }}
{{- end -}}
