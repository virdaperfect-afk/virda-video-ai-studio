#!/data/data/com.termux/files/usr/bin/bash
# One-time model download. After it completes, inference works without internet.
set -euo pipefail

MODEL_DIR="${VIRDA_MODEL_DIR:-$HOME/models}"
MODEL_NAME="qwen2.5-1.5b-instruct-q4_k_m.gguf"
MODEL_PATH="$MODEL_DIR/$MODEL_NAME"
URL="https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/$MODEL_NAME?download=true"
mkdir -p "$MODEL_DIR"

if [[ -s "$MODEL_PATH" ]]; then
  echo "Модель уже существует: $MODEL_PATH"
  ls -lh "$MODEL_PATH"
  exit 0
fi

FREE_KB=$(df -Pk "$MODEL_DIR" | awk 'NR==2 {print $4}')
NEEDED_KB=1800000
if [[ -z "$FREE_KB" || "$FREE_KB" -lt "$NEEDED_KB" ]]; then
  echo "Недостаточно места. Нужно не менее 1.8 ГБ свободного пространства для загрузки модели." >&2
  exit 1
fi

TMP="$MODEL_PATH.part"
rm -f "$TMP"
echo "Загружаю Qwen2.5-1.5B-Instruct Q4_K_M (~1.12 ГБ). Это последняя обязательная загрузка модели."
curl -L --fail --retry 4 --retry-delay 2 --connect-timeout 20 -o "$TMP" "$URL"
if [[ ! -s "$TMP" ]]; then
  echo "Загрузка не удалась: файл пустой." >&2
  rm -f "$TMP"
  exit 2
fi
mv "$TMP" "$MODEL_PATH"
echo "Модель сохранена: $MODEL_PATH"
ls -lh "$MODEL_PATH"
echo "Лицензия модели: Apache-2.0. Сохрани файл LICENSE из карточки модели вместе с моделью при распространении."
