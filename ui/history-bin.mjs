import {btn,esc,icon,clock,date,footer,hint,empty} from "./view.mjs";

// Only the desktop can ask to remove, restore or purge a history selection.
// Never send names, ids or selection fingerprints to the browser or MCP.
export async function manageHistory(act,value,{rpc,modal,hide,toast,refresh}){
  const reload=async()=>{
    hide();
    await refresh(true);
  };
  const list=async()=>{
    const {rows,check}=await rpc("history-overview");
    const total=rows.reduce((sum,r)=>sum+r.count,0);
    const content=rows.map(r=>{
      const ref=JSON.stringify({id:r.id,at:r.at});
      return `<div class="history-bin-row">
        ${icon(r.chat?"gemini":r.kind==="folder"?"folder":"history",17)}
        <div class="history-bin-content"><b title="${esc(r.title)}">${esc(r.title)}</b>
          <small>${r.manual?"本机删除":"网页列表移除"} · ${r.count} 次调用 · ${date(r.at)} ${clock(r.at).slice(0,5)}</small></div>
        <div class="row">${btn("history-restore","","恢复",ref,"btn")}${btn("history-confirm-purge","","彻底删除",ref,"red")}</div>
      </div>`;
    }).join("");
    return modal("最近删除",rows.length?
      `<div class="row bin-actions"><span class="flex">${rows.length} 组 · ${total} 条调用</span>${btn("history-ask-empty","trash","一键清空",JSON.stringify({check,total,count:rows.length}),"btn red")}</div><p class="help">恢复或清除本机记录不会修改网页、磁盘文件或撤销备份。</p><div class="history-bin-list">${content}</div>`:
      empty("trash","最近删除为空","已删除的对话和调用记录会先保存在这里。"));
  };
  if(act==="history-dismiss"){
    const count=await rpc("history-dismiss",JSON.parse(value));
    await reload();
    return toast(count+" 条记录已退回未归属 · 保留原始记录");
  }
  if(act==="history-bin")return list();
  if(act==="history-pick-task"){
    const params=JSON.parse(value);
    const {check,choices,count,verified,start,end}=await rpc("history-task-targets",params);
    return modal("按任务拆分归档",
      `<p>把这条任务路径中尚无独立回执的 <b>${count} 条</b>作为单独一组归档。已核对的 ${verified} 条仍保留在原回复。</p>
        <div class="help">${date(start)} ${clock(start)} – ${date(start)!==date(end)?date(end)+" ":""}${clock(end)}</div>
        <div class="filing-choices">${choices.map(r=>`<label><input type="radio" name="taskTarget" value="${esc(r.key)}"><span><b>${esc(r.title)}</b></span></label>`).join("")}</div>`+
      hint("用于切到其他对话续做同一任务。只改变本机归档，可右键撤销。拆分后不再单凭这条路径归类，请为新任务复制新路径。")+
      footer("history-task-file","确认归档",JSON.stringify({...params,check}),"primary"));
  }
  if(act==="history-task-file"){
    const selected=document.querySelector('input[name="taskTarget"]:checked');
    if(!selected)return toast("请选择目标对话");
    await rpc(act,{...JSON.parse(value),confirm:true,target:selected.value});await reload();
    return toast("已单独归档，网页回执保持原位");
  }
  if(act==="history-pick"){
    const refs=JSON.parse(value);
    const {check,choices}=await rpc("history-targets",{refs});
    if(!choices.length)return modal("归入对话轮次",empty("history","目前没有已核对的轮次","请先在 Chrome 打开含 WebAGY 回执的对话。"));
    return modal("归入对话轮次",
      `<p>已选择 <b>${refs.length} 条</b>未归属记录。请根据原对话选择对应的轮次。</p>`+
      `<div class="filing-choices">${choices.map(r=>`<label><input type="radio" name="roundTarget" value="${r.seq}"><span><b>${esc(r.title)} · 第 ${r.turn} 轮</b><small>${date(r.at)} ${clock(r.at)} · ${r.count} 次调用</small>${r.question?`<span>${esc(r.question)}</span>`:""}</span></label>`).join("")}</div>`+
      hint("仅调整本机显示，标为「本机归档」。若以后收到真实回执，自动以网页核对结果为准。可右键单条记录撤销。")+
      footer("history-file","确认归档",JSON.stringify({refs,check}),"primary"));
  }
  if(act==="history-file"||act==="history-unfile"){
    const args=JSON.parse(value);
    if(act==="history-file"){
      const selected=document.querySelector('input[name="roundTarget"]:checked');
      if(!selected)return toast("请先选择对话轮次");
      args.target=Number(selected.value);
    }
    await rpc(act,{...args,confirm:true});await reload();
    return toast(act==="history-file"?"已归入选定轮次 · 本机归档":"已退回未归属");
  }
  if(act==="history-ask-empty"){
    const {count,total,check}=JSON.parse(value);
    return modal("清空最近删除？",
      `<p>将永久清除 <b>${count} 组 · ${total} 条调用</b>及关联的本机问题和日志。清空后无法恢复。</p>`+
      hint("不会删除 Gemini 对话、磁盘文件、独立撤销备份或防重复执行标记。",true)+
      `<div class="footer">${btn("history-bin","","返回","","btn")}${btn("history-empty","","确认清空",JSON.stringify({check}),"btn red")}</div>`);
  }
  if(act==="history-ask-next")return modal("允许下次重新运行？",hint("下次收到相同脚本、测试或构建请求时可以再执行一次。当前不会运行命令，不改变文件修改权限。",true)+footer("history-allow-next","允许复跑一次",value,"primary"));
  if(act==="history-delete"||act==="history-ask-permanent"){
    const selector=value.startsWith("{")?JSON.parse(value):{group:value};
    const item=await rpc("history-preview",selector);
    const details=item.kind==="call"?"只移走这一条调用。":
      item.kind==="turn"?"包含这一轮全部调用，即使部分记录被筛选隐藏。保留对话和其他轮次。":
      item.chat?"只移走已核对归属的调用。其他对话和未归属记录保留。":
      "会同时从所属对话移走这些调用，保留对话标题和其他目录的记录。";
    if(act==="history-ask-permanent")return modal("彻底删除本机记录？",
      `<div class="history-selection">${icon("trash",18)}<strong>${esc(item.title)}</strong></div>`+
      `<p>将永久清除 ${item.chat?"本机对话和 ":""}<b>${item.count} 条调用记录</b>及相关日志。跳过最近删除，无法恢复。</p>`+
      hint(details+" 不影响网页对话、磁盘文件、撤销备份和防重复执行标记。",true)+
      footer("history-permanent","彻底删除",JSON.stringify({...selector,check:item.check}),"red"));
    return modal(item.kind==="call"?"删除这条调用记录？":item.kind==="turn"?"删除这一轮记录？":item.chat?"删除本机对话和记录？":"删除这组调用记录？",
      `<div class="history-selection">${icon(item.chat?"gemini":item.kind?"history":"folder",20)}<strong>${esc(item.title)}</strong></div>
       <p>将 ${item.chat?"这条本机对话及其 ":""}<b>${item.count} 条调用记录</b>移入「最近删除」，可随时恢复。</p>`+
      hint(details+" 不会删除 Gemini 网页对话、磁盘文件或撤销备份。")+
      footer("history-remove","移入最近删除",JSON.stringify({...selector,check:item.check}),"red"));
  }
  const ref=JSON.parse(value);
  if(["history-empty","history-permanent","history-allow-next"].includes(act)){
    await rpc(act,{...ref,confirm:true});
    await reload();
    return toast(act==="history-empty"?"已清空最近删除":act==="history-allow-next"?"已允许相同任务复跑一次":"已彻底删除本机记录");
  }
  if(act==="history-remove"){
    await rpc(act,{...ref,confirm:true});
    await reload();
    return toast("已移入「最近删除」，可从左栏恢复");
  }
  if(act==="history-confirm-purge"){
    const item=(await rpc("history-bin")).find(x=>x.id===ref.id&&x.at===ref.at);
    if(!item)return list();
    return modal("彻底删除本机记录？",
      `<div class="history-selection">${icon("trash",18)}<strong>${esc(item.title)}</strong></div>`+
      hint("将清除这组记录及 "+item.count+" 条调用的详细日志，无法再恢复。继续保留防重复写入标记和独立的撤销备份。不会改动磁盘文件或网页对话。",true)+
      `<div class="footer">${btn("history-bin","","返回","","btn")}${btn("history-purge","","彻底删除",value,"btn red")}</div>`);
  }
  if(act==="history-restore"||act==="history-purge"){
    await rpc(act,{...ref,confirm:true});
    await reload();
    if((await rpc("history-bin")).length)return list();
    return toast(act==="history-restore"?"已恢复本机记录":"已清除这组本机记录");
  }
}
