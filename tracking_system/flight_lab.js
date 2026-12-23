// Offline 1 Hz GPS replay only. The estimator receives fixes and their per-axis noise.
const matrix = (n, f) =>
  Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => f(i, j)));
const dot = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0);
function push(A, P) {
  const T = A.map((row) => P.map((col) => dot(row, col)));
  return T.map((row) => A.map((col) => dot(row, col)));
}
// Both models advance by one second. In the EKF the rotation rate is itself estimated.
function transition(x) {
  const [e, n, v, u, w] = x;
  if (x.length === 4)
    return {
      y: [e + v, n + u, v, u],
      F: [
        [1, 0, 1, 0],
        [0, 1, 0, 1],
        [0, 0, 1, 0],
        [0, 0, 0, 1],
      ],
    };
  const c = Math.cos(w),
    s = Math.sin(w);
  let a, b, da, db;
  if (Math.abs(w) < 0.002) {
    a = 1 - (w * w) / 6 + w ** 4 / 120;
    b = w / 2 - w ** 3 / 24 + w ** 5 / 720;
    da = -w / 3 + w ** 3 / 30;
    db = 0.5 - (w * w) / 8 + w ** 4 / 144;
  } else {
    a = s / w;
    b = (1 - c) / w;
    da = (c - a) / w;
    db = (s - b) / w;
  }
  const y = [e + a * v + b * u, n - b * v + a * u, c * v + s * u, -s * v + c * u, w];
  const F = [
    [1, 0, a, b, da * v + db * u],
    [0, 1, -b, a, -db * v + da * u],
    [0, 0, c, s, y[3]],
    [0, 0, -s, c, -y[2]],
    [0, 0, 0, 0, 1],
  ];
  return { y, F };
}
function observe(x) {
  return { z: x.slice(0, 2), H: [0, 1].map((q) => x.map((_, j) => Number(j === q))) };
}
// A Cholesky test is deliberately stricter than PSD. The GPS model has positive variances.
function factor(A) {
  const L = matrix(A.length, () => 0);
  for (let i = 0; i < A.length; i++)
    for (let j = 0; j <= i; j++) {
      const v = A[i][j],
        u = A[j][i];
      if (!Number.isFinite(v) || !Number.isFinite(u) || Math.abs(v - u) > 1e-10 * (1 + Math.abs(v)))
        throw Error("Invalid covariance symmetry");
      const el = v - dot(L[i], L[j]);
      if (i === j && !(el > 0)) throw Error("Covariance is not positive definite");
      L[i][j] = i === j ? Math.sqrt(el) : el / L[j][j];
    }
  return L;
}
function squaredDistance(error, cov) {
  const L = factor(cov),
    u = Array(error.length).fill(0);
  for (let i = 0; i < u.length; i++) u[i] = (error[i] - dot(u, L[i])) / L[i][i];
  return dot(u, u);
}
const limit = -2 * Math.log(0.001); // 99.9th percentile for two degrees of freedom
function estimate(z, sigma, turn, check = null, gate = false) {
  if (
    !(sigma > 0 && Number.isFinite(sigma)) ||
    z.length < 2 ||
    z.some((p) => p.length !== 2 || !p.every(Number.isFinite))
  )
    throw Error("Invalid GPS sample");
  const d = turn ? 5 : 4,
    r = sigma ** 2;
  const out = z.slice(0, 2).map((p) => ({ prior: null, post: p.slice() }));
  function start(i) {
    const x = [...z[i], z[i][0] - z[i - 1][0], z[i][1] - z[i - 1][1]];
    if (turn) x.push(0);
    const P = matrix(d, (i, j) =>
      i === 4 || j === 4
        ? i === j
          ? (3.5 * rad) ** 2
          : 0
        : i % 2 === j % 2
          ? r * (i > 1 && j > 1 ? 2 : 1)
          : 0,
    );
    return { x, P };
  }
  let { x, P } = start(1);
  let skippedLast = false;
  // Independent random accelerations held for one interval. Extra rate random walk in the EKF.
  const Q = matrix(d, (i, j) =>
    i === 4 || j === 4
      ? i === j
        ? (1.65 * rad) ** 2
        : 0
      : i % 2 === j % 2
        ? 2.2 ** 2 * (i < 2 ? 0.5 : 1) * (j < 2 ? 0.5 : 1)
        : 0,
  );
  factor(P);
  for (let k = 2; k < z.length; k++) {
    const { y, F } = transition(x);
    const C = push(F, P);
    P = matrix(d, (i, j) => C[i][j] + Q[i][j]);
    x = y;
    factor(P);
    const { z: prior, H } = observe(y);
    const S2 = push(H, P);
    S2[0][0] += r;
    S2[1][1] += r;
    const nis = squaredDistance(
      prior.map((v, j) => z[k][j] - v),
      S2,
    );
    const rejected = gate && nis > limit;
    // Sequential scalar corrections are equivalent to one 2D update for diagonal R.
    if (!rejected)
      for (let q = 0; q < 2; q++) {
        const S = P[q][q] + r;
        const K = P.map((row) => dot(row, H[q]) / S);
        const innovation = z[k][q] - dot(x, H[q]);
        x = x.map((v, i) => v + K[i] * innovation);
        const J = matrix(d, (i, j) => Number(i === j) - K[i] * H[q][j]);
        const cov = push(J, P);
        P = matrix(d, (i, j) => 0.5 * (cov[i][j] + cov[j][i]) + r * K[i] * K[j]);
      }
    // Two consecutive failed checks end the segment. Start a fresh two-fix estimate.
    // Both failed innovation tests remain in the statistics, including the restart sample.
    const restart = rejected && skippedLast;
    if (restart) ({ x, P } = start(k));
    skippedLast = rejected && !restart;
    factor(P);
    if (!x.every(Number.isFinite) || !Number.isFinite(nis))
      throw Error("Invalid navigation result");
    if (check) check(x, P, k);
    out.push({ prior, post: x.slice(0, 2), state: x, cov: P, nis, rejected, restart });
  }
  return out;
}
