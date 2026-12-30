import {$,$$,esc,icon,ib,btn,pill,input,clock,date} from "./view.mjs";

import {mountComputer} from "./computer.mjs";
import {mountUsage} from "./usage.mjs";
import {connectionBody,connectionKey} from "./connection.mjs";
import {mountOnboarding} from "./onboarding.mjs";

const defaults={layout:"engineering",awake:false,tray:false,updates:false,
  showStats:true,notice:true,failures:true,accent:"pink",zoom:100,detail:"stream",autoOverview:true};
const storageKey="webagy.ui.prefs.v1";
const scaleSteps=[75,80,90,100,110,125,140,150];
const colors=["pink","blue","jade","violet","orange"];
const ephemeral=location.search==="?smoke=1"||location.search.includes("fixture");
function load(){
  const p={...defaults};
  if(ephemeral)return p;
  try{
    const raw=JSON.parse(localStorage.getItem(storageKey));
    for(const key of Object.keys(p)){
      const v=raw?.[key];
      if(typeof p[key]==="boolean"?typeof v==="boolean":({zoom:scaleSteps,layout:["engineering","research"],detail:["stream","table"],accent:colors})[key]?.includes(v))p[key]=v;
    }
  }catch{}
  return p;
}
export const prefs=load();
function sync(){
  const d=document.documentElement;
  d.dataset.accent=prefs.accent;d.dataset.layout=prefs.layout;
  d.dataset.stats=prefs.showStats?"on":"off";
  d.dataset.detail=prefs.detail;
}
sync();
export async function initialize(rpc,toast){
  if(prefs.zoom!==100)await rpc("zoom",{percent:prefs.zoom});
  if(prefs.tray||prefs.awake)await rpc("behavior",{tray:prefs.tray,awake:prefs.awake});
  if(prefs.updates){
    const r=await rpc("updates");
    if(r.current!==r.local)toast("本机有新版本 "+r.local+"，请在菜单中查看");
  }
}
export function preferencePanel({rpc,toast,context,redraw}){
  const dialog=$("#dialog");
  let section,filter="",state,proof=null,poll,serial=0,cleanupSetup=()=>{};
  function stop(){
    ++serial;clearTimeout(poll);proof=null;cleanupSetup();cleanupSetup=()=>{};
  }
  function watch(){
    clearTimeout(poll);
    if(section!=="models"||!state.configured){proof=null;return;}
    const n=serial,node=$("#model-connection"),before=connectionKey(state);
    const live=()=>n===serial&&dialog.open&&node?.isConnected;
    poll=setTimeout(async()=>{
      if(!live())return;
      try{
        const s=await rpc("oauth-status");
        if(!live())return;
        if(connectionKey(s)!==before||proof&&s.until<=Date.now()){
          if(s.until!==state.until||s.until<=Date.now())proof=null;
          state=s;render(true);
        }else watch();
      }catch{
        if(live()){proof=null;node.innerHTML='<p>暂时无法读取连接状态。</p>'+btn("refresh-live","history","重新读取","","btn");}
      }
    },2200);
  }
  
  async function save(key,value){
    if(!Object.hasOwn(defaults,key))return;
    const next={...prefs,[key]:value};
    if(["tray","awake"].includes(key))await rpc("behavior",{tray:next.tray,awake:next.awake});
    if(key==="zoom"){
      if(!scaleSteps.includes(value))return;
      await rpc("zoom",{percent:value});
    }
    prefs[key]=value;
    if(!ephemeral)localStorage.setItem(storageKey,JSON.stringify(prefs));
    sync();redraw(key);
  }
  async function zoom(act){
    const i=scaleSteps.indexOf(prefs.zoom);
    const v=act==="zoom-reset"?100:scaleSteps[Math.max(0,Math.min(scaleSteps.length-1,i+(act==="zoom-in"?1:-1)))];
    await save("zoom",v);
    if($(".pref-main"))render(true);else toast("缩放至 "+v+"%");
  }
  const pages=[
    ["偏好设置",[["setup","安装与首次使用","download","安装 初始化 环境 向导 隧道 Cloudflare"],["general","常规","settings","界面布局 知识工作 软件工程 防止休眠 托盘 菜单栏 更新 版本 应用"],
      ["look","外观","palette","强调色 颜色 主题 缩放 状态栏 概览 调用记录 表格"],
      ["keys","键盘快捷键","keyboard","快捷键 命令面板 新建对话"],["notifications","通知","bell","测试失败 任务完成 提醒"]]],
    ["智能体",[["models","模型","spark","Gemini Web 关联应用 连接 管理连接 授权 MCP 隧道 OAuth 开发 验证 连接码"],["usage","用量","usage","配额 额度 工具调用"],
      ["permissions","权限","shield","授权 文件 访问 读写"],["browser","浏览器","globe","插件 跟随 关联 扩展"]]],
    ["系统",[["computer","这台电脑","laptop","全盘 磁盘 文件 所有盘 访问 Gemini WebAGY 只读 读写 工作引用 恢复 撤销"],["runtime","运行环境","terminal","Python Node.js WASI 测试 容器"]]]];
  const group=(name,contents)=>'<section class="pref-group"><h3>'+esc(name)+'</h3><div class="pref-box">'+contents+'</div></section>';
  const row=(title,detail,control)=>'<div class="pref-row"><div class="pref-label"><div>'+esc(title)+'</div>'+(detail?'<p>'+esc(detail)+'</p>':"")+'</div>'+control+'</div>';
  const sw=(key,title)=>'<button type="button" class="pref-switch" role="switch" data-pref="'+key+'" aria-label="'+esc(title)+'" aria-checked="'+!!prefs[key]+'"></button>';
  const toggle=(key,t,d)=>row(t,d,sw(key,t));
  const segment=(key,opts)=>'<div class="segment">'+opts.map(([v,t])=>'<button data-pref="'+key+'" data-option="'+v+'" aria-pressed="'+(v===prefs[key])+'">'+t+'</button>').join("")+'</div>';
  const layout=(key,im,title,detail)=>'<button class="layout-option" data-pref="layout" data-option="'+key+'" aria-pressed="'+(prefs.layout===key)+'">'+icon(im,16)+'<b>'+title+'</b><small>'+detail+'</small></button>';
  function body(){
    const {data,w}=context();
    const title=(h,sub)=>'<h2>'+esc(h)+'</h2><p class="pref-sub">'+esc(sub)+'</p>';
    const jump=(a,t,v="")=>btn(a,"",t,v,"btn");
    switch(section){
      case "setup":return title("安装与首次使用","检查随包运行环境，连接自己的 Cloudflare 域名、Chrome 扩展和 Gemini Web。")+'<div id="setup-panel"></div>';
      case "general":return title("常规","配置界面布局、应用行为和工作区默认设置。")+
        '<section class="pref-group"><h3>界面布局</h3><div class="layout-grid">'+
          layout("research","brief","知识工作","用于研究、写作和日常任务的简化界面。")+
          layout("engineering","tools","软件工程","用于编程、开发工具和项目管理的完整界面。")+'</div></section>'+
        group("应用",toggle("awake","防止休眠","在应用运行期间防止计算机自动休眠。")+
          toggle("tray","保留在系统托盘中","关闭窗口后，让应用保持运行并可从托盘访问。")+
          toggle("updates","自动检查更新","启动时检查本地发布包，发现新版时提醒。"))+
        group("版本",row("应用版本","","<span class=\"version\">"+esc(data.version)+"</span>"))+
        group("个人资料",row("本机称呼","仅用于工作台欢迎语。",jump("nickname","编辑")));
      case "look":return title("外观","调整强调色、窗口缩放和工作区内的信息密度。")+
        group("界面",row("强调色","应用到设置选项和开关。",'<div class="swatches">'+colors.map((c,i)=>'<button data-pref="accent" data-option="'+c+'" aria-label="'+["粉色","蓝色","绿色","紫色","橙色"][i]+'" aria-pressed="'+(prefs.accent===c)+'">'+(c===prefs.accent?icon("check",15):"")+'</button>').join("")+'</div>')+
          row("窗口缩放","调整应用内全部内容。",'<div class="zoom-control">'+ib("zoom-out","min","缩小")+jump("zoom-reset",prefs.zoom+"%")+ib("zoom-in","add","放大")+'</div>'))+
          group("工作区",toggle("showStats","顶部状态栏","显示 Gemini 剩余额度、运行中任务、调用与测试结果。")+
          toggle("autoOverview","自动展开概览","在较宽的窗口打开工作时显示右侧概览。")+
          row("调用记录","按发生时间排列，可展开查看详情。",segment("detail",[["stream","对话"],["table","表格"]])));
      case "keys":return title("键盘快捷键","使用键盘在对话、项目和工具之间切换。")+
          group("工作台",[["新建对话","Ctrl+N"],["搜索","Ctrl+K"],["命令面板","Ctrl+Shift+P"],["切换侧栏","Ctrl+B"],["概览","Ctrl+Alt+O"],["侧边面板","Ctrl+Shift+B"],["查找文件","Ctrl+P"],["新建 / 关闭标签页","Ctrl+T / Ctrl+W"],["重新打开已关闭的标签页","Ctrl+Shift+T"],["切换标签","Ctrl+Tab / Ctrl+Shift+Tab"],["最大化或还原面板","Ctrl+Shift+M"],["文件向右 / 向下拆分","Ctrl+D / Ctrl+Shift+D"],["文内查找 / 转到行","Ctrl+F / Ctrl+G"],["下一处 / 上一处改动","F7 / Shift+F7"],["停靠终端","Ctrl+`"],["设置","Ctrl+,"],["放大或缩小","Ctrl++ / Ctrl+-"],["重置缩放","Ctrl+0"],["关闭浮层","Esc"]].map(([t,k])=>row(t,"","<kbd>"+k+"</kbd>")).join(""))+
          group("对话与编辑",row("对话向右 / 向下拆分","在调用记录中使用","<kbd>Ctrl+D / Ctrl+Shift+D</kbd>")+row("保存 / 替换","在编辑器中使用","<kbd>Ctrl+S / Ctrl+H</kbd>")+row("全部保存","仅保存当前对话的编辑文件","<kbd>Ctrl+Shift+S</kbd>"));
      case "notifications":return title("通知","仅在本机窗口内提示，不发送系统通知。")+
          group("工作进度",toggle("notice","操作完成","当前工作的新工具调用完成时提醒。")+toggle("failures","失败提醒","工具或测试失败时提示查看详情。"));
      case "models":return title("模型","模型及推理强度由你在 Gemini Web 对话中选择。")+
          '<div id="model-connection">'+(state.configured?connectionBody(state,proof):
            group("当前入口",row("Gemini Web","尚未配置固定 HTTPS 地址，网络入口关闭。详见 docs/接入与权限.md。",jump("refresh-live","刷新状态"))))+'</div>';
      case "usage":return title("用量","查看 Gemini Web 剩余额度、重置时间和本机工具传输记录。")+'<div id="usage-panel"></div>'+
          group("本机记录",row("项目数","",data.projects.length)+row("工作对话","",data.works.length)+row("累计操作","含本机与 MCP 操作。",data.works.reduce((n,t)=>n+t.seq,0))+
            (w?row("当前工作",w.title,w.seq+" 次"):""));
      case "computer":return title("这台电脑","项目与磁盘共用一个 WebAGY 连接。你可以随时调整每个盘的权限。")+'<div id="computer-panel" aria-live="off"></div>';
      case "permissions":return title("权限","通过同一条连接访问项目和文件，分别管理权限。")+
          group("本机磁盘",row("这台电脑","按盘设置不开放、只读或读写，查看操作记录与恢复副本。",btn("preferences","laptop","管理磁盘","computer","btn")))+
          group("项目",row("工作授权",w?w.title:"请先打开工作对话。",jump("access","管理权限"))+row("项目开发","核对源码范围后，可授权测试通过时写回真实目录。",jump("choose-project","选择项目"))) +
          group("连接",row("Gemini Web",state.grants?"授权有效至 "+date(state.expires)+" "+clock(state.expires):state.legacy?"旧版已连接，待升级":"尚未连接",jump("oauth","查看连接")));
      case "browser":return title("浏览器","Chrome 的用量同步和对话跟随可分别开启。")+
          group("Gemini Web",row("用量同步","只在你打开官方用量页时识别额度与重置时间。",btn("preferences","usage","管理用量","usage","btn"))+
          row("对话跟随",data.follow?"已开启，切换已关联页面时跟随。":"已关闭，手动切换工作。",jump("relation","管理关联"))+
          row("插件",data.browser_seen?"最近收到事件 "+date(data.browser_seen)+" "+clock(data.browser_seen):"暂无本机浏览器事件。",jump("plugins","插件和接入")));
      case "runtime":return title("运行环境","查看当前工作台检测到的本机运行器。")+
          group("项目开发",row("Python 3.13","unittest · AppContainer",data.engines.includes("python")?"已检测":"不可用")+row("Node.js","node --test · AppContainer",data.engines.includes("node")?"已检测":"不可用"))+
          group("副本",row("WASI","纯 Python 测试",data.wasi?"已就绪":"未配置")+row("容器测试","需逐项审批",data.runner?"已配置":"未配置"));
      case "feedback":return title("提供反馈","复制不含项目名、路径或账号信息的本机版本摘要，附在问题描述中。")+
          group("诊断摘要",row("WebAGY "+data.version,"包含运行时可用性和连接状态。",jump("copy-diagnostics","复制摘要")));
      case "unassigned":return title("对话","查看和管理工作对话。")+group("项目与对话",row("本机工作","每个已保存的工作都归属一个项目。",jump("find","查找对话")));
      default:{
        const p=data.projects.find(x=>section==="project-"+x.id);
        if(!p)return title("项目","请重新选择一个项目。");
        return title(p.name,"管理项目、查看工作对话和创建新分支。")+
          group("项目范围",row("导入文件",p.stats.files+" 个文件",jump("project","管理项目",p.id)))+
          group("对话",data.works.filter(x=>x.project===p.id).map(t=>row(t.title,"v"+t.rev,jump("work","打开",t.id))).join("")+row("新建工作","",jump("new-in","新建对话",p.id)));
      }
    }
  }
  function sidebar(){
    const {data}=context(),q=filter.toLowerCase().trim();
    const groups=[...pages,["项目",data.projects.map(p=>["project-"+p.id,p.name,"folder","项目"])],["未关联项目",[["unassigned","对话","", "查找"]]],["",[["feedback","提供反馈","feedback","反馈 诊断"]]]];
    const entries=groups.map(([name,items])=>[name,items.filter(([id,t,im,tags])=>(t+" "+tags+" "+name).toLowerCase().includes(q))]).filter(([,items])=>items.length);
    if(q&&entries.length&&!entries.some(([,items])=>items.some(([id])=>id===section)))section=entries[0][1][0][0];
    $(".pref-nav").innerHTML=entries.map(([name,items])=>'<section>'+(name?'<h4>'+name+'</h4>':"")+items.map(([id,label,im])=>'<button data-page="'+esc(id)+'" aria-current="'+(section===id)+'">'+(im?icon(im,15):"")+'<span class="ell">'+esc(label)+'</span></button>').join("")+'</section>').join("")||'<p>未找到匹配的设置</p>';
  }
  function render(keep=false){
    const main=$(".pref-main"),pos=keep?main.scrollTop:0;
    const expanded=keep?$$('#model-connection details[open][data-section]').map(t=>t.dataset.section):[];
    const feedback=keep?$$('#model-connection [role=status]:not([hidden])').map(el=>[el.id,el.textContent,el.closest("section").querySelector("[data-do]")?.dataset.value]):[];
    cleanupSetup();cleanupSetup=()=>{};
    sidebar();main.innerHTML='<div class="pref-inner">'+body()+'</div>';
    for(const t of $$('#model-connection details[data-section]'))if(expanded.includes(t.dataset.section))t.open=true;
    for(const [id,text,ref] of feedback){
      const el=$("#"+id);
      if(el&&ref&&el.closest("section").querySelector("[data-do]")?.dataset.value===ref){el.hidden=false;el.textContent=text;}
    }
    if(section==="computer")mountComputer($("#computer-panel"),rpc,toast,state.service);
    if(section==="usage")mountUsage($("#usage-panel"),rpc,context().w,ephemeral);
    if(section==="setup")cleanupSetup=mountOnboarding($("#setup-panel"),rpc,toast,state);
    main.scrollTop=pos;watch();
  }
  async function open(page="general",code=null){
    const {data}=context(),prev=$(".pref-main");
    stop();
    const n=serial,s=await rpc("oauth-status");
    if(n!==serial||prev&&!prev.isConnected)return;
    state=s;proof=code;
    if(prev&&page==="models"&&section==="models"){
      render(!code);
      if(code)$(".connection-code")?.scrollIntoView({block:"nearest"});
      return;
    }
    section=page||"general";filter="";
    dialog.className="settings-window";
    dialog.innerHTML='<aside class="pref-side"><label class="pref-search">'+icon("search",14)+input("pref-search","","搜索设置")+'</label><div class="pref-nav"></div>'+
      '<button data-do="nickname" class="pref-profile"><span class="avatar">'+esc(Array.from(data.nickname)[0]?.toUpperCase())+'</span><span class="ell">'+esc(data.nickname)+'<small>WebAGY · 本机工作台</small></span></button></aside>'+
      '<div class="pref-main"></div>'+ib("dismiss","close","关闭设置","","pref-close",19);
    render();if(!dialog.open)dialog.showModal();
    $(".pref-close").focus({preventScroll:true});
    $("#pref-search").oninput=e=>{filter=e.target.value;render();};
    $(".pref-nav [aria-current=true]")?.scrollIntoView({block:"nearest"});
  }
  dialog.addEventListener("click",async e=>{
    const b=e.target.closest("[data-page],[data-pref]");if(!b)return;
    if(b.dataset.page){section=b.dataset.page;render();return;}
    const key=b.dataset.pref;
    b.disabled=true;
    try{
      await save(key,b.dataset.option??!prefs[key]);
      if($(".pref-main")){
        render(true);$$(`[data-pref="${key}"]`).find(el=>el.dataset.option===b.dataset.option)?.focus({preventScroll:true});
      }
    }catch(error){toast(error.message);b.disabled=false;}
  });
  return {open,zoom,stop};
}
