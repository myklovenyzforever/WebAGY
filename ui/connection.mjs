import {btn,clock,date,esc,icon,pill} from "./view.mjs";

// The exact text on screen is also the clipboard payload. Never include a
// connection code, expected answer, OAuth data or a different work.
export function trialPrompt(id) {
  return "请使用 WebAGY 做一次只读验证。先调用 resume_work，work_ref 为 "+id+
    "。再用同一个 work_ref 和返回的 checkpoint_ref 调用 read_file，读取 sample.csv。"+
    "请返回文件中的样本编号、换算成 bar 的压力、CH₄ 和 C₂H₆ 的吸附量及单位。"+
    "不要写入或执行命令。若调用失败，请说明是哪一步和具体报错，不要猜测数据。";
}

export function developmentPrompt(id) {
  return "请用 WebAGY 独立完成两轮 Python 开发验证，work_ref = "+id+"。先调用 resume_work，核对任务，阅读 README.md、源码、测试和数据，依据 development.tests 中的失败定位问题。第一轮只用一次 propose_patch 合并修复 units.py 和 metrics.py。工具会在独立副本自动运行 WASI unittest。读返回的 tests.log 和新 checkpoint_ref 后直接进入第二轮，用一次 propose_patch 实现 screening.py 的 rank_materials，并新增 test_regression.py 覆盖零乙烷边界。若仍失败请根据堆栈继续修复。不要修改已有测试，不要调用 Docker、Shell 或写报告，不要动其他工作。后续调用使用最新 checkpoint_ref，每轮换一个 request_key，同一请求重试才复用。最后调用 workspace_diff 审查，汇报每轮测试通过数、最终差异和未验证项。除 Google 要求的确认外，不用等我说继续。";
}

export function developmentCard(s) {
  const d=s.development,active=d?.expires>Date.now();
  const fresh=active&&d.original&&d.remaining===12;
  const status=d?.tests?pill("v"+d.rev+" · "+d.tests.passed+"/"+d.tests.total+" 通过",d.tests.state==="ok"?"green":"amber"):"";
  const note=!s.wasi?"本机未就绪。请先按《连续开发与测试》核对隔离运行时。":
    !active?"在单独的吸附筛选项目里修复单位与选择性、编写排名功能并复测。只授权合成副本 30 分钟，最多 12 次。":
    fresh?"在 Gemini 普通新对话输入 @ 选中 WebAGY，粘贴下方任务。留意网页写入确认。":
    "请在原 Gemini 对话继续。可查看每次修改、测试结果和差异。";
  return `<section class="stack box trial-card"><div class="row wrap"><b class="flex">连续开发验证</b>${status}</div>
    <p>${esc(note)}</p>
    ${fresh?`<details data-section="dev"><summary>查看完整任务</summary><div id="development-prompt">${esc(developmentPrompt(d.id))}</div></details>`:""}
    ${active?`<p class="help">仅限示例副本 · ${clock(d.expires)} 收回 · 剩余 ${d.remaining} 次修改</p>`:""}
    <div class="row wrap">${fresh?btn("copy-development","copy","复制开发验证任务",d.id,"btn primary"):
      !active&&s.wasi?btn("new-development","add","新建隔离开发示例","","btn primary"):""}
      ${d?btn("work","note","查看开发记录",d.id,"link"):""}</div>
    <p id="development-feedback" role="status" hidden></p></section>`;
}

export function connectionKey(s) {
  const t=s.trial;
  return JSON.stringify([s.configured,s.origin,s.url,s.legacy,s.drives,s.until,s.grants,s.expires,s.client_until,s.stage,
    s.development,s.development?.expires>Date.now(),s.wasi,
    s.service.connected,s.service.running,t?.id,t?.opened,t?.read,t?.expires,t?.expires>Date.now()]);
}

export function trialCard(t,linked) {
  const active=t?.expires>Date.now();
  const status=t?.read?pill("已读取 · "+clock(t.read),"green"):
    !active?"":t.opened?pill("已核对工作，等待读取","amber"):pill("等待首次调用");
  const history=t?btn("work","note","查看调用记录",t.id,"link"):"";
  const proof=t?.sample?'<p class="trial-proof">请核对 Gemini 回复中的样本编号 <code>'+
    esc(t.sample)+'</code>。本机只确认了文件读取，无法看到网页回复。</p>':"";
  const info=active?'<p>在 Gemini 普通新对话输入 <b>@</b>，选中 <b>WebAGY</b>，再粘贴并发送下方文字。</p>'+
    '<div id="trial-prompt" dir="auto">'+esc(trialPrompt(t.id))+'</div>'+
    '<p class="help">本示例仅开放一行合成数据，至 '+date(t.expires)+' '+clock(t.expires)+'。无需发送连接码。</p>':
    '<p class="help">'+(t?"原示例的只读验证已结束。":"")+'创建独立的 sample.csv，只开放一行合成吸附数据，1 小时后自动收回读取权限。</p>';
  return '<section class="stack box trial-card"><div class="row wrap"><b class="flex">'+
    (linked?"":"3　")+'验证只读调用</b>'+status+'</div>'+proof+
    (t?.read&&active?'<details data-section="read"><summary>再次查看验证任务</summary><div class="stack">'+info+'</div></details>':info)+
    '<div class="row wrap">'+(active?btn("copy-trial","copy","复制验证任务",t.id,"btn"+(t.read?"":" primary")):
    btn("new-trial","add","创建只读示例","","btn"+(linked&&!t?.read?" primary":"")))+history+
    '</div><p id="trial-feedback" role="status" hidden></p></section>';
}

export function connectionBody(s,proof=null) {
  const svc=s.service,t=s.trial;
  const online=svc.connected;
  const valid=proof&&s.until>Date.now()&&proof.origin===s.origin;
  const state=online?"隧道在线":svc.running?"隧道连接中":svc.available?"隧道已停止":"未配置本机隧道";
  const linked=s.grants>0;
  const code=valid?'<div class="connection-code"><b class="mono">'+esc(proof.code)+'</b><small>一次有效 · '+clock(s.until)+' 到期</small></div>':"";
  const exchanging=s.stage==="exchange";
  const arm=!exchanging&&(online||!svc.available)&&!(valid&&s.stage==="login")?btn("oauth-arm","lock",valid?"换一个码":linked?"重新授权":"生成连接码","","btn"+(valid||linked?"":" primary")):"";
  const stepHint=exchanging?"本机已确认，正在等 Google 换取令牌。请回到 Gemini，不要重复提交连接码。":
    valid&&s.stage==="login"?"授权页已打开。请用这个码完成当前页面，不要重复提交。":
    valid?"请到 Gemini 添加下方地址。连接码只在授权页输入一次。":
    linked&&s.expires?"当前连接有效至 "+date(s.expires)+" "+clock(s.expires)+"。工作权限单独设置。":
    !online&&svc.available?"先启动隧道，确认在线后再连接。":"先生成连接码，再到 Gemini 添加应用。";
  const button=svc.running?btn("stop-live","close","停止隧道","","btn"):svc.available?btn("start-live","play","启动隧道","","btn primary"):"";
  const ready=linked&&!valid&&!exchanging;
  const setup=
    '<div class="stack box"><div class="row"><b class="flex">1　准备本机授权</b>'+arm+'</div>'+code+
    '<p>'+esc(stepHint)+'</p>'+
    '<p class="help">连接成功将替换旧连接，原 HTTP 工作与磁盘需重新授权。只在你刚从 Gemini 打开的 '+esc(s.origin)+' 授权页输入连接码，无需 Google 密码。请勿把码发到聊天里。</p></div>'+
    '<div class="stack box connection-panel"><b>2　添加自定义应用</b><p>Gemini → Settings → Connected Apps → Custom apps</p>'+
    (s.legacy?'<p class="help">升级时请在 Gemini 的旧 WebAGY 详情中选择「移除应用」，再用下方地址添加一次。仅关闭开关可能仍显示已关联。</p>':"")+
    '<div class="row wrap"><code class="flex">'+esc(s.url||s.origin+"/v4/mcp")+'</code>'+btn("copy-endpoint","copy","复制地址","","btn")+'</div></div>';
  const lifetime=s.registration_days&&s.idle_days?
    `新注册最长 ${s.registration_days} 天，连续 ${s.idle_days} 天无成功调用则过期。刷新令牌不延长闲置期。`:"";
  const project=ready?`<section class="pref-group"><h3>工作权限</h3><div class="pref-box">
    <div class="pref-row"><div class="pref-label">项目开发<p>仅限选中的文件。自动测试通过后写回项目，不限修改轮数。</p></div>
    ${btn("choose-project","folder","选择项目开发","","btn primary")}</div>
    <div class="pref-row"><div class="pref-label">已有工作<p>按对话查看、调整或收回访问权限。</p></div>${btn("open-authorizations","shield","管理授权","","btn")}</div>
    </div></section>`:"";
  const trial=t?.read&&ready?`<details class="connection-settings" data-section="trial"><summary>只读连通验证 · 已读取</summary>${trialCard(t,ready)}</details>`:trialCard(t,ready);
  const manage=`<section class="pref-group"><h3>连接管理</h3>
    <div class="pref-box">${ready?`<details class="connection-settings" data-section="setup"><summary>MCP 地址与重新授权</summary><div class="stack">${setup}</div></details>`:""}
    <div class="pref-row"><div class="pref-label">本机隧道<p>关闭工作台后隧道仍会运行。双击桌面快捷方式可恢复上次运行的连接，手动停止后保持离线。</p></div>${online||!ready?button:""}</div>
    ${linked||s.legacy?`<div class="pref-row"><div class="pref-label">授权期限<p>${esc(lifetime)}${s.client_until?"注册截止 "+date(s.client_until)+" "+clock(s.client_until)+"。":""}</p></div>
      ${btn("oauth-revoke","","撤销全部 HTTP 授权","","btn red")}</div>`:""}</div></section>`;
  return `<section class="pref-group"><h3>当前入口</h3><div class="pref-box">
    <div class="pref-row"><div class="pref-label"><div class="row wrap">${icon("gemini",18)}Gemini Web
      ${pill(state,online?"green":"amber")}${pill(linked?"OAuth 已授权":s.legacy?"旧版已连接":"尚未授权",linked?"green":s.legacy?"amber":"")}</div>
      ${ready?`<p>${esc(stepHint)}</p>`:""}</div>${ready&&!online?button:""}
      ${btn("refresh-live",valid?"lock":"history",valid?"隐藏连接码":"刷新状态","","btn")}</div>
    ${ready?"":`<div class="stack setup">${setup}</div>`}</div></section>
    <section class="pref-group"><h3>跨盘文件</h3><div class="pref-box"><div class="pref-row">
      <div class="pref-label">本机磁盘<p>${s.drives?"已开放"+(s.drives.writable?"读写":"只读")+" · "+(s.drives.allChats?"所有对话":"凭工作引用")+"。":"磁盘访问默认关闭。"}项目与磁盘共用一个 WebAGY，在桌面逐盘调节权限。</p></div>
      ${btn("preferences","laptop","这台电脑","computer","btn")}</div></div></section>
    ${project}
    <section class="pref-group"><h3>连接验证</h3><div class="pref-box">${ready?developmentCard(s):""}${trial}</div></section>
    ${manage}`;
}
