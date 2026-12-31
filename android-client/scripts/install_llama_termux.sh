#!/data/data/com.termux/files/usr/bin/bash
# Build llama.cpp locally for the POCO M6 Pro (ARM64/Termux). Internet is needed once.
set -euo pipefail

PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
SRC_DIR="${VIRDA_LLAMA_SRC:-$HOME/src/llama.cpp}"
JOBS="${VIRDA_BUILD_JOBS:-2}"

if [[ "$(uname -m)" != "aarch64" ]]; then
  echo "Ожидался Android ARM64 (aarch64), обнаружено: $(uname -m)" >&2
  exit 1
fi

pkg update -y
# Termux repositories on some devices do not provide a package named libomp.
# Build without OpenMP; llama.cpp still uses its own CPU thread pool.
pkg install -y git cmake clang make curl
mkdir -p "$(dirname "$SRC_DIR")"
if [[ -d "$SRC_DIR/.git" ]]; then
  git -C "$SRC_DIR" pull --ff-only
else
  git clone --depth 1 https://github.com/ggml-org/llama.cpp.git "$SRC_DIR"
fi

cmake -S "$SRC_DIR" -B "$SRC_DIR/build" \
  -DCMAKE_BUILD_TYPE=Release \
  -DGGML_NATIVE=OFF \
  -DGGML_OPENMP=OFF \
  -DLLAMA_BUILD_SERVER=ON \
  -DLLAMA_BUILD_TESTS=OFF \
  -DLLAMA_BUILD_EXAMPLES=OFF
cmake --build "$SRC_DIR/build" --config Release --target llama-server -j"$JOBS"

BIN="$SRC_DIR/build/bin/llama-server"
if [[ ! -x "$BIN" ]]; then
  echo "Сборка завершилась, но llama-server не найден: $BIN" >&2
  exit 2
fi
install -m 755 "$BIN" "$PREFIX/bin/llama-server"
echo
echo "Установка завершена: $(command -v llama-server)"
echo "Следующий шаг: cd ~/virda-video-ai-studio && bash scripts/download_qwen_model.sh"
echo "Если сборка остановилась из-за памяти/нагрева, повтори позже с VIRDA_BUILD_JOBS=1."
