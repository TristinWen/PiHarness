/** Live check using the installed Pi MCP parser and transport, without a model or a user agent directory. */
import assert from "node:assert/strict";
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { test } from "node:test";

const [agentDir, cwd] = process.argv.slice(2);
const enabled = process.env.PIHARNESS_TEST_SERENA === "1" && agentDir && cwd
    && existsSync(new URL("../.local/pi/node_modules/@earendil-works/pi-coding-agent/dist/extensions/mcp/runtime.js", import.meta.url))
    && existsSync(new URL("../.local/serena/env/Scripts/serena.exe", import.meta.url));
test("Optional Pi stdio transport for Serena", { skip: !enabled }, async () => {
    const { getMcpToolExposure, loadMcpConfig } = await import("../.local/pi/node_modules/@earendil-works/pi-coding-agent/dist/extensions/mcp/config.js");
    const { McpServerConnection, createDefaultTransport } = await import("../.local/pi/node_modules/@earendil-works/pi-coding-agent/dist/extensions/mcp/runtime.js");
    assert.equal(loadMcpConfig({ agentDir, cwd, projectTrusted: false }).servers.length, 0);
    const result = loadMcpConfig({ agentDir, cwd, projectTrusted: true });
    assert.deepEqual(result.errors, []);
    assert.equal(result.servers.length, 1);
    const [entry] = result.servers;
    assert.equal(entry.name, "serena");
    assert.equal(entry.config.enabled, false);
    entry.config.enabled = true;
    const connection = new McpServerConnection({ entry, cwd, createTransport: createDefaultTransport, onTools() {} });
    const request = async (name, params) => {
        const response = await connection.callTool(name, params, { timeoutMs: 120000 });
        const text = response.content.map(c => c.text).join("\n");
        console.log(name, text.slice(0, 500));
        assert(!response.isError, text);
        return text;
    };
    try {
        await connection.getClient();
        const active = connection.tools.map(t => t.name).filter(name => getMcpToolExposure(entry.config, name) !== "hidden");
        assert.deepEqual(active.sort(), ["find_referencing_symbols", "find_symbol", "get_diagnostics_for_file"]);
        const file = { relative_path: "billing.py" };
        assert.match(await request("find_symbol", { ...file, name_path_pattern: "subtotal" }), /subtotal/);
        assert.match(await request("find_referencing_symbols", { ...file, name_path: "subtotal" }), /final_cost/);
        assert.match(await request("get_diagnostics_for_file", file), /missing_value/);
    } catch (error) {
        if (connection.error) console.error(connection.error);
        throw error;
    } finally {
        await connection.close();
    }
});

test("Trusted Pi sessions connect on a semantic query and drop the idle server", { skip: !enabled }, async t => {
    const packages = new URL("../.local/pi/node_modules/@earendil-works/", import.meta.url);
    const pi = await import(new URL("pi-coding-agent/dist/index.js", packages));
    const { builtInExtensions } = await import(new URL("pi-coding-agent/dist/extensions/index.js", packages));
    const { createAssistantMessageEventStream } = await import(new URL("pi-ai/dist/index.js", packages));
    const modelRuntime = await pi.ModelRuntime.create({
        authPath: join(agentDir, "auth.json"), modelsPath: null, allowModelNetwork: false, refreshOnCreate: false,
    });
    process.env.PIHARNESS_SERENA_IDLE_SECONDS = "1";
    t.after(() => modelRuntime.dispose());
    const clean = join(agentDir, "auto");
    mkdirSync(clean);
    copyFileSync(join(cwd, "billing.py"), join(clean, "billing.py"));
    let api;
    async function open(workspace, trusted) {
        const settingsManager = pi.SettingsManager.inMemory({
            extensions: [fileURLToPath(new URL("../pi-extensions/piharness-tools.ts", import.meta.url))],
            defaultTools: ["read", "grep", "tool_search", "codemode"],
        });
        settingsManager.setProjectTrusted(trusted);
        const resourceLoader = new pi.DefaultResourceLoader({
            cwd: workspace, agentDir, settingsManager, extensionFactories: [...builtInExtensions, p => { api = p; }],
            noSkills: true, noPromptTemplates: true, noContextFiles: true, noThemes: true,
        });
        await resourceLoader.reload();
        assert.deepEqual(resourceLoader.getExtensions().errors, []);
        const { session } = await pi.createAgentSession({
            cwd: workspace, agentDir, settingsManager, resourceLoader, modelRuntime,
            sessionManager: pi.SessionManager.inMemory(workspace),
            model: { id: "offline", name: "Test", provider: "piharness", api: "openai-completions",
                contextWindow: 65536, input: ["text"], reasoning: false, maxTokens: 512 },
        });
        await session.bindExtensions({ uiContext: { notify: console.log, setStatus() {}, setWidget() {} } });
        return session;
    }
    for (const [project, trusted] of [[clean, false], [cwd, true]]) {
        const session = await open(project, trusted);
        assert.ok(!api.getAllTools().some(t => t.name === "semantic_check"));
        assert.deepEqual(api.getMcpServers(), []);
        session.dispose();
    }
    const session = await open(clean, true);
    t.after(() => session.dispose());
    assert.equal(api.getAllTools().find(t => t.name === "semantic_check")?.exposure, "deferred");
    assert.ok(!session.getActiveToolNames().includes("semantic_check"));
    assert.deepEqual(api.getMcpServers(), []);

    // Only the assistant's choice is scripted. Pi runs the real extension,
    // native MCP transport, nested tool validation, and Serena language server.
    let next, id = 0;
    t.mock.method(modelRuntime, "hasConfiguredAuth", () => true);
    t.mock.method(modelRuntime, "streamSimple", async (model, context, options) => {
        const stream = createAssistantMessageEventStream();
        const call = next;
        next = undefined;
        const cost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
        const message = {
            role: "assistant", api: model.api, provider: model.provider, model: model.id, timestamp: Date.now(),
            usage: { input: 200, output: 100, cacheRead: 0, cacheWrite: 0, totalTokens: 300, cost },
            content: call ? [{ type: "toolCall", id: "s" + ++id, name: "semantic_check", arguments: call }]
                          : [{ type: "text", text: "done" }],
            stopReason: call ? "toolUse" : "stop",
        };
        stream.push({ type: "done", reason: message.stopReason, message });
        stream.end();
        return stream;
    });
    async function query(action, pattern) {
        next = { path: "billing.py", action, symbol: "subtotal" };
        await session.prompt("Find " + action + " for subtotal in billing.py");
        const result = session.messages.findLast(m => m.role === "toolResult");
        assert.ok(result && !result.isError, JSON.stringify(result));
        assert.match(result.content[0].text, pattern);
        assert.deepEqual(api.getMcpServers().map(s => s.name), ["serena"]);
    }
    await query("definition", /subtotal/);
    await query("references", /final_cost/);
    await delay(1500);
    assert.deepEqual(api.getMcpServers(), []);
    await query("diagnostics", /missing_value/);
    await delay(1500);
    assert.deepEqual(api.getMcpServers(), []);
    assert.ok(!existsSync(join(clean, ".pi")));
    assert.ok(!existsSync(join(clean, ".serena")));
});
