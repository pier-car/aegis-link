"""Validate AEGIS-LINK demo records before describing a synthetic run."""
import csv
import hashlib
import json
import math
from pathlib import Path
import re

HEADERS = {
    "run.csv": "ts_ns,packet_id,d2,maneuver,lock_state,sigma_p,px,py,pz,ex,ey,ez",
    "engagement.csv": "ts_ns,state,ix,iy,iz,vx,vy,vz,range,closing,pred_miss,fuel_frac,a_cmd",
    "ir_sensor.csv": "ts_ns,is_false_alarm,px,py,pz,vx,vy,vz,var_x,var_y,var_z,var_vel,snr,tau",
}
FLAGS = {"maneuver": {0, 1}, "lock_state": {0, 1, 2}, "is_false_alarm": {0, 1}}
STATES = {"IDLE", "ARMED", "ENGAGED", "KILL", "MISS"}


def records(path):
    """Read an ordered CSV, retaining timestamps as integers down to the last ns."""
    path = Path(path)
    fields = HEADERS[path.name].split(",")
    result = []
    with path.open(newline="") as src:
        reader = csv.reader(src, strict=True)
        if next(reader, None) != fields:
            raise ValueError(f"{path}: missing or incorrect header")
        for line, values in enumerate(reader, 2):
            try:
                row = {}
                for key, value in zip(fields, values, strict=True):
                    if key == "state":
                        if value not in STATES:
                            raise ValueError("unknown state")
                    elif key in FLAGS or key in ("ts_ns", "packet_id"):
                        value = int(value)
                        if key in FLAGS and value not in FLAGS[key]:
                            raise ValueError(f"invalid {key}")
                        if key not in FLAGS and not 0 < value < 2**(64 if key == "ts_ns" else 32):
                            raise ValueError(f"invalid {key}")
                    else:
                        value = float(value)
                        if not math.isfinite(value):
                            raise ValueError(f"non-finite {key}")
                        if key in ("tau", "fuel_frac") and not 0 <= value <= 1:
                            raise ValueError(f"invalid {key}")
                        if (key in ("sigma_p", "d2", "snr") or key.startswith("var_")) and value < 0:
                            raise ValueError(f"negative {key}")
                    row[key] = value
                if result:
                    last = result[-1]
                    dt = row["ts_ns"] - last["ts_ns"]
                    # IR can emit one detection and one clutter record per sample.
                    if dt < 0 or (dt == 0 and not (
                        row.get("is_false_alarm") == 1 and last.get("is_false_alarm") == 0
                    )):
                        raise ValueError("duplicate or reversed timestamp")
                    if "packet_id" in row and row["packet_id"] <= last["packet_id"]:
                        raise ValueError("packet counter reversed or duplicated")
                result.append(row)
            except ValueError as exc:
                raise ValueError(f"{path}:{line}: {exc}") from exc
    if not result and path.name != "ir_sensor.csv":
        raise ValueError(f"{path}: no samples")
    return result


def summarize(rows, warmup_s=10):
    if not rows:
        raise ValueError("no paired samples")
    start = rows[0]["ts_ns"]
    span = (rows[-1]["ts_ns"] - start) / 1e9
    errors = [math.dist([r[k] for k in ("px", "py", "pz")],
                        [r[k] for k in ("ex", "ey", "ez")])
              for r in rows if r["ts_ns"] - start > warmup_s * 1_000_000_000]
    rmse = math.hypot(*errors) / math.sqrt(len(errors)) if errors else None
    if rmse is not None and not math.isfinite(rmse):
        raise ValueError("non-finite position error")
    return dict(pairs=len(rows), span_s=span, sample_hz=(len(rows)-1)/span if span else None,
                missing_ids=rows[-1]["packet_id"] - rows[0]["packet_id"] + 1 - len(rows),
                warmup_s=warmup_s, post_warmup=len(errors), rmse_m=rmse)


def ir_counts(log, rows):
    matches = re.findall(r"^\[irst\] done\.\s+rx=(\d+)\s+detected=(\d+)\s+"
                         r"missed=(\d+)\s+false_alarms=(\d+)\s*$", log, re.M)
    if len(matches) != 1:
        raise ValueError("missing or ambiguous IR summary")
    rx, detected, missed, clutter = map(int, matches[0])
    if (rx == 0 or rx != detected + missed or detected + clutter != len(rows)
            or sum(r["is_false_alarm"] for r in rows) != clutter):
        raise ValueError("IR input, log and CSV counters disagree or no input")
    return dict(received=rx, detections=detected, missed=missed, false_alarms=clutter)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_run(root):
    """Open one completed capture only. Prevent accidental reuse of stale CSVs."""
    root = Path(root)
    status = root / "run_status.json"
    if not status.exists():
        raise ValueError("No verified capture. Run ./run_demo.sh first.")
    meta = json.loads(status.read_text())
    if not isinstance(meta, dict) or meta.get("status") != "complete":
        state = meta.get("status", "invalid") if isinstance(meta, dict) else "invalid"
        raise ValueError(f"Last run is {state}. See {status}.")
    data = {name: records(root/name) for name in HEADERS}
    hashes = meta.get("sha256")
    if not isinstance(hashes, dict) or any(
        digest(root/name) != hashes.get(name) for name in HEADERS
    ):
        raise ValueError("capture files have changed since validation")
    summary = summarize(data["run.csv"])
    for key, value in summary.items():
        saved = meta.get(key)
        if isinstance(value, float) and type(saved) in (float, int):
            if math.isclose(value, saved, rel_tol=1e-12):
                continue
        if key not in meta or type(saved) is not type(value) or saved != value:
            raise ValueError(f"tracking summary disagrees with recorded samples ({key})")
    ir = data["ir_sensor.csv"]
    clutter = sum(row["is_false_alarm"] for row in ir)
    received, missed = meta.get("received"), meta.get("missed")
    if (type(received) is not int or type(missed) is not int or received <= 0 or missed < 0
            or type(meta.get("detections")) is not int or type(meta.get("false_alarms")) is not int
            or meta.get("detections") != len(ir) - clutter or meta.get("false_alarms") != clutter
            or received != missed + len(ir) - clutter):
        raise ValueError("IR summary disagrees with recorded observations")
    state = data["engagement.csv"][-1]["state"]
    if meta.get("outcome") != (state if state in ("MISS", "KILL") else "INCOMPLETE"):
        raise ValueError("scenario label disagrees with last recorded state")
    if json.loads(status.read_text()) != meta:
        raise ValueError("capture changed while loading")
    return data, meta
