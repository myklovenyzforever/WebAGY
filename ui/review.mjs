import {esc,btn,ib,icon,pill,hint,empty,status,jobLabel} from "./view.mjs";

function emphasize(a,b,side){
  const text=side?b:a;
  if(a==null||b==null||a===b)return esc(text);
  let start=0,end=0,limit=Math.min(a.length,b.length);
  while(start<limit&&a[start]===b[start])start++;
  while(end<limit-start&&a[a.length-1-end]===b[b.length-1-end])end++;
  return esc(text.slice(0,start))+"<mark>"+esc(text.slice(start,text.length-end))+"</mark>"+esc(text.slice(text.length-end));
}

// One grid row per pair. Wrapped lines grow together and both sides share one scrollbar.
export function diffBody(d,split){
  let a=0,b=0,i=0,old=[],next=[],rows=[],blocks=0;
  const cell=(line,n,style,sign)=>`<div class="delta ${style}" data-n="${n??""}" data-sign="${sign}"><span>${line}</span></div>`;
  const row=(s,flag="")=>`<div class="delta-row ${flag}">${s}</div>`;
  function flush(){
    if(!old.length&&!next.length)return;
    const id=++blocks;
    const start=rows.length;
    if(split){
      for(let j=0;j<Math.max(old.length,next.length);j++){
        const l=old[j],r=next[j];
        rows.push(row((l==null?cell("",null,"void",""):cell(emphasize(l,r,false),a++,"removed","−"))+
          (r==null?cell("",null,"void",""):cell(emphasize(l,r,true),b++,"added","+"))));
      }
    }else{
      old.forEach((l,j)=>rows.push(row(cell(emphasize(l,next[j],false),a++,"removed","−"))));
      next.forEach((r,j)=>rows.push(row(cell(emphasize(old[j],r,true),b++,"added","+"))));
    }
    rows[start]=rows[start].replace('<div ',`<div data-change="${id}" `);
    old=[];next=[];
  }
  for(const raw of d.diff.split("\n")){
    if(i++<2||!raw)continue;
    const m=/^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(raw);
    if(m){flush();a=+m[1];b=+m[2];rows.push(`<div class="chunk">${esc(raw)}</div>`);continue;}
    if(raw[0]==="-"){if(next.length)flush();old.push(raw.slice(1));}
    else if(raw[0]==="+")next.push(raw.slice(1));
    else if(raw[0]===" "){
      flush();const text=esc(raw.slice(1));
      rows.push(row(split?cell(text,a,"","")+cell(text,b,"",""):cell(text,a+" · "+b,"","")));a++;b++;
    }else if(raw[0]==="\\"){
      const side=next.length?next:old;
      if(side.length)side[side.length-1]+=" ⟨无行尾换行⟩";
      else rows.push('<div class="chunk">无行尾换行</div>');
    }
  }
  flush();
  return `<div class="diff ${split?"paired":"unified"}" tabindex="0">${split?'<div class="delta-guide"><span>修改前</span><span>修改后</span></div>':""}${rows.join("")||'<div class="chunk">仅文件状态变化</div>'}</div>`;
}

export function reviewPage(tab,{w,data,undo,planFor}){
  const {files,selection:d}=tab.diff,plan=data.plans.find(p=>p.id===tab.value);
  const test=plan?.state==="applied"?data.jobs.find(j=>planFor(j)?.id===plan.id):null;
  const pre=plan?.diagnostics?JSON.parse(plan.diagnostics):null;
  const pending=plan?.state==="pending",bad=pre&&pre.passed!==pre.total;
  const sum=key=>files.reduce((v,f)=>v+f[key],0);
  const counts=f=>`<span class="counts"><span class="green">+${f.added}</span> <span class="red">−${f.removed}</span></span>`;
  const list=files.map(f=>`<button class="review-file${d.path===f.path?" selected":""}" data-do="diff-file" data-value="${esc(f.path)}"
    title="${esc(f.path)}">${icon(tab.seen.has(f.path)?"check":"file",14)}<span class="ell flex">${esc(f.path)}</span>${counts(f)}</button>`).join("");
  const select=`<select id="review-scope" aria-label="选择审查范围"><option value="">相对导入基线 · v${w.rev}</option>${data.plans.map(p=>
    `<option value="${esc(p.id)}" ${tab.value===p.id?"selected":""}>${esc((p.applied?"v"+p.rev+" → v"+p.applied:status(p.state))+" · "+p.reason)}</option>`).join("")}</select>`;
  const tools=`<div class="review-tools row wrap"><b>审查</b>${select}
    <span class="flex"></span>${w.mode==="project"?ib("access","shield","项目授权"):ib("compare","sync","与本机目录核对")}
    ${ib("versions","history","历史版本")}${!plan&&d?ib("export","download","导出全部补丁","diff")+ib("export","folder","导出副本","copy"):""}</div>`;
  return `<div class="review-page">${tools}
    ${plan?`<div class="scope-note">${esc(plan.reason)} · ${status(plan.state)} ${test?btn("job","terminal","单测 "+jobLabel(test),test.id,"link"):""}</div>`:""}
    ${pre?hint("Python 语法预检 · "+pre.passed+" / "+pre.total+" 通过"+(bad?"。"+pre.errors.map(t=>t.path+" 第 "+t.line+" 行 "+t.message).join("。"):""),bad):""}
    ${d?`<div class="review-total row">${ib("desk-list",tab.hideList?"next":"down","切换改动文件列表")}<span>${files.length} 个文件</span>${counts({added:sum("added"),removed:sum("removed")})}
      <small class="right">已审阅 ${tab.seen.size} / ${files.length}</small></div>
      ${tab.hideList?"":`<div class="review-list">${list}</div>`}
      <div class="diff-head row wrap"><b class="ell flex" title="${esc(d.path)}">${esc(d.path)}</b>
       <div class="row hunk-nav">${ib("desk-change","arrowUp","上一处改动 · Shift+F7","-1")}<small id="change-index"></small>${ib("desk-change","arrowDown","下一处改动 · F7","1")}</div>
       ${ib("desk-pair","split","并排打开完整新旧文件")}${ib("desk-copy-patch","copy","复制此文件补丁")}
       <div class="segment">${["分屏","统一"].map((t,i)=>`<button data-do="split" data-value="${1-i}" aria-pressed="${tab.split===!i}">${t}</button>`).join("")}</div></div>
      ${diffBody(d,tab.split)}
      <div class="review-bottom row wrap"><label class="row"><input id="review-check" type="checkbox" ${tab.seen.has(d.path)?"checked":""}>已审阅</label>
      ${files.length>1?btn("desk-next-diff","next","下一文件","","link"):""}<span class="flex"></span>${undo}
      ${pending?btn("reject","close","拒绝提案",plan.id,"btn")+btn(bad?"confirm-bad":"accept","check","应用整个提案",plan.id,"btn primary"):
        pill(w.mode==="project"?"磁盘 v"+data.direct?.disk_rev:"独立副本")}</div>`:
       empty("check","没有文件差异",plan?"该提案没有文本改动":"当前工作与导入基线一致",btn("files","file","查看文件","","btn"))}</div>`;
}
