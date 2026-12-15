#!/usr/bin/env bash
set -euo pipefail
# Run on Spark after stopping the original qwen38-nvfp4 container.
# Keep that original container intact for rollback.
if docker container inspect rag-local-llm >/dev/null 2>&1; then
    docker start rag-local-llm
else
    docker run -d --name rag-local-llm --gpus all --ipc=host \
        --restart unless-stopped \
        -p 127.0.0.1:30000:30000 \
        -v /data/models/Qwen3.8-27B-NVFP4:/model:ro \
        lmsysorg/sglang@sha256:febfb971c7352570fc445c466ebd6ffc9d896024958e544a60f2137fd85856b1 \
        python3 -m sglang.launch_server \
        --model-path /model --host 0.0.0.0 --port 30000 --trust-remote-code \
        --mem-fraction-static 0.55 --context-length 32768 --max-running-requests 2 \
        --chunked-prefill-size 2048 --mamba-full-memory-ratio 4.59 \
        --mamba-radix-cache-strategy extra_buffer --mamba-ssm-dtype float32 \
        --kv-cache-dtype fp8_e4m3 --reasoning-parser qwen3 --tool-call-parser qwen3_coder
fi
