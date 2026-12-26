"""Summarize archived probe.log and Madeira samples; all sizes are MiB, not decimal MB.

python tools/benchmark_memory.py RUN_DIRECTORY [--start MM:SS.mmm --end MM:SS.mmm]
Bounds select an inclusive probe.log phase (end may cross an hour). Madeira's
untimed footprint peak is kept separate and cannot be assigned to that phase.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import statistics
from datetime import datetime
from capture_memory import metrics

STAMP = r"(\d{2}):(\d{2}\.\d{3})"
MEMORY = re.compile(STAMP + r" memory: (\d+) MB in use, graphics (\d+) MB,.* compressed (\d+)")


def clock(value):
    minute, second = map(float, value.split(":"))
    if not 0 <= minute < 60 or not 0 <= second < 60:
        raise ValueError("clock must be MM:SS.mmm within an hour")
    return minute * 60 + second


def summarize(probe, madeira="", start=None, end=None):
    rows = []
    hour, previous = 0, None
    # Unwrap using all timestamped lines, not just sparse memory samples.
    for line in probe.replace("\0", "").splitlines():
        stamp = re.match(STAMP, line)
        if not stamp:
            continue
        t = int(stamp[1]) * 60 + float(stamp[2])
        if previous is not None and t < previous - 1800:
            hour += 3600
        previous = t
        m = MEMORY.match(line)
        if m:
            rows.append((hour + t, *map(int, m.groups()[2:])))
    if not rows:
        raise ValueError("No memory samples in probe.log")
    lower = clock(start) if start else rows[0][0]
    upper = clock(end) if end else rows[-1][0]
    if start and end and upper < lower:
        upper += 3600
    selected = [r for r in rows if lower <= r[0] <= upper]
    if not selected:
        raise ValueError("No memory samples in the selected phase")
    peaks = [int(x) for x in re.findall(r"\[footprint\].*?phys=(\d+) MB", madeira)]
    return {
        "probe_samples": len(selected),
        "sample_span_seconds": round(selected[-1][0] - selected[0][0], 3),
        "sampled_peak_footprint_mib": max(r[1] for r in selected),
        "median_footprint_mib": statistics.median(r[1] for r in selected),
        "last_footprint_mib": selected[-1][1],
        "sampled_peak_metal_allocated_mib": max(r[2] for r in selected),
        "sampled_peak_compressed_mib": max(r[3] for r in selected),
        "madeira_whole_log_sampled_peak_mib": max(peaks) if peaks else None,
        "caveat": "Sampled maxima can miss peaks. Metal allocations and footprint overlap; do not add them. No disk-write estimate is inferred from swap allocation logs.",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--from-utc", help="inclusive Instruments sample bound, ISO 8601 with timezone")
    p.add_argument("--to-utc", help="inclusive Instruments sample bound, ISO 8601 with timezone")
    a = p.parse_args()
    probe, madeira = a.run / "probe.log", a.run / "madeira-log.txt"
    samples = a.run / "samples.jsonl"
    try:
        if samples.exists():
            if a.start or a.end:
                raise ValueError("Use --from-utc/--to-utc with Instruments samples")
            lower = datetime.fromisoformat(a.from_utc) if a.from_utc else None
            upper = datetime.fromisoformat(a.to_utc) if a.to_utc else None
            if any(t is not None and t.tzinfo is None for t in (lower, upper)):
                raise ValueError("UTC bounds must include a timezone")
            rows = [json.loads(line) for line in samples.read_text().splitlines() if line.strip()]
            rows = [r for r in rows if (lower is None or datetime.fromisoformat(r['utc']) >= lower) and (upper is None or datetime.fromisoformat(r['utc']) <= upper)]
            result = metrics(rows)
            result["bounds"] = {"from_utc": a.from_utc, "to_utc": a.to_utc}
        else:
            if a.from_utc or a.to_utc:
                raise ValueError("UTC bounds require samples.jsonl")
            result = summarize(probe.read_text(errors="replace"), madeira.read_text(errors="replace") if madeira.exists() else "", a.start, a.end)
            result["bounds"] = {"start": a.start, "end": a.end}
    except (OSError, ValueError) as error:
        p.error(str(error))
    result["sha256"] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (samples, probe, madeira) if f.exists()}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
