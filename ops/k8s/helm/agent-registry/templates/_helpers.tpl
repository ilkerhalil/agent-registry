{{- define "agent-registry.database-url" -}}
{{- if .Values.registry.databaseUrlSecret -}}
valueFrom:
  secretKeyRef:
    name: {{ .Values.registry.databaseUrlSecret }}
    key: {{ .Values.registry.databaseUrlSecretKey }}
{{- else if .Values.postgres.enabled -}}
value: "postgresql://{{ .Values.postgres.auth.username }}:{{ .Values.postgres.auth.password }}@{{ .Release.Name }}-postgres:5432/{{ .Values.postgres.auth.database }}?sslmode=disable"
{{- else -}}
value: {{ required "set registry.databaseUrl, registry.databaseUrlSecret, or postgres.enabled=true" .Values.registry.databaseUrl | quote }}
{{- end -}}
{{- end -}}

{{- define "agent-registry.registry-env" -}}
- name: DATABASE_URL
  {{- include "agent-registry.database-url" . | nindent 2 }}
- name: REGISTRY_SIGNING_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.existingSecret }}
      key: signing-key
- name: REGISTRY_API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.existingSecret }}
      key: api-keys
- name: GRANT_SIGNING_KEY_PATH
  value: /keys/grant.key
{{- with .Values.registry.extraEnv }}
{{ toYaml . }}
{{- end }}
{{- end -}}
