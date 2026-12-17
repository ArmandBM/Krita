#!/usr/bin/env bash
set -euo pipefail
source_dir="$1"
build_dir="$2"
install_dir="$3"
jobs="${KRITA_BUILD_JOBS:-2}"
echo "[CHECK] Checking required template metadata"
missing=0
for category in animation comics design dslr texture; do
  resource="$source_dir/krita/data/templates/$category/.directory"
  if [[ ! -s "$resource" ]]; then
    printf 'Missing required template metadata: %s\n' "$resource" >&2
    missing=1
  fi
done
if (( missing )); then
  echo "Restore the template .directory files and commit them before building." >&2
  exit 1
fi
echo "[BUILD] Configuring CMake"
cmake -S "$source_dir" -B "$build_dir" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_WITH_QT6=OFF -DBUILD_TESTING=ON \
  -DKRITA_ENABLE_BROKEN_TESTS=OFF -DLIMIT_LONG_TESTS=ON \
  -DKRITA_ENABLE_PCH=OFF -DFOUNDATION_BUILD=OFF -DENABLE_UPDATERS=OFF \
  -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache \
  -DCMAKE_INSTALL_PREFIX="$install_dir" -DKDE_INSTALL_LIBDIR=lib
echo "[BUILD] Compiling with Ninja ($jobs jobs)"
cmake --build "$build_dir" --parallel "$jobs"
echo "[BUILD] Installing compiled targets"
cmake --install "$build_dir"
export PATH="$install_dir/bin:$PATH"
export LD_LIBRARY_PATH="$install_dir/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export XDG_DATA_DIRS="$install_dir/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export QT_PLUGIN_PATH="$install_dir/lib/kritaplugins:$install_dir/lib/plugins:$install_dir/lib/qt5/plugins"
export QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1
# CTest retorna erro se nenhum teste for descoberto; não há filtros nem exclusões adicionais.
echo "[TEST] Running CTest"
dbus-run-session -- xvfb-run -a ctest --test-dir "$build_dir" --output-on-failure \
  --no-tests=error --timeout 240 --parallel "$jobs" --output-junit "$build_dir/ctest-results.xml"
