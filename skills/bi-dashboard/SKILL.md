---
name: bi-dashboard
description: Generate adaptive Plotly charts and an executive Markdown report from the detected schema and audit results.
version: 2.0.0
---

# Adaptive BI Dashboard & Executive Report Skill

## Objective
Deliver stakeholder-facing charts and a concise report that reflect the available dataset columns without assuming a fixed retail schema.

## When to Use
Use this skill only AFTER `kpi-anomaly` has produced the KPI and anomaly JSON.

## Deliverables
`generate_bi_outputs(file_path, executive_summary)` produces:

1. A time-series chart when a date dimension is available.
2. A top group breakdown using an available text dimension.
3. A distribution chart for the selected primary metric.
4. `outputs/charts.json` with the adaptive Plotly figures and detected metadata.
5. `outputs/dashboard.html`, a standalone interactive dashboard.
6. `outputs/final_report.md` with numeric KPIs, anomaly findings, audit flag counts, and the executive summary.

The audit-first cleaning step also writes `outputs/audit_log.csv` and `outputs/audit_verification.json`; do not represent that missing, zero, negative, or malformed values were corrected.

## Executive Summary Requirements
The `executive_summary` argument must be Markdown containing:
- A headline assessment grounded in returned KPIs.
- A short anomaly impact statement.
- Exactly three numbered, actionable recommendations.

## Procedure
1. Call `load_skill("bi-dashboard")` and read these instructions.
2. Compose the summary from the actual KPI/anomaly results.
3. Call `generate_bi_outputs(file_path="outputs/cleaned_data.csv", executive_summary=<your Markdown>)`.
4. Confirm the tool returned `status: "success"` and include the audit log and verification files in the final answer.

## Rules
- Do not write chart code yourself; use the deterministic tool so output files stay consistent.
- Do not include raw customer identifiers in the executive report.
- Treat anomalies and audit flags as review signals, not proof of invalid data.

## Expected Output
A final answer naming the generated artifacts, key metrics, anomaly findings, and recommendations.
