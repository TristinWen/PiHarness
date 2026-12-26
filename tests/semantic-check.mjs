/** Live check using the installed Pi MCP parser and transport, without a model or a user agent directory. */
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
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
