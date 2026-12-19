#!/usr/bin/env bash
# Ubuntu 24.04 / WSL2. Use the existing Julia installation and system C++ compiler.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.juliaup/bin:$PATH"
if ! command -v julia >/dev/null; then
    echo "Install Julia 1.10.10 or later and put julia on PATH before setup." >&2
    exit 1
fi
if [[ "${1:-}" != --skip-apt ]]; then
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends \
        build-essential cmake pkg-config libzmq3-dev cppzmq-dev libeigen3-dev \
        python3 python3-venv python3-dev python3-tk ca-certificates
fi
python3 -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"'
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cmake -S tracking_system -B tracking_system/build -DCMAKE_BUILD_TYPE=Release
cmake --build tracking_system/build --target aegis_tracker stream_test --parallel 2
julia --project=simulation_engine -e 'using Pkg; Pkg.instantiate()'
julia --project=simulation_engine tests/simulator.jl
MPLBACKEND=Agg .venv/bin/python -m unittest discover -s tests -v
echo "Setup and local checks finished. Use ./run_demo.sh 30 for a recording."
