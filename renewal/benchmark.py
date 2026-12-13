"""Measure batch runs, fresh reloads, and an isolated incremental update."""

import argparse
import json
from pathlib import Path
import shutil
from statistics import median
import sys
import tempfile
from time import perf_counter

from .__main__ import write_answers
from .engine import RenewalEngine
from .replay import replay_time
from .storage import Snapshot


def peak_memory_mib():
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                ("peak_working_set", ctypes.c_size_t), ("working_set", ctypes.c_size_t),
                ("peak_paged_pool", ctypes.c_size_t), ("paged_pool", ctypes.c_size_t),
                ("peak_nonpaged_pool", ctypes.c_size_t), ("nonpaged_pool", ctypes.c_size_t),
                ("pagefile", ctypes.c_size_t), ("peak_pagefile", ctypes.c_size_t),
            ]

        handle = ctypes.windll.kernel32.GetCurrentProcess
        handle.restype = wintypes.HANDLE
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        read = ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not read(handle(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError()
        return counters.peak_working_set / 1024**2

    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024**2 if sys.platform == "darwin" else 1024)


def reload_with_withdrawal(args, question, scope, quote_id):
    with tempfile.TemporaryDirectory(prefix="renewal-benchmark-") as work:
        folder = Path(work)
        for source in args.input.glob("*.jsonl"):
            if source.name != "checks.jsonl" and source.name != "documents.jsonl":
                shutil.copyfile(source, folder / source.name)
        with (args.input / "documents.jsonl").open(encoding="utf-8-sig") as source:
            with (folder / "documents.jsonl").open("w", encoding="utf-8", newline="\n") as target:
                for line in source:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if (row["org"], row["room"], row["id"]) == (*scope, quote_id):
                        row["access_ends"] = replay_time(question["at"])
                    target.write(json.dumps(row) + "\n")
        start_update = perf_counter()
        with Snapshot.from_folder(folder, indexed=not args.baseline) as changed:
            result = RenewalEngine(changed).evaluate(question).answer
        update = perf_counter() - start_update
    if result["price"] and result["price"]["quote"] == quote_id:
        raise ValueError("The withdrawn quote still appeared in the changed case")
    return result, update


def incremental_withdrawal(snapshot, question, scope, quote_id, original, reloaded):
    engine = RenewalEngine(snapshot)
    samples = []
    for _ in range(15):
        start = perf_counter()
        with snapshot.temporary_quote_cutoff(*scope, quote_id, question["at"]):
            answer = engine.evaluate(question).answer
            samples.append(perf_counter() - start)
        if answer != reloaded:
            raise ValueError("Incremental update differs from the fresh snapshot")
    if engine.evaluate(question).answer != original:
        raise ValueError("The original snapshot was not restored after the incremental trial")
    return median(samples)


def run_benchmark(args):
    start = perf_counter()
    with Snapshot.from_folder(args.input, indexed=not args.baseline) as snapshot:
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", newline="\n") as output:
            write_answers(snapshot, output)
            output.flush()
            elapsed = perf_counter() - start
            peak = peak_memory_mib()
            output.seek(0)
            if output.read() != args.reference.read_text(encoding="utf-8"):
                raise ValueError("Benchmark output differs from the checker-passing reference")
        question = snapshot.rows("questions", id=args.question)[0]
        expected = RenewalEngine(snapshot).evaluate(question).answer
        quote_id = expected["price"]["quote"]
        task = snapshot.rows("tasks", org=question["org"], id=question["task"])[0]
        scope = task["org"], task["room"]
        reloaded, update = reload_with_withdrawal(args, question, scope, quote_id)
        if not args.baseline:
            incremental = incremental_withdrawal(snapshot, question, scope, quote_id, expected, reloaded)
    print(f"{'Scan baseline' if args.baseline else 'Indexed'} | {elapsed:.3f} s total | {peak:.1f} MiB peak | "
          f"{update * 1000:.1f} ms reload and re-answer after withdrawal | matches {args.reference}")
    if not args.baseline:
        print(f"Incremental indexed | {incremental * 1000:.3f} ms median (15 trials) | "
              "one quote row updated, answer matches the fresh reload, original restored")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--baseline", action="store_true")
    run_benchmark(parser.parse_args())


if __name__ == "__main__":
    main()
