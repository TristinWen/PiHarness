# Contributing to PiHarness

Start with [the architecture guide](ARCHITECTURE.md). Use a focused branch and an imperative English commit title. Keep new dependencies optional when possible. Add Chinese and English labels for desktop changes.

Run the checks from a Windows checkout with Python 3.11 and Node.js 24.

```powershell
py -3.11 -B -m unittest discover -s tests
node --test tests/extension.mjs
py -3.11 tools/build_release.py v0.0.0-preview --output "$env:TEMP/PiHarness-$([guid]::NewGuid())"
```

Use temporary workspaces and synthetic documents in tests. Exercise both language settings. Include your reproduction steps and test results in the pull request. Keep model weights, API keys, sessions, indexes, personal paths and local logs out of commits and issue reports.

Run checks locally for routine pushes. Pull requests, manual runs and version tags build a Windows launcher archive from the committed tree. Pushing a version tag such as `v1.2.3` publishes the verified ZIP and SHA-256 checksum. Reserve tags for intended releases.
