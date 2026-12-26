const causes:[RegExp,string][]=[
  [/no valid unity|unity hub license/i,"Check Unity Hub activation. Stop until licensed."],
  [/access is denied|permission denied|unauthorizedaccess|拒绝访问|权限不足/i,"Report the permission boundary. Do not escalate."],
  [/cannot find path|enoent|no such file|找不到路径|系统找不到指定的文件/i,"Use host_probe with the path, or list its parent. Confirm the target."],
  [/not recognized|commandnotfound|command not found|无法将.+识别|不是内部或外部命令/i,"Use host_probe for installed tools, or a direct file tool."],
  [/parsererror|unexpected token|syntax error|缺少表达式|意外的标记/i,"Avoid shell nesting. Use a direct tool or inspect the syntax."],
  [/econnrefused|connection refused|积极拒绝|handshake timed out/i,"Verify the listener with windows_status or check local_mcp configuration."],
];
function group(name:string){
  return ["bash","powershell","exec_command","write_stdin"].includes(name)?"shell":
    ["unity_connect","local_mcp"].includes(name)?name:"";
}
export class FailureRoute {
  private last="";
  private repeats=0;
  private cause=-1;
  reset(){this.last="";this.repeats=0;this.cause=-1}
  observe(name:string,failed:boolean,text:string){
    const route=group(name);
    if(!failed){ if(route || ["edit","write","ls","host_probe","windows_status","read"].includes(name)) this.reset(); return; }
    if(!route)return;
    const index=causes.findIndex(([pattern])=>pattern.test(text.slice(0,4096)));
    if(index<0){this.reset();return}
    this.repeats=route===this.last && index===this.cause?this.repeats+1:1;
    this.cause=index;this.last=route;
  }
  block(name:string){
    if(this.last && group(name)===this.last && this.repeats>=3)
      return {block:true,reason:"Same failure three times. "+causes[this.cause][1]+" Obtain new evidence before retrying."};
  }
}
