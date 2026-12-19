# Contributing to PiHarness

Start with [the architecture guide](ARCHITECTURE.md). Use a focused branch and an imperative English commit title. Keep new dependencies optional when possible. Add Chinese and English labels for desktop changes.

Run the checks from a Windows checkout with Python 3.11 and Node.js 24.

```powershell
py -3.11 -B -m unittest discover -s tests
node --test tests/extension.mjs
```

Use temporary workspaces and synthetic documents in tests. Exercise both language settings. Include your reproduction steps and test results in the pull request. Keep model weights, API keys, sessions, indexes, personal paths and local logs out of commits and issue reports.

Run checks locally for routine changes. The optional Windows workflow runs tests only when started manually. Only build an archive, create a tag or publish a release when the maintainer explicitly requests it.
