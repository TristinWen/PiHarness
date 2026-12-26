# Browser checks on Windows

The [browser-check skill](../pi-skills/browser-check/SKILL.md) uses [Microsoft Playwright CLI](https://github.com/microsoft/playwright-cli) through PowerShell. For `exec_command` select `shell: "powershell"`. Use the skill to verify rendered content, form behavior and controls. For a static source use `webfetch`. No extra provider, browser MCP server or model is needed.

## Install once

Use the portable Node installation from PiHarness and an existing Edge or Chrome browser. In the PiHarness directory run

```powershell
py -3.11 scripts/browser_check.py --install
```

This command uses npm ci and the skill's lockfile to install the CLI into `.local/playwright-cli`. Package scripts and browser downloads are disabled. It does not install a global command. Normal browser checks never install packages.

## Run a check

In Pi, invoke `/skill:browser-check` with the URL and the expected result. Alternatively, with your own development server running, replace the example URL and selectors below.

```powershell
py -3.11 -X utf8 scripts/browser_check.py 'http://127.0.0.1:3000/' --target main
py -3.11 -X utf8 scripts/browser_check.py 'http://127.0.0.1:3000/' --fill '#query' 'test' --click '#search' --target '#results'
```

Edge is the default. Add `--browser chrome` to use an installed Chrome. Fills run before clicks. Each option can repeat. Each run opens its own headless session with a temporary browser profile, prints up to 6,000 characters from the final accessibility snapshot, then closes that session. The CLI runs a browser process and a session daemon during the check. The one-minute idle timeout covers interrupted checks. See [Playwright sessions](https://github.com/microsoft/playwright.dev/blob/main/agent-cli/sessions.mdx).

Use stable selectors across calls. The snapshot is evidence to review. The script has no knowledge of the intended application state. A page can trigger real requests and side effects. Use only authorized pages and disposable test inputs. Command arguments may be logged, so avoid credentials and private data.

## Local verification

The optional integration test serves a temporary page on loopback, fills a field, clicks a button and checks its new label in Edge. Run this in a separate PowerShell session.

```powershell
$env:PIHARNESS_TEST_BROWSER='1'
py -3.11 -B -m unittest discover -s tests -p test_browser_check.py -v
```
