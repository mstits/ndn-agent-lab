#!/bin/sh
set -eu
cd .build
get_verified() {
  if ! echo "$1  $2" | sha256sum --check --status 2>/dev/null; then
    curl --retry 2 --max-time 300 -fsSL "$3" -o "$2.tmp"
    echo "$1  $2.tmp" | sha256sum --check
    mv "$2.tmp" "$2"
  fi
}
get_verified 74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db model.gguf \
  https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf
get_verified fd79e995f2f491b24bd142b9e4a306d7d90f58fab3b0cf20ab6451aa1ef100b2 llama.tar.gz \
  https://github.com/ggml-org/llama.cpp/releases/download/b13851/llama-b13851-bin-ubuntu-arm64.tar.gz
mkdir -p llama
tar -xzf llama.tar.gz -C llama --strip-components=1
