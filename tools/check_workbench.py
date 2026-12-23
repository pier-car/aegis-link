"""Reproduce the README table in Chromium with the standalone HTML and default controls."""
import math
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
# Sample counts and reference values are only for the JavaScript model.
REFERENCE = {
    668181: (3757, 8.59317, 1.62520),
    1: (3705, 8.60829, 1.76468),
    2: (4670, 8.64099, 1.72600),
    3: (4008, 8.67279, 1.83056),
}

MEASURE = """seed => {
  document.getElementById('inSeed').value = seed;
  resetSim();
  const raw = [], model = S.ekf, update = model.update;
  model.update = function(z, ...args) {
    if (S.t > 10) raw.push(Math.hypot(...S.r.map((v, k) => z[k] - v)));
    return update.call(this, z, ...args);
  };
  for (let i=0; i<8000 && !S.ended; i++) stepSim();
  const filtered = S.errP.filter((v, i) => S.T[i] > 10);
  if (!S.ended || S.nonfinite || S.rmseN !== raw.length || raw.length !== filtered.length ||
      S.orch.unmatched || S.orch.matched !== S.T.length) throw Error("incomplete trial");
  updateTiles();
  return {raw, filtered, rawSum: S.rawSum, sum: S.rmseSum};
}"""


def chart(raw, filtered):
    import matplotlib.pyplot as plt
    import numpy as np
    # Plot non-overlapping 1 s windows. Only the chart omits the fractional last second.
    def windows(errors):
        return 100 * np.sqrt(np.mean(np.array(errors[:len(errors)//100*100])
                                     .reshape(-1,100)**2, axis=1))
    fig, ax = plt.subplots(figsize=(11.5, 3.5), facecolor="#0e1b2b")
    fig.subplots_adjust(left=.07, bottom=.22, right=.97, top=.73)
    ax.set_facecolor("#0e1b2b")
    for errors, color, label in [(raw,"#ffb25d","Raw position"),
                                 (filtered,"#52dfc3","Kalman estimate")]:
        values = windows(errors)
        ax.plot(10.5 + np.arange(len(values)), values, lw=2.3, marker=".", color=color, label=label)
    ax.set(xlim=(10, 47), ylim=(0, 10.5), yticks=[0,2,4,6,8,10])
    ax.spines[:].set_visible(False)
    ax.tick_params(colors="#b9c9dd", length=0, pad=6)
    ax.grid(axis="y", alpha=.15)
    ax.set_xlabel("Simulated time (s)", color="#b9c9dd", labelpad=5)
    ax.legend(loc="center right", frameon=False, labelcolor="linecolor", ncol=2)
    fig.text(.065,.87,"3D position error", color="#eff6ff", size=19, weight="bold")
    fig.text(.066,.792,"RMSE in centimetres  /  one point per complete second",
             color="#b9c9dd", size=11)
    fig.text(.965,.87,"BROWSER MODEL     /     SEED 668181", ha="right", color="#52dfc3", size=10)
    path = ROOT/"docs/img/position-error.png"
    path.parent.mkdir(exist_ok=True)
    fig.savefig(path, dpi=145)
    plt.close(fig)


def check_history(page):
    """The timeline describes recorded decisions, even if the 3-sigma band is wide."""
    assert page.evaluate("""() => {
        const times = [1, 2, 3, 4, 5, 6];
        const accepted = [NaN, 0, NaN, NaN, 2, NaN];
        const rejected = [NaN, NaN, 7, 8, NaN, 9];
        const gap = gateHistory(times, accepted, rejected);
        return gap.last === 4 && gap.gaps.length === 2 &&
               gap.longest.start === 2 && gap.longest.end === 3 &&
               gap.longest.resumed === 5 && gap.open.start === 5 &&
               gap.open.resumed === null;
    }""")
    # Use a display fixture to check units, the warning and a subsequent acceptance.
    assert page.evaluate("""() => {
        const previous = S;
        try {
            S = {...previous, T: [1,2,3], t: 3, ended: false,
                 d2ok: [NaN,NaN,NaN], d2rej: [NaN,7,8]};
            const el = id => document.getElementById(id);
            if (renderHistory() !== 'rejected' || !el('historyNow').textContent.includes('2 consecutive')) return false;
            S.T.push(4); S.t=4; S.d2ok.push(0); S.d2rej.push(NaN);
            if (renderHistory() !== 'accepted' || !el('historyNote').textContent.includes('4.00 s')) return false;
            // Keep the full set of recorded samples when drawing all metric tiles.
            S = {...previous, rmseN: 1, rmseSum: 1200**2, rawSum: .08**2};
            updateTiles();
            return el('t_rmse').textContent === '1.20 km / 8.00 cm' &&
                   el('t_rmse').classList.contains('badc') && distanceLabel(32) === '32.00 m';
        } finally {
            S = previous;
            updateTiles();
        }
    }""")


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto((ROOT/"docs/index.html").as_uri())
        for seed, (n, raw, filtered) in REFERENCE.items():
            run = page.evaluate(MEASURE, seed)
            assert len(run["raw"]) == n
            for key, total, expected in [("raw","rawSum",raw), ("filtered","sum",filtered)]:
                ss = math.fsum(x*x for x in run[key])
                assert math.isclose(ss, run[total], rel_tol=1e-10)
                assert abs(100*math.sqrt(ss/n) - expected) < .001
            print(seed, n, "%.2f cm" % (100*math.sqrt(run["rawSum"]/n)),
                  "%.2f cm" % (100*math.sqrt(run["sum"]/n)),
                  "%.1f%%" % (100*(1-math.sqrt(run["sum"]/run["rawSum"]))))
            if seed == 668181 and "--chart" in sys.argv:
                chart(run["raw"], run["filtered"])
        check_history(page)
        page.select_option("#selClock", "37")
        assert page.evaluate("() => {stepSim(); return S.orch.unmatched===1 && S.orch.matched===0}")
        page.select_option("#selClock", "0")
        assert page.evaluate("() => {stepSim(); return S.orch.matched===1 && S.orch.unmatched===0}")
        page.click("#btnSampleIR")
        assert "SNR" in page.inner_text("#decOut") and "valid:" in page.inner_text("#decOut")
        page.click("#btnBad")
        assert "non-finite" in page.inner_text("#decOut") and "schema_version" in page.inner_text("#decOut")
        page.click("#btnReset")
        assert page.evaluate("S.rmseN === 0 && S.rawSum === 0")
        assert page.get_attribute("#history", "data-state") == "idle"
        assert not page.locator("#t_rmse.badc").count()
        page.locator("summary").click()
        for width in (320,390,640,1024,1280):
            page.set_viewport_size({"width":width, "height":800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
