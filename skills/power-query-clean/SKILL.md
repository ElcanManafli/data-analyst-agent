---
name: power-query-clean
description: Standardize detectable values without deleting rows or overwriting business data, and write an exact row-level audit log.
version: 2.0.0
---

# Audit-First Standardization Skill

## Objective
Make a CSV/XLSX dataset easier to analyze while preserving every source row and every missing, zero, negative, or unparseable value.

## When to Use
Use this skill only AFTER `data-profiling` has described the source dataset.

## Transformation Contract
The `profile_and_clean_data(file_path, mode="clean")` tool:

1. Detects numeric-like, date-like, and text columns without requiring fixed column names.
2. Converts parseable numeric values (including common currency formats) to numeric types, dates to `YYYY-MM-DD`, and trims leading/trailing text whitespace.
3. Preserves duplicate rows, missing values, zeros, negative values, and unparseable cell contents. It does not impute or replace values.
4. Adds an `audit_flag` column (`CLEAN`, `DUPLICATE_ROW`, `MISSING_NUMERIC`, and/or `NEGATIVE_OR_ZERO_VALUE`). If the source already has a column with that name, it preserves the source column and uses a separate generated name.
5. Writes every standardized cell and flagged row to `outputs/audit_log.csv`.
6. Writes row-count, row-order, and file-checksum details to `outputs/audit_verification.json`; `row_count_preserved` must be true before continuing.
7. Saves the standardized data to `outputs/cleaned_data.csv` (UTF-8).

## Procedure
1. Call `load_skill("power-query-clean")` and read these instructions.
2. Call `profile_and_clean_data(file_path=<raw file>, mode="clean")`.
3. Confirm `rows_before == rows_after`, `rows_removed == 0`, and `checksum_verification.row_count_preserved == true`.
4. Inspect the audit flag counts and review `outputs/audit_log.csv`; never claim missing or invalid values were repaired unless the source was separately corrected by an authorized person.
5. Use `outputs/cleaned_data.csv` as the input for downstream analysis.

## Rules
- Never delete duplicate rows or silently impute, clamp, or replace values.
- Keep the original raw file untouched.
- Preserve original columns and row order; generated audit metadata is additive.
- Treat anomalies and flags as prompts for human review, not proof of bad data.
