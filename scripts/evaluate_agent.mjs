import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {join,resolve,relative,isAbsolute} from "node:path";
import {fileURLToPath} from "node:url";

const root=fileURLToPath(new URL("../",import.meta.url));
const cwd=process.cwd(), agentDir=join(cwd,"../agent");
mkdirSync(agentDir);
Object.assign(process.env,{PI_OFFLINE:"1",PI_CODING_AGENT_DIR:agentDir,PI_SKIP_VERSION_CHECK:"1",PIHARNESS_AUTO_THINKING:"0"});
const sdk=new URL("../.local/pi/node_modules/@earendil-works/pi-coding-agent/dist/index.js",import.meta.url);
const pi=await import(sdk.href);
const {builtInExtensions}=await import(new URL("./extensions/index.js",sdk));
const provider=JSON.parse(readFileSync(join(root,".local/pi-data-bonsai/models.json"),"utf8")).providers.piharness;
const modelsPath=join(agentDir,"models.json");
writeFileSync(modelsPath,JSON.stringify({providers:{piharness:{api:"openai-completions",apiKey:"local-only",
  baseUrl:"http://127.0.0.1:18080/v1",compat:provider.compat,models:provider.models}}}));
const modelRuntime=await pi.ModelRuntime.create({authPath:join(agentDir,"auth.json"),modelsPath,allowModelNetwork:false,refreshOnCreate:false});
const model=modelRuntime.getModel("piharness","bonsai-2.5-27b");
if(!model || model.baseUrl!=="http://127.0.0.1:18080/v1") throw Error("Expected local Bonsai profile");
const tools=["read","ls","find","grep","edit","tool_search"];
const calls=[];
let previous="", repeats=0;
function guard(api){
  api.on("tool_call",e=>{
    const arg=e.input;
    calls.push(e.toolName);
    const signature=JSON.stringify([e.toolName,arg]);
    if(signature===previous) repeats++;
    previous=signature;
    if(calls.length>14)return {block:true,terminate:true,reason:"Evaluation budget reached"};
    if(e.toolName==="tool_search")return;
    const handles=e.toolName==="windows_status" && arg.kind==="handles";
    const file=handles?arg.value:arg.path??".";
    const rel=relative(cwd,resolve(cwd,file));
    if((!tools.includes(e.toolName)&&!handles)||rel.startsWith("..")||isAbsolute(rel)||file.includes(":")&&!isAbsolute(file)||
       e.toolName==="edit"&&rel!=="config.json"||e.toolName==="find"&&arg.pattern?.includes(".."))
      return {block:true,reason:"Only local fixture reads and config.json edits allowed"};
  });
}
const settingsManager=pi.SettingsManager.inMemory({extensions:[join(root,"pi-extensions/piharness-tools.ts")],
  defaultTools:tools,retry:{enabled:false},compaction:{enabled:false}});
const resourceLoader=new pi.DefaultResourceLoader({cwd,agentDir,settingsManager,extensionFactories:[guard,...builtInExtensions],
  noSkills:true,noPromptTemplates:true,noThemes:true,noContextFiles:true});
await resourceLoader.reload();
if(resourceLoader.getExtensions().errors.length) throw Error("Extension load failed");
const {session}=await pi.createAgentSession({cwd,agentDir,settingsManager,resourceLoader,modelRuntime,model,
  thinkingLevel:"off",sessionManager:pi.SessionManager.inMemory(cwd)});
const timeout=setTimeout(()=>session.abort(),90000);
try{
  await session.bindExtensions({uiContext:{notify(){},setWidget(){},setStatus(){}}});
  await session.prompt(process.argv[2]);
  const last=session.messages.at(-1);
  if(last?.role!=="assistant"||last.errorMessage) throw Error(last?.errorMessage||"Incomplete response");
  writeFileSync(join(agentDir,"result.json"),JSON.stringify({calls,repeats,answer:last.content.filter(x=>x.type==="text").map(x=>x.text).join("\n")}));
}finally{
  clearTimeout(timeout);
  await session.extensionRunner.emit({type:"session_shutdown",reason:"quit"});
  session.dispose();
  await modelRuntime.dispose();
}
