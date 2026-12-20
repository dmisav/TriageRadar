#!/usr/bin/env python3
"""Report replay accuracy plus regression, latency, and cost metrics."""

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("actual", type=Path)
    parser.add_argument("expected", type=Path)
    parser.add_argument(
        "--metrics",
        type=Path,
        help="optional JSON list/object with latency_ms and cost_usd per case",
    )
    args = parser.parse_args()
    actual = _rows(args.actual)
    expected = _rows(args.expected)
    keys = sorted(set(actual) | set(expected))
    correct = sum(actual.get(key) == expected.get(key) for key in keys)
    missing = sorted(key for key in expected if key not in actual)
    unexpected = sorted(key for key in actual if key not in expected)
    accuracy = correct / len(keys) if keys else 1.0
    report = {
        "correct": correct,
        "total": len(keys),
        "accuracy": accuracy,
        "regression_failures": [
            key for key in keys if actual.get(key) != expected.get(key)
        ],
        "missing_cases": missing,
        "unexpected_cases": unexpected,
    }
    if args.metrics:
        report["metrics"] = _metrics(args.metrics)
    print(json.dumps(report, sort_keys=True))
    return 0 if correct == len(keys) else 1


def _rows(path: Path) -> dict[str, str]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return {
        row["item_id"]: row["verdict"]["value"]
        for section in document.get("sections", [])
        for row in section.get("rows", [])
    }


def _metrics(path: Path) -> dict[str, float | int]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload if isinstance(payload, list) else payload.get("cases", [])
    if not isinstance(cases, list):
        raise ValueError("metrics must be a JSON list or an object with a cases list")
    latencies = sorted(float(case["latency_ms"]) for case in cases)
    costs = [float(case["cost_usd"]) for case in cases if "cost_usd" in case]
    return {
        "cases": len(cases),
        "latency_ms_p50": latencies[(len(latencies) - 1) // 2] if latencies else 0,
        "latency_ms_max": max(latencies, default=0),
        "cost_usd_total": round(sum(costs), 8),
    }


if __name__ == "__main__":
    raise SystemExit(main())
