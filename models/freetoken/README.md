# FreeToken models

Place each complete Hugging Face or FTW checkpoint in its own subfolder. Do not place loose shards directly here.

Example:

```text
models/freetoken/gpt-oss-20b/
  config.json
  model-00000-of-00002.safetensors
  model-00001-of-00002.safetensors
  model-00002-of-00002.safetensors
  model.safetensors.index.json
  tokenizer.json
  tokenizer_config.json
```

Recommended first test model: `https://huggingface.co/openai/gpt-oss-20b/tree/main`.
