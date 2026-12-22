# Paired Monte Carlo on steady-glide logs. All speeds and sink rates in m/s.
using Random, Libdl, Test

const S0, V0 = 0.66, 23.0
const LEVELS = [21, 23, 26, 29, 33, 37]
const N = 180
const TAU, SD_AIR, SD_INSTRUMENT = 12.0, 0.21, 0.07
const TIMES = [k + 15 * (k ÷ 15) for k in 0:N-1]
const DECAY = exp.(-diff(TIMES) ./ TAU)
const DIFFUSION = SD_AIR .* sqrt.(1 .- DECAY.^2)

function polar(v, smin, vmin)
    r = v / vmin
    return smin * (r^3 + 3/r) / 4
end

# Native code sees only a dense matrix of onboard observations.
function fit!(fn, obs::Matrix{Float64}, out::Array{Float64,3})
    size(obs) == (4,N) && size(out) == (10,3,N) || error("Incorrect array layout")
    ccall(fn, Cint, (Ptr{Cdouble},Csize_t,Ptr{Cdouble},Csize_t),
          obs, length(obs), out, length(out))
end

function checks(lib, fn)
    @test polar(V0,S0,V0) ≈ S0
    @test all(polar(v,S0,V0) >= S0 for v in 15:0.1:42)
    @test abs(polar(V0+0.001,S0,V0)-polar(V0-0.001,S0,V0)) < 1e-10
    @test ccall(dlsym(lib,:check_polar),Cint,()) == 0
    obs = zeros(4,N)
    out = zeros(10,3,N)
    obs[1,:] .= TIMES
    obs[2,:] .= 26
    @test fit!(fn,obs,out) == 4  # empty record
    obs[3,:] .= 1
    obs[4,:] .= .67
    @test fit!(fn,obs,out) == 0
    @test_throws ErrorException fit!(fn,obs[:,1:end-1],out)
    for (row,bad) in ((1,0.), (2,-2.), (3,2.), (4,NaN))
        broken = copy(obs)
        broken[row,2] = bad
        @test fit!(fn,broken,out) == 2
    end
end

# L is the lower Cholesky factor already computed for the covariance check.
# Solve L*y = (estimate - truth) one row at a time. NEES = y'y.
function scores!(dest, states, m, truth1, truth2, air, offset, count)
    nees, nis = 0., 0.
    for k in 1:N
        y1 = (states[1,m,k] - truth1) / states[4,m,k]
        y2 = (states[2,m,k] - truth2 - states[5,m,k]*y1) / states[6,m,k]
        y3 = (states[3,m,k] - (air[k]+offset) - states[7,m,k]*y1 -
              states[8,m,k]*y2) / states[9,m,k]
        nees += y1*y1 + y2*y2 + y3*y3
        nis += max(0.,states[10,m,k])
    end
    # Save the final 2-D marginal and two within-trial diagnostics per method.
    pos = 5 + (m-1)*7
    dest[pos+1:pos+7] .= (states[1,m,N], states[2,m,N], states[4,m,N],
                           states[5,m,N], states[6,m,N], nis/count, nees/N)
end

function trial!(batch, idx, trial, seed, fn, obs, states, folder, last)
    # Stream numbers and trial IDs reproduce the original 300 trials at seed 0.
    rng(i) = Xoshiro(1_000_000*seed + 100_000*i + trial)
    smin = S0 * exp(0.14 * randn(rng(1)))
    vmin = V0 * exp(0.065 * randn(rng(2)))
    order = rng(3)
    levels = vcat(shuffle(order,LEVELS),shuffle(order,LEVELS))
    gust, noise, draw = randn(rng(4),N), randn(rng(5),N), rand(rng(6),N)
    air = Vector{Float64}(undef,N)
    air[1] = SD_AIR * gust[1]
    obs[1,:] .= TIMES
    obs[3,:] .= draw .>= 0.12
    count = sum(@view obs[3,:])
    for k in 2:N
        air[k] = DECAY[k-1]*air[k-1] + DIFFUSION[k-1]*gust[k]
    end
    for scenario in 0:2
        offset = scenario == 2 ? 0.18 : 0.0
        for k in 1:N
            v = scenario == 1 ? 26 : levels[cld(k,15)]
            obs[2,k] = v
            z = polar(v,smin,vmin) - (air[k]+offset) + SD_INSTRUMENT*noise[k]
            obs[4,k] = obs[3,k] == 1 ? z : 0.
        end
        rc = fit!(fn,obs,states)
        rc == 0 || error("Estimator failed at trial $trial case $scenario (code $rc)")
        dest = @view batch[:,scenario+1,idx]
        dest[1:5] .= (trial,scenario,smin,vmin,count)
        for m in 1:3
            a,b = m==1 ? (smin/4*(23/vmin)^3, .75*smin*vmin/23) :
                         (log(smin/S0),log(vmin/V0))
            scores!(dest,states,m,a,b,air,offset,count)
        end
        if trial <= 3 || trial == last
            open(joinpath(folder,"sample-$(trial)-$(scenario).bin"),"w") do io
                write(io,obs,air .+ offset,states)
            end
        end
    end
end

function experiment(folder, trials, seed, libpath)
    1 <= trials <= 100_000 || error("Trial count out of range")
    0 <= seed <= 1_000_000_000 || error("Seed out of range")
    lib = dlopen(libpath)
    fn = dlsym(lib,:fit_polar)
    checks(lib,fn)
    buffers = [(zeros(4,N),zeros(10,3,N)) for _ in 1:Threads.nthreads()]
    chunk = 256
    open(joinpath(folder,"summary.bin"),"w") do io
        for first in 1:chunk:trials
            n = min(trials-first+1,chunk)
            batch = Array{Float64}(undef,26,3,n)
            Threads.@threads :static for i in 1:n
                obs,states = buffers[Threads.threadid()]
                trial!(batch,i,first+i-1,seed,fn,obs,states,folder,trials)
            end
            # Always serialize in trial order, irrespective of scheduling.
            write(io,batch)
        end
    end
    dlclose(lib)
end

if abspath(PROGRAM_FILE) == @__FILE__
    experiment(ARGS[1], parse(Int,ARGS[2]), parse(Int,ARGS[3]), ARGS[4])
end
