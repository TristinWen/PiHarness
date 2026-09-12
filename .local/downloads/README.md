# Manual downloads

Files in this directory are ignored by Git. QwenHarness checks these locations
before downloading anything:

```text
.local/downloads/
  opencode/  # opencode.exe or opencode-windows-x64.zip
  llama.cpp/ # official Windows CUDA llama.cpp ZIP archives
  models/    # optional GGUF staging area; models/source is preferred
  node/      # optional official Node.js Windows x64 ZIP
```

Archives may also be placed directly in `.local/downloads/` for compatibility.
Run `one_click_deploy.bat` again after copying a file. Valid cached files are
reused; invalid or incomplete archives are reported instead of silently used.
