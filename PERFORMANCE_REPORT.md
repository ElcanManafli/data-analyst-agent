# RowVault Performance Report

Run date: 2026-12-19.

## Host

- Windows desktop, 15.6 GB total RAM (approximately 2.5 GB free before benchmark), 8 logical CPUs, approximately 110 GB disk free.
- Python virtual environment `.venv`.
- Next.js dev server was used for browser E2E; production build was measured separately.

## Scale Benchmark

Command:

```powershell
.venv\Scripts\python.exe -m backend.benchmark 1000000
```

Observed output:

```json
{"rows": 1000000, "seconds": 22.55, "peak_mib": 873.1}
{"rows": 1000000, "seconds": 22.55, "peak_mib": 873.1, "export_seconds": 77.6, "total_peak_mib": 873.1}
```

Interpretation:

- Input: two generated CSV files of 1,000,000 rows each, with two mappings and a single expected USD 0.03 difference.
- Workflow processing (read + reconciliation) completed in **22.55 s** with **873.1 MiB** peak memory.
- Report export (`export_report`, including XLSX/audit/summary artifacts) added **77.6 s**, for a combined processing-plus-export elapsed time of approximately **100.15 s**. The second JSON line repeats the processing time and adds export timing; peak memory remained 873.1 MiB.
- Reported memory is the benchmark subprocess peak working set, not total system usage.

## Other Timings Observed

| Operation | Observed time |
| --- | --- |
| Backend pytest without browser | 13.35 s (37 passed, 5 skipped) |
| Backend pytest with Chrome | 26.04 s (41 passed, 1 environmental failure) |
| Browser E2E suite | 13.45 s (3 passed) |
| Hardening tests | 4.20 s (12 passed) |
| Next.js production compile | ~1.67 s compile, ~6.3 s TypeScript/static generation phase |

## Limits

- This is a CSV benchmark, not an Excel import benchmark; XLSX parsing and writing have different costs.
- Only one run was recorded for the 1,000,000-row case in this round, on a machine with limited free RAM. It does not establish throughput on smaller machines, cloud disks, or multi-user deployments.
- Browser startup, antivirus scanning, disk encryption, and network filesystems can materially change real-world timings.
- Memory headroom is limited on this host at 873.1 MiB peak for 1M rows; choose smaller batches or a provisioned machine when free RAM is below a few gigabytes.
