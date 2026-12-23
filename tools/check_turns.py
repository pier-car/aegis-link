"""Cross-check the standalone Flight Lab page with an independent Python implementation."""
import math
import os
from pathlib import Path
import sys

import numpy as np
from playwright.sync_api import sync_playwright


def advance(x):
    """One second in the horizontal plane. Use a complex rotation and midpoint direction."""
    p = complex(*x[:2])
    v = complex(*x[2:4])
    omega = x[4] if len(x) == 5 else 0
    p += v * np.sinc(omega / (2 * np.pi)) * np.exp(-0.5j * omega)
    v *= np.exp(-1j * omega)
    return np.array([p.real, p.imag, v.real, v.imag, omega])[:len(x)]


def derivative(x):
    eps = 1e-5
    return np.column_stack([(advance(x+d) - advance(x-d))/(2*eps) for d in eps*np.eye(len(x))])


def reference(fixes, sigma, d):
    """Independent 2-D batch measurement update with a numerical transition Jacobian."""
    r = np.eye(2) * sigma**2
    state = np.r_[fixes[1], fixes[1]-fixes[0], 0.][:d]
    p = np.zeros((d, d))
    p[:4, :4] = np.block([[r, r], [r, 2*r]])
    g = np.zeros((d, 2))
    g[:2] = 0.5*np.eye(2)
    g[2:4] = np.eye(2)
    q = 2.2**2 * g@g.T
    if d == 5:
        p[4, 4] = np.deg2rad(3.5)**2
        q[4, 4] = np.deg2rad(1.65)**2
    h = np.eye(d)[:2]
    for fix in fixes[2:]:
        f = derivative(state)
        p = f@p@f.T + q
        pred = advance(state)
        k = np.linalg.solve(h@p@h.T+r, h@p).T
        state = pred + k@(fix-h@pred)
        p = (np.eye(d)-k@h)@p
        p = (p+p.T)/2
        yield pred[:2], state[:2], p


def check_page(page):
    # Straight flight, both turn directions, and the zero-rate limit.
    for rate in [0., 1e-8, -.00199, .002, -.14, .3]:
        x = np.array([31., 102., 27., -37., rate])
        result = page.evaluate("x=>Flight.transition(x)", x.tolist())
        np.testing.assert_allclose(result["y"], advance(x), atol=1e-10, rtol=0)
        np.testing.assert_allclose(result["F"], derivative(x), atol=2e-7, rtol=0)
    for seed, sigma, wind in [(17, 9, 0), (18, 4, 6), (50, 18, 0)]:
        result = page.evaluate("""params=>{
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
        }""", [seed, sigma, wind])
        pos = np.asarray(result["truth"])[:, :2]
        delta = pos - np.asarray(result["air"])[:, :2]
        np.testing.assert_allclose(delta[:, 0], np.arange(121)*wind, atol=1e-8)
        np.testing.assert_allclose(delta[:, 1], 0, atol=1e-8)
        z = np.asarray(result["z"])
        assert len(z) == 121
        for m, dim in enumerate((4, 5)):
            cov = np.asarray(result['cov'][m])
            np.linalg.cholesky(cov)
            for i, (prior, post, p) in enumerate(reference(z, sigma, dim), 2):
                row = result['rows'][i]
                np.testing.assert_allclose(row['prior'][m], prior, atol=5e-5, rtol=0)
                np.testing.assert_allclose(row['post'][m], post, atol=5e-5, rtol=0)
                np.testing.assert_allclose(cov[i-2], p, atol=2e-4, rtol=0)
        for stage, key in [('post', 'ec'), ('prior', 'ep')]:
            err = np.array([r[stage] for r in result['rows'][2:]]) - pos[2:, None, :]
            distance = np.linalg.norm(err, axis=2)
            np.testing.assert_allclose(distance, [r[key] for r in result['rows'][2:]], atol=1e-10)
            if stage == 'post':
                np.testing.assert_allclose(np.sqrt(np.mean(distance**2, axis=0)), result['rms'])
                for numbers, lo, hi in zip(result['parts'], [2,16,41,53,78,106], [16,41,53,78,106,121]):
                    np.testing.assert_allclose(np.sqrt(np.mean(distance[lo-2:hi-2]**2,axis=0)), numbers)
        print(f"Series {seed}, sigma {sigma}, wind {wind}. RMSE in metres [KF, EKF, GPS]",
              np.round(result['rms'], 3))
    assert page.evaluate("Flight.run().samples[63].ec[1] < Flight.run().samples[63].ec[0]")
    assert page.evaluate("Flight.run().samples[66].ec[1] > Flight.run().samples[66].ec[0]")


if __name__ == '__main__':
    default = Path(__file__).resolve().parents[1]/'docs/turns/index.html'
    target = Path(sys.argv[1]) if len(sys.argv)>1 else default
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM'),
                                     args=['--disable-gpu', '--disable-software-rasterizer'])
        tab = browser.new_page()
        errors = []
        tab.on('pageerror', lambda e: errors.append(str(e)))
        tab.goto(target.resolve().as_uri())
        check_page(tab)
        assert not errors, errors
        print("Motion, Jacobian, measurements, predictions, updates and phase scores verified.")
        browser.close()
