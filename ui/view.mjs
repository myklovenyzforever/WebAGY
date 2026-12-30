import {icon} from "./icons.mjs";
export {icon};
export const $ = s => document.querySelector(s);
export const $$ = s => Array.from(document.querySelectorAll(s));
export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
}
export const btn = (act, image, title, value="", cls="") => `<button type="button" data-do="${act}" data-value="${esc(value)}" class="${cls}">${image?icon(image):""}${esc(title)}</button>`;
export const ib = (act,image,title,value="",cls="",size=17) => `<button type="button" aria-label="${esc(title)}" title="${esc(title)}" data-do="${act}" data-value="${esc(value)}" class="ico ${cls}">${icon(image,size)}</button>`;
export const choice = (act,im,title,detail,val="") => `<button class="choice" data-do="${act}" data-value="${esc(val)}">${icon(im,20)}<span class="flex">${esc(title)}<small>${esc(detail)}</small></span>${icon("next",15)}</button>`;
export const pick = (act,im,title,val="",trailing="",on=false) => `<button data-do="${act}" data-value="${esc(val)}" class="pick ${on?"on":""}" title="${esc(title)}">${icon(im)}<span class="ell">${esc(title)}</span>${trailing}</button>`;
export const empty = (im,t,sub="",extra="") => `<div class="empty">${icon(im,28)}<h3>${esc(t)}</h3><small>${esc(sub)}</small>${extra}</div>`;
export const pill = (v,cls="") => `<span class="pill ${cls}">${esc(v)}</span>`;
export const select = (id,opts,selected) => `<select id="${id}">${opts.map(o=>{const [v,t]=Array.isArray(o)?o:[o,o];return `<option value="${esc(v)}" ${v===selected?"selected":""}>${esc(t)}</option>`;}).join("")}</select>`;
export const field = (t,v) => `<label><span class="label">${esc(t)}</span>${v}</label>`;
export const input = (id,t="",ph="",max=160) => `<input id="${id}" type="text" maxlength="${max}" value="${esc(t)}" placeholder="${esc(ph)}" autocomplete="off" spellcheck="false">`;
export const area = (id,v="",n=5,ph="") => `<textarea class="field" id="${id}" rows="${n}" placeholder="${esc(ph)}" spellcheck="false">${esc(v)}</textarea>`;
export const footer = (act,t,value="",cls="primary") => `<div class="footer">${btn("dismiss","","取消","","btn")}${btn(act,"",t,value,"btn "+cls)}</div>`;
export const hint = (text,warn=false) => `<div class="callout ${warn?"warn":""}">${esc(text)}</div>`;
export const pad = n=>String(n).padStart(2,"0");
export function clock(stamp) {
  const d=new Date(stamp);
  return [d.getHours(),d.getMinutes(),d.getSeconds()].map(pad).join(":");
}
export function date(stamp) {
  const d=new Date(stamp);
  return d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate());
}
export function ago(stamp,short=true) {
  const ms=Date.now()-stamp;
  if(!short) return date(stamp)===date(Date.now()) ? "今天" : date(stamp);
  if(ms<60000) return "刚刚";
  if(ms<3600000) return Math.floor(ms/60000)+" 分钟前";
  if(ms<86400000) return Math.floor(ms/3600000)+" 小时前";
  return Math.floor(ms/86400000)+" 天前";
}
export const size = b => b<1024?b+" B":b<1048576?(b/1024).toFixed(1)+" KB":(b/1048576).toFixed(1)+" MB";
export const opName = {editor_save:"保存代码",
  project_retest:"本机复测",project_baseline:"项目基线测试",apply_project_patch:"修改与自动测试",run_project_tests:"项目复测",undo_disk:"撤销项目写入",compare:"核对目录",batch_read:"批量读取",
  resume_work:"核对工作版本", workspace_snapshot:"查看项目快照", read_file:"读取",search_code:"搜索项目",code_outline:"提取声明",workspace_diff:"检查差异",
  propose_patch:"提交修改",apply:"应用修改",reject:"拒绝",restore:"恢复副本",run_check:"运行检查",request_test:"申请测试",job_status:"查看任务状态",
  approve_test:"批准容器测试",test_result:"测试完成",wasi_check:"隔离单测",access:"更新授权",save_report:"保存报告",save_checkpoint:"保存工作进度",read_artifact:"读取产物",analyze_file:"分析",pair_receipt:"生成关联回执"
};
export const status = s=>({ok:"通过",pending:"待审查",rejected:"已拒绝",stale:"版本已过期",expired:"授权已变化",failed:"失败",applied:"已应用",running:"运行中",unknown:"需核实"})[s]||s;
export const channel = v=>({http:"HTTP MCP",stdio:"本机 stdio",local:"仅本机"})[v]||v;
export const checkName = v=>({pressure:"Pa → bar 表达式",syntax:"Python 语法",python_unittest:"Python unittest · 容器",native_unittest:"本机测试 · AppContainer",wasi_unittest:"隔离单测 · WASI"})[v]||v;

export function wasiReport(j){
  if(!["native_unittest","wasi_unittest"].includes(j?.kind))return null;
  try{return JSON.parse(j.report);}catch{return null;}
}
export function jobLabel(j){
  const r=wasiReport(j);
  return r?`${r.passed}/${r.total} 通过${r.entry?" · 试跑退出 "+r.exit_code:""}`:status(j.state);
}

// Most recent result for each revision, in revision order. A local retest
// should not look like another round of model edits.
export function testProgress(jobs){
  const byRev=new Map();
  for(const j of jobs){
    if(!byRev.has(j.rev)&&wasiReport(j))byRev.set(j.rev,j);
  }
  if(byRev.size<2)return "";
  const revisions=[...byRev.values()].sort((a,b)=>a.rev-b.rev).slice(-13);
  return `<div class="test-progress row wrap" aria-label="各版本最近一次测试">
    ${revisions.map(j=>`<button data-do="job" data-value="${esc(j.id)}" title="查看 v${j.rev} 测试日志">
      <span>v${j.rev}</span><b class="${j.state==="ok"?"green":"red"}">${esc(jobLabel(j))}</b></button>`).join(icon("next",13))}
  </div>`;
}

export function table(heads,rows) {
  return `<div class="table-holder"><table class="kv"><thead><tr>${heads.map(h=>"<th>"+esc(h)+"</th>").join("")}</tr></thead><tbody>${rows.map(r=>"<tr>"+r.map(v=>"<td>"+esc(v??"—")+"</td>").join("")+"</tr>").join("")}</tbody></table></div>`;
}
const num = v=>typeof v==="number"?String(+v.toPrecision(6)):v??"—";
export function plot(data) {
  if(!data?.points?.length) return "";
  const px = data.points.map(p=>p[0]),py=data.points.map(p=>p[1]);
  const minX=Math.min(...px),maxX=Math.max(...px),minY=Math.min(...py),maxY=Math.max(...py);
  const min=minY>=0?0:minY, max=maxY<=0?0:maxY;
  const x=v=>80+350*(v-minX)/(maxX-minX || 1),y=v=>210-180*(v-min)/(max-min||1);
  let lines="";
  for(let i=0;i<=4;i++) {
    const pos=210-45*i;
    lines+=`<path d="M80 ${pos}H430" stroke="#e2e6ed"/><text x="71" y="${pos+4}" text-anchor="end">${esc(num(min+(max-min)*i/4))}</text>`;
  }
  const pts=data.points.map(([a,b])=>`<circle cx="${x(a)}" cy="${y(b)}" r="4" fill="#3976d2" stroke="#fff" stroke-width="1.2"/>`).join("");
  return `<div class="plot"><svg viewBox="0 0 495 268" role="img" aria-label="数据散点图"><text x="80" y="16" class="axis">${esc(data.y.slice(0,47))}</text>${lines}
    <text x="80" y="229" text-anchor="middle">${esc(num(minX))}</text><text x="430" y="229" text-anchor="middle">${esc(num(maxX))}</text><text x="255" y="253" class="axis" text-anchor="middle">${esc(data.x.slice(0,44))}</text>
    ${pts}</svg><small>${data.paired} 个数值对 · ${data.sampled?"等序号抽样显示 80 点":"全部显示"} · 未拟合</small></div>`;
}
export function artifact(a) {
  if(a.kind==="report")return '<div class="markdown">'+esc(a.body)+'</div>';
  const d=JSON.parse(a.body);
  let html="";
  if(d.kind==="pressure"){
    html=`<h3>${d.passed} / ${d.total} 通过</h3>`+table(["输入 Pa","期望 bar","实际 bar","结果"],d.cases.map(r=>[r.Pa,r.expected_bar,r.actual_bar,r.pass?"通过":"失败"]));
  }else if(d.kind==="syntax"){
    html=`<h3>${d.passed} / ${d.total} 通过</h3>`+(d.errors.length?table(["路径","行","列","问题"],d.errors.map(r=>[r.path,r.line,r.column,r.message])):"")+hint(d.paths.join(" · "));
  }else if(d.kind==="table"){
    html=plot(d.plot)+table(["列名","有效数","均值","样本标准差"],d.columns.map(r=>[r.name,r.numeric,num(r.mean),num(r.sample_sd)]))
      +`<small>${d.rows} 行 · 跳过 ${d.ragged_rows_excluded} 条列数异常记录</small>`;
  }else if(d.kind==="errors"){
    html=plot(d.plot)+table(["预测误差","结果"],[["有效数值对",d.paired],["排除",d.excluded],["MAE",num(d.mae)],["RMSE",num(d.rmse)],["偏差",num(d.bias)],["R²",num(d.r2)],["最大绝对误差",num(d.max_abs)],["所在记录（含表头）",d.worst_record]]);
  }else if(d.kind==="xvg"||d.kind==="lammps"){
    html=plot(d.plot)+table(["所选区段","结果"],[["区段总数",d.blocks],["原文行号",d.first_line+" – "+d.last_line],["无效数值对",d.excluded_pairs],["最小值",num(d.min)],["均值",num(d.mean)],["最大值",num(d.max)],["末值",num(d.last)],["横轴非递减",d.x_monotonic?"是":"否"]])+hint("列名 · "+d.columns.join(" / ")+(d.warning_lines.length?"　需核对行 "+d.warning_lines.join(", "):""));
  }else if(d.kind==="raspa"){
    html=table(["条件","数值","单位","行"],d.conditions.map(r=>[r.name,r.value,r.unit,r.line]))+table(["组分","类型","吸附量","±","单位","行"],d.loadings.map(r=>[r.component,r.quantity,r.value,r.reported_plus_minus,r.unit,r.line]));
  }else if(d.kind==="paper"){
    html=table(["行","候选标题"],d.sections.map(r=>[r.line,r.heading]))+hint("候选 DOI · "+(d.doi_candidates.join("  ")||"未提取到"));
  }
  return html+`<p class="help">${esc(d.note||d.scope)}</p>${d.path?btn("open-file","file",d.path,d.path,"link"):""}<details><summary>原始检查记录</summary><pre class="source">${esc(JSON.stringify(d,null,2))}</pre></details>`;
}
