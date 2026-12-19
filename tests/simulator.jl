using Test
include(joinpath(@__DIR__, "..", "simulation_engine", "main.jl"))

@testset "Synthetic sample grid and seeds" begin
    sample(seed, duration) = run_simulation(bind_addr="inproc://fixture",
                                            rng_seed=seed, duration_s=duration)
    a = sample(42, 0.1)
    b = sample(42, 0.1)
    c = sample(43, 0.1)
    @test a.packets == b.packets == c.packets == 10
    @test a.state == b.state
    @test a.state != c.state
    @test sample(44, 0.105).packets == 10
    @test sample(45, 1.0).packets == 100
    @test_throws ErrorException sample(0, 0.1)
end
