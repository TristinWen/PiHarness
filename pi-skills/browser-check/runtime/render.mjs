// Use the Playwright already installed with @playwright/cli. Chromium stays
// offline. The Python parent alone can supply checked, same-origin responses.
import { createRequire } from "node:module";
import { createInterface } from "node:readline";

const { chromium } = createRequire(process.argv[2])("playwright");
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
const lines = input[Symbol.asyncIterator]();
const read = async () => JSON.parse((await lines.next()).value);
const send = value => process.stdout.write(JSON.stringify(value) + "\n");
const job = await read();
const origin = new URL(job.url).origin;
const timer = setTimeout(() => process.exit(1), 20000);
const browser = await chromium.launch({
  channel: job.browser, chromiumSandbox: true, timeout: 7000,
  args: ["--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
});

try {
  const context = await browser.newContext({ offline: true, serviceWorkers: "block", acceptDownloads: false });
  await context.routeWebSocket("**/*", socket => socket.close());
  const page = await context.newPage();
  page.setDefaultTimeout(4000);
  let opened = false, blocked = 0;
  await context.route("**/*", async route => {
    const req = route.request();
    const first = !opened && req.isNavigationRequest() && req.frame() === page.mainFrame();
    const asset = job.live && ["stylesheet", "script", "xhr", "fetch"].includes(req.resourceType());
    if ((first || asset) && req.method() === "GET" && new URL(req.url()).origin === origin) {
      opened = true;
      send({ request: req.url() });
      const response = await read();
      if (response.body) {
        return route.fulfill({ contentType: response.contentType, body: Buffer.from(response.body, "base64"),
          headers: { "X-DNS-Prefetch-Control": "off", "Content-Security-Policy":
            "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-src 'none'; worker-src 'none'" } });
      }
    }
    blocked++;
    await route.abort();
  });

  await page.goto(job.url, { waitUntil: "domcontentloaded", timeout: 10000 });
  for (const [key, value] of job.fill) {
    const field = page.locator(key);
    if (await field.evaluate(el => el.matches('input[type=password],input[type=file],[autocomplete*=password]')))
      throw Error("Protected field");
    await field.fill(value);
  }
  for (const key of job.click) await page.locator(key).click();
  const target = page.locator(job.target || "body");
  await target.waitFor({ state: "attached" });
  // Short, bounded wait for asynchronous component hydration.
  await page.waitForLoadState("networkidle", { timeout: 2000 }).catch(() => {});
  const text = job.live ? (await target.ariaSnapshot()).slice(0, 6001)
    : await target.evaluate(element => element.innerText.slice(0, 100000));
  send({ text, blocked });
} catch {
  send({ error: "Browser check failed. Verify URL, page readiness and selectors. Redirects and off-origin resources are blocked." });
} finally {
  await browser.close();
  clearTimeout(timer);
  input.close();
}
