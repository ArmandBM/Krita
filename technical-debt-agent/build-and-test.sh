#!/usr/bin/env bash
set -euo pipefail
source_dir="$1"
build_dir="$2"
install_dir="$3"
jobs="${KRITA_BUILD_JOBS:-2}"
changed="$4"
scope="$5"
plan="$6"
expected="${7:-}"
agent_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$build_dir/.cmake/api/v1/query"
touch "$build_dir/.cmake/api/v1/query/codemodel-v2"
echo "[BUILD] Configuring CMake"
cmake -S "$source_dir" -B "$build_dir" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_WITH_QT6=OFF -DBUILD_TESTING=ON \
  -DKRITA_ENABLE_BROKEN_TESTS=OFF -DLIMIT_LONG_TESTS=ON \
  -DKRITA_ENABLE_PCH=OFF -DFOUNDATION_BUILD=OFF -DENABLE_UPDATERS=OFF \
  -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache \
  -DCMAKE_INSTALL_PREFIX="$install_dir" -DKDE_INSTALL_LIBDIR=lib
# No full install: only build selected targets and run their CTest cases.
export QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1
# Tests requiring installed plugins or resources may fail; never ignore their errors.
python "$agent_dir/targeted.py" plan "$source_dir" "$build_dir" "$plan" "$changed" "$scope"
python "$agent_dir/targeted.py" execute "$source_dir" "$build_dir" "$plan" "$changed" "$scope" "$expected"
