################################################################################
#  AEGIS-LINK :: simulation_engine/main.jl
# ------------------------------------------------------------------------------
#  Illustrative model of a single ballistic point mass immersed
#  in a turbulent atmosphere. The dynamics are formulated as a system of
#  Stochastic Differential Equations (SDEs):
#
#      dr  = v dt
#      dv  = (a_cmd(t) - g e_z + W) dt                (W = wind-induced acceleration)
#      dW  = -theta * W dt + sigma_w dB(t)     (Ornstein-Uhlenbeck, "colored noise")
#
#  W is a synthetic correlated acceleration, not a meteorological forecast.
#  State vector layout (9D internally, 6D published):
#      x = [ r_x r_y r_z | v_x v_y v_z | W_x W_y W_z ]
#
#  Integration uses SOSRI. Output uses the 128-byte layout in shared/messages.h.
using ZMQ
using StaticArrays
using DifferentialEquations
using StochasticDiffEq: SOSRI
using Random
using Printf
using Dates

# ---------------------------------------------------------------------------
#  TrackPacket binary layout (mirrors shared/messages.h, 128 bytes total)
# ---------------------------------------------------------------------------
const SCHEMA_VERSION   = UInt16(1)
const PRODUCER_SIM     = UInt32(1)
const FLAG_NONE        = UInt16(0)
const PACKET_NBYTES    = 128

"""
    pack_track_packet!(buf, pkt_id, ts_ns, state6, covdiag6; flags=0)

Write a 128-byte TrackPacket into the preallocated `buf::Vector{UInt8}`.
The struct layout is:

    [0:4)    UInt32 packet_id
    [4:8)    UInt32 producer_id
    [8:16)   UInt64 timestamp_ns
    [16:64)  6 × Float64 state
    [64:112) 6 × Float64 cov_diag
    [112:114) UInt16 schema_version
    [114:116) UInt16 flags
    [116:128) 12 bytes padding (zeroed)
"""
function pack_track_packet!(buf::Vector{UInt8}, pkt_id::UInt32, ts_ns::UInt64,
                            state6::SVector{6,Float64}, covdiag6::SVector{6,Float64};
                            flags::UInt16 = FLAG_NONE)
    @assert length(buf) == PACKET_NBYTES
    fill!(buf, 0x00)
    GC.@preserve buf begin
        p = pointer(buf)
        unsafe_store!(Ptr{UInt32}(p + 0),  pkt_id)
        unsafe_store!(Ptr{UInt32}(p + 4),  PRODUCER_SIM)
        unsafe_store!(Ptr{UInt64}(p + 8),  ts_ns)
        for i in 1:6
            unsafe_store!(Ptr{Float64}(p + 16 + (i-1)*8), state6[i])
            unsafe_store!(Ptr{Float64}(p + 64 + (i-1)*8), covdiag6[i])
        end
        unsafe_store!(Ptr{UInt16}(p + 112), SCHEMA_VERSION)
        unsafe_store!(Ptr{UInt16}(p + 114), flags)
    end
    return buf
end

# ---------------------------------------------------------------------------
#  Physics: SDE drift & diffusion (in-place, allocation-free)
# ---------------------------------------------------------------------------
# Parameters bag (immutable, stack-friendly).
struct SimParams
    theta::Float64        # OU mean-reversion rate         [1/s]   (=> tau = 1/theta)
    sigma_w::Float64      # OU diffusion (gust intensity) [m/s^2 / sqrt(s)]
    g::Float64            # gravity                       [m/s^2]
    a_cmd::SVector{3,Float64}  # commanded acceleration   [m/s^2]
end

"Drift f(x,p,t): deterministic part of the SDE."
function drift!(du, u, p::SimParams, t)
    # u = [r(3), v(3), W(3)]
    @inbounds begin
        du[1] = u[4];  du[2] = u[5];  du[3] = u[6]                       # dr/dt = v
        du[4] = p.a_cmd[1] + u[7]                                         # dv/dt = a_cmd + W
        du[5] = p.a_cmd[2] + u[8]
        du[6] = p.a_cmd[3] + u[9] - p.g                                   # +gravity on z
        du[7] = -p.theta * u[7]                                           # OU mean-reversion
        du[8] = -p.theta * u[8]
        du[9] = -p.theta * u[9]
    end
    return nothing
end

"Diffusion g(x,p,t): noise enters ONLY the wind components (W_x,W_y,W_z)."
function diffusion!(du, u, p::SimParams, t)
    @inbounds begin
        du[1] = 0.0; du[2] = 0.0; du[3] = 0.0
        du[4] = 0.0; du[5] = 0.0; du[6] = 0.0
        du[7] = p.sigma_w
        du[8] = p.sigma_w
        du[9] = p.sigma_w
    end
    return nothing
end

# ---------------------------------------------------------------------------
#  Main simulation loop
# ---------------------------------------------------------------------------
function run_simulation(; bind_addr::String = "tcp://127.0.0.1:5555",
                          dt_publish::Float64  = 0.01,   # 100 Hz telemetry
                          duration_s::Float64  = 600.0,
                          rng_seed::Integer    = 0xA3615)

    isfinite(dt_publish) && dt_publish >= 1e-9 || error("invalid sample interval")
    isfinite(duration_s) && duration_s >= dt_publish || error("invalid duration")
    rng_seed in 1:typemax(UInt32) || error("seed must be a nonzero UInt32")
    sample_times = dt_publish:dt_publish:duration_s
    length(sample_times) <= typemax(UInt32) || error("packet counter overflow")

    # --- ZeroMQ publisher (binary frames) ---------------------------------
    ctx  = Context()
    sock = Socket(ctx, PUB)
    # PUB can drop messages for slow subscribers.
    sock.sndhwm = 16
    ZMQ.bind(sock, bind_addr)
    @info "AEGIS-LINK simulator publishing on $bind_addr"

    # --- Initial conditions: ballistic launch from ground level ----------
    # Eastbound 50 m/s + vertical 250 m/s -> apogee ~ 3.2 km at t~25 s,
    # ground impact at t~51 s (sqrt(2*z/g)*2). Gives a clean arc to track.
    u0 = [ 0.0, 0.0,   10.0,    # r_x r_y r_z   (10 m off the ground to avoid t=0 trigger)
          50.0, 0.0,  250.0,    # v_x v_y v_z
           0.0, 0.0,    0.0 ]   # W_x W_y W_z (OU wind, starts at 0)

    params = SimParams(
        0.5,                          # theta  -> tau = 2 s (typical gust scale)
        2.5,                          # sigma_w in m/s^2/sqrt(s)
        9.80665,
        SVector(0.0, 0.0, 0.0)        # nominal: ballistic, no thrust
    )

    # One step of solver headroom avoids a round-off sized final step.
    tspan   = (0.0, duration_s + dt_publish)
    prob    = SDEProblem(drift!, diffusion!, u0, tspan, params)
    integ   = init(prob, SOSRI(); seed=UInt64(rng_seed), dt = 1e-3, adaptive = true,
                   save_everystep = false, save_start = false)

    buf       = Vector{UInt8}(undef, PACKET_NBYTES)
    pkt_id    = UInt32(0)

    # Process-wide measurement-noise model (variance broadcast on the wire so
    # downstream consumers know the *truth-side* uncertainty of this packet).
    cov_truth = SVector(1e-6, 1e-6, 1e-6, 1e-4, 1e-4, 1e-4)

    # Wall-clock pacing: we want to *emit* one packet every dt_publish seconds
    # of real time (soft real-time, 100 Hz default). Without this the loop
    # would run at maximum CPU speed and finish 10 minutes of simulated flight
    # in < 1 second of wall time, before any subscriber can connect.
    # One epoch per synthetic run. Keep OS scheduling jitter out of sample time.
    epoch_ns = round(UInt64, time() * 1e9)
    t_wall0 = UInt64(0)

    try
        for target in sample_times
            step!(integ, target - integ.t, true)
            isapprox(integ.t, target; rtol=0, atol=1e-10) || error("solver stopped early")
            all(isfinite, integ.u) || error("invalid simulated sample")
            u = integ.u
            state6 = SVector(u[1], u[2], u[3], u[4], u[5], u[6])

            ts_ns = epoch_ns + round(UInt64, target * 1e9)
            pkt_id += UInt32(1)
            pack_track_packet!(buf, pkt_id, ts_ns, state6, cov_truth)
            ZMQ.send(sock, buf)

            if u[3] <= 0.0
                @info "Ground impact at t=$(round(integ.t, digits=2))s"
                break
            end

            if pkt_id % 200 == 0
                @printf("[sim] t=%7.2fs  pos=(%8.2f %8.2f %8.2f)  |W|=%.3f\n",
                        integ.t, u[1], u[2], u[3], hypot(u[7], u[8], u[9]))
            end

            # Soft real-time pacing.
            pkt_id == 1 && (t_wall0 = time_ns())
            t_lag = integ.t - Float64(time_ns() - t_wall0) * 1e-9
            if t_lag > 0
                sleep(t_lag)
            end
        end
    finally
        close(sock); close(ctx)
        @info "Simulator stopped after $(pkt_id) packets."
    end
    return (packets=pkt_id, state=copy(integ.u))
end

# Entry point
if abspath(PROGRAM_FILE) == @__FILE__
    seed = parse(UInt32, get(ENV, "AEGIS_SIM_SEED", string(0xA3615)))
    run_simulation(rng_seed=seed)
end
