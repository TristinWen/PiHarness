import type { ExtensionContext } from "@earendil-works/pi-coding-agent";

// Use Pi's branch as the only store. Never interpolate model, file or tool text into policy.
const routes = {
  document_read: [/\.(pptx|docx|xlsx|pdf|epub)\b/i, "Use document_read and its page ranges before trying external parsers."],
  repo_map: [/架构|代码结构|architecture|codebase/i, "Use repo_map to select source files, then read the relevant implementation."],
  windows_status: [/占用|文件锁|open handles?|file lock/i, "Use windows_status handles. Distinguish open handles from exclusive locks."],
  unity_connect: [/unity.*mcp|mcp.*unity/i, "Use unity_connect and recheck the actual instance name."],
} as const;

export function experience(ctx:ExtensionContext,prompt:string) {
  if(process.env.PIHARNESS_EXPERIENCE==="0" || ctx.model?.provider!=="piharness" ||
      !ctx.isProjectTrusted?.() || !ctx.sessionManager?.getSessionFile?.()) return;
  const seen=new Set<string>();
  for(const entry of ctx.sessionManager.getBranch().slice(-100).reverse()){
    if(entry.type!=="message" || entry.message.role!=="toolResult") continue;
    const m=entry.message, name=m.toolName;
    if(!Object.hasOwn(routes,name)||seen.has(name)) continue;
    seen.add(name);
    const [match,hint]=routes[name as keyof typeof routes];
    if(m.isError || !match.test(prompt)) continue;
    const data=m.details as {text?:string;sourceFiles?:unknown[]}|undefined;
    let verified=name==="document_read" ? !!data?.text?.trim() : name==="repo_map" && !!data?.sourceFiles?.length;
    if(name==="windows_status" || name==="unity_connect"){
      try {
        const result=JSON.parse(m.content.find(x=>x.type==="text")?.text??"");
        verified=name==="windows_status" ? result.partial===false && result.handles?.length>0 : result.candidates?.length===1;
      } catch { continue; }
    }
    if(verified) return "Previously useful in this branch (revalidate now): "+hint;
  }
}
