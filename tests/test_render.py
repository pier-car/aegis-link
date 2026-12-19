"""Check real sensor packet serialization and headless Matplotlib rendering."""
import os
os.environ["MPLBACKEND"] = "Agg"
from pathlib import Path
import struct
import unittest

import numpy as np

from ir_sensor.main import IRSTSensor, TrackPacket, pack_ir_packet
from viz_live import LiveViewer, _decode, FLAG_TEST


def packet(pid, ns, x):
    return struct.pack("<IIQ12dHH12x", 1, pid, ns, x, 0, 100, 0, 0, 0, *([1.0]*6), 1, 0)


class View(unittest.TestCase):
    def test_panel_and_separate_ir(self):
        viewer = LiveViewer()
        self.addCleanup(viewer._shutdown)
        t = 1_700_000_000_000_000_001
        truth = packet(1,t,10)
        viewer.truth.buf.append(_decode(truth, 1))
        viewer.est.buf.append(_decode(packet(2,t+1,12),2))
        viewer._redraw(0)
        self.assertFalse(len(viewer._err_line.get_ydata()))
        viewer.truth.buf.append(_decode(packet(1,t+1,11),1))
        sensor = IRSTSensor(np.zeros(3), np.random.default_rng(42))
        state, diag, flags, snr, tau = sensor.process_truth(TrackPacket.unpack(truth))
        raw = pack_ir_packet(1, t, state, diag, flags)
        self.assertEqual(len(raw), 128)
        html = (Path(__file__).resolve().parents[1]/"docs/index.html").read_text()
        example = bytes.fromhex(html.split("const irExample = '")[1].split("'")[0])
        supplied = _decode(example, 5)
        np.testing.assert_allclose(supplied.pos, state[:3], atol=1e-10)
        np.testing.assert_allclose(supplied.cov_diag, diag, atol=1e-10)
        self.assertEqual(supplied.ts_ns, t)
        ir = _decode(raw,5)
        self.assertEqual(ir.ts_ns, t)
        self.assertEqual((ir.cov_diag[4],ir.cov_diag[5]),(snr,tau))
        viewer.ir.buf.append(ir)
        viewer.ir.buf.append(_decode(pack_ir_packet(2,t,state,diag,FLAG_TEST),5))
        with self.assertRaises(ValueError):
            _decode(raw,2)
        for i in (1,2):
            viewer._redraw(i)
            np.testing.assert_array_equal(viewer._err_line.get_ydata(),[1])
            self.assertEqual(viewer.alert_box.get_text().count("IR buffer det=1  FA=1"),1)
        viewer.fig.canvas.draw()
