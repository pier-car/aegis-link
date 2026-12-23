"""Offline publication and numerical checks. No simulator or filter imports."""

import math
import re
import unittest
from pathlib import Path

import numpy as np

if __package__:
    from .verify import verify_section
else:
    from verify import verify_section

HERE = Path(__file__).resolve().parent
STUDY = HERE.parents[1] / "docs" / "turns" / "STUDY.md"
REGIMES = ("Uniform", "Roll", "CT", "Singer", "Transient")


def checked_llt(matrix):
    """Strict positive definiteness for the small real-valued test fixtures."""
    matrix = np.asarray(matrix)
    if matrix.dtype.kind not in "iuf":
        raise ValueError("expected real numeric entries")
    if matrix.ndim != 2 or not matrix.size or matrix.shape[0] != matrix.shape[1]:
        raise ValueError("expected a nonempty square matrix")
    matrix = matrix.astype(np.float64, copy=False)
    if not np.isfinite(matrix).all():
        raise ValueError("nonfinite entry")
    # LAPACK may read just one triangle. Check the original two halves first.
    # A fixed absolute floor would hide asymmetry in very small units.
    if not np.allclose(matrix, matrix.T, rtol=1e-12, atol=0.0):
        raise ValueError("asymmetric matrix")
    return np.linalg.cholesky(matrix)


class NumericalExamples(unittest.TestCase):
    def test_covariance_factors_and_scores(self):
        # Fixed 2-D calibration examples with exact reference quadratic forms.
        examples = (
            ("NEES", [[4, 2], [2, 2]], [2, 3], 5.0),
            ("NIS", [[2, -1], [-1, 2]], [1, 2], 14 / 3),
        )
        for name, entries, residual, expected in examples:
            with self.subTest(metric=name):
                matrix = np.array(entries, dtype=float)
                matrix.setflags(write=False)
                lower = checked_llt(matrix)
                np.testing.assert_allclose(lower @ lower.T, matrix, rtol=1e-13)
                scaled = np.linalg.solve(lower, residual)
                self.assertAlmostEqual(float(scaled @ scaled), expected, places=12)

    def test_scale_and_dtype(self):
        for factor in (1e-20, 1.0, 1e20):
            with self.subTest(factor=factor):
                valid = factor * np.array([[4.0, 1.0], [1.0, 3.0]])
                lower = checked_llt(valid)
                np.testing.assert_allclose(lower @ lower.T, valid, rtol=1e-12, atol=0)
                valid[1, 0] = 0.0
                with self.assertRaisesRegex(ValueError, "asymmetric"):
                    checked_llt(valid)
        for dtype in (np.int32, np.float16, np.float32, np.float64):
            sample = np.eye(2, dtype=dtype)
            np.testing.assert_array_equal(checked_llt(sample), sample)

    def test_invalid_inputs(self):
        for entries, error in (
            ([[1, 2]], "square"),
            ([[2, 1j], [1j, 2]], "real numeric"),
            ([["1", "0"], ["0", "1"]], "real numeric"),
            ([[True]], "real numeric"),
            (np.empty((0, 0)), "square"),
            ([[2, 100], [0, 2]], "asymmetric"),
            ([[1, 0], [0, np.nan]], "nonfinite"),
            ([[1, 0], [0, np.inf]], "nonfinite"),
        ):
            with (
                self.subTest(entries=entries),
                self.assertRaisesRegex(ValueError, error),
            ):
                checked_llt(entries)

    def test_singular_and_indefinite_are_distinct_from_spd(self):
        for entries in ([[1, 1], [1, 1]], [[1, 2], [2, 1]]):
            with (
                self.subTest(entries=entries),
                self.assertRaises(np.linalg.LinAlgError),
            ):
                checked_llt(np.array(entries, dtype=float))

    def test_pooled_distance_rmse(self):
        # Two batches of unequal size. The denominator counts observations.
        errors = np.array([[3, 4], [0, 0], [0, 12]], dtype=float)
        distances = np.linalg.norm(errors, axis=1)
        rms = np.sqrt(np.mean(distances**2))
        self.assertAlmostEqual(float(rms), 13 / math.sqrt(3), places=12)
        batch_rms = [np.sqrt(np.mean(batch**2)) for batch in np.split(distances, [2])]
        self.assertNotAlmostEqual(float(rms), float(np.mean(batch_rms)))


class PublishedStudy(unittest.TestCase):
    def test_archive_comparison_fails_closed(self):
        capture = (HERE / "flight_lab.txt").read_text(encoding="utf-8")
        end = "Motion, Jacobian, measurements, predictions, updates and phase scores verified."
        good = "Earlier checks\n" + capture + end
        rows = verify_section(good.replace("   ", " "), capture)
        self.assertEqual(len(rows), 10)
        values = {(r["regime"], r["model"]): r["nis"] for r in rows}
        self.assertEqual(values["Roll", "KF"], 2.892)
        self.assertEqual(values["Singer", "KF"], 1.679)
        for bad in (
            good.replace("2.892", "2.938"),
            good.replace("1.679", "1.698"),
            good.replace("Gate True", "Gate False"),
            good.replace(end, ""),
            capture + good,
        ):
            with self.assertRaises(ValueError):
                verify_section(bad, capture)

    def table(self, second_column):
        lines = STUDY.read_text(encoding="utf-8").splitlines()
        prefix = f"| Regime | {second_column} |"
        starts = [i for i, line in enumerate(lines) if line.startswith(prefix)]
        self.assertEqual(len(starts), 1, prefix)
        start = starts[0]
        if second_column == "Fixes":
            expected = "| Regime | Fixes | KF RMSE | EKF RMSE | KF NEES | EKF NEES | KF NIS | EKF NIS | Restarts KF / EKF |"
            self.assertEqual(lines[start], expected)
        rows = []
        for line in lines[start + 2 :]:
            if not line.startswith("|"):
                break
            rows.append([cell.strip() for cell in line.strip("|").split("|")])
        self.assertEqual([row[0] for row in rows], list(REGIMES))
        return rows

    def published_times(self):
        times = {}
        for regime, spans, _ in self.table("Scored integer seconds, inclusive"):
            times[regime] = []
            for span in spans.split(", "):
                self.assertRegex(span, r"^[0-9]+[–-][0-9]+$")
                first, last = map(int, re.split("[–-]", span))
                self.assertLessEqual(first, last)
                times[regime].extend(range(first, last + 1))
        return times

    def test_scored_instants_appear_once(self):
        all_times = [t for group in self.published_times().values() for t in group]
        self.assertCountEqual(all_times, range(2, 121))

    def test_published_numbers(self):
        capture = (HERE / "flight_lab.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(capture[0], "Gate True")
        fields = [
            "Regime",
            "Model",
            "N",
            "GPS_RMSE",
            "RMSE",
            "NEES",
            "NEES_xy",
            "NIS",
            "skips",
            "resets",
        ]
        self.assertEqual(capture[1].split(), fields)
        rows = {}
        for line in capture[2:]:
            record = dict(zip(fields, line.split(), strict=True))
            key = record["Regime"], record["Model"]
            self.assertNotIn(key, rows)
            rows[key] = record
            for column in ("GPS_RMSE", "RMSE", "NEES", "NEES_xy", "NIS"):
                value = float(record[column])
                self.assertTrue(math.isfinite(value) and value >= 0, (key, column))
            self.assertTrue(
                0 <= int(record["resets"]) <= int(record["skips"]) <= int(record["N"])
            )
        self.assertEqual(set(rows), {(r, m) for r in REGIMES for m in ("KF", "EKF")})

        times = self.published_times()
        for cells in self.table("Fixes"):
            regime = cells[0]
            with self.subTest(regime=regime):
                pair = [rows[regime, model] for model in ("KF", "EKF")]
                n = 64 * len(times[regime])
                self.assertEqual([int(row["N"]) for row in pair], [n, n])
                self.assertEqual(pair[0]["GPS_RMSE"], pair[1]["GPS_RMSE"])
                metrics = [row[k] for k in ("RMSE", "NEES", "NIS") for row in pair]
                resets = " / ".join(row["resets"] for row in pair)
                expected = [regime, f"{n:,}", *metrics, resets]
                self.assertEqual(cells, expected)


if __name__ == "__main__":
    unittest.main()
