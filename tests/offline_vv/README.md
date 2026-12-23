# Offline verification of the Flight Lab report

This audit checks the [published table](../../docs/turns/STUDY.md#what-was-measured)
for the simulated aircraft's own GPS. It also checks the binary layout of
the existing shared header and a few independent arithmetic examples.
It runs without a network connection, a live data source or a running simulator.

## Verify the full report

From the repository root, use a C++20 compiler and the
[Flight Lab prerequisites](../../docs/turns/STUDY.md#reproduce-the-results).
Use the first command for a terminal summary or the second for a JSON report.

```bash
python -B tests/offline_vv/verify.py
python -B tests/offline_vv/verify.py --json > audit.json
```

The runner loads the offline audit tests via discovery from `tests/`, compiles
the ABI translation unit and runs the existing 64-flight study in an offline
browser. It compares all ten gated rows with the archive at their three-decimal
precision. The two language layouts also exercise the time controls, the map
and the regime selection. Set `CXX` or `CHROMIUM` to select a compiler or browser.

A failed check returns a nonzero exit code. JSON goes to standard output and
test messages go to standard error. Check `status` before using `published_rows`.
The two NIS values corrected in the report are covered by regression tests.
The `unavailable` list names quantities absent from the source table.
Identical checksums refer to identical files. The numerical comparison uses
the displayed precision. Python's optimized mode disables assertions, so the
runner rejects it.

## Run only the local arithmetic and ABI checks

Use the repository root with a C++20 compiler, Python 3.11+ and NumPy.

```bash
c++ -std=c++20 -Wall -Wextra -Werror -pedantic-errors -I. -fsyntax-only tests/offline_vv/abi_contract.cpp
python -B -m unittest discover -s tests/offline_vv -v
```

The translation unit checks the existing header's offset assertions, the
128-byte size, 64-byte alignment, schema, array types and trailing padding.
It emits no executable. This checks the build host's layout only.

The numerical examples use real, read-only covariance matrices. They check
relative symmetry before Cholesky factorization, verify two quadratic forms against
exact values (5 and 14/3) and pool distances of 5, 0 and 12 into an RMSE of
13/√3. A singular positive semidefinite matrix fails this strict positive
definiteness check. No fixture is read from or passed to a filter.

## Evidence and limits

[flight_lab.txt](flight_lab.txt) preserves the gated section of the existing
Flight Lab output from commit `5d7d46378c898e806e7ef5dccd9fbccb9e8b9785`.
The original report copied the KF position-only NEES values into the KF NIS
column in two rows. The recorded NIS values are 2.892 for Roll and 1.679 for
Singer. This correction leaves the simulation output unchanged.

The tests check the report at its displayed precision. Every integer second
from 2 through 120 must occur once per flight. The 64 flights contribute
7,616 observations per model. The printed counts do not identify recovery
times, false alarms or the longest consecutive run of rejections. An
unavailable metric has no numeric value here.

## Inspect the raw browser output separately

Use the [Flight Lab prerequisites](../../docs/turns/STUDY.md#reproduce-the-results)
with Chromium and Playwright installed. The recorded environment used Python
3.12.16, NumPy 2.3.5, Playwright 1.62.0, Chromium 131.0.6778.0 and GCC 14.2.0.
The existing study fixes GPS seeds 1–64 and acceleration seeds 303–366.

```bash
set -eu
export LC_ALL=C PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
tmpdir=$(mktemp -d)
trap 'rm -f "$tmpdir/run.txt" "$tmpdir/section.txt" && rmdir "$tmpdir"' EXIT
python -B tools/check_turns.py --sweep > "$tmpdir/run.txt"
awk '/^Gate True$/ {copy=1} /^Motion,/ {copy=0} copy' "$tmpdir/run.txt" > "$tmpdir/section.txt"
diff -u tests/offline_vv/flight_lab.txt "$tmpdir/section.txt"
```

The comparison reads the saved file without overwriting it. The original
browser check covers the civilian model's Jacobians. These checks do not
establish the performance of any native estimator.
