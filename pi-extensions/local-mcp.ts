import { Type } from "@earendil-works/pi-ai";
import { defineTool, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { output, type Runner } from "./host.ts";

type Entry = {name:string;source:string;url?:string};
const key = (s:string) => s.toLowerCase().replaceAll("-","_");
export function localMcp(pi:ExtensionAPI, run:Runner) {
  const owned = new Set<string>();
  const catalog = (ctx:ExtensionContext, signal?:AbortSignal):Promise<Entry[]> =>
    run("mcp_catalog.py",[ctx.cwd],signal);
  pi.on("session_shutdown",()=>{
    for(const name of owned) pi.unregisterMcpServer(name);
    owned.clear();
  });
  async function connect(name:string, url:string, ctx:ExtensionContext, signal?:AbortSignal) {
    if (!ctx.isProjectTrusted?.() || signal?.aborted) throw Error("Trusted project required.");
    if (!pi.getCommands().some(c=>c.name==="mcp" && c.sourceInfo.path==="builtin:mcp"))
      throw Error("Enable Pi native MCP first.");
    if (!owned.has(name)) {
      if (pi.getMcpServers().some(s=>key(s.name)===key(name))) throw Error("Already managed by Pi. Use /mcp.");
      pi.registerMcpServer(name,{url,exposure:"deferred",timeout:12});
      owned.add(name);
    }
    await new Promise(resolve=>setImmediate(resolve));
    const prefix = "mcp__"+name.replaceAll("-","_");
    const pending = pi.getPendingNamespaces().find(n=>n.namespace.name===prefix);
    let timer:NodeJS.Timeout | undefined;
    try {
      if (pending) await Promise.race([pending.ready,new Promise((_,reject)=>{
        timer=setTimeout(()=>reject(Error("MCP handshake timed out")),15000);
      })]);
      if (signal?.aborted) throw Error("Cancelled");
      const tools=pi.getAllTools().filter(t=>t.name.startsWith(prefix+"__")).map(t=>t.name);
      if(!tools.length) throw Error("No tools registered. Check the service or /mcp.");
      return {server:name,toolCount:tools.length,examples:tools.slice(0,6)};
    } catch (error) {
      if(owned.delete(name)) pi.unregisterMcpServer(name);
      throw error;
    } finally { clearTimeout(timer); }
  }
  const tool=defineTool({
    name:"local_mcp",label:"Local MCP",
    description:"List installed MCP configurations or connect a named local HTTP server for this trusted session. No commands, remote endpoints or credentials are imported. Use tool_search after connection.",
    parameters:Type.Object({server:Type.Optional(Type.String())}),
    async execute(_id,p,signal,_update,ctx) {
      if(!ctx.isProjectTrusted?.()) throw Error("Trusted project required.");
      const rows=await catalog(ctx,signal);
      if(!p.server) return output(rows.map(({name,source,url})=>({name,source,localHTTP:!!url})));
      const matches=rows.filter(r=>key(r.name)===key(p.server!));
      if(matches.length!==1 || !matches[0].url || matches[0].source.startsWith("Pi"))
        throw Error("No unique eligible local server. Use Pi /mcp to manage existing or authenticated servers.");
      const {name,url,source}=matches[0];
      if(!ctx.hasUI || !await ctx.ui.confirm("连接本地 MCP · Connect for this session?",source+" · "+name+" · "+url))
        throw Error("Connection not approved.");
      return output(await connect(name,url!,ctx,signal));
    },
  });
  return {tool,connect,catalog,owned};
}
