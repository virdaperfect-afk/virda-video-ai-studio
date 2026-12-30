#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
MODEL="${1:-$HOME/models/qwen2.5-1.5b-instruct-q4_k_m.gguf}"
echo "=== Virda Local Brain diagnostics ==="
echo "Android ABI: $(uname -m)"
echo "Termux prefix: ${PREFIX:-unknown}"
echo "RAM snapshot:"
if [[ -r /proc/meminfo ]]; then grep -E 'MemTotal|MemAvailable|SwapTotal|SwapFree' /proc/meminfo; fi
echo "Storage snapshot:"
df -h "$HOME" | tail -n 1
echo "llama-server: $(command -v llama-server || echo NOT_INSTALLED)"
echo "Model: $MODEL"
if [[ -s "$MODEL" ]]; then ls -lh "$MODEL"; else echo "MODEL_NOT_FOUND"; fi
