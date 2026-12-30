import {btn,esc,icon,pill} from "./view.mjs";
import {connectionBody,connectionKey} from "./connection.mjs";

const steps=[
  ["environment","检查运行环境","先检查必需组件。Node.js、Git 和 GitHub CLI 只在使用对应工具时需要。"],
  ["network","连接自己的域名","创建独立的 Cloudflare Tunnel，不经过 WebAGY 作者的服务器。"],
  ["browser","连接 Chrome 扩展","可选。用来同步对话和额度，跳过也能在 Gemini 里使用工具。"],
  ["gemini","关联 Gemini Web","在 Gemini 的 Connected Apps 中添加自定义应用，只输入一次性连接码。"],
  ["access","开放这台电脑","逐盘选择关闭、只读或读写。磁盘权限默认关闭。"]
];

export function setupBody(state){
  const s=state||{},ready=s.grants>0;
  return `<section class="pref-group"><h3>安装检查</h3><div class="pref-box">
    <div class="pref-row"><div class="pref-label"><div>${icon("spark",18)} WebAGY 首次使用</div>
      <p>五步完成本机连接。已有配置和授权不会自动更改。</p></div>
      ${pill(ready?"已关联":s.configured?"等待关联":"待配置",ready?"green":"amber")}</div></div></section>
    <p id="setup-feedback" class="setup-feedback" role="status" hidden></p>
    <div class="setup-steps">${steps.map(([id,title,detail],i)=>`<section class="setup-step ${i===0?"current":""}" data-step="${id}">
      <span class="setup-number">${i+1}</span><div><h3>${title}</h3><p>${detail}</p><div class="setup-step-body"></div></div>
    </section>`).join("")}</div>
    <p class="help">配置只写入当前安装目录的 local 文件夹。可随时在设置中停止隧道、撤销 Chrome 站点权限或收回磁盘访问。</p>`;
}

export function mountOnboarding(node,rpc,toast,state){
  let serial=0,env=state,token="",expiry,disposed=false,cleanupWatch=()=>{};
  function clearToken(){clearTimeout(expiry);token="";}
  const stopped=()=>disposed||!node.isConnected;
  const q=(selector,root=node)=>root.querySelector(selector);
  function note(text,error=false){
    const n=q("#setup-feedback");
    if(n){n.hidden=false;n.textContent=text;n.className="setup-feedback"+(error?" red":"");}
  }
  function clearNote(){const n=q("#setup-feedback");if(n)n.hidden=true;}
  async function environment(){
    clearToken();const n=++serial;
    node.innerHTML=setupBody(env);note("正在核对本机环境…");
    try{
      env=await rpc("setup-environment");
      if(n!==serial||stopped())return;
      cleanupWatch();cleanupWatch=()=>{};
      node.innerHTML=setupBody(env);
      const e=env;
      const rows=[
        ["Python 3.13",e.python?.available?"已检测":"缺失",e.python?.available],
        ["WebView2 Runtime",e.webview2?.available?"已检测":"未检测到",e.webview2?.available],
        ["WASI 隔离运行库",e.wasi?.available?"已就绪":"未就绪",e.wasi?.available],
        ["cloudflared",e.cloudflared?.available?"已就绪":"缺失",e.cloudflared?.available],
        ["Chrome",e.chrome?.available?"已检测":"未检测到",e.chrome?.available],
        ["Node.js",e.node?.available?e.node.version||"已检测":"可选 · 未检测到",e.node?.available],
        ["Git",e.git?.available?e.git.version||"已检测":"可选 · 未检测到",e.git?.available],
        ["GitHub CLI",e.gh?.available?e.gh.version||"已检测":"可选 · 未检测到",e.gh?.available]
      ];
      const envNode=q('[data-step="environment"] .setup-step-body');
      if(envNode)envNode.innerHTML=`<div class="setup-env">${rows.map(([a,b,ok])=>`<div><span>${esc(a)}</span><span class="${ok?"green":"muted"}">${esc(b)}</span></div>`).join("")}</div>
        <p class="help">Python、WebView2 SDK、WASI 和 cloudflared 随安装包提供。WebView2 Runtime 缺失时请重新运行安装器。</p>`;
      if(!e.configured){
        const net=q('[data-step="network"] .setup-step-body');
        if(net)net.innerHTML=`<div class="stack setup-form">
          <label>Cloudflare API Token<input id="setup-token" type="password" autocomplete="off" spellcheck="false" placeholder="仅本次配置使用，不写入磁盘"></label>
          <label>WebAGY 专用域名<input id="setup-host" type="text" autocomplete="off" spellcheck="false" placeholder="例如 webagy.example.com"></label>
          <p class="help">需要一个已接入 Cloudflare 的域名。Token 仅授予 Account / Cloudflare Tunnel / Edit、Zone / Zone / Read、Zone / DNS / Edit、Zone / DNS / Read。仅限目标账户和域名。</p>
          <div class="row wrap">${btn("setup-preview","search","检测域名","","btn")}<span class="help">这一步只读取，不创建资源。</span></div>
          <div id="setup-review" hidden></div></div>`;
      }else{
        const net=q('[data-step="network"] .setup-step-body');
        if(net)net.innerHTML=`<div class="row wrap"><code class="flex">${esc(e.origin)}</code>${pill(e.service?.connected?"在线":e.service?.running?"连接中":"已停止",e.service?.connected?"green":"amber")}
          ${btn("setup-live","play",e.service?.running?"重新读取状态":"启动隧道","","btn")}</div><p class="help">隧道配置已加密保存在本机。更换域名前请先停止并撤销旧连接。</p>`;
      }
      const input=q("#setup-token");
      const invalidate=()=>{clearToken();const review=q("#setup-review");if(review)review.hidden=true;clearNote();};
      input?.addEventListener("input",invalidate);
      q("#setup-host")?.addEventListener("input",invalidate);
      const browser=q('[data-step="browser"] .setup-step-body');
      const extension=await rpc("companion-path");
      if(stopped()||n!==serial)return;
      if(browser)browser.innerHTML=`<ol class="setup-list">
          <li>打开 Chrome 的 <code>chrome://extensions</code>，开启右上角「开发者模式」。</li>
          <li>点「加载已解压的扩展程序」，选择下面的 companion 文件夹。</li>
          <li>打开 WebAGY 扩展，只开启需要的「用量同步」和「同步对话列表」，批准 Gemini 站点权限。</li></ol>
        <div class="row wrap"><code id="setup-extension" class="flex">${esc(extension)}</code>${btn("setup-copy","copy","复制扩展路径","","btn")}${btn("setup-open-folder","folder","打开扩展文件夹","","btn")}${btn("setup-open-chrome","globe","打开 Chrome 扩展管理","","btn")}</div>
        <p class="help">本机通信宿主 ${e.native_host==="registered"?pill("已注册","green"):pill("未注册","amber")}。Chrome 不允许网页或安装包静默安装扩展。</p>
        ${e.native_host!=="registered"?btn("setup-register","shield","登记本机通信宿主","","btn"):""}`;
      if(e.configured){
        const gemini=q('[data-step="gemini"] .setup-step-body');
        if(gemini)gemini.innerHTML='<div id="setup-connection"></div>';
        const conn=q("#setup-connection");
        cleanupWatch=mountConnection(conn,rpc,toast,e,next=>{env=next;updateAccess(next);});
      }else{
        const gemini=q('[data-step="gemini"] .setup-step-body');
        if(gemini)gemini.innerHTML='<p class="help">完成上方域名配置并确认隧道在线后，这里会显示 MCP 地址和连接码。</p>';
      }
      updateAccess(e);
    }catch(error){if(n===serial&&!stopped())note(error.message||"环境检查失败",true);}
  }
  function updateAccess(e=env){
    const access=q('[data-step="access"] .setup-step-body');
    if(!access)return;
    const linked=e.grants>0;
    access.innerHTML=`<p>${linked?"Gemini 已授权。":"关联后，"}在「这台电脑」中逐盘授权。建议先只读，确认需要写文件时再开放对应磁盘。</p>
      <div class="row wrap">${btn("setup-access","laptop","打开磁盘权限","","btn primary")}${btn("setup-check","check","重新检查环境","","btn")}</div>`;
    for(const id of ["environment","network","browser","gemini","access"])q(`[data-step="${id}"]`)?.classList.toggle("current",
      e.configured?((id==="access"&&linked)||(id!=="access"&&!linked)):id==="environment"||id==="network");
  }
  async function pollResult(result){
    if(stopped())return;
    try{
      if(result.error){clearToken();note(result.error,true);return;}
      if(result.configured){clearNote();toast("Cloudflare 隧道已创建并保存在本机");await environment();return;}
      if(result.ready){
        clearNote();const review=q("#setup-review");
        if(review){review.hidden=false;review.innerHTML=`<div class="setup-review"><b>即将创建</b><p>专用域名 <code>${esc(result.hostname)}</code></p>
          <p>检测到 Zone <code>${esc(result.zone)}</code>。将新建一个隧道、远程 Ingress 和 CNAME，不覆盖已有 DNS。确认后才会创建。</p>
          <div class="row wrap">${btn("setup-create","check","确认创建并保存","","btn primary")}<span class="help">预览有效 3 分钟。管理令牌仅用于本次配置。</span></div></div>`;}
      }
    }catch(error){if(!stopped())note(error.message||"读取配置状态失败",true);}
  }
  async function click(event){
    const el=event.target.closest("[data-do]");
    if(!el||el.disabled)return;
    event.stopPropagation();
    el.disabled=true;
    try{
      const act=el.dataset.do;
      if(act==="setup-preview"||act==="setup-create"){
        const field=q("#setup-token");if(!field)return;
        if(act==="setup-preview"){clearToken();token=field.value.trim();field.value="";}
        else if(!token){note("检测已过期，请重新粘贴令牌并检测域名。",true);return;}
        const host=q("#setup-host").value;
        if(!token){note("请先粘贴 Cloudflare API Token",true);return;}
        const form=field.closest(".setup-form");
        const fields=[...form.querySelectorAll("input,button")];
        fields.forEach(b=>b.disabled=true);
        try{
          const pending=rpc(act,{token,hostname:host,...(act==="setup-create"?{confirm:true}:{})});
          if(act==="setup-create")clearToken();
          else expiry=setTimeout(clearToken,180000);
          await pending;
          while(!stopped()){
            const result=await rpc("setup-result");
            if(!result.busy){await pollResult(result);break;}
            note("正在连接 Cloudflare，请稍候…");
            await new Promise(resolve=>setTimeout(resolve,700));
          }
        }finally{fields.forEach(b=>b.disabled=false);}
      }else if(act==="setup-copy"){
        await rpc("copy",{text:q("#setup-extension").textContent});toast("扩展路径已复制");
      }else if(act==="setup-open-folder"){
        await rpc("open-extension-folder",{gesture:true});
      }else if(act==="setup-open-chrome"){
        await rpc("open-extensions",{gesture:true});
      }else if(act==="setup-register"){
        await rpc("quota-control",{action:"register",confirm:true});toast("本机通信宿主已登记");await environment();
      }else if(act==="setup-live"){
        if(!env.service?.running)await rpc("network-open");toast("已请求启动隧道");await environment();
      }else if(act==="setup-check"){clearNote();await environment();}
      else if(act==="setup-access")window.dispatchEvent(new CustomEvent("webagy-setup-page",{detail:"computer"}));
    }catch(error){clearToken();note(error.message||"操作失败",true);}
    finally{if(el.isConnected)el.disabled=false;}
  }
  node.addEventListener("click",click);
  environment();
  return ()=>{disposed=true;clearToken();serial++;cleanupWatch();node.removeEventListener("click",click);};
}

export function mountConnection(node,rpc,toast,state,update){
  let serial=0,timer,proof=null,key=connectionKey(state),env=state;
  const stopped=()=>!node.isConnected;
  function paint(){
    if(stopped())return;
    node.innerHTML=connectionBody(env,proof);
    const b=node.querySelector(".connection-code");
    if(b)b.scrollIntoView({block:"nearest"});
  }
  function watch(){
    clearTimeout(timer);if(stopped()||!env.configured)return;
    const n=serial;
    timer=setTimeout(async()=>{
      if(n!==serial||stopped())return;
      try{
        const s=await rpc("oauth-status");
        if(stopped()||n!==serial)return;
        const k=connectionKey(s);env=s;
        if(k!==key){key=k;update?.(s);paint();}
        watch();
      }catch{if(n===serial&&!stopped())watch();}
    },2200);
  }
  async function click(event){
    const el=event.target.closest("[data-do]");if(!el||el.disabled)return;
    event.stopPropagation();
    const act=el.dataset.do;
    if(act==="oauth-arm"){
      el.disabled=true;
      try{proof=await rpc("oauth-arm");env=await rpc("oauth-status");key=connectionKey(env);update?.(env);paint();}catch(error){toast(error.message);}
      finally{if(el.isConnected)el.disabled=false;}return;
    }
    if(act==="copy-endpoint"){
      await rpc("copy",{text:env.url||env.origin+"/v4/mcp"});toast("MCP 地址已复制");return;
    }
    if(act==="start-live"){
      el.disabled=true;try{await rpc("network-open");await new Promise(r=>setTimeout(r,400));env=await rpc("oauth-status");update?.(env);paint();}
      catch(error){toast(error.message);}finally{if(el.isConnected)el.disabled=false;}return;
    }
    if(act==="stop-live"){
      el.disabled=true;try{await rpc("network-close");env=await rpc("oauth-status");update?.(env);paint();}
      catch(error){toast(error.message);}finally{if(el.isConnected)el.disabled=false;}return;
    }
    if(act==="refresh-live"){
      el.disabled=true;try{proof=null;env=await rpc("oauth-status");update?.(env);paint();}
      catch(error){toast(error.message);}finally{if(el.isConnected)el.disabled=false;}return;
    }
    window.dispatchEvent(new CustomEvent("webagy-setup-connection",{detail:{act,value:el.dataset.value||""}}));
  }
  node.addEventListener("click",click);paint();watch();
  return ()=>{serial++;clearTimeout(timer);node.removeEventListener("click",click);};
}
