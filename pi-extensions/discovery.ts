import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { webIntent, localOnly, needsReferences } from "./research.ts";

// Hints save a round trip on common tasks. Pi's tool_search handles everything
// else, including tools that become relevant only after reading a file.
const hints: Record<string, RegExp> = {
  unity_connect: /unity.*mcp|mcp.*unity/i,
  local_mcp: /mcp/i,
  windows_status: /占用|文件锁|进程|监听端口|端口监听|open handles?|file lock|listening port|process id/i,
  host_probe: /本机环境|开发环境|环境变量|安装位置|装了什么|路径不对|找不到路径|本机工具|电脑上有没有|installed tools|environment check|missing path|locate installation/i,
  document_read: /\.(?:docx|xlsx|pdf|pptx|epub|ipynb)\b|文档|演示文稿|演讲者备注|幻灯片|电子表格|\b(?:pdf|pptx?|docx|xlsx|presentations?|speaker notes|slides?|spreadsheets?|powerpoint)\b/i,
  repo_map: /代码结构|源码|架构|代码库|\b(?:repo(?:sitory)? map|architecture|codebase|code structure)\b/i,
  knowledge_search: /知识库|资料库|已导入|\b(?:knowledge base|imported documents?|local library)\b/i,
  session_recall: /之前.{0,12}(?:说|提|聊|消息)|压缩前|回忆|聊天记录|\b(?:recall|earlier messages?|before compaction)\b/i,
  websearch: webIntent,
  webfetch: /https?:\/\/|联网|网页|上网|网上|\b(?:webpage|web search|search (?:online|the web)|browse the web)\b/i,
  browser_check: /https?:\/\/|浏览器|网页交互|点击|填表|渲染|动态网页|前端|\b(?:browser|playwright|click|rendered|fill (?:in |out )?(?:a |the )?form|interactive page)\b/i,
  semantic_check: /符号|引用|调用[者方链]|哪里.{0,5}调用|定义|诊断|编译错误|\b(?:references?|callers?|definition|diagnostics?|where is .* used|serena|CS\d{4})\b/i,
  checkpoint_review: /检查点|回退|回滚|撤销|还原|恢复.{0,6}(?:文件|修改)|\b(?:checkpoint|roll ?back|revert|undo|restore)\b/i,
};

export function nativeDiscovery(pi: ExtensionAPI) {
  return pi.getActiveTools?.().includes("tool_search") &&
    pi.getAllTools().some(t => t.name === "tool_search" && t.sourceInfo.path === "builtin:tool-search");
}

export function taskDiscovery(pi: ExtensionAPI, entry: string) {
  const temporary = new Set<string>();
  const own = () => pi.getAllTools().filter(t => t.exposure === "deferred" &&
    t.sourceInfo.path === entry && !t.namespace && Object.hasOwn(hints, t.name)).map(t => t.name);

  return {
    reset() { temporary.clear(); },
    loaded(names: string[]) {
      for (const name of own()) if (names.includes(name)) temporary.add(name);
    },
    select(prompt: string, denied: (name: string) => unknown, preferred?: string) {
      if (!nativeDiscovery(pi)) return;
      const available = own();
      const current = pi.getActiveTools();
      const next = current.filter(name => !temporary.has(name) || !available.includes(name));
      temporary.clear();
      for (const name of available) {
        if (next.includes(name) || denied(name)) continue;
        if (localOnly.test(prompt) && ["websearch","webfetch","browser_check"].includes(name)) continue;
        if (preferred === name || hints[name].test(prompt) || (["webfetch","websearch"].includes(name) && needsReferences(prompt))) {
          next.push(name);
          temporary.add(name);
        }
      }
      if (current.length !== next.length || next.some((n, i) => n !== current[i])) pi.setActiveTools(next);
      return pi.getActiveTools();
    },
  };
}
