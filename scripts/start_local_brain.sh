#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

MODEL_PATH="${1:-$HOME/models/qwen2.5-1.5b-instruct-q4_k_m.gguf}"
PORT="${VIRDA_LLM_PORT:-8080}"
THREADS="${VIRDA_LLM_THREADS:-4}"
CONTEXT="${VIRDA_LLM_CONTEXT:-2048}"

if ! command -v llama-server >/dev/null 2>&1; then
  echo "llama-server не найден. Сначала установи/собери llama.cpp для Termux arm64."
  echo "Инструкция: docs/LOCAL_BRAIN_ANDROID.md"
  exit 127
fi
if [[ ! -f "$MODEL_PATH" ]]; then
  echo "Файл GGUF не найден: $MODEL_PATH"
  echo "Положи совместимую instruct GGUF модель по этому пути или передай путь аргументом."
  exit 2
fi

mkdir -p "$HOME/.cache/virda"
echo "Запуск локального мозга Virda на 127.0.0.1:$PORT"
echo "Модель: $MODEL_PATH"
echo "Контекст: $CONTEXT · Потоки CPU: $THREADS"
exec llama-server -m "$MODEL_PATH" --host 127.0.0.1 --port "$PORT" -c "$CONTEXT" -t "$THREADS" --no-webui
