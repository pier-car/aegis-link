"""Reproduce the existing civilian Flight Lab report and check the test contracts."""

import argparse
import difflib
import hashlib
import json
import os
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def verify_section(output, reference):
    """Compare only the archived section, preserving labels, order and precision."""
    lines = [" ".join(line.split()) for line in output.splitlines() if line.strip()]
    start = "Gate True"
    end = "Motion, Jacobian, measurements, predictions, updates and phase scores verified."
    if lines.count(start) != 1 or not lines or lines[-1] != end:
        raise ValueError("Missing or repeated table, or incomplete Flight Lab run")
    actual = lines[lines.index(start) : -1]
    expected = [
        " ".join(line.split()) for line in reference.splitlines() if line.strip()
    ]
    if expected != actual:
        diff = difflib.unified_diff(expected, actual, "archive", "current", lineterm="")
        raise ValueError("Flight Lab results differ\n" + "\n".join(diff))
    columns = actual[1].split()
    results = []
    for line in actual[2:]:
        cells = dict(zip(columns, line.split(), strict=True))
        results.append(
            {
                "regime": cells["Regime"],
                "model": cells["Model"],
                "samples": int(cells["N"]),
                "rmse_m": float(cells["RMSE"]),
                "nees": float(cells["NEES"]),
                "nis": float(cells["NIS"]),
            }
        )
    return results


def verify():
    if not __debug__:
        raise ValueError(
            "Python assertions must be enabled. Remove -O and PYTHONOPTIMIZE."
        )
    tests = unittest.defaultTestLoader.discover(
        str(ROOT / "tests"), pattern="test_audit.py"
    )
    result = unittest.TextTestRunner().run(tests)
    if not result.testsRun or not result.wasSuccessful() or result.skipped:
        raise ValueError("Offline unit tests failed, missing or skipped")

    compiler = shlex.split(os.environ.get("CXX", "c++"))
    if not compiler:
        raise ValueError("CXX is empty")
    subprocess.run(
        [
            *compiler,
            "-std=c++20",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            "-I.",
            "-fsyntax-only",
            "tests/offline_vv/abi_contract.cpp",
        ],
        cwd=ROOT,
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=30,
    )
    env = dict(
        os.environ,
        PYTHONHASHSEED="0",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        LC_ALL="C",
        PYTHONUTF8="1",
    )
    run = subprocess.run(
        [sys.executable, "-B", "tools/check_turns.py", "--sweep"],
        cwd=ROOT,
        env=env,
        check=True,
        timeout=180,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    snapshot = HERE / "flight_lab.txt"
    results = verify_section(run.stdout, snapshot.read_text(encoding="utf-8"))
    return {
        "status": "passed",
        "scope": "Offline Flight Lab publication and C++ layout",
        "unit_tests": result.testsRun,
        "abi_compile": "passed",
        "matched_at_decimals": 3,
        "recorded_flights": 64,
        "observations_per_model": sum(
            row["samples"] for row in results if row["model"] == "KF"
        ),
        "published_rows": results,
        "unavailable": ["ttn_s", "false_alarm_rate", "max_consecutive_rejections"],
        "sha256": {
            path.relative_to(ROOT).as_posix(): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in (
                ROOT / "shared/messages.h",
                snapshot,
                ROOT / "docs/turns/index.html",
                ROOT / "docs/turns/STUDY.md",
                ROOT / "tools/check_turns.py",
            )
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="Write machine-readable results to stdout"
    )
    args = parser.parse_args()
    try:
        report = verify()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        report = {"status": "failed", "error": str(error)}
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    elif report["status"] == "passed":
        print(
            "C++ layout passed. All 10 Flight Lab rows match the archive at printed precision."
        )
    else:
        print(report["error"], file=sys.stderr)
    return int(report["status"] != "passed")


if __name__ == "__main__":
    sys.exit(main())
