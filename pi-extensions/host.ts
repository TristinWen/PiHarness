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
  })];
}
