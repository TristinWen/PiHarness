# Browser checks on Windows

Ask Pi directly, for example “Check the search form on http://127.0.0.1:3000/ with the sample query demo and verify the result.” The [browser-check skill](../pi-skills/browser-check/SKILL.md) guides tool selection. Both paths reuse Playwright from the [Microsoft Playwright CLI](https://github.com/microsoft/playwright-cli) install. No browser daemon runs between agent requests.

## What the model can do

- `webfetch` starts with static extraction. A sparse JavaScript shell can trigger a temporary offline Edge page with just the downloaded HTML. No external resources are loaded there. The static result remains available if rendering fails.
- The deferred `browser_check` tool accepts an exact HTTP(S) URL from the current user message, including an explicitly requested loopback development page. It renders a fresh accessibility snapshot. Optional fills and clicks appear in a separate confirmation dialog. An unattended session can only inspect. Keep credentials and private data out of prompts, URLs and arguments.
- The browser itself stays offline. [Playwright routing](https://playwright.dev/docs/network#handle-requests) supplies checked responses from Python. An explicit check can load the initial page and same-origin scripts, CSS and GET data, up to 32 requests and 8 MB total. Redirects, cross-origin requests, POSTs and login state are excluded. Some pages will be incomplete. Confirm results with the application's own tests when needed.

## Install once

Use the portable Node installation from PiHarness and an existing Edge or Chrome browser. In the PiHarness directory run

```powershell
py -3.11 scripts/browser_check.py --install
```

This command uses npm ci and the skill's lockfile to install the CLI into `.local/playwright-cli`. Package scripts and browser downloads are disabled. It does not install a global command. Normal browser checks never install packages.

## Manual CLI for a trusted development site

No slash command is required for the agent. The following manual CLI examples run a separate, network-enabled session outside the restricted agent tool. Use them only on a trusted site you control.

```powershell
py -3.11 -X utf8 scripts/browser_check.py 'http://127.0.0.1:3000/' --target main
py -3.11 -X utf8 scripts/browser_check.py 'http://127.0.0.1:3000/' --fill '#query' 'test' --click '#search' --target '#results'
```

Edge is the default. Add `--browser chrome` to use an installed Chrome. Fills run before clicks. Each option can repeat. Each run opens its own headless session with a temporary browser profile, prints up to 6,000 characters from the final accessibility snapshot, then closes that session. The CLI runs a browser process and a session daemon during the check. The one-minute idle timeout covers interrupted checks. See [Playwright sessions](https://github.com/microsoft/playwright.dev/blob/main/agent-cli/sessions.mdx).

Use stable selectors across calls. The snapshot is evidence to review. The script has no knowledge of the intended application state. A page can trigger real requests and side effects. Use only authorized pages and disposable test inputs. Command arguments may be logged, so avoid credentials and private data.

## Local verification

These opt-in tests exercise offline rendering, same-origin script and API loading, blocked requests and the manual CLI against temporary loopback pages. Run them in a separate PowerShell session.

```powershell
$env:PIHARNESS_TEST_BROWSER='1'
py -3.11 -B -m unittest discover -s tests -p 'test_browser*.py' -v
```
