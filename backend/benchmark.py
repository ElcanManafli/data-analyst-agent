"""Compare isolated subprocesses with: python -m backend.benchmark 10000 100000 ..."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from backend.reports import export_report
from backend.workflows import Mapping, Workflow, run_workflow


def peak_mb():
    if os.name == "nt":
        from ctypes import byref, c_size_t, c_ulong, sizeof, Structure, windll

        class Counters(Structure):
            _fields_ = [("cb", c_ulong), ("faults", c_ulong), ("peak", c_size_t), ("rest", c_size_t * 7)]
        info = Counters()
        if not windll.psapi.GetProcessMemoryInfo(c_size_t(-1), byref(info), sizeof(info)):
            raise OSError("Working set unavailable")
        return round(info.peak / 1048576, 1)
    import resource
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1048576 if sys.platform == "darwin" else 1024), 1)


def benchmark(n, export=False):
    with TemporaryDirectory() as folder:
        paths = [Path(folder) / name for name in ("left.csv", "right.csv")]
        for i, path in enumerate(paths):
            with path.open("w") as out:
                out.write("id,amount,currency\n")
                out.writelines(f"{k},10.20,USD\n" for k in range(n-1))
                out.write(f"{n-1},10.{23 if i else 20},USD\n")
        mapping = Mapping(key="id", amount="amount", currency="currency")
        workflow = Workflow(name="scale", mappings=[mapping, mapping])
        start = perf_counter()
        result, frames = run_workflow(paths, workflow)
        elapsed = perf_counter() - start
        pair = result["pairs"][0]
        assert pair["matched"] == n - 1 and pair["totals"][0]["net"] == "0.03"
        row = dict(rows=n, seconds=round(elapsed, 2), peak_mib=peak_mb())
        print(json.dumps(row), flush=True)
        if export:
            start = perf_counter()
            export_report(Path(folder), result, frames)
            row.update(export_seconds=round(perf_counter()-start, 2), total_peak_mib=peak_mb())
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    import subprocess
    if sys.argv[1:2] == ["--single"]:
        benchmark(int(sys.argv[2]), True)
    else:
        for size in sys.argv[1:] or ["10000", "100000"]:
            subprocess.run([sys.executable, "-m", "backend.benchmark", "--single", str(int(size))], check=True)
