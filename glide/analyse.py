"""Reproduce the offline sailplane experiment, evaluate trials and refresh the static replay."""
from pathlib import Path
import json
import os
import subprocess as sp
import sys
import tempfile

import numpy as np

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs" / "glide" / "index.html"
M = ["KF", "EKF", "UKF"]
# Midpoints keep every evaluation speed distinct from the speed settings in the logs.
RATIOS = np.arange(21.25, 37, .5) / 23
BASIS = np.stack([RATIOS**3, 1/RATIOS])


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def coefficients(x, P):
    # Posterior mean of sink, integrating the Gaussian in log coordinates.
    L = np.array([[1., -3.], [1., 1.]])
    q = np.einsum("ij,...jk,ik->...i", L, P[..., :2, :2], L)
    return [.165, .495] * np.exp(x[..., :2] @ L.T + q/2)


def batch_reference(log):
    # Independent generalized least squares after marginalizing the OU air term.
    rows = log[log[:, 5] == 1]
    t, r = rows[:, 3], rows[:, 4]/23
    design = np.stack([r**3, 1/r], axis=1)
    C = .21**2*np.exp(-np.abs(t[:, None]-t[None, :])/12) + .07**2*np.eye(len(t))
    # Closed-form lognormal prior from the two independent physical parameters.
    u, v = .14**2, .065**2
    W = np.array([[u+9*v, u-3*v], [u-3*v, u+v]])
    m = [.165, .495] * np.exp(np.diag(W)/2)
    B = np.outer(m, m) * np.expm1(W)
    gain = np.linalg.solve(C + design@B@design.T, design@B).T
    return m + gain@(rows[:, 6]-design@m), B - gain@design@B


def evaluate(folder, trials):
    log = np.loadtxt(folder/"samples.txt").reshape(trials, 3, 180, 7)
    truth = np.loadtxt(folder/"truth.csv", delimiter=",", skiprows=1).reshape(trials, 3, 180, 6)
    result = np.loadtxt(folder/"out.txt").reshape(trials, 3, 180, 33)
    for arr in (log, truth, result):
        require(np.isfinite(arr).all(), "non-finite data")
        np.testing.assert_array_equal(arr[..., :3], log[..., :3])
    require(np.all(log[..., 5].sum(axis=2) > 0), "empty polar record")
    np.testing.assert_array_equal(log[:, 0, :, 5], log[:, 2, :, 5])
    np.testing.assert_allclose(truth[:, 2, :, 5] - truth[:, 0, :, 5], .18)
    np.testing.assert_allclose(truth[:, 1, :, 3:], truth[:, 0, :, 3:])
    np.testing.assert_array_equal(log[:, 0, :, 4], log[:, 2, :, 4])
    require(np.all(log[:, 1, :, 4] == 26), "fixed-speed control changed")
    for j in range(3):
        require(np.linalg.matrix_rank(np.stack([(log[0,j,:,4]/23)**3,23/log[0,j,:,4]])) ==
                (1 if j == 1 else 2), "unexpected design rank")

    raw = result[..., 3:].reshape(trials, 3, 180, 3, 10)
    x, nis = raw[..., :3], raw[..., 9]
    P = np.empty(x.shape+(3,))
    ii, jj = np.tril_indices(3)
    P[..., ii, jj] = P[..., jj, ii] = raw[..., 3:9]
    np.linalg.cholesky(P)
    for j in range(3):
        for i in [0, trials-1]:
            mean, cov = batch_reference(log[i,j])
            np.testing.assert_allclose(x[i,j,-1,0,:2], mean, atol=1e-10, rtol=0)
            np.testing.assert_allclose(P[i,j,-1,0,:2,:2], cov, atol=1e-10, rtol=0)
    mask = log[..., 5, None] == 1
    require(np.all((nis >= 0) == mask), "incorrect missing value policy")
    avg_nis = np.where(mask, nis, 0).sum(axis=2) / mask.sum(axis=2)
    s, v, air = np.moveaxis(truth[..., 3:], -1, 0)
    params = np.stack([np.log(s/.66), np.log(v/23), air], axis=-1)
    ref = np.stack([s/4*(23/v)**3, .75*s*v/23], axis=-1)
    error = x - params[..., None, :]
    error[..., 0, :2] = x[..., 0, :2] - ref
    norm = np.linalg.solve(P, error[..., None])[..., 0]
    avg_nees = (error*norm).sum(axis=-1).mean(axis=2)
    coeff = x[..., :2].copy()
    coeff[..., 1:, :] = coefficients(x[..., 1:, :], P[..., 1:, :, :])
    rmse = np.sqrt(np.mean(((coeff-ref[..., None, :])@BASIS)**2, axis=-1))
    require(np.isfinite(rmse).all(), "invalid curve")
    require((coeff[0] > 0).all(), "invalid replay polar")
    rng = np.random.default_rng(20261222)
    idx = rng.integers(0, trials, (4000, trials))
    data = {"trials":trials, "cases":[]}
    for j in range(3):
        final = rmse[:, j, -1, :] * 100
        delta = final[:,1] - final[:,0]
        ci = np.percentile(delta[idx].mean(axis=1), [2.5,97.5])
        means = np.stack([final.mean(axis=0), np.median(final,axis=0),
                          np.percentile(final,90,axis=0), avg_nis[:,j].mean(axis=0),
                          avg_nees[:,j].mean(axis=0)],axis=1)
        print(f"Condition {j}     mean   median    p90     NIS    NEES")
        for label, row in zip(M,means):
            print(label, *(f"{v:7.3f}" for v in row))
        print("Paired EKF minus KF (cm/s)",delta.mean(),ci)
        frames = []
        for k in range(4,180,5):
            readings = log[0,j,:k+1,5]
            frames.append([int(log[0,j,k,3]), int(readings.sum()),
                           int(log[0,j,k,4]), *coeff[0,j,k].round(8).ravel().tolist(),
                           *(100*rmse[0,j,k]).round(4).tolist()])
        points = [[int(v),round(z,4) if ok else None] for v,ok,z in log[0,j,:,4:]]
        data["cases"].append({"ref":ref[0,j,0].round(8).tolist(), "points":points,
                              "frames":frames, "stats":means.round(5).tolist(),
                              "delta":[delta.mean(),*ci]})
    return data


def run(trials, update):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        exe = folder/"polar"
        sp.run([os.environ.get("JULIA","julia"),"--startup-file=no",
                HERE/"experiment.jl", folder, str(trials)],check=True)
        sp.run([os.environ.get("CXX","g++"),"-std=c++20","-O2","-Wall","-Wextra",
                "-I",os.environ.get("EIGEN_INCLUDE","/usr/include/eigen3"),
                HERE/"polar.cpp","-o",exe],check=True)
        sp.run([exe,"--check"], check=True)
        for malformed in (b"", b"0 1 1 0 26 1 0.63\n", b"0 1 1 0 -2 1 0\n"):
            require(sp.run([exe], input=malformed, stdout=sp.DEVNULL).returncode == 2,
                    "invalid log accepted")
        with (folder/"samples.txt").open() as src, (folder/"out.txt").open("w") as dst:
            sp.run([exe], stdin=src, stdout=dst, check=True)
        data = evaluate(folder, trials)
        if trials == 300:
            tag = '<script id="experiment" type="application/json">'
            head, body = PAGE.read_text(encoding="utf-8").split(tag)
            old, tail = body.split("</script>",1)
            if update:
                PAGE.write_text(head+tag+json.dumps(data,allow_nan=False,separators=(',',':'))+
                                "</script>"+tail, encoding="utf-8")
            else:
                saved = json.loads(old)
                require(saved["trials"] == trials, "wrong sample count")
                for a,b in zip(data["cases"],saved["cases"],strict=True):
                    for key in ["stats","frames","ref","delta"]:
                        np.testing.assert_allclose(a[key], b[key], atol=1e-5, rtol=0)
                    require(a["points"]==b["points"], "replay differs")
        print("Checks passed")


if __name__ == "__main__":
    options = sys.argv[1:]
    if options not in ([],["--quick"],["--refresh"]):
        sys.exit("usage: python analyse.py [--quick | --refresh]")
    run(6 if "--quick" in options else 300, "--refresh" in options)
