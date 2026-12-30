// The browser supplies the user's opt-in excerpt, never a model answer.
// Everything below a question is derived from this page of the local journal.
import {esc,icon,clock,date,ago,ib} from "./view.mjs";

export function displayPrompt(original){
  let s=String(original||"").trim().replace(/^(?:你说|You said)\s*[:：]?\s+/i,"");
  // Older Gemini bubbles sometimes rendered a preview followed by the full
  // duplicate. Discard a preview only when the complete prefix matches again.
  for(const stop of s.matchAll(/(?:\.\.\.|…)\s*/g)){
    const prefix=s.slice(0,stop.index).trim(),tail=s.slice(stop.index+stop[0].length).trim();
    if(prefix.length>=16&&tail.length>prefix.length&&tail.startsWith(prefix)){s=tail;break;}
  }
  return s;
}
function relativeSpan(rows){
  const start=rows[0].at;
  const finish=Math.max(...rows.map(r=>r.at+Math.max(0,Number(r.details.elapsed)||0)));
  const sec=Math.round((finish-start)/1000);
  const time=sec>3599?Math.floor(sec/3600)+" 小时 "+Math.floor(sec/60)%60+" 分钟":
    sec>=60?Math.floor(sec/60)+" 分 "+sec%60+" 秒":sec+" 秒";
  return sec>0?" · 跨度 "+time:"";
}
const basename=s=>s.replaceAll("\\","/").replace(/\/$/,"").split("/").pop();
function jump(row,body,title,css=""){
  return `<button type="button" class="trace-link ${css}" data-inspect="${row.seq}" title="${esc(title)}">${body}</button>`;
}
function report(rows,{label,outcome,tone}){
  const changed=rows.filter(r=>r.kind==="change"&&r.state==="done"&&!r.problem&&!r.request&&!r.live);
  const writes=changed.filter(r=>["write_file","create_file","edit_text","apply_tested_patch"].includes(r.op));
  const files=new Map(writes.flatMap(r=>r.paths.map(path=>[path,r])));
  const running=rows.filter(r=>r.live),reused=rows.filter(r=>r.kind==="reuse");
  const tests=new Map(),read=rows.filter(r=>r.kind==="read"&&!r.request&&!r.problem&&!r.live);
  const checks=[];
  for(const r of rows){
    if(r.kind!=="run"||r.request||r.live)continue;
    const key=r.op+"\n"+r.group;
    if(!tests.has(key))tests.set(key,[]);
    tests.get(key).push(r);
  }
  const status=r=>jump(r,`<b class="${tone(r)}">${esc(outcome(r)||"已完成")}</b>`,clock(r.at)+" · 打开本次记录");
  const names=new Map();
  for(const group of tests.values())names.set(group[0].op,(names.get(group[0].op)||0)+1);
  for(const group of tests.values()){
    const first=group[0],last=group.at(-1),d=last.details;
    const description=esc(label(last))+(names.get(last.op)>1&&last.directory?" · "+esc(last.directory):"");
    const diff=group.length>1&&outcome(first)!==outcome(last)?status(first)+" → ":"";
    const trace=d.outputs?.files!=null?"，生成 "+d.outputs.files+" 个临时文件":"";
    const duration=d.elapsed>0?`<small>${(d.elapsed/1000).toFixed(2)} 秒</small>`:"";
    checks.push(`<li>${jump(last,description,"查看记录与输出","check-name")}　${diff}${status(last)}${trace}${duration}</li>`);
  }
  const filesMarkup=[...files.entries()].slice(0,12).map(([path,r])=>
    jump(r,`<code>${esc(basename(path))}</code>`,path+" · 查看写入记录","write-path")).join("、");
  const lines=[];
  if(running.length)lines.push(`${jump(running[0],"<strong>正在执行</strong>","查看正在进行的操作")} ${esc(label(running[0]))}。`);
  if(files.size){
    const patches=writes.filter(r=>r.op==="apply_tested_patch"&&r.details.state==="written");
    const count=patches.length===writes.length?"已写回":"已写入";
    lines.push(`${count} <strong>${files.size} 个文件</strong>，包括 ${filesMarkup}${files.size>12?" 等":""}。`);
    const verified=patches.filter(r=>r.details.total!=null&&r.details.passed!=null);
    if(verified.length){
      const score=verified.map(r=>jump(r,esc(({pytest:"pytest",npm_test_build:"npm 测试与构建",npm_test:"npm 测试"})[r.details.suite]||"测试")+
        ` <b>${r.details.passed}/${r.details.total}</b>`,"查看写回前的检查")).join("，");
      lines.push("补丁验证通过，"+score+"。");
    }
  }
  const other=changed.filter(r=>!writes.includes(r));
  if(other.length)lines.push(jump(other[0],"已完成 "+other.length+" 次其他文件操作","核对文件操作")+"。");
  if(read.length&&checks.length===0&&!changed.length){
    const groups=new Map();
    for(const r of read){
      if(!groups.has(r.op))groups.set(r.op,{row:r,n:0});
      groups.get(r.op).n++;
    }
    lines.push("已完成"+[...groups.values()].slice(0,6).map(({row,n})=>jump(row,esc(label(row))+(n>1?" "+n+" 次":""),"查看读取记录")).join("、")+(groups.size>6?"等操作":"")+"。");
  }
  if(checks.length){
    const firstWrite=rows.indexOf(writes[0]),lastWrite=rows.lastIndexOf(writes.at(-1));
    const performed=r=>r.kind==="run"&&!r.request&&!r.live;
    const caption=firstWrite<0?"独立检查结果":rows.findLastIndex(performed)<firstWrite?"改动前的检查":
      rows.findIndex(performed)>lastWrite?"写回后的独立检查":"检查与复测";
    lines.push(`<div class="check-caption">${caption}</div><ul class="turn-checks">${checks.join("")}</ul>`);
  }
  if(reused.length)lines.push(jump(reused[0],`有 ${reused.length} 次请求复用了已有操作`,"查看复用记录")+"，没有重复执行。");
  const errors=rows.filter(r=>r.problem&&(r.kind!=="run"||r.request));
  if(errors.length)lines.push(jump(errors[0],esc(label(errors[0]))+" · "+esc(outcome(errors[0]))+(errors.length>1?" 等 "+errors.length+" 条异常":""),"查看异常记录","issue-link")+"。");
  if(!lines.length)lines.push(jump(rows.at(-1),esc(label(rows.at(-1)))+" · "+esc(outcome(rows.at(-1))||"查看记录"),"查看操作"));
  return lines.map(s=>s.startsWith("<div")?s:"<p>"+s+"</p>").join("");
}
export function exchange({rows,id,question,kind,time,context,shown,progress,live,open,content,details}){
  const first=rows[0],last=rows.at(-1),prompt=displayPrompt(question);
  const origin=rows.every(r=>r.estimate)?"自动匹配 · 未核实":rows.some(r=>r.estimate)?"含自动匹配 · 未核实":rows.every(r=>r.manual)?"本机归档":rows.some(r=>r.manual)?"含本机归档":rows.some(r=>r.taskPath)?"任务路径":id?"网页回执":"轮次待核对";
  const timestamp=`<time title="首次调用 · ${date(first.at)} ${clock(first.at)}">${ago(first.at)}</time>`;
  const ask=prompt?`<div class="ask-stack">
    <div class="turn-question"><span>${esc(prompt)}</span>
      <button class="ask-more" type="button" aria-expanded="false" hidden>展开全文 ${icon("down",13)}</button></div>
    <div class="ask-footer">${timestamp}${ib("journal-prompt","copy","复制发起问题",first.seq,"",15)}
      <button class="ico go-process" type="button" aria-label="定位本轮调用" title="定位本轮调用" data-inspect="${first.seq}">${icon("list",16)}</button></div>
    </div>`:"";
  const explanation=rows.some(r=>r.estimate)?origin:rows.length<first.roundCount?"仅显示这一轮的部分记录":origin;
  const summary=report(rows,details);
  return `<article class="work-exchange" data-exchange="${id}">
    ${ask}
    <details class="turn-block" data-round="${id}" ${open?"open":""}>
      <summary class="turn-head" title="${esc(time)} · ${esc(progress)}">
        <span class="turn-stats"><span>${live?"执行中 · ":""}${shown}${relativeSpan(rows)}</span>${icon("next",14)}</span>
        <span class="turn-title"><b>${kind}</b>${context}</span>
      </summary>
      <div class="turn-content"><div class="trace-meta">${esc(progress)}<time>${esc(time)}</time></div>${content}</div>
    </details>
    <div class="turn-summary"><div class="report-body">${summary}</div></div>
    <div class="report-footer">${ib("journal-report","copy","复制执行摘要",first.seq,"",15)}
      <span>本机执行记录</span><span>·</span><span>${explanation}</span><span>·</span>
      <time title="最近调用 · ${date(last.at)} ${clock(last.at)}">${clock(last.at)}</time>
    </div></article>`;
}
