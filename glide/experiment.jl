# Synthetic steady-glide observations. No flight position or navigation data.
using Random, Test

const S0, V0 = 0.66, 23.0
const LEVELS = [21, 23, 26, 29, 33, 37]
const N = 180
const TAU, SD_AIR, SD_INSTRUMENT = 12.0, 0.21, 0.07

# Positive sink relative to the air. Speed and sink are expressed in m/s.
function polar(v, smin, vmin)
    r = v / vmin
    return smin * (r^3 + 3/r) / 4
end

function experiment(folder, trials)
    mkpath(folder)
    open(joinpath(folder,"truth.csv"),"w") do truth
        open(joinpath(folder,"samples.txt"),"w") do obs
            println(truth,"scenario,trial,k,smin,vmin,air")
            for trial in 1:trials
                # Separate streams, paired across conditions within each trial.
                rng(i) = Xoshiro(100_000 * i + trial)
                smin = S0 * exp(0.14 * randn(rng(1)))
                vmin = V0 * exp(0.065 * randn(rng(2)))
                order = rng(3)
                levels = vcat(shuffle(order, LEVELS), shuffle(order, LEVELS))
                gust, noise, missingdraw = randn(rng(4),N), randn(rng(5),N), rand(rng(6),N)
                for scenario in 0:2
                    air = SD_AIR * gust[1]
                    t = 0
                    for k in 1:N
                        # Sample 15 steady seconds per leg. Speed transitions are unobserved.
                        if k > 1
                            dt = (k-1)%15 == 0 ? 16 : 1
                            t += dt
                            a = exp(-dt / TAU)
                            air = a * air + SD_AIR * sqrt(1-a^2) * gust[k]
                        end
                        v = scenario == 1 ? 26 : levels[cld(k,15)]
                        w = air + (scenario == 2 ? 0.18 : 0.0)
                        z = polar(v, smin, vmin) - w + SD_INSTRUMENT * noise[k]
                        ok = missingdraw[k] >= 0.12
                        # Withheld measurements never reach the estimators.
                        println(obs, join((scenario,trial,k,t,v,Int(ok),ok ? z : 0.0),' '))
                        println(truth, join((scenario,trial,k,smin,vmin,w),','))
                    end
                end
            end
        end
    end
end

if abspath(PROGRAM_FILE) == @__FILE__
    @test polar(V0,S0,V0) ≈ S0
    @test all(polar(v,S0,V0) >= S0 for v in 15:0.1:42)
    @test abs(polar(V0+0.001,S0,V0)-polar(V0-0.001,S0,V0)) < 1e-10
    trials = parse(Int,ARGS[2])
    1 <= trials <= 10000 || error("Trial count out of range")
    experiment(ARGS[1],trials)
end
