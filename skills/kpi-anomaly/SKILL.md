---
name: kpi-anomaly
description: Calculate KPIs across detected numeric columns and flag statistical outliers using Z-score and IQR.
version: 2.0.0
---

# Schema-Agnostic KPI & Anomaly Skill

## Objective
Calculate numeric KPIs from the standardized dataset and identify metric outliers for review without changing the source values.

## When to Use
Use this skill only AFTER `power-query-clean` has produced `outputs/cleaned_data.csv` and its row-count checksum is verified.

## KPI and Column Selection
- Include every detected numeric column in `numeric_metrics`.
- Select the primary metric using revenue, sales, amount, total, price, profit, cost, or value column names; if none match, use the largest-magnitude numeric column.
- Use available non-identifier text columns as group dimensions.
- If a date column exists, aggregate the primary metric by normalized date. Otherwise, evaluate per-row metric values.
- Do not assume fixed names such as `revenue`, `units_sold`, `category`, or `city`.

## Anomaly Rules
Flag a period or row when either rule triggers (with at least three valid observations):
- Z-score: `abs(value - mean) / population_std > 2.0` (requires std > 0).
- IQR: `value < Q1 - 1.5 * IQR` or `value > Q3 + 1.5 * IQR`.

Report the detected metric, period/row, value, direction, z-score, and fired rules. An anomaly is a review signal, not proof of invalid business data.

## Procedure
1. Call `load_skill("kpi-anomaly")` and read these instructions.
2. Call `analyze_kpis_and_anomalies(file_path="outputs/cleaned_data.csv")`.
3. Use only returned numeric KPIs and outlier results in the executive summary.

## Rules
- Never drop rows, overwrite values, or assume anomalies are errors.
- Round displayed monetary values to two decimals when appropriate; preserve full precision in the tool results.

## Expected Output
Structured JSON with detected column mappings, all numeric KPIs, group breakdowns, optional time series, and anomalies.
