import {ib,icon,btn,esc,clock,status,jobLabel,checkName} from "./view.mjs";

const help=[
  "help                 查看可用命令",
  "ls [目录]            列出快照文件",
  "cat <路径>           查看文件内容（前 12,000 字）",
  "find <关键词>        在当前工作中搜索",
  "diff [路径]          查看基线差异",
  "syntax [路径]        Python 语法检查",
  "pressure [路径]      验证 pa_to_bar 换算",
  "test                 按当前工作环境隔离复测",
  "history / clear      当前终端历史 / 清屏"
].join("\n");
const commands=["help","ls","cat","find","diff","syntax","pressure","test","history","clear"];
const project=w=>w.mode==="project";
const canRun=({w,data})=>project(w)?w.expires>Date.now()&&!w.direct_closed&&w.access==="http":data.wasi;
export function session(){
  return {log:[],history:[],index:0,draft:"",job:"",busy:false,scroll:null};
}
export function attachCompleted(t,previous,current,owner){
  if(!t||!previous||!current)return;
  const known=new Set(previous.filter(j=>["ok","failed"].includes(j.state)).map(j=>j.id));
  for(const j of current.slice().reverse()){
    if(j.work!==owner||!["ok","failed"].includes(j.state)||!["stdio","http"].includes(j.origin)||
       known.has(j.id)||t.log.some(line=>line.job?.id===j.id))continue;
    const origin=j.origin==="http"?"HTTP MCP":"本机 stdio";
    t.log.push({cmd:origin+" · "+checkName(j.kind),rev:j.rev,job:j});
    t.log=t.log.slice(-32);
  }
}
function logHtml(text,r,j,data){
  const links=new Map();
  const add=(path,line,label)=>{
    if(!data.files.includes(path)||!(line>0&&line<=18000))return esc(label);
    const key=path+":"+line,ref=JSON.stringify([j.id,path,+line]);
    if(links.size<12)links.set(key,btn("test-at","file",key,ref,"link"));
    return btn("test-at","",label,ref,"trace-inline");
  };
  const raw=String(text||"无日志");
  let pos=0,html="";
  for(const m of raw.matchAll(/(?:File "\/project\/([^"\r\n]+)", line (\d+)|\/project\/([^:\r\n]+?\.[cm]?js):(\d+):\d+)/g)){
    html+=esc(raw.slice(pos,m.index))+add(m[1]||m[3],m[2]||m[4],m[0]);pos=m.index+m[0].length;
  }
  if(Array.isArray(r.errors))for(const err of r.errors)add(err.path,err.line,err.path);
  return `<pre class="term">${html}${esc(raw.slice(pos))}</pre><div class="trace-links row wrap">${[...links.values()].join("")}</div>`;
}
export function report(j,data){
  let r={};
  try{r=JSON.parse(j.report)||{};}catch{}
  const text=r.log||r.cases?.map(t=>`${t.pass?"✓":"×"} ${t.Pa} Pa → ${t.actual_bar} bar    预期 ${t.expected_bar}`).join("\n")||
    (Array.isArray(r.errors)?r.errors.map(e=>e.path+":"+e.line+"  "+e.message).join("\n")||r.scope:j.report);
  return `<div class="console-job"><div class="run-title">${esc(clock(j.created))}　v${j.rev}　${esc(r.runtime||checkName(j.kind))}</div>
    <div class="${j.state==="ok"?"console-ok":"console-err"}">${esc(status(j.state))}${r.total!=null?"　"+esc(r.passed)+" / "+esc(r.total):""}${r.entry?"　"+esc(r.entry)+" · exit "+esc(r.exit_code):""}</div>
    ${logHtml(text,r,j,data)}</div>`;
}
export function terminal(t,ctx,docked=false){
  const {data,w}=ctx;
  const jobs=data.jobs.filter(j=>j.state==="failed"||j.state==="ok");
  const selected=jobs.find(j=>j.id===t.job);
  const runtime=project(w)?data.direct.engine+" · AppContainer":data.wasi?"Python · WASI":"固定检查";
  return `<section class="console${docked?" dock-terminal":""}">
   <div class="console-top row">
     ${icon("terminal",15)}<b>终端</b>
     <select id="term-jobs" class="flex" aria-label="切换输出"><option value="">当前会话 · ${esc(runtime)}</option>
     ${jobs.map(j=>`<option value="${esc(j.id)}" ${j===selected?"selected":""}>v${j.rev} · ${clock(j.created)} · ${esc(checkName(j.kind))} · ${esc(jobLabel(j))}</option>`).join("")}</select>
     ${canRun(ctx)?ib("term-run","play","复测当前 v"+w.rev+(project(w)?" · 已授权运行时":" · WASI"),"test"):""}
     ${ib("term-copy","copy","复制终端输出")}${ib("term-clear","trash","清屏 · Ctrl+L")}
     ${docked?ib("desk-dock","close","收起终端"):ib("desk-new-terminal","add","新终端")}</div>
   <div class="console-screen" tabindex="0">
    ${selected?report(selected,data):t.log.map(line=>`<div class="transcript"><div class="prompt-echo">v${line.rev} ❯ ${esc(line.cmd)}</div>${line.job?report(line.job,data):`<pre class="term ${line.error?"console-err":""}">${esc(line.text)}</pre>`}</div>`).join("")||
      `<pre class="term">WebAGY　${esc(runtime)}\n仅限当前工作快照。输入 help 查看命令。\n↑ ↓ 历史命令　Tab 补全　Ctrl+L 清屏</pre>`}
    ${t.busy?'<div class="console-busy">正在运行…</div>':""}</div>
   <div class="command-line row"><span>v${w.rev} ❯</span><input id="term-input" aria-label="受控终端命令" placeholder="输入命令或 help" spellcheck="false" autocomplete="off" maxlength="480" value="${esc(t.draft)}" ${t.busy?"disabled":""}>
    ${ib("term-submit","arrowUp","执行 · Enter")}</div>
   <div class="console-bottom row"><span class="ell flex" title="仅执行固定命令，不启动系统 Shell。日志内容仅供诊断。">${icon("shield",14)} ${esc(runtime)} · 受控命令</span>
    ${btn("term-run","","帮助","help","link")}${btn("checks","","固定检查","","link")}
    ${!project(w)&&data.wasi?btn("wasi-check","","隔离单测","","link"):""}${!docked?btn("request-test","","容器测试","","link"):""}</div>
   </section>`;
}
export function termKey(e,t,ctx){
  const input=e.target;
  if(e.key==="ArrowUp"||e.key==="ArrowDown"){
    if(t.index===t.history.length)t.unsent=input.value;
    t.index=Math.max(0,Math.min(t.history.length,t.index+(e.key==="ArrowUp"?-1:1)));
    input.value=t.draft=t.history[t.index]??t.unsent??"";
  }else if(e.key==="Tab"&&!e.shiftKey){
    const m=/^(\w+\s+)?(.*)$/.exec(input.value),opts=m[1]?ctx.data.files:commands;
    if(!input.value)return false;
    const list=opts.filter(c=>c.toLowerCase().startsWith(m[2].toLowerCase()));
    if(!list.length)return false;
    let prefix=list[0];
    for(const v of list)while(prefix&&!v.startsWith(prefix))prefix=prefix.slice(0,-1);
    input.value=t.draft=(m[1]||"")+prefix;
  }else return false;
  input.setSelectionRange(input.value.length,input.value.length);return true;
}

// Parse into a closed set of operations. Never forward raw input to a process.
export async function execute(t,raw,ctx,rpc){
  const {data,w}=ctx,cmd=raw.trim();
  if(!cmd||t.busy)return;
  const [_,op,arg=""]=/^(\S+)(?:\s+(.+))?$/.exec(cmd);
  t.draft="";t.job="";t.scroll=null;t.unsent="";
  if(op==="clear"&&!arg){t.log=[];return;}
  const line={cmd,rev:w.rev,text:""};t.log.push(line);t.log=t.log.slice(-32);
  const base={work:w.id,checkpoint:w.checkpoint_ref};
  t.busy=true;
  try{
    if(!commands.includes(op)||!["ls","cat","find","diff","syntax","pressure"].includes(op)&&arg)
      throw Error("未支持此命令或参数。输入 help 查看范围，未启动系统 Shell。");
    if(["syntax","pressure","cat","diff"].includes(op)&&arg&&!data.files.includes(arg))
      throw Error("只能指定已导入的完整相对路径。");
    if(t.history.at(-1)!==cmd)t.history.push(cmd);
    t.history=t.history.slice(-60);t.index=t.history.length;
    let result;
    switch(op){
      case "help":line.text=help;break;
      case "history":line.text=t.history.join("\n");break;
      case "ls":line.text=data.files.filter(p=>p.startsWith(arg)).join("\n")||"未找到文件";break;
      case "cat":
        if(!arg)throw Error("请指定相对路径");
        line.text=await rpc("file",{...base,path:arg,rev:w.rev});break;
      case "find":{
        if(!arg)throw Error("请指定关键词");
        const res=await rpc("invoke",{...base,op:"search_code",fields:{query:arg,offset:0}});
        line.text=res.hits.map(h=>h.path+":"+h.line+"  "+h.snippet).join("\n")||"没有匹配";
        if(res.next_offset)line.text+="\n… 更多结果可使用项目搜索";break;
      }
      case "diff":{
        const d=await rpc("diff",{...base,path:arg});
        line.text=arg?(d.selection?.path===arg?d.selection.diff:"没有改动"):
          d.files.map(f=>f.path+"   +"+f.added+" -"+f.removed).join("\n")||"没有改动";break;
      }
      case "syntax":case "pressure":
        result=await rpc("invoke",{...base,op:"run_check",fields:{path:arg||(op==="pressure"?"units.py":""),kind:op}});break;
      case "test":
        if(!canRun(ctx))throw Error("当前项目授权已结束或隔离运行时未就绪。");
        result=project(w)?await rpc("project-retest",{...base,epoch:w.epoch}):await rpc("wasi-check",base);break;
    }
    if(result)line.job=(await rpc("state",{work:w.id})).jobs.find(j=>j.id===result.job_id);
    if(result&&!line.job)line.text="已完成，请查看工作时间线。";
    if(line.text.length>12000)line.text=line.text.slice(0,12000)+"\n… 仅显示前 12,000 字";
  }catch(error){line.error=true;line.text=error.message;}
  finally{t.busy=false;}
}
