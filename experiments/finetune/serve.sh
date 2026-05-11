#!/usr/bin/env bash
# Convert the fused mlx model to GGUF and register it with Ollama.
# Run on the Mac host after train.py produces a winner.
#
# Prerequisites:
#   pip install mlx-lm
#   brew install llama.cpp   (or build from source)
#
# Usage:
#   bash experiments/finetune/serve.sh [quant]
#   quant: q4_k_m (default), q5_k_m, q8_0

set -euo pipefail

QUANT=${1:-q4_k_m}
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FUSED="$ROOT/experiments/finetune/fused-model"
GGUF_DIR="$ROOT/experiments/finetune/gguf"
MODEL_NAME="rewriter-ft"

echo "── Converting fused model to GGUF ($QUANT) ──"
mkdir -p "$GGUF_DIR"

python -m mlx_lm convert \
    --hf-path "$FUSED" \
    --mlx-path "$GGUF_DIR" \
    --quantize \
    --q-bits 4 \
    --gguf

GGUF_FILE=$(ls "$GGUF_DIR"/*.gguf 2>/dev/null | head -1)
if [ -z "$GGUF_FILE" ]; then
    echo "ERROR: no .gguf file found in $GGUF_DIR"
    exit 1
fi

echo "── Creating Ollama model: $MODEL_NAME ──"
cat > "$GGUF_DIR/Modelfile" <<EOF
FROM $GGUF_FILE

PARAMETER temperature 0.3
PARAMETER num_predict 1024
PARAMETER stop "<|im_end|>"
EOF

ollama create "$MODEL_NAME" -f "$GGUF_DIR/Modelfile"

echo ""
echo "Model registered as '$MODEL_NAME' in Ollama."
echo "To benchmark against production:"
echo "  OLLAMA_MODEL=$MODEL_NAME docker compose exec web python experiments/rewrite_bench.py"
echo ""
echo "To promote to production, update .env:"
echo "  OLLAMA_MODEL=$MODEL_NAME"
