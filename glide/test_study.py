"""Regression tests for the standalone study. Run with python glide/test_study.py."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

import analyse as a


class Statistics(unittest.TestCase):
    def test_paired_bootstrap_small_batches(self):
        # Independent direct implementation, with all bootstrap IDs in memory.
        scores = np.random.default_rng(77).normal(size=(37, 3, 3))
        ids = np.random.default_rng(a.BOOT_SEED).integers(0, 37, size=(137, 37))
        methods = scores[ids].mean(axis=1)
        full = np.stack([methods[..., i] - methods[..., j] for i, j in a.CONTRASTS], axis=-1)
        ref = np.percentile(full, [2.5, 97.5], axis=0)
        np.testing.assert_allclose(a.paired_bootstrap(scores, 137, budget=117), ref, atol=1e-14)

    def test_common_noise_cancels(self):
        scores = np.ones((8, 3, 3, 3))
        scores[..., 0] = np.arange(8)[:, None, None] + [1, 1, 3]
        for case in a.checkpoint(scores, 100)['cases']:
            self.assertGreater(case['methods'][0]['se'], 0)
            for pair, delta in zip(case['pairs'], [0, 2, 2]):
                self.assertEqual(pair, dict(diff=delta, lo=delta, hi=delta, wins=0, se=0))

    def test_direction_and_mcse(self):
        scores = np.ones((4, 3, 3, 3))
        scores[:, :, 1, 0] = [[0], [0], [0], [2]]
        row = a.checkpoint(scores, 100)['cases'][0]['pairs'][0]
        self.assertAlmostEqual(row['diff'], -0.5)
        self.assertAlmostEqual(row['se'], 0.5)
        self.assertAlmostEqual(row['wins'], 0.75)

    def test_reject_invalid_settings_before_compilation(self):
        for argv in (["--trials", "100001"], ["--trials", "2"], ["--seed", "-1"],
                     ["--workers", "0"], ["--quick", "--refresh"], ["--bootstrap", "0"],
                     ["--seed", "1", "--refresh"], ["--export", str(a.HERE)]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    a.cli(argv)
                self.assertEqual(exc.exception.code, 2)

    def test_truncated_record(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder/"summary.bin").write_bytes(b"short")
            with self.assertRaisesRegex(ValueError, "summary size"):
                a.unpack(folder, 3)


class Reproducibility(unittest.TestCase):
    def test_threads_prefix_and_original_release(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            a.simulate(root, 300, 0, 1)
            data, meta, metrics = a.report(root, 300, 0, a.RESAMPLES)
            # Original public 300-trial study, before the storage format changed.
            row = data['checkpoints'][-1]['cases'][0]['pairs'][0]
            np.testing.assert_allclose([row[k] for k in ('diff','lo','hi')],
                                       [-.017993916450267166, -.10701421874171992, .06950195665862931],
                                       rtol=0, atol=1e-10)
            published = json.loads(a.PAGE.read_text(encoding="utf-8").split(a.TAG)[1].split("</script>")[0])
            a.check_equal(data['checkpoints'], published['checkpoints'][:2])
            a.check_equal(data['examples'], published['examples'])
            parallel = root/"parallel"
            parallel.mkdir()
            a.sample_logs(parallel, 300, 0, 4, root/"polar.so")
            for f in root.glob("*.bin"):
                self.assertTrue(f.read_bytes() == (parallel/f.name).read_bytes(), f.name)
            other = root/"other"
            other.mkdir()
            a.sample_logs(other, 3, 1, 1, root/"polar.so")
            _, fresh, _ = a.report(other, 3, 1, 100)
            self.assertTrue((meta[:3, :, 2] != fresh[:, :, 2]).all())
            self.assertEqual(metrics.shape, (300, 3, 3, 3))


if __name__ == "__main__":
    unittest.main()
