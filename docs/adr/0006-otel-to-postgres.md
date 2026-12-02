# 0006 · OpenTelemetry SDK writing spans to Postgres

## Context
Reviewers ask for latency evidence by stage, and the admin portal needs percentiles and a trace waterfall. A full observability stack is heavy for a demo machine.

## Decision
Use the OpenTelemetry SDK for spans and W3C trace propagation. A custom span processor queues finished spans and a background task writes them to a `spans` table in batches, off the turn path. SQL timing comes from SQLAlchemy cursor events on the application engine only. Admin queries compute percentiles from the table.

## Alternatives considered
- **Collector + Tempo + Prometheus + Grafana:** production grade, but four more containers for a POC.
- **Hand-rolled timers:** no trace context, no standard to migrate from.

## Consequences
- Real traces and percentiles with no extra infrastructure.
- Not for production volume; production swaps the exporter for OTLP without touching instrumentation.
