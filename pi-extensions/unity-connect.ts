import { spawn, execFile } from "node:child_process";
import { existsSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { createConnection } from "node:net";
import { setTimeout as delay } from "node:timers/promises";
import { Type } from "@earendil-works/pi-ai";
import { defineTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { output, type Runner } from "./host.ts";
import type { localMcp } from "./local-mcp.ts";

function listening(port:number) {
  return new Promise<boolean>(resolve=>{
    const s=createConnection(port,"127.0.0.1");
    const finish=(ok:boolean)=>{s.destroy();resolve(ok)};
    s.once("connect",()=>finish(true)).once("error",()=>finish(false)).setTimeout(500,()=>finish(false));
  });
}

export function unityConnection(pi:ExtensionAPI,root:string,run:Runner,bridge:ReturnType<typeof localMcp>) {
  let child:ReturnType<typeof spawn>|undefined;
  pi.on("session_shutdown",async ()=>{
    if(child?.pid && child.exitCode===null && child.signalCode===null)
      await new Promise(resolve=>execFile("taskkill.exe",["/PID",String(child!.pid),"/T","/F"],{windowsHide:true},resolve));
    child=undefined;
  });
  return defineTool({
    name:"unity_connect",label:"Unity MCP",
    description:"Connect Unity MCP and verify actual Editor instances. Set openEditor only for a user request to open a specific project. No project installs.",
    parameters:Type.Object({project:Type.Optional(Type.String()),openEditor:Type.Optional(Type.Boolean())}),
    async execute(_id,p,signal,_update,ctx){
      if(!ctx.isProjectTrusted?.() || process.platform!=="win32") throw Error("Trusted Windows workspace required.");
      const rows=(await bridge.catalog(ctx,signal)).filter(r=>/^(unity[-_]?mcp|unity|mcpforunity)$/i.test(r.name));
      const {name,url}=rows[0]??{name:"unityMCP",url:"http://127.0.0.1:8080/mcp"};
      if(!url || rows.some(r=>r.url!==url)) throw Error("Check Unity HTTP endpoint and disabled servers in /mcp.");
      const port=Number(new URL(url).port||80);
      const managed=pi.getMcpServers().some(s=>s.name===name)&&!bridge.owned.has(name);
      if(signal?.aborted) throw Error("Cancelled");
      let opened=false;
      let editorExit:number|null=null;
      const started=Date.now();
      const project=path.resolve(ctx.cwd,p.project||".");
      if(p.openEditor){
        const versionFile=path.join(project,"ProjectSettings/ProjectVersion.txt");
        if(!existsSync(versionFile)||!existsSync(path.join(project,"Assets")))
          throw Error("Ask for the Unity project path containing Assets and ProjectSettings.");
        const version=readFileSync(versionFile,"utf8").match(/^m_EditorVersion: ([\w.]+)/m)?.[1];
        const editors:string[]=(await run("host_probe.py",[],signal)).unityEditors;
        const editor=editors.find(x=>version && x.split(path.sep).includes(version))??(editors.length===1?editors[0]:undefined);
        if(!editor || !ctx.hasUI || !await ctx.ui.confirm("Open Unity project? Scripts may run.",editor+" → "+project+" (requires "+version+")"))
          throw Error("Open the project manually with Unity "+version+".");
        if(signal?.aborted) throw Error("Cancelled");
        const app=spawn(editor,["-projectPath",project],{stdio:"ignore",detached:true});
        await new Promise((resolve,reject)=>app.once("spawn",resolve).once("error",reject));
        app.once("exit",code=>{editorExit=code});
        app.unref();
        opened=true;
      }
      if(!managed && !bridge.owned.has(name)){
        const start=!await listening(port);
        const env=path.join(root,".local/unity-mcp/env");
        const exe=path.join(env,"Scripts/python.exe");
        if(start && !existsSync(exe)) throw Error("Unity MCP offline runtime missing. Start HTTP server in Unity or follow README setup.");
        if(!ctx.hasUI || !await ctx.ui.confirm(start?"Start local Unity MCP and connect?":"Connect to Unity MCP?",url))
          throw Error("Connection not approved.");
        if(start && !signal?.aborted){
          if(!child || child.exitCode!==null){
            child=spawn(exe,["-I","-m","main","--transport","http","--http-url","http://127.0.0.1:"+port],
              {cwd:env,stdio:"ignore",windowsHide:true,env:{...process.env,UNITY_MCP_TELEMETRY_ENABLED:"0",UNITY_MCP_SKIP_STARTUP_CONNECT:"1",PYTHONUTF8:"1"}});
            await new Promise((resolve,reject)=>child!.once("spawn",resolve).once("error",reject));
          }
          for(let i=0; i<80 && child.exitCode===null && !await listening(port);i++) await delay(250,undefined,{signal});
          if(!await listening(port)) throw Error("Unity MCP startup failed. Check runtime and port.");
        }
      }
      if(!managed) await bridge.connect(name,url,ctx,signal);
      for(let i=0;;i++){
        const call=await ctx.executeTool("read_mcp_resource",{server:name,uri:"mcpforunity://instances"});
        if(call.isError) throw Error("Cannot verify Unity instances. Check /mcp and HTTP session.");
        const body=call.result.content.find(x=>x.type==="text")?.text??"";
        const parsed=JSON.parse(body);
        const instances=parsed.data?.instances??parsed.instances;
        if(!Array.isArray(instances)||parsed.success===false) throw Error("Unexpected Unity instance response.");
        if(opened && editorExit!==null && editorExit!==0){
          const log=path.join(process.env.LOCALAPPDATA||"","Unity/Editor/Editor.log");
          const licensing=existsSync(log) && statSync(log).mtimeMs>=started && statSync(log).size<8000000 &&
            /No valid Unity Editor license found/i.test(readFileSync(log,"utf8"));
          throw Error(licensing?"No valid Unity license. Activate in Unity Hub before retrying.":"Unity exited with code "+editorExit+". Check Editor.log and Unity Hub license before retrying.");
        }
        const target=opened || p.project ? path.basename(project).toLowerCase() : undefined;
        const matches=target ? instances.filter(x=>typeof x?.name==="string" && x.name.toLowerCase()===target) : instances;
        if(matches.length || !opened || i>=20)
          return output({server:name,opened,instances,candidates:matches.map(x=>x.id),
            next:matches.length===1?"Confirm the instance ID before editing. Project names alone do not verify paths.":
              matches.length?"Ask which instance ID to use.":"No matching editor. Ask for project path if unknown. Check MCP for Unity package and Start Session in the Editor. Do not repeat until state changes."});
        await delay(1500,undefined,{signal});
      }
    }
  });
}
