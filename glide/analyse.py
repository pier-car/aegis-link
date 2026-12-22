"""Reproduce the paired sailplane study and validate the offline dashboard."""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess as sp
import tempfile
import time

import numpy as np

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs" / "glide" / "index.html"
TAG = '<script id="experiment" type="application/json">'
METHODS = ("KF", "EKF", "UKF")
CASES = ("Variable speed", "Single speed", "Persistent lift")
CONTRASTS = ((1, 0), (2, 0), (2, 1))
PUBLISHED = 10_000
REPLICATION = 100_000
REPLICA_SEED = 1
RESAMPLES = 4_000
BOOT_SEED = 20261222
# None of these 32 midpoints coincide with an observed airspeed.
RATIOS = np.arange(21.25, 37, .5) / 23
BASIS = np.stack([RATIOS**3, 1/RATIOS])


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def coefficients(x, P):
    # Mean coefficients of the sink curve, including lognormal variance corrections.
    L = np.array([[1., -3.], [1., 1.]])
    q = np.einsum("ij,...jk,ik->...i", L, P[..., :2, :2], L)
    return [.165, .495] * np.exp(x[..., :2] @ L.T + q/2)


def physical(s, v):
    return np.stack([s/4*(23/v)**3, .75*s*v/23], axis=-1)


def curves(x, P, ref):
    """Report one RMSE per complete curve, in cm/s. Method is the penultimate axis."""
    coeff = x[..., :2].copy()
    coeff[..., 1:, :] = coefficients(x[..., 1:, :], P[..., 1:, :, :])
    deviation = (coeff - ref[..., None, :]) @ BASIS
    return coeff, 100*np.sqrt(np.mean(deviation**2, axis=-1))


def batch_reference(log):
    # Independent generalized least squares after marginalizing the OU air term.
    rows = log[log[:, 2] == 1]
    t, r = rows[:, 0], rows[:, 1]/23
    design = np.stack([r**3, 1/r], axis=1)
    C = .21**2*np.exp(-np.abs(t[:, None]-t[None, :])/12) + .07**2*np.eye(len(t))
    u, v = .14**2, .065**2
    W = np.array([[u+9*v, u-3*v], [u-3*v, u+v]])
    m = [.165, .495] * np.exp(np.diag(W)/2)
    B = np.outer(m, m) * np.expm1(W)
    gain = np.linalg.solve(C + design@B@design.T, design@B).T
    return m + gain@(rows[:, 3]-design@m), B - gain@design@B


def unpack(folder, trials):
    # Native-endian Float64 temporary files, produced and consumed on the same host.
    path = folder / "summary.bin"
    require(path.stat().st_size == trials*3*26*8, "wrong summary size")
    summary = np.fromfile(path).reshape(trials, 3, 26)
    require(np.isfinite(summary).all(), "non-finite summary")
    require((summary[..., 0] == np.arange(1, trials+1)[:, None]).all(), "trial IDs")
    require((summary[..., 1] == np.arange(3)).all(), "scenario IDs")
    require((summary[..., 2:5] == summary[:, :1, 2:5]).all(), "unpaired records")
    require((summary[..., 2:5] > 0).all() and (summary[..., 4] <= 180).all(), "invalid truth or count")
    # Per method: x1, x2, L11, L21, L22, mean NIS, mean NEES.
    marginal = summary[..., 5:].reshape(trials, 3, 3, 7)
    require((marginal[..., [2, 4]] > 0).all(), "invalid Cholesky diagonal")
    require((marginal[..., 5:] >= 0).all(), "negative squared error")
    metrics = np.empty((trials, 3, 3, 3))  # final RMSE, average NIS, average NEES
    metrics[..., 1:] = marginal[..., 5:]
    # Bound the workspace for the 32-speed grid even on a large custom run.
    for start in range(0, trials, 1024):
        sl = slice(start, start+1024)
        m = marginal[sl]
        L = np.zeros(m.shape[:-1] + (2, 2))
        L[..., 0, 0], L[..., 1, 0], L[..., 1, 1] = np.moveaxis(m[..., 2:5], -1, 0)
        ref = physical(summary[sl, :, 2], summary[sl, :, 3])
        _, metrics[sl, ..., 0] = curves(m[..., :2], L @ L.swapaxes(-1,-2), ref)
    require(np.isfinite(metrics).all(), "invalid final metric")
    return summary[..., :5].copy(), metrics


def audit_trial(folder, trial, meta, metrics):
    """Recompute all scores with NumPy for detailed records, independent of Julia reductions."""
    examples, logs, winds = [], [], []
    for case in range(3):
        data = np.fromfile(folder / f"sample-{trial}-{case}.bin")
        require(data.size == 180*35 and np.isfinite(data).all(), "invalid replay file")
        log, air = data[:720].reshape(180, 4), data[720:900]
        logs.append(log)
        winds.append(air)
        raw = data[900:].reshape(180, 3, 10)
        x, nis = raw[..., :3], raw[..., 9]
        L = np.zeros((180, 3, 3, 3))
        i,j = np.tril_indices(3)
        L[..., i, j] = raw[..., 3:9]
        cov = L @ L.swapaxes(-1,-2)
        np.linalg.cholesky(cov)
        _, _, s, v, count = meta[trial-1, case]
        valid = log[:, 2] == 1
        require(valid.sum() == count and (log[~valid,3] == 0).all(), "missing observations")
        require(((nis >= 0) == valid[:,None]).all(), "incorrect NIS mask")
        k = np.arange(180)
        np.testing.assert_array_equal(log[:,0], k + 15*(k//15))
        if case == 1:
            require((log[:,1] == 26).all(), "single speed control changed")
        else:
            for legs in log[:,1].reshape(2, 6, 15):
                np.testing.assert_array_equal(np.sort(legs[:,0]), [21,23,26,29,33,37])
                require((legs == legs[:,:1]).all(), "unsteady leg")
        mean, B = batch_reference(log)
        np.testing.assert_allclose(x[-1,0,:2], mean, atol=1e-10, rtol=0)
        np.testing.assert_allclose(cov[-1,0,:2,:2], B, atol=1e-10, rtol=0)
        ref = physical(s, v)
        err = x.copy()
        err[:,0,:2] -= ref
        err[:,1:,:2] -= np.log([s/.66, v/23])
        err[:,:,2] -= air[:,None]
        norm = np.linalg.solve(cov, err[...,None])[...,0]
        nees = (err*norm).sum(axis=-1).mean(axis=0)
        coeff, rmse = curves(x, cov, ref)
        check = np.stack([rmse[-1], nis[valid].mean(axis=0), nees], axis=1)
        np.testing.assert_allclose(metrics[trial-1,case], check, atol=1e-9, rtol=1e-10)
        frames = [[int(log[k,0]), int(valid[:k+1].sum()), int(log[k,1]),
                   *coeff[k].round(8).ravel().tolist(), *rmse[k].round(4).tolist()]
                  for k in range(4,180,5)]
        points = [[int(speed),round(z,4) if ok else None] for _,speed,ok,z in log]
        examples.append(dict(trial=trial, ref=ref.round(8).tolist(), frames=frames, points=points))
    for other in logs[1:]:
        np.testing.assert_array_equal(logs[0][:,2], other[:,2])
    np.testing.assert_array_equal(logs[0][:,1], logs[2][:,1])
    np.testing.assert_array_equal(winds[0], winds[1])
    np.testing.assert_allclose(winds[2]-winds[0], .18, atol=1e-12)
    np.testing.assert_allclose(logs[0][:,3]-logs[2][:,3], .18*logs[0][:,2], atol=1e-12)
    return examples


def paired_bootstrap(errors, repeats, budget=131_072):
    """Resample whole trial IDs. The same indices apply to every method and condition."""
    n = len(errors)
    rng = np.random.default_rng(BOOT_SEED)
    # Bootstrap the two contrasts against KF. Their difference gives UKF - EKF.
    contrasts = np.ascontiguousarray((errors[...,1:]-errors[...,:1]).transpose(1,2,0))
    means = np.empty((repeats, 3, 3))
    batch = max(1, budget//n)
    for i in range(0, repeats, batch):
        dest = means[i:i+batch]
        ids = rng.integers(0, n, size=(len(dest), n))
        for case in range(3):
            for d in range(2):
                dest[:,case,d] = contrasts[case,d][ids].mean(axis=1)
        dest[:,:,2] = dest[:,:,1] - dest[:,:,0]
    return np.percentile(means, [2.5,97.5], axis=0)


def checkpoint(metrics, repeats):
    n = len(metrics)
    errors = metrics[..., 0]
    low, high = paired_bootstrap(errors, repeats)
    result = []
    for j in range(3):
        e = errors[:,j]
        methods, pairs = [], []
        for m in range(3):
            col = e[:,m]
            methods.append(dict(mean=col.mean(), median=np.median(col),
                                p90=np.percentile(col,90), se=col.std(ddof=1)/np.sqrt(n),
                                nis=metrics[:,j,m,1].mean(), nees=metrics[:,j,m,2].mean()))
        for i,(a,b) in enumerate(CONTRASTS):
            dif = e[:,a]-e[:,b]
            pairs.append(dict(diff=dif.mean(), lo=low[j,i], hi=high[j,i],
                              se=dif.std(ddof=1)/np.sqrt(n), wins=(dif < 0).mean()))
        result.append(dict(methods=methods,pairs=pairs))
    return dict(n=n, cases=result)


def report(folder, trials, seed, repeats):
    meta, metrics = unpack(folder, trials)
    examples = []
    for t in sorted({1, 2, 3, trials}):
        rows = audit_trial(folder, t, meta, metrics)
        if t <= 3:
            examples.append(rows)
    sizes = [k for k in (100, 300, 1000, 3000, 10000, 30000) if k < trials] + [trials]
    data = dict(trials=trials, seed=seed, resamples=repeats, bootstrapSeed=BOOT_SEED,
                readings=int(meta[:,:,4].sum()), methods=METHODS, cases=CASES,
                contrasts=CONTRASTS, checkpoints=[checkpoint(metrics[:n], repeats) for n in sizes],
                examples=examples)
    return data, meta, metrics


def print_results(data):
    print(f"{data['trials']:,} paired trials per condition, {data['readings']:,} readings")
    for j,c in enumerate(data['checkpoints'][-1]['cases']):
        print(f"{CASES[j]:20s} mean    MCSE  median     p90     NIS    NEES")
        for label, m in zip(METHODS,c["methods"]):
            print(f"{label:16s}", *(f"{m[f]:7.3f}" for f in ('mean','se','median','p90','nis','nees')))
        for (a,b), row in zip(CONTRASTS,c["pairs"]):
            print(f"  {METHODS[a]} - {METHODS[b]}: {row['diff']:+.4f} cm/s "
                  f"[{row['lo']:+.4f}, {row['hi']:+.4f}]   MCSE {row['se']:.4f}")


def check_equal(actual, expected, path="report"):
    if isinstance(actual,dict):
        require(actual.keys() == expected.keys(), f"keys changed: {path}")
        for key in actual:
            check_equal(actual[key],expected[key],f"{path}.{key}")
    elif isinstance(actual,(list,tuple)):
        require(len(actual)==len(expected), f"length changed: {path}")
        for i,(a,b) in enumerate(zip(actual,expected)):
            check_equal(a,b,f"{path}[{i}]")
    elif isinstance(actual,float):
        require(abs(actual-expected) <= 1e-7, f"metric changed: {path}")
    else:
        require(actual == expected, f"value changed: {path}")


def replication_row(data):
    """Keep only the independent endpoint. Replays always come from the main study."""
    row = data["checkpoints"][-1]
    return {**row, **{k: data[k] for k in ("seed", "readings", "resamples", "bootstrapSeed")}}


def publish(data, refresh, replica=False):
    head, body = PAGE.read_text(encoding="utf-8").split(TAG)
    old, tail = body.split("</script>",1)
    if refresh:
        require("replication" in data, "missing independent replication")
        embedded = json.dumps(data,allow_nan=False,separators=(',',':'))
        temp = PAGE.with_suffix(".tmp")
        temp.write_text(head+TAG+embedded+"</script>"+tail, encoding="utf-8")
        temp.replace(PAGE)
    else:
        expected = json.loads(old)
        independent = expected.pop("replication")
        if replica:
            check_equal(replication_row(data), independent)
            print("The published replication endpoint matches.")
        else:
            check_equal(data, expected)
            print("The published replays and all primary checkpoints match.")


def export(path, data, meta, metrics):
    path.mkdir(parents=True, exist_ok=False)
    (path/"summary.json").write_text(json.dumps(data, allow_nan=False, indent=2)+"\n")
    with (path/"trials.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["trial","condition","readings","true_sink_m_s","true_speed_m_s",
                         "method","rmse_cm_s","mean_nis","mean_nees"])
        for i, rows in enumerate(metrics):
            for j, case in enumerate(rows):
                _, _, s, v, n = meta[i,j]
                for label, values in zip(METHODS, case):
                    writer.writerow([i+1, CASES[j], int(n), s, v, label, *values])


def simulate(folder, trials, seed, workers):
    lib = folder/"polar.so"
    sp.run([os.environ.get("CXX","g++"), "-std=c++20", "-O2", "-Wall", "-Wextra",
            "-fPIC", "-shared", "-I",os.environ.get("EIGEN_INCLUDE","/usr/include/eigen3"),
            HERE/"polar.cpp","-o",lib], check=True)
    return sample_logs(folder, trials, seed, workers, lib)


def sample_logs(folder, trials, seed, workers, lib):
    t = time.perf_counter()
    sp.run([os.environ.get("JULIA","julia"), "--startup-file=no", f"--threads={workers}",
            HERE/"experiment.jl",folder,str(trials),str(seed),lib], check=True)
    return time.perf_counter()-t


def cli(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--trials", type=int, default=PUBLISHED, help="paired trials per condition (3–100000)")
    mode.add_argument("--quick", action="store_true", help="six-trial smoke test")
    p.add_argument("--seed",type=int,default=0,help="independent simulation stream group (0–1000000000)")
    p.add_argument("--workers",type=int,default=min(4,os.cpu_count() or 1),help="Julia worker threads")
    p.add_argument("--bootstrap",type=int,default=RESAMPLES,help="paired resamples per checkpoint")
    p.add_argument("--export",type=Path,help="new directory for trials.csv and summary.json")
    p.add_argument("--refresh",action="store_true",help="regenerate both canonical studies in the standalone page")
    opt=p.parse_args(argv)
    if opt.quick:
        opt.trials = 6
    if not (3 <= opt.trials <= 100000 and 0 <= opt.seed <= 10**9 and
            1 <= opt.workers <= 64 and 100 <= opt.bootstrap <= 20000):
        p.error("Expected 3–100000 trials, seed 0–10^9, 1–64 workers and 100–20000 resamples")
    if opt.export and opt.export.exists():
        p.error("export directory must be new")
    canonical = (opt.trials,opt.seed,opt.bootstrap) == (PUBLISHED,0,RESAMPLES)
    replica = (opt.trials,opt.seed,opt.bootstrap) == (REPLICATION,REPLICA_SEED,RESAMPLES)
    if opt.refresh and not canonical:
        p.error("--refresh requires the default trials, seed and resample count")
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        simulation = simulate(folder,opt.trials,opt.seed,opt.workers)
        size = sum(f.stat().st_size for f in folder.glob("*.bin"))
        begin = time.perf_counter()
        data, meta, metrics = report(folder,opt.trials,opt.seed,opt.bootstrap)
        print(f"Trials + Julia startup: {simulation:.2f} s | Analysis: {time.perf_counter()-begin:.2f} s "
              f"| Temporary records: {size/1e6:.2f} MB | Threads: {opt.workers}")
        if opt.refresh:
            print("Running independent replication before replacing the page data.")
            independent = folder / "independent"
            independent.mkdir()
            sample_logs(independent, REPLICATION, REPLICA_SEED, opt.workers, folder/"polar.so")
            second, _, _ = report(independent, REPLICATION, REPLICA_SEED, RESAMPLES)
            publish(dict(data, replication=replication_row(second)), True)
        elif canonical or replica:
            publish(data, False, replica)
        if opt.export:
            export(opt.export,data,meta,metrics)
        print_results(data)
        print(f"Checks passed in {time.perf_counter()-start:.2f} s including compilation")
        if opt.trials < 100:
            print("Smoke test only. Too few trials for performance claims.")
        if opt.bootstrap < 1000:
            print("Low resample count. Treat percentile endpoints as a rough check.")


if __name__ == "__main__":
    cli()
