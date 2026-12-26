// Match external research, not local filename searches. Selection never grants a tool.
export const webIntent = /联网|上网|网上|全网|搜索引擎|搜一下|查一下官网|查(?:找|询)?官方文档|搜索.{0,20}(?:现成|开源|解决方案|工具|资料|攻略|官网)|有没有现成的?|现成的?(?:工具|方案)|\b(?:web search|search (?:online|the web)|look up|browse the web|research online|official docs|existing tools?)\b/i;
export const localOnly = /(?:不(?:要|能|可|用|许)?|无需|禁止|别)\s*(?:联网|上网|搜索网络|使用网络)|(?:完全|保持|仅限)离线|仅(?:用|查)本地|\b(?:offline only|fully offline|no (?:network|internet|web) access|do not (?:browse|search online)|without (?:internet|network))\b/i;

export class Research {
  active=false;
  localFirst=false;
  attempted=false;
  start(prompt=""){
    this.active=webIntent.test(prompt) && !localOnly.test(prompt);
    this.localFirst=this.active && /本地|当前目录|本机|先读|先看|先检查|结合.{0,15}文件|\b(?:local files?|installed version|read first|workspace)\b|\.(?:txt|json|ini|toml|log|md)\b/i.test(prompt) &&
      !/先(?:联网|上网|搜索)|search first/i.test(prompt);
    this.attempted=false;
  }
  policy(){
    return "Use websearch for online facts. tool_search only discovers callable tools. " +
      (this.localFirst?"Check local metadata before searching. ":"") +
      "Keep product names, versions and ambiguous abbreviations verbatim in the first search. Verify their meaning in the original language before translating. Never send private paths, documents or tokens. Check source applicability against local facts.";
  }
  narrow(body:Record<string,unknown>){
    if(!this.active || this.attempted || !Array.isArray(body.tools) || (body.tool_choice && body.tool_choice!=="auto"))return;
    const tools=body.tools;
    if(!tools.some(t=>t.function?.name==="websearch"))return;
    const filtered=tools.filter(t=>t.function?.name!=="tool_search" &&
      (!this.localFirst || !["websearch","webfetch","browser_check"].includes(t.function?.name)));
    if(this.localFirst && !filtered.some(t=>["read","ls","find","host_probe","repo_map"].includes(t.function?.name)))return;
    if(filtered.length && filtered.length!==tools.length)return {...body,tools:filtered};
  }
  observe(name:string){
    if(["read","ls","find","grep","host_probe","repo_map","project_brief","document_read","exec_command"].includes(name))this.localFirst=false;
    if(name==="websearch" || name==="webfetch")this.attempted=true;
  }
}
