"""Supervise a local synthetic recording. All outputs are staged before publication."""
import argparse
import csv
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from tools.reporting import HEADERS, digest, ir_counts, records, summarize

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = {"orch": "run.csv", "engage": "engagement.csv"}


def seeds(base, index):
    first = base + 3 * index
    if first < 1 or first + 2 >= 2**32:
        raise ValueError("use a positive seed with room for three uint32 values per run")
    return dict(sim_seed=first, tracker_seed=first+1, ir_seed=first+2)


def commands(folder, values):
    if not shutil.which("julia"):
        raise RuntimeError("Julia is missing from PATH. Check the setup instructions.")
    for path in [".venv/bin/python", "tracking_system/build/aegis_tracker"]:
        if not os.access(ROOT / path, os.X_OK):
            raise RuntimeError(f"Missing {path}. Run ./install_all.sh first.")
    py = str(ROOT / ".venv/bin/python")
    return {
        "orch": [py, "ai_orchestrator/main.py"],
        "irst": [py, "ir_sensor/main.py", "--csv", str(folder/"ir_sensor.csv"),
                 "--seed", str(values["ir_seed"])],
        "engage": [py, "engagement_engine/main.py", "--config", "engagement_engine/config.yaml"],
        "trk": ["tracking_system/build/aegis_tracker"],
        "sim": ["julia", "--project=simulation_engine", "simulation_engine/main.jl"],
    }


def terminal(log, rc):
    matches = re.findall(r"^\[engage\] outcome=(\w+)\b", log, re.M)
    if len(matches) != 1 or {"KILL": 0, "MISS": 1, "NO_LOCK": 1, "INCOMPLETE": 1}.get(matches[0]) != rc:
        raise ValueError(f"missing or contradictory engine exit record (code {rc})")
    return matches[0]


def stop(children):
    # Signal only processes owned by this invocation, including on partial startup.
    stopped = set()
    for name, child in children.items():
        if child.poll() is None:
            child.terminate()
            stopped.add(name)
    end = time.monotonic() + 5
    for child in children.values():
        try:
            child.wait(timeout=max(0, end-time.monotonic()))
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
    return stopped


def record(folder, seconds, values, startup=240, factory=commands):
    env = dict(os.environ, AEGIS_SIM_SEED=str(values["sim_seed"]),
               AEGIS_TRACKER_SEED=str(values["tracker_seed"]))
    children = {}
    finished = set()
    ground = False
    try:
        for name, argv in factory(folder, values).items():
            with (folder/OUTPUT.get(name, name+".out")).open("wb") as out, \
                    (folder/(name+".log")).open("wb") as err:
                children[name] = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=out, stderr=err,
                                                  start_new_session=True)
        start = time.monotonic()
        first = None
        last_size = 0
        with (folder/"run.csv").open("rb") as stream:
            while True:
                for name, child in children.items():
                    rc = child.poll()
                    if rc is None or name in finished:
                        continue
                    log = (folder/(name+".log")).read_text(errors="replace")
                    if name == "engage" and terminal(log, rc) in ("KILL", "MISS"):
                        finished.add(name)
                    elif name == "sim" and rc == 0 and "Ground impact at" in log:
                        ground = True
                    else:
                        raise RuntimeError(f"{name} exited prematurely (code {rc})")
                if ground:
                    time.sleep(.2)  # let the consumers drain their final frames
                    break
                now = time.monotonic()
                if first is None:
                    stream.seek(0)
                    if stream.readline().endswith(b"\n") and stream.readline().endswith(b"\n"):
                        first = progress = now
                    elif now - start > startup:
                        raise RuntimeError("no paired samples before startup deadline")
                else:
                    size = os.fstat(stream.fileno()).st_size
                    if size > last_size:
                        last_size, progress = size, now
                    if now - progress > 3:
                        raise RuntimeError("paired sample stream stalled")
                    if now - first >= seconds:
                        break
                time.sleep(.05)
    finally:
        stopped = stop(children)

    for name, child in children.items():
        rc = child.returncode
        if name == "engage":
            outcome = terminal((folder/"engage.log").read_text(), rc)
            if outcome in ("NO_LOCK", "INCOMPLETE"):
                if name not in stopped:
                    raise RuntimeError("engine exited before a terminal record")
                outcome = "INCOMPLETE"
        elif name == "sim":
            if name in stopped and rc in (0, -signal.SIGTERM, 143):
                continue
            if rc == 0 and "Ground impact at" in (folder/"sim.log").read_text():
                ground = True
                continue
            raise RuntimeError(f"simulator failed (code {rc})")
        elif rc != 0 or name not in stopped:
            raise RuntimeError(f"{name} failed (code {rc})")

    data = {n: records(folder/n) for n in HEADERS}
    summary = summarize(data["run.csv"])
    if summary["pairs"] < 2:
        raise ValueError("need at least two paired samples")
    if not ground and summary["span_s"] < seconds * .8:
        raise ValueError("sample span below 80% of requested recording, check logs")
    last_state = data["engagement.csv"][-1]["state"]
    if (outcome == "INCOMPLETE" and last_state in ("KILL", "MISS")) or (
            outcome != "INCOMPLETE" and last_state != outcome):
        raise ValueError("engine log and CSV disagree")
    ir = ir_counts((folder/"irst.log").read_text(), data["ir_sensor.csv"])
    return dict(**values, **summary, **ir, end="ground" if ground else "duration",
                outcome=outcome, requested_s=seconds)


def publish(src, dest):
    tmp = dest.with_suffix(dest.suffix+".tmp")
    shutil.copyfile(src, tmp)
    tmp.replace(dest)


def capture(root, count, seconds, base, batch, runner=record):
    if count < 1 or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("runs and seconds must be positive and finite")
    seeds(base, 0)
    seeds(base, count-1)
    logs = root/"logs"
    logs.mkdir(exist_ok=True)
    with (logs/"capture.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        work = Path(tempfile.mkdtemp(prefix="batch-" if batch else "run-", dir=logs))
        status = root/("mc_status.json" if batch else "run_status.json")

        def mark(state, **extra):
            tmp = work/"status.tmp"
            tmp.write_text(json.dumps(dict(status=state, logs=str(work.relative_to(root)), **extra),
                                      allow_nan=False, indent=2)+"\n")
            tmp.replace(status)

        print(f"Diagnostics: {work}", flush=True)
        mark("running")
        try:
            rows = []
            for i in range(count):
                folder = work/str(i+1) if batch else work
                folder.mkdir(exist_ok=True)
                row = runner(folder, seconds, seeds(base, i))
                if batch and row["outcome"] == "INCOMPLETE":
                    raise RuntimeError(f"trial {i+1} has no terminal event")
                rows.append(dict(run_idx=i+1, **row))
            if batch:
                names = ["mc_results.csv"]
                with (work/names[0]).open("w", newline="") as out:
                    writer = csv.DictWriter(out, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
                meta = {"runs": count, "base_seed": base}
            else:
                names = list(HEADERS)
                meta = rows[0]
            hashes = {n: digest(work/n) for n in names}
            for name in names:
                publish(work/name, root/name)
            mark("complete", sha256=hashes, **meta)
        except BaseException:
            mark("failed")
            raise
        print("Validated recording:", json.dumps(meta, allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", action="store_true")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--seed", type=int, default=668181)
    parser.add_argument("--startup", type=float, default=240)
    parser.add_argument("seconds", type=float, nargs="?", default=30)
    args = parser.parse_args()
    if not math.isfinite(args.startup) or args.startup <= 0 or (args.runs != 1 and not args.batch):
        parser.error("check --startup and --runs")

    def interrupt(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        capture(ROOT, args.runs, args.seconds, args.seed, args.batch,
                lambda *a: record(*a, startup=args.startup))
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError, csv.Error) as exc:
        print(f"Recording failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
