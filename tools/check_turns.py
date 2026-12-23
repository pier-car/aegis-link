"""Cross-check the standalone Flight Lab page with an independent Python implementation."""

import argparse
import math
import os
from pathlib import Path

import numpy as np
from playwright.sync_api import sync_playwright


def advance(x):
    """One second in the horizontal plane. Use a complex rotation and midpoint direction."""
    p = complex(*x[:2])
    v = complex(*x[2:4])
    omega = x[4] if len(x) == 5 else 0
    p += v * np.sinc(omega / (2 * np.pi)) * np.exp(-0.5j * omega)
    v *= np.exp(-1j * omega)
    return np.array([p.real, p.imag, v.real, v.imag, omega])[: len(x)]


def derivative(x):
    eps = 1e-5
    return np.column_stack(
        [(advance(x + d) - advance(x - d)) / (2 * eps) for d in eps * np.eye(len(x))]
    )


def reference(fixes, sigma, d, gate=False):
    """Independent 2-D batch measurement update with a numerical transition Jacobian."""
    r = np.eye(2) * sigma**2
    state = np.r_[fixes[1], fixes[1] - fixes[0], 0.0][:d]
    p = np.zeros((d, d))
    p[:4, :4] = np.block([[r, r], [r, 2 * r]])
    g = np.zeros((d, 2))
    g[:2] = 0.5 * np.eye(2)
    g[2:4] = np.eye(2)
    q = 2.2**2 * g @ g.T
    if d == 5:
        p[4, 4] = np.deg2rad(3.5) ** 2
        q[4, 4] = np.deg2rad(1.65) ** 2
    h = np.eye(d)[:2]
    p0 = p.copy()
    failed = False
    for i, fix in enumerate(fixes[2:], 2):
        f = derivative(state)
        p = f @ p @ f.T + q
        pred = advance(state)
        innovation = fix - h @ pred
        s = h @ p @ h.T + r
        nis = innovation @ np.linalg.solve(s, innovation)
        reject = bool(gate and nis > 13.815510557964274)
        reset = reject and failed
        if reset:
            state = np.r_[fix, fix - fixes[i - 1], 0.0][:d]
            p = p0.copy()
        elif reject:
            state = pred
        else:
            k = np.linalg.solve(s, h @ p).T
            state = pred + k @ innovation
            p = (np.eye(d) - k @ h) @ p
            p = (p + p.T) / 2
        failed = reject and not reset
        yield pred, state, p, nis, reject, reset


def check_page(page):
    # Straight flight, both turn directions, and the zero-rate limit.
    for rate in [0.0, 1e-8, -0.00199, 0.002, -0.14, 0.3]:
        x = np.array([31.0, 102.0, 27.0, -37.0, rate])
        result = page.evaluate("x=>Flight.transition(x)", x.tolist())
        np.testing.assert_allclose(result["y"], advance(x), atol=1e-10, rtol=0)
        np.testing.assert_allclose(result["F"], derivative(x), atol=2e-7, rtol=0)
    for seed, sigma, wind in [(17, 9, 0), (18, 4, 6), (50, 18, 0)]:
        result = page.evaluate(
            """params=>{
          const d=Flight.run(...params), z=d.samples.map(r=>r.post[2]);
          const cov=[[],[]];
          for(let m=0;m<2;m++){
            const seq=Flight.estimate(z,d.sigma,!!m,(x,P)=>cov[m].push(P));
            const test=z.map(p=>p.slice());
            test[63][0]+=100;
            const changed=Flight.estimate(test,d.sigma,!!m);
            if(JSON.stringify(seq.slice(0,63))!==JSON.stringify(changed.slice(0,63)) ||
               JSON.stringify(seq[63].prior)!==JSON.stringify(changed[63].prior) ||
               JSON.stringify(seq[63].post)===JSON.stringify(changed[63].post))
               throw Error('Causality failure');
          }
          return {z,cov,rows:d.samples,truth:d.path.filter((_,k)=>k%20===0),
             air:Flight.fly(0).filter((_,k)=>k%20===0),
             rms:Flight.rmse(d,'ec'),parts:Flight.boundaries.slice(0,-1).map((_,k)=>Flight.rmse(d,'ec',k))};
        }""",
            [seed, sigma, wind],
        )
        pos = np.asarray(result["truth"])[:, :2]
        delta = pos - np.asarray(result["air"])[:, :2]
        np.testing.assert_allclose(delta[:, 0], np.arange(121) * wind, atol=1e-8)
        np.testing.assert_allclose(delta[:, 1], 0, atol=1e-8)
        z = np.asarray(result["z"])
        assert len(z) == 121
        for m, dim in enumerate((4, 5)):
            cov = np.asarray(result["cov"][m])
            np.linalg.cholesky(cov)
            for i, (prior, post, p, *_) in enumerate(reference(z, sigma, dim), 2):
                row = result["rows"][i]
                np.testing.assert_allclose(
                    row["prior"][m], prior[:2], atol=5e-5, rtol=0
                )
                np.testing.assert_allclose(row["post"][m], post[:2], atol=5e-5, rtol=0)
                np.testing.assert_allclose(cov[i - 2], p, atol=2e-4, rtol=0)
        for stage, key in [("post", "ec"), ("prior", "ep")]:
            err = np.array([r[stage] for r in result["rows"][2:]]) - pos[2:, None, :]
            distance = np.linalg.norm(err, axis=2)
            np.testing.assert_allclose(
                distance, [r[key] for r in result["rows"][2:]], atol=1e-10
            )
            if stage == "post":
                np.testing.assert_allclose(
                    np.sqrt(np.mean(distance**2, axis=0)), result["rms"]
                )
                for numbers, lo, hi in zip(
                    result["parts"],
                    [2, 16, 41, 53, 78, 106],
                    [16, 41, 53, 78, 106, 121],
                ):
                    np.testing.assert_allclose(
                        np.sqrt(np.mean(distance[lo - 2 : hi - 2] ** 2, axis=0)),
                        numbers,
                    )
        print(
            f"Series {seed}, sigma {sigma}, wind {wind}. RMSE in metres [KF, EKF, GPS]",
            np.round(result["rms"], 3),
        )
    assert page.evaluate(
        "Flight.run().samples[63].ec[1] < Flight.run().samples[63].ec[0]"
    )
    assert page.evaluate(
        "Flight.run().samples[66].ec[1] > Flight.run().samples[66].ec[0]"
    )


def validate_regimes(page):
    # Test the state-dependent transition and the linear position map separately.
    for rate in [-0.11, 0.0, 0.18]:
        x = np.array([3.0, 12.0, -41.0, 27.0, rate])
        for d in (4, 5):
            H = page.evaluate("x=>Flight.observe(x).H", x[:d].tolist())
            eps = 1e-5
            values = page.evaluate(
                "xs=>xs.map(x=>Flight.observe(x).z)",
                [
                    (x[:d] + sign * h).tolist()
                    for sign in [1, -1]
                    for h in np.eye(d) * eps
                ],
            )
            numeric = (np.array(values[:d]) - np.array(values[d:])).T / (2 * eps)
            np.testing.assert_allclose(H, numeric, atol=1e-9, rtol=0)
    checks = page.evaluate("""()=>{
        let rejected=0;
        for(const m of [[[1,2],[0,1]],[[1,2],[2,1]],[[1,0],[0,NaN]]]){
           try{Flight.factor(m)}catch(e){rejected++}
        }
        const d=Flight.run(17,9,0,true,true);
        const z=d.samples.map(r=>r.post[2].slice());
        z[10][0]+=500;
        const gate=[false,true].every(turn=>{
           const a=Flight.estimate(z,9,turn,null,true);
           const b=Flight.estimate(z,9,turn,null,false);
           return a[10].rejected&&!a[10].restart&&!b[10].rejected&&a[10].nis>Flight.limit&&
             a[10].post.every((x,j)=>x===a[10].prior[j])&&!a[11].rejected;
        });
        return [rejected,gate,JSON.stringify(d)===JSON.stringify(Flight.run(17,9,0,true,true)),
          JSON.stringify(d.path)===JSON.stringify(Flight.run(18,9,0,true,true).path)];
    }""")
    assert checks == [3, True, True, True], checks
    restarts = 0
    for series, air_seed, enabled in [(17, 303, True), (2, 304, True), (2, 304, False)]:
        raw = page.evaluate(
            """args=>{
          const d=Flight.run(...args),z=d.samples.map(r=>r.post[2]);
          return {rows:d.samples,truth:d.path.filter((v,i)=>i%20===0),
             groups:Flight.breakdown(d),filters:[false,true].map(turn=>Flight.estimate(z,9,turn,null,d.gate))};
        }""",
            [series, 9, 0, True, enabled, air_seed],
        )
        actual = np.asarray(raw["truth"])
        assert actual.shape == (121, 8)
        np.testing.assert_allclose(actual[2:16, 7], 0, atol=1e-14)
        np.testing.assert_allclose(
            actual[19:38, 7], -9.81 * math.tan(math.radians(20)) / 42, atol=1e-12
        )
        assert np.ptp(actual[53:78, 4]) > 0.1
        assert np.max(np.abs(actual[78:106, 7] * actual[78:106, 4])) > 6.0
        fixes = np.array([r["post"][2] for r in raw["rows"]])
        for m, d in enumerate([4, 5]):
            for k, (prior, post, p, stat, skip, restart) in enumerate(
                reference(fixes, 9, d, enabled), 2
            ):
                js = raw["filters"][m][k]
                row = raw["rows"][k]["diagnostics"][m]
                assert skip == js["rejected"] == row["rejected"]
                assert restart == js["restart"] == row["restart"]
                restarts += int(restart)
                np.testing.assert_allclose(js["prior"], prior[:2], atol=5e-5, rtol=0)
                np.testing.assert_allclose(js["state"], post, atol=5e-5, rtol=0)
                np.testing.assert_allclose(js["cov"], p, atol=2e-4, rtol=0)
                np.linalg.cholesky(js["cov"])
                truth = actual[k, [0, 1, 5, 6, 7]][:d]
                err = post - truth
                nees = err @ np.linalg.solve(p, err)
                xy = err[:2] @ np.linalg.solve(p[:2, :2], err[:2])
                np.testing.assert_allclose(
                    [row["nis"], row["nees"], row["posNees"]],
                    [stat, nees, xy],
                    atol=2e-4,
                    rtol=2e-5,
                )
        for g in raw["groups"]:

            def group(k):
                if 53 <= k < 78:
                    return "Singer"
                if 78 <= k < 106:
                    return "Transient"
                if 19 <= k < 38:
                    return "CT"
                return "Roll" if 16 <= k < 41 else "Uniform"

            rows = [
                r for k, r in enumerate(raw["rows"]) if k >= 2 and group(k) == g["name"]
            ]
            assert g["n"] == len(rows)
            for m, stats in enumerate(g["stats"]):
                assert math.isclose(
                    stats["rmse"], math.sqrt(np.mean([r["ec"][m] ** 2 for r in rows]))
                )
                for key in ["nees", "posNees", "nis"]:
                    assert math.isclose(
                        stats[key], np.mean([r["diagnostics"][m][key] for r in rows])
                    )
                for key, source in [("skips", "rejected"), ("resets", "restart")]:
                    assert stats[key] == sum(r["diagnostics"][m][source] for r in rows)
    assert restarts > 0
    print(
        "Mixed-flight checks passed, including a rejected GPS outlier and a two-fix restart."
    )


def sweep(page):
    # Equal sample count per regime across series, so pool squared errors before taking roots.
    print(
        "64 paired synthetic flights, 9 m per axis, no wind. NIS includes rejected observations."
    )
    for gate in (False, True):
        runs = page.evaluate(
            """gate=>Array.from({length:64},(_,i)=>
            Flight.breakdown(Flight.run(1+i,9,0,true,gate,303+i)))""",
            gate,
        )
        assert len(runs) == 64
        print("Gate", gate)
        print(
            "Regime     Model   N   GPS_RMSE    RMSE     NEES   NEES_xy      NIS  skips resets"
        )
        for j, g in enumerate(runs[0]):
            group = [rows[j] for rows in runs]
            n = sum(s["n"] for s in group)
            assert all(s["n"] == g["n"] for s in group)
            gps = math.sqrt(np.mean([s["gps"] ** 2 for s in group]))
            for m, name in enumerate(("KF", "EKF")):
                stats = [s["stats"][m] for s in group]
                rms = math.sqrt(np.mean([s["rmse"] ** 2 for s in stats]))
                means = [
                    np.mean([s[key] for s in stats])
                    for key in ("nees", "posNees", "nis")
                ]
                skips, resets = [
                    sum(s[key] for s in stats) for key in ("skips", "resets")
                ]
                assert np.isfinite([rms, gps, *means]).all() and (
                    gate or skips == resets == 0
                )
                print(
                    f"{g['name']:10s} {name:4s} {n:5d} {gps:9.3f} {rms:8.3f}",
                    *(f"{x:8.3f}" for x in means),
                    f"{skips:5d} {resets:6d}",
                )


def check_replay(page, url):
    """A button must show the recorded post-fix error at the selected second."""
    for lang in ("it", "en"):
        page.goto(f"{url}?example=gps&lang={lang}")
        assert page.evaluate("idx() === 96 && data.seed === 2 && data.airSeed === 304")
        buttons = page.locator("#reviewSteps button")
        assert buttons.count() == 4
        for i, status in enumerate(("skip", "restart", "accept", "accept")):
            button = buttons.nth(i)
            assert button.get_attribute("data-state") == status
            page.click("#before")
            assert not page.locator("#reviewSteps [aria-pressed=true]").count()
            button.click()
            assert button.get_attribute("aria-pressed") == "true"
            assert page.evaluate(
                """k => idx() === k && after && !playing &&
                   document.querySelector('#reviewSteps [aria-pressed=true] b').textContent
                    === fmt(data.samples[k].ec[1]) + ' m'""",
                i + 96,
            )
        page.click("#gate")
        assert page.evaluate("data.airSeed === 304 && $('sampleReview').hidden")
        page.click("#default")
        assert page.evaluate("data.airSeed === 303 && idx() === 29 && !data.mixed")


def check_controls(page, url):
    """Both layouts show the same phase, timing and selection as the chart."""
    for width, lang, rows, title in (
        (390, "it", "#compact", "Rollio"),
        (1280, "en", "#regimeBody", "Roll"),
    ):
        page.set_viewport_size({"width": width, "height": 850})
        page.goto(f"{url}?scenario=regimes&lang={lang}&view=zoom&stage=prior&t=18")
        assert page.evaluate("!after && idx()===18")
        button = page.locator(rows + " button").nth(1)
        button.click()
        assert button.get_attribute("aria-current") == "true"
        assert page.locator("#phase").inner_text() == title
        assert page.locator("#after").get_attribute("aria-pressed") == "true"
        assert "16–40 s" in page.locator("#scoreLine").inner_text()
        assert page.evaluate(
            "after && idx()===18 && document.documentElement.scrollWidth <= innerWidth"
        )
        # No movement relative to a fixed observation between two 1 Hz fixes.
        assert page.evaluate("""() => {
            const frame = () => $('scene').toDataURL();
            const start = frame();
            t = 18.75; show();
            const held = frame() === start;
            seek(19);
            return held && frame() !== start;
        }""")
        assert (
            page.locator(rows + " button").nth(2).get_attribute("aria-current")
            == "true"
        )
        page.click("#compareAll")
        assert "2–120 s" in page.locator("#scoreLine").inner_text()
        chart = page.locator("#chart")
        for key, second in (("Home", "0"), ("ArrowRight", "1"), ("End", "120")):
            chart.press(key)
            assert chart.get_attribute("aria-valuenow") == second
            assert page.locator("#scrub").input_value() == second
        assert page.locator("#next").is_disabled()


def verify_bundle(target, sync):
    begin = "// BEGIN GENERATED FLIGHT MODEL\n"
    end = "// END GENERATED FLIGHT MODEL"
    base = Path(__file__).resolve().parents[1]
    src = "".join(
        (base / p / "flight_lab.js").read_text(encoding="utf-8")
        for p in ["simulation_engine", "tracking_system"]
    )
    page = target.read_text(encoding="utf-8")
    left, body = page.split(begin)
    old, right = body.split(end)
    if sync:
        target.write_text(left + begin + src + end + right, encoding="utf-8")
    elif old != src:
        raise ValueError(
            "Embedded sources differ. Run python tools/check_turns.py --sync"
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(
            "Verification requires Python assertions. Remove -O and PYTHONOPTIMIZE."
        )
    default = Path(__file__).resolve().parents[1] / "docs/turns/index.html"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("page", type=Path, default=default, nargs="?")
    parser.add_argument(
        "--sync",
        action="store_true",
        help="refresh the embedded JS from the two model sources",
    )
    parser.add_argument(
        "--sweep", action="store_true", help="report 64 paired GPS series by regime"
    )
    args = parser.parse_args()
    target = args.page
    verify_bundle(target, args.sync)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM"),
            args=["--disable-gpu", "--disable-software-rasterizer"],
        )
        tab = browser.new_page(offline=True)
        tab.set_default_timeout(10000)
        errors = []
        tab.on("pageerror", lambda e: errors.append(str(e)))
        tab.goto(target.resolve().as_uri())
        check_page(tab)
        validate_regimes(tab)
        if args.sweep:
            sweep(tab)
        check_replay(tab, target.resolve().as_uri())
        check_controls(tab, target.resolve().as_uri())
        assert not errors, errors
        print(
            "Motion, Jacobian, measurements, predictions, updates and phase scores verified."
        )
        browser.close()
