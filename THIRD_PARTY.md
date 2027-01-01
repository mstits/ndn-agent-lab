# External code, data and models

The MIT license at the root covers this project's original work. These downloads have their own licenses and version history. The repository includes small synthetic test artifacts and aggregate benchmark scores. The FiQA corpus, model weights and runtime binaries stay in the local build cache.

| Input | When it is used | Source and terms |
| --- | --- | --- |
| NDNd | The SDK setup builds the Go forwarder at a fixed commit. | [Source and MIT license](https://github.com/named-data/ndnd/blob/c269ab623a92e8bee759a8b8e88655d14acd6ba1/LICENSE.md) |
| NDNts | The Node analyst sends Interests over its Unix face. [Route registration](register.mjs) uses the packet and TLV libraries for the local NDNd control command. | [Source and ISC license](https://github.com/yoursunny/NDNts) |
| python-ndn | The Python tests use a pinned implementation to read NDN packets. | [Source and Apache-2.0 terms](https://github.com/named-data/python-ndn/tree/937c4a7d6da84812326e6c4b848b0e3b79f8fff8) |
| potion-base-8M | [Model setup](model_assets.py) verifies the tokenizer, configuration and model weights by size and SHA-256. | [Model card and MIT terms](https://huggingface.co/minishlab/potion-base-8M/tree/bf8b056651a2c21b8d2565580b8569da283cab23) |
| FiQA | Only the optional [benchmark](benchmark_fiqa.py) reads the dataset. Check the dataset terms before using or distributing it. | [BEIR dataset list and FiQA attribution](https://github.com/beir-cellar/beir) |
| Qwen2.5-0.5B-Instruct-GGUF | The optional Linux model image downloads a quantized model. | [Qwen model card and Apache-2.0 terms](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) |
| llama.cpp | The same [optional installer](install-model.sh) downloads a Linux ARM64 binary. | [Release](https://github.com/ggml-org/llama.cpp/releases/tag/b13851) and [license](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE) |

See [Python requirements](requirements.txt), [framework requirements](frameworks/requirements.txt), the [Node lockfile](package-lock.json) and [framework lockfile](frameworks/package-lock.json) for adapter dependencies. The Rust repositories carry their own Cargo lockfiles. Review the corresponding dependency notices before distributing any compiled bundle or container.
