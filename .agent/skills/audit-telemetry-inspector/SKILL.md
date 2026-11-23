---
name: audit-telemetry-inspector
description: OpenTelemetry audit event inspection, span tracing, and Sentry error diagnostics.
---

# Audit Telemetry Inspector Skill

Provides observability, audit compliance, and error diagnostics across the recommendation pipeline.

## When to Use
- When tracing the lifecycle of a user query across multi-agent steps.
- When validating provenance links and compliance audit logs.
- When diagnosing exceptions captured by Sentry or OpenTelemetry spans.

## Telemetry Fields
- `trace_id`: 32-character hexadecimal OpenTelemetry trace identifier.
- `span_id`: 16-character hexadecimal span identifier.
- `agent_name`: Name of the executing agent (`RequirementAnalyzer`, `HybridRetriever`, `RankingAgent`, etc.).
- `status`: SUCCESS, WARNING, or ERROR.
- `latency_ms`: Execution duration in milliseconds.

## Usage Example
```bash
curl http://localhost:8000/api/audit
```
