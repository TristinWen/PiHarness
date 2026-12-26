// Match external research, not local filename searches. Selection never grants a tool.
export const webIntent = /联网|上网|网上|全网|搜索引擎|搜一下|查一下官网|查(?:找|询)?官方文档|搜索.{0,20}(?:现成|开源|解决方案|工具|资料|攻略|官网)|有没有现成的?|现成的?(?:工具|方案)|\b(?:web search|search (?:online|the web)|look up|browse the web|research online|official docs|existing tools?)\b/i;
export const localOnly = /(?:不(?:要|能|可|用|许)?|无需|禁止|别)\s*(?:联网|上网|搜索网络|使用网络)|(?:完全|保持|仅限)离线|仅(?:用|查)本地|\b(?:offline only|fully offline|no (?:network|internet|web) access|do not (?:browse|search online)|without (?:internet|network))\b/i;

// Expose reference lookups when handling an unfamiliar format. No network request
// is made by discovery. Explicit offline instructions still take precedence.
export function needsReferences(prompt:string){
  return !localOnly.test(prompt) && (webIntent.test(prompt) ||
    /存档|二进制格式|不支持的格式|未知格式|兼容性问题|依赖冲突|unsupported format|unknown file format|dependency conflict|save file/i.test(prompt) &&
    /修改|编辑|转换|修复|解析|解决|排查|\b(?:edit|convert|fix|parse|resolve|diagnose)\b/i.test(prompt));
}

export class Research {
  private sources=new Set<string>();
  private missedDiscovery=false;
  private formatTask=false;
  private checkedMetadata=false;
  private stopOnGap=false;
  private workspaceInventory=false;
  private originalLanguage=false;
  private explicitUrls=new Set<string>();
  private seen=new Set<string>();
  private unverifiedRequests=0;
  private recent:Set<string>[]=[];
  private redundant=0;
  private rejected={websearch:0,webfetch:0};
  private failed=new Set<string>();
  private deniedHosts=new Set<string>();
  private counts={websearch:0,webfetch:0};
  private limits={websearch:Infinity,webfetch:Infinity};
  private errors=0;
  active=false;
  localFirst=false;
  attempted=false;
  start(prompt=""){
    this.sources.clear();
    this.missedDiscovery=false;
    this.checkedMetadata=false;
    this.stopOnGap=/不能验证|无法验证|无法确认|不能确认|不确定就|if (?:unverified|unable to verify)/i.test(prompt);
    this.seen.clear();
    this.unverifiedRequests=0;
    this.recent=[];
    this.redundant=0;
    this.rejected={websearch:0,webfetch:0};
    this.failed.clear();
    this.deniedHosts.clear();
    this.counts={websearch:0,webfetch:0};
    this.errors=0;
    const limit=(value?:string)=>value ? Number(value.replace(/[一二两三四五六七八九十]/g,c=>String("一二三四五六七八九十".indexOf(c==="两"?"二":c)+1))) : Infinity;
    this.limits={
      websearch:limit(prompt.match(/(?:最多|至多|只|限制|上限)\s*(?:搜索|查询|联网搜索)?\s*(\d+|[一二两三四五六七八九十])\s*次(?:联网)?(?:搜索|查询)|(?:最多|至多|只)(?:联网)?搜索\s*(\d+|[一二两三四五六七八九十])次|(?:at most|up to|only)\s+(\d+)\s+(?:web )?searches?\b/i)?.slice(1).find(Boolean)),
      webfetch:limit(prompt.match(/(?:最多|至多|只)?(?:读|读取|打开|抓取)\s*(\d+|[一二两三四五六七八九十])\s*(?:次|个)?(?:网页|页面)|(?:at most|up to|only)\s+(\d+)\s+(?:pages|fetches)\b/i)?.slice(1).find(Boolean)),
    };
    this.active=needsReferences(prompt);
    this.formatTask=this.active && /存档|二进制格式|未知格式|save file|unknown format/i.test(prompt);
    this.originalLanguage=this.formatTask && /[\u4e00-\u9fff]/.test(prompt) && !/英文搜|用英语|英文查|search in english/i.test(prompt);
    this.workspaceInventory=this.formatTask && /工作区|当前目录|当前文件夹|workspace|current directory/i.test(prompt);
    this.explicitUrls=new Set(prompt.match(/https?:\/\/[^\s<>"，。；）]+/gi)??[]);
    this.localFirst=this.active && /本地|当前目录|本机|先读|先看|先检查|结合.{0,15}文件|存档|[a-z]盘|\b(?:local files?|installed version|read first|workspace|save file)\b|\.(?:txt|json|ini|toml|log|md)\b/i.test(prompt) &&
      !/先(?:联网|上网|搜索)|search first/i.test(prompt);
    this.attempted=false;
  }
  review(answer:string){
    if(!this.active && !this.attempted)return;
    const cited=answer.match(/https?:\/\/[^\s<>"\x60，。；）]+/gi)??[];
    const unsupported=cited.some(link=>!this.sources.has(link.replace(/[.,;)\]]+$/,"")));
    if(unsupported || (!this.sources.size && (this.missedDiscovery||this.attempted) &&
      /已(?:找到|查到|确认)|搜索结果显示|证实|官方支持|found a|verified that|according to/i.test(answer))){
      return "Correct the answer using only evidence already returned. Omit unobserved URLs and unsupported claims. Tool discovery is not web evidence. State what remains unknown. No more calls.";
    }
  }
  policy(){
    return (this.formatTask?"For proprietary formats first search the original product name and ambiguous terms in the user's language. Then search for documented editors and supported fields. Never guess offsets. ":"") +
      "Use websearch for online facts. tool_search only discovers callable tools. " +
      (this.localFirst?"Check local identity and version metadata first. Read small manifests before large or binary files. For unknown formats verify documented support before changing data. ":"") +
      "Keep product names, versions and ambiguous abbreviations verbatim in the first search. Verify their meaning in the original language before translating. Never send private paths, documents or tokens. Check source applicability against local facts.";
  }
  exhausted(name:string){
    return (name==="websearch"||name==="webfetch") && (this.counts[name]>=this.limits[name] || this.errors>=3);
  }
  private page(input:Record<string,unknown>){
    try{
      const url=new URL(String(input.url));
      url.hash="";
      return {url:url.href,host:url.hostname};
    }catch{return {url:"",host:""}}
  }
  check(name:string,input:Record<string,unknown>){
    if(name!=="websearch" && name!=="webfetch")return;
    const stop=(reason:string)=>{
      if(++this.rejected[name]>=2)this.limits[name]=this.counts[name];
      return {block:true,reason:reason+" Use existing evidence and report gaps. Do not repeat."};
    };
    if(this.exhausted(name))return stop("Research limit reached.");
    const {url,host}=this.page(input);
    if(this.formatTask && name==="webfetch" && !this.explicitUrls.has(String(input.url)) &&
       !this.sources.has(url) && !this.sources.has(String(input.url))){
      if(++this.unverifiedRequests>=2)this.limits.webfetch=this.counts.webfetch;
      return {block:true,reason:"No source returned this URL. Do not invent repository names. Search for public documentation or report missing evidence."};
    }
    let query=String(input.query??"").trim().toLowerCase().replace(/\s+/g," ");
    if(name==="websearch" && /(?:\b[a-z]:[\\/]|\\\\|\/(?:home|users)\/|bearer\s+|(?:token|api[_-]?key|password)\s*[:=])/i.test(query))
      return stop("Remove private paths and credentials from the public query.");
    if(name==="webfetch" && this.active && !this.explicitUrls.has(String(input.url)) &&
        /(^|\.)(google\.[a-z.]+|bing\.com|duckduckgo\.com|baidu\.com|yahoo\.com)$/i.test(host) &&
        /[?&](q|wd|p)=/i.test(url))
      return {block:true,reason:"Use websearch with public terms, not a constructed search engine URL."};
    if(this.formatTask && name==="websearch" && /(?:\.(bin|sav)\b|\boffsets?\b|\b[0-9a-f]{24,}\b|偏移)/i.test(query)){
      // Reduce an over-specific lookup to public terminology. Never add local
      // file contents, user paths or inferred names to the outgoing query.
      const terms=String(input.query).replace(/\S*\.(?:bin|sav)\b\S*|\b(?:0x)?[a-f0-9]{8,}\b|\boffsets?\b|偏移(?:地址|量)?/gi," ")
        .replace(/\s+/g," ").trim();
      if(terms.length<4 || !/[\p{L}]/u.test(terms))
        return stop("No public terms left. Use the product name and supported fields.");
      input.query=terms;
      query=terms.toLowerCase();
    }
    if(this.originalLanguage && name==="websearch" && !this.counts.websearch && !/[\u4e00-\u9fff]/.test(query)){
      this.originalLanguage=false;
      return {block:true,reason:"First verify the original Chinese name and terminology with a Chinese websearch. Keep the user's abbreviations verbatim."};
    }
    if(name==="webfetch" && (this.failed.has(url)||this.deniedHosts.has(host)))
      return stop("This source was unavailable. Use a different source.");
    const key=name==="websearch" ? JSON.stringify([query,input.region??"wt-wt",input.numResults??3]) :
      JSON.stringify([url,input.offset??0,input.maxChars??16000]);
    if(this.seen.has(key))return stop("Already requested this lookup.");
    if(name==="websearch"){
      // Compare a short window only. Retain versions and leave short,
      // unrelated queries alone. Han text also gets adjacent character pairs.
      const terms=new Set(query.match(/[\p{L}\d]+(?:\.\d+)*/gu)??[]);
      for(const run of query.match(/[\u4e00-\u9fff]{3,}/g)??[])
        for(let i=1;i<run.length;i++)terms.add(run.slice(i-1,i+1));
      const similar=this.recent.filter(prev=>{
        const common=[...terms].filter(t=>prev.has(t)).length;
        return common>=5 && common*2 >= .75*(prev.size+terms.size);
      });
      if(similar.length>=3){
        if(++this.redundant>=2)this.limits.websearch=this.counts.websearch;
        return stop("Three similar searches already ran. Only pursue a different unresolved question.");
      }
      this.recent.push(terms);
      if(this.recent.length>6)this.recent.shift();
    }
    this.rejected[name]=0;
    this.seen.add(key);
    this.counts[name]++;
  }
  result(name:string,input:Record<string,unknown>,error:boolean,text:string){
    this.observe(name,error);
    if(name==="tool_search" && this.active && (error||/No matching tools/i.test(text))){
      this.missedDiscovery=true;
      return "No capability matched. This was NOT an internet search. Use websearch for public facts, never infer availability from tool_search.";
    }
    if(name!=="websearch" && name!=="webfetch")return;
    if(!error && !/^No (web results|complete citation)/i.test(text)){
      this.errors=0;
      if(name==="webfetch"){
        this.sources.add(String(input.url));
        for(const match of text.matchAll(/\]\((https?:\/\/[^\s)]+)\)/g))this.sources.add(match[1]);
      }else{
        for(const m of text.matchAll(/^\[\d+\] URL: (https?:\/\/\S+)/gm))this.sources.add(m[1]);
        return "Search excerpts only. Check product, version and platform. Do not infer field support or task completion from a title. Cite only returned URLs.";
      }
      return;
    }
    this.errors++;
    if(name==="webfetch"){
      const {url,host}=this.page(input);
      this.failed.add(url);
      if(/HTTP\s*(?:401|403|429)\b/i.test(text))this.deniedHosts.add(host);
    }
    return "This lookup supplied no verified facts. Do not repeat it. " +
      (this.errors>=3?"Stop web calls and report what remains unknown.":"Use another source or state the limitation.");
  }
  narrow(body:Record<string,unknown>){
    if(this.stopOnGap && this.attempted && this.exhausted("websearch") && this.exhausted("webfetch") &&
       this.errors>0 && Array.isArray(body.messages) && (!body.tool_choice || body.tool_choice==="auto")){
      const {tools,tool_choice,parallel_tool_calls,...rest}=body;
      return {...rest,messages:[...body.messages,{role:"user",content:
        "Research limits reached after an unsuccessful lookup. Give a concise final answer in the original language. Separate verified evidence from unknowns. Do not speculate about fields or claim unverified changes."}]};
    }
    if(!this.active || (this.attempted && (!this.formatTask || this.sources.size)) ||
      !Array.isArray(body.tools) || (body.tool_choice && body.tool_choice!=="auto"))return;
    const tools=body.tools;
    if(!tools.some(t=>t.function?.name==="websearch"))return;
    if(this.workspaceInventory && this.localFirst && tools.some(t=>t.function?.name==="ls"))
      return {...body,tools:tools.filter(t=>t.function?.name==="ls")};
    const filtered=tools.filter(t=>t.function?.name!=="tool_search" &&
      (!this.localFirst || !["websearch","webfetch","browser_check"].includes(t.function?.name)));
    if(this.localFirst && !filtered.some(t=>["read","ls","find","host_probe","repo_map"].includes(t.function?.name)))return;
    if(this.formatTask && this.checkedMetadata && !this.localFirst && this.counts.websearch<2 && !this.explicitUrls.size){
      const lookup=filtered.filter(t=>t.function?.name==="websearch");
      if(lookup.length)return {...body,tools:lookup};
    }
    if(filtered.length && filtered.length!==tools.length)return {...body,tools:filtered};
  }
  observe(name:string,error=false){
    if(!error && ["read","document_read","host_probe"].includes(name))this.checkedMetadata=true;
    if(["read","ls","find","grep","host_probe","repo_map","project_brief","document_read","exec_command"].includes(name))this.localFirst=false;
    if(name==="websearch" || name==="webfetch")this.attempted=true;
  }
}
