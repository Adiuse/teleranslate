#!/usr/bin/env bash
set -Eeuo pipefail

PYTHON="${PYTHON:-python}"
RUNTIME_ROOT="${XDG_CACHE_HOME:-$HOME/.cache}/teleranslate/llama-cpp-python"
PYTHON_COMMIT="c4efd1b38fdf97a6c6c132ae5fa8c80f6bfbd400"
EXPECTED_LLAMA_CPP_COMMIT="56354d960f6da37d0de1d52f3cc5254b24298423"

if ! command -v git >/dev/null 2>&1; then
    echo "git is required. Install it with your system package manager." >&2
    exit 1
fi

if ! command -v cmake >/dev/null 2>&1; then
    echo "cmake is required. Install it with your system package manager." >&2
    exit 1
fi

if [[ -d "$RUNTIME_ROOT/.git" ]]; then
    git -C "$RUNTIME_ROOT" fetch --filter=blob:none origin main
else
    mkdir -p "$(dirname "$RUNTIME_ROOT")"
    git clone --filter=blob:none --no-checkout \
        https://github.com/abetlen/llama-cpp-python.git "$RUNTIME_ROOT"
fi

git -C "$RUNTIME_ROOT" checkout --force "$PYTHON_COMMIT"
git -C "$RUNTIME_ROOT" submodule sync --recursive
git -C "$RUNTIME_ROOT" submodule update --init --recursive

ACTUAL_LLAMA_CPP_COMMIT="$(git -C "$RUNTIME_ROOT/vendor/llama.cpp" rev-parse HEAD)"
if [[ "$ACTUAL_LLAMA_CPP_COMMIT" != "$EXPECTED_LLAMA_CPP_COMMIT" ]]; then
    echo "Unexpected llama.cpp submodule commit: $ACTUAL_LLAMA_CPP_COMMIT" >&2
    echo "Expected: $EXPECTED_LLAMA_CPP_COMMIT" >&2
    exit 1
fi

export CMAKE_ARGS="-DGGML_NATIVE=ON -DGGML_CUDA=OFF -DGGML_HIP=OFF -DGGML_METAL=OFF -DGGML_VULKAN=OFF -DGGML_SYCL=OFF -DGGML_OPENMP=ON -DGGML_BLAS=ON -DGGML_BLAS_VENDOR=OpenBLAS"
export FORCE_CMAKE=1

"$PYTHON" -m pip install --no-cache-dir --force-reinstall "$RUNTIME_ROOT"
"$PYTHON" - <<'PY'
from pathlib import Path
import llama_cpp
from llama_cpp import Llama, __version__

marker = Path(llama_cpp.__file__).resolve().parent / ".teleranslate_llama_cpp_backend_commit"
marker.write_text("56354d960f6da37d0de1d52f3cc5254b24298423", encoding="ascii")
print(f"llama-cpp-python {__version__} installed.")
print(f"Verified backend marker: {marker.read_text(encoding='ascii').strip()}")
PY
