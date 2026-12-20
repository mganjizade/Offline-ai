#!/usr/bin/env bash
set -euo pipefail
base=$(dirname "$(realpath "$0")")
root=$(dirname "$base")
build="$root/.cache/desktop/build"
cmake -S "$base" -B "$build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$build" --parallel 2
export OFFLINE_AI_HOME="$root"
exec "$build/offline-ai" "$@"
