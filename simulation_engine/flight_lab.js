// Browser replay of our own light aircraft. No native packets, subscriptions or control outputs.
const rad = Math.PI / 180,
  V = 42,
  Hz = 20,
  END = 120;
const boundaries = [0, 16, 41, 53, 78, 106, 120];
function bank(t) {
  // Smooth 3 s roll-in and roll-out. Wings level at each chapter boundary.
  function hold(first, last, degrees) {
    const f = Math.min(1, Math.max(0, Math.min(t - first, last - t) / 3));
    return (degrees * rad * (1 - Math.cos(Math.PI * f))) / 2;
  }
  return hold(16, 41, -20) + hold(53, 78, 32) + hold(78, 92, -27) + hold(92, 106, 27);
}
function normalPair(seed) {
  let u = seed >>> 0;
  function uniform() {
    u = (u + 0x6d2b79f5) >>> 0;
    let v = Math.imul(u ^ (u >>> 15), 1 | u);
    v ^= v + Math.imul(v ^ (v >>> 7), 61 | v);
    return (((v ^ (v >>> 14)) >>> 0) + 0.5) / 4294967296;
  }
  return () => {
    const d = Math.sqrt(-2 * Math.log(uniform())),
      a = 2 * Math.PI * uniform();
    return [d * Math.cos(a), d * Math.sin(a)];
  };
}
// A second synthetic, level flight. The pilot's bank program is hidden from the estimators.
function pulse(t) {
  return t >= 78 && t < 106 ? -6.5 * Math.sin((2 * Math.PI * (t - 78)) / 14) : 0;
}
function regime(t) {
  if (t >= 53 && t < 78) return "Singer";
  if (t >= 78 && t < 106) return "Transient";
  if (t >= 19 && t < 38) return "CT";
  if (t >= 16 && t < 41) return "Roll";
  return "Uniform";
}
function fly(wind, mixed = false, airSeed = 303) {
  const states = [],
    dt = 1 / Hz,
    draw = normalPair(airSeed + 0x40000000);
  const tau = 2.5,
    rho = Math.exp(-dt / tau),
    sd = 0.45 * Math.sqrt(-Math.expm1((-2 * dt) / tau));
  let e = 0,
    n = 0,
    h = 53 * rad,
    speed = V,
    ae = 0,
    an = 0;
  for (let i = 0; i <= END * Hz; i++) {
    const t = i / Hz,
      singer = mixed && t >= 53 && t < 78;
    const lateral = (time) => (mixed && time >= 53 ? pulse(time) : 9.81 * Math.tan(bank(time)));
    const ve = speed * Math.sin(h),
      vn = speed * Math.cos(h);
    const ax = singer ? ae : lateral(t) * Math.cos(h),
      ay = singer ? an : -lateral(t) * Math.sin(h);
    const tilt = Math.atan((ax * Math.cos(h) - ay * Math.sin(h)) / 9.81);
    // State used only by the renderer and the offline scorer. Turn rate is over ground.
    const rate = (vn * ax - (ve + wind) * ay) / ((ve + wind) ** 2 + vn ** 2);
    states.push([e, n, h, tilt, speed, ve + wind, vn, rate]);
    if (singer) {
      // Exact OU acceleration draws. Integrate with constant acceleration over each 50 ms.
      e += (ve + wind + 0.5 * ae * dt) * dt;
      n += (vn + 0.5 * an * dt) * dt;
      const vx = ve + ae * dt,
        vy = vn + an * dt;
      h = Math.atan2(vx, vy);
      speed = Math.hypot(vx, vy);
      const [p, q] = draw();
      ae = rho * ae + sd * p;
      an = rho * an + sd * q;
    } else {
      const da = (lateral(t + 0.5 * dt) / speed) * dt;
      e += (speed * Math.sin(h + 0.5 * da) + wind) * dt;
      n += speed * Math.cos(h + 0.5 * da) * dt;
      h += da;
    }
  }
  return states;
}
function noisy(path, sigma, seed) {
  const draw = normalPair(seed);
  return Array.from({ length: END + 1 }, (_, i) => {
    const [x, y] = path[i * Hz],
      [a, b] = draw();
    return [x + sigma * a, y + sigma * b];
  });
}
