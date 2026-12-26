import path from "node:path";
import { Type } from "@earendil-works/pi-ai";
import { defineTool } from "@earendil-works/pi-coding-agent";

export type Runner = (file: string, args: string[], signal?: AbortSignal, timeout?: number) => Promise<any>;
export const output = (result: unknown) => ({content:[{type:"text" as const,text:JSON.stringify(result)}],details:{}});
export function hostTools(run: Runner) {
  let cached: {until:number; value:unknown} | undefined;
  return [defineTool({
    name:"host_probe", label:"Local environment",
    description:"Discover local developer tools and Unity installations. Supply path to check existence and similar names without reading contents. Refresh after installations.",
    parameters:Type.Object({path:Type.Optional(Type.String()),refresh:Type.Optional(Type.Boolean())}),
    async execute(_id, params, signal, _update, ctx) {
      if (params.path) return output(await run("host_probe.py",[path.resolve(ctx.cwd,params.path)],signal));
      if (!cached || cached.until < Date.now() || params.refresh)
        cached = {value:await run("host_probe.py",[],signal),until:Date.now()+60000};
      return output(cached.value);
    },
  }), defineTool({
    name:"windows_status", label:"Windows diagnostics",
    description:"Read-only Windows file/directory handle owners, TCP listeners or processes. Open handles do not prove a lock. For missing paths check alternatives and retry the intended path only.",
    parameters:Type.Object({kind:Type.Union([Type.Literal("handles"),Type.Literal("port"),Type.Literal("process")]),
      value:Type.String({description:"Exact local path, TCP port, PID or process name"}),beforeToday:Type.Optional(Type.Boolean())}),
    async execute(_id, p, signal, _update, ctx) {
      const value = p.kind === "handles" ? path.resolve(ctx.cwd,p.value) : p.value;
      return output(await run("windows_status.py",[p.kind,value,...(p.beforeToday?["--older"]:[])],signal,15000));
    },
  })];
}
