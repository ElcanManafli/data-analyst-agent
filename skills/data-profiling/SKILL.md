---
name: data-profiling
description: Inspect the raw dataset's schema, types, nulls, duplicates and summary statistics before any modification.
version: 1.0.0
---

# Data Profiling Skill

## Objective
Understand the shape and quality of the raw data before changing anything. Never transform a dataset you have not profiled.

## When to Use
Use this skill as the FIRST step of any BI workflow, immediately after a dataset path is known.

## Procedure
1. Call `profile_and_clean_data(file_path=<raw file>, mode="profile")`.
2. Read the returned JSON carefully:
   - `shape`: number of rows and columns.
   - `columns`: column names and inferred dtypes.
   - `null_counts`: missing values per column.
   - `duplicate_rows`: number of exact duplicate rows.
   - `summary`: numeric min/max/mean/median and text cardinality.
   - `sample_rows`: first rows for a human sanity check.
3. Report the discovered quality issues in one short paragraph to the user.
4. Decide which cleanup operations are required before calling the next skill.

## Rules
- Do NOT edit, filter, or impute data in this step.
- Do NOT skip this step even if the data looks clean.
- If the profile reports zero rows or a missing file, stop and ask for a valid path.

## Expected Output
A short plain-language summary of the data profile plus the JSON profile attached to the agent trace.
