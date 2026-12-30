import "./quota-core.js";
import {pattern,hex} from "./route.mjs";
import {destination,target,launch,feedback,fresh as unexpired} from "./usage-refresh.mjs";
const api=globalThis.WebAGYQuota;
const host="local.webagy.companion";
export const quotaAccess={origins:[pattern],permissions:["scripting"]};
const local=chrome.storage.local;
const session=chrome.storage.session;
let chain=Promise.resolve();
let desktopPort=null,owner=null;
function closeButton(){
  const old=desktopPort;desktopPort=owner=null;
  if(old)try{old.disconnect();}catch{}
}
// The port carries one wake-up signal only. The native host must independently
// confirm a fresh, unspent desktop click for this exact profile and account slot.
export async function connectButton(){
  if(!chrome.runtime.connectNative||!await enabled())return closeButton();
  const {quotaProfile:profile}=await local.get("quotaProfile");
  if(!/^[a-f0-9]{24}$/.test(profile||""))return;
  if(desktopPort&&owner===profile)return;
  closeButton();
  const port=chrome.runtime.connectNative(host);
  desktopPort=port;owner=profile;
  port.onDisconnect.addListener(()=>{
    void chrome.runtime.lastError;
    if(port===desktopPort){desktopPort=owner=null;}
  });
  port.onMessage.addListener(msg=>{
    if(port!==desktopPort||msg?.type!=="quota-button"||Object.keys(msg).length!==1)return;
    serial(async()=>{
      if(port!==desktopPort||!await enabled())return;
      const {usageSlot:slot,quotaProfile}=await local.get(["usageSlot","quotaProfile"]);
      if(!Number.isInteger(slot)||profile!==quotaProfile)return;
      const r=await chrome.runtime.sendNativeMessage(host,{type:"claim-refresh",profile,slot});
      if(r?.status!=="claimed"||!/^[a-f0-9]{24}$/.test(r.key)||port!==desktopPort)return;
      await beginRefresh({profile,key:r.key,slot});
    }).catch(()=>{});
  });
  port.postMessage({type:"watch-usage",profile});
}
async function finishButton(click,result){
  if(click)await chrome.runtime.sendNativeMessage(host,{type:"finish-refresh",profile:click.profile,key:click.key,result}).catch(()=>{});
}
const serial=fn=>{
  const task=chain.then(fn);
  chain=task.catch(()=>{});
  return task;
};
async function enabled(){
  return !!(await local.get("usageEnabled")).usageEnabled&&await chrome.permissions.contains(quotaAccess);
}
async function status(code){
  await local.set({usageStatus:code});
}
async function notify(event,extra={}){
  const state=await local.get(["quotaProfile","quotaSeq"]);
  const profile=state.quotaProfile||hex(crypto.getRandomValues(new Uint8Array(12)));
  const seq=(state.quotaSeq||0)+1;
  await local.set({quotaProfile:profile,quotaSeq:seq});
  try{
    const r=await chrome.runtime.sendNativeMessage(host,{type:"quota",event,profile,seq,at:Date.now(),...extra});
    await status(r.status);
    return r.status;
  }catch{
    await status("unavailable");
    return "unavailable";
  }
}
function usable(tab){
  return !!tab&&!tab.incognito&&!tab.discarded&&!tab.frozen&&!tab.pendingUrl&&
    Number.isInteger(tab.id)&&tab.id>=0&&api.slot(tab.url)!==null;
}
const eligible=tab=>usable(tab)&&tab.active===true;
const matches=(p,t)=>usable(t)&&t.pinned===true&&t.id===p.tabId&&api.slot(t.url)===p.slot;
async function binding(){
  return session?(await session.get("usagePin")).usagePin:null;
}
async function inject(tab){
  if(!eligible(tab)||!await enabled())return;
  try{
    const owner=await binding();
    const fresh=await chrome.tabs.get(tab.id);
    if(!eligible(fresh)||api.slot(fresh.url)!==api.slot(tab.url)||owner&&!matches(owner,fresh)||!await enabled())return;
    return await chrome.scripting.executeScript({target:{tabId:tab.id,frameIds:[0]},world:"ISOLATED",
      files:["quota-core.js","quota-dom.js","usage-reader.js"]});
  }catch{
    if(await enabled())await status("cannot-read");
  }
}
export function inspect(tab){
  if(eligible(tab))inject(tab).catch(()=>{});
}
export async function inspectActive(){
  if(!await enabled())return;
  for(const tab of await chrome.tabs.query({active:true,lastFocusedWindow:true,url:pattern}))if(eligible(tab))await inject(tab);
}

// A pin is a document-scoped grant. A user-triggered load has its own short-lived
// ticket, consumed when the new top document is checked and attached.
async function release(id){
  const p=await binding();
  if(!p||id!==undefined&&id!==p.tabId)return;
  await session.remove("usagePin");
  try{
    await chrome.tabs.sendMessage(p.tabId,"pin-ended",{documentId:p.documentId});
  }catch{} // tab closed, discarded or navigated
}
const pending=async()=>session?(await session.get("usageNavigation")).usageNavigation:null;
async function cancel(id,reason="ended"){
  const job=await pending();
  if(job&&(id===undefined||job.tabId===id)){
    await session.remove("usageNavigation");
    await feedback(reason);
    await finishButton(job.click,reason);
  }
  const pin=await binding();
  if(pin&&(id===undefined||id===pin.tabId)){
    await release(id);
    if(pin.requested||reason==="ended")await feedback(reason);
    await finishButton(pin.click,reason);
  }
}
export function endPin(id){
  return serial(()=>cancel(id));
}
export function requestUsageRefresh(){
  return serial(()=>beginRefresh(null));
}
async function beginRefresh(click){
  if(!session||!await enabled()){await finishButton(click,"off");return false;}
  await session.remove("restoringPin");
  const prior=await pending(),pin=await binding();
  if(unexpired(prior?.at)||unexpired(pin?.requested)){await finishButton(click,"busy");return true;}
  if(prior||pin?.requested)await cancel(undefined,"timeout");
  try{
    const stillAllowed=async()=>{
      if(!await enabled())return false;
      if(!click)return true;
      const state=await local.get(["usageSlot","quotaProfile"]);
      return state.usageSlot===click.slot&&state.quotaProfile===click.profile&&desktopPort&&owner===click.profile;
    };
    const ticket=await launch(pin?.requested?null:pin,stillAllowed);
    if(ticket.error){await feedback(ticket.error);await finishButton(click,ticket.error);return false;}
    if(!await stillAllowed()){await finishButton(click,"off");return false;}
    if(click)ticket.click=click;
    if(pin&&!pin.requested){
      ticket.previous=pin.documentId;
      await session.remove("usagePin");
    }
    await session.set({usageNavigation:ticket});
    await feedback("loading");
    return true;
  }catch{
    await feedback("failed");await finishButton(click,"failed");
    return false;
  }
}
async function attach(ticket){
  const id=ticket.tabId;
  const valid=t=>target(t,ticket.slot)&&t.id===id&&t.status==="complete"&&!t.frozen&&!t.discarded;
  try{
    if(!unexpired(ticket.at)||!await enabled()||!valid(await chrome.tabs.get(id)))return false;
    const frames=await chrome.scripting.executeScript({target:{tabId:id,frameIds:[0]},world:"ISOLATED",
      files:["quota-core.js","quota-dom.js","usage-reader.js"]});
    const doc=frames?.find(r=>r.frameId===0)?.documentId;
    if(typeof doc!=="string"||!doc||doc.length>128||doc===ticket.previous||
      !valid(await chrome.tabs.get(id))||!await enabled()||!unexpired(ticket.at))return false;
    const pin={tabId:id,documentId:doc,slot:ticket.slot,changes:0,when:0,visibleWhen:0,requested:ticket.at};
    if(ticket.click)pin.click=ticket.click;
    await session.set({usagePin:pin});
    const started=await chrome.tabs.sendMessage(id,"pin-refresh",{documentId:doc});
    if(!started?.ok)return false;
    await session.remove("usageNavigation");
    return true;
  }catch{return false;}
}
export function pinTransition(id,info){
  if(!session||!("url" in info||"status" in info||info.pinned===false||info.discarded===true))return Promise.resolve();
  return serial(async()=>{
    const job=await pending();
    if(job?.tabId===id){
      if(!unexpired(job.at))return cancel(id,"timeout");
      if(info.pinned===false||info.discarded===true||("url" in info&&destination(info.url)!==job.slot))
        return cancel(id,"unexpected");
      if(info.status==="complete"&&!await attach(job))await cancel(id,"unexpected");
      return;
    }
    if(info.pinned===false||info.discarded===true||"url" in info||info.status==="loading")await cancel(id);
  });
}
export function setPin(id){
  return serial(async()=>{
    if(id===null){
      await local.set({restorePin:false});
      await session?.remove("restoringPin");
      await cancel();
      await inspectActive();
      return true;
    }
    if(!session||!Number.isInteger(id)||id<0||!await enabled()||await binding()||unexpired((await pending())?.at))return false;
    const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true,pinned:true,url:pattern});
    if(!eligible(tab)||tab.pinned!==true||tab.id!==id||tab.status!=="complete")return false;
    const frames=await inject(tab);
    const doc=frames?.find(r=>r.frameId===0)?.documentId;
    if(typeof doc!=="string"||!doc||doc.length>128)return false;
    const p={tabId:id,documentId:doc,slot:api.slot(tab.url),changes:0,when:0,visibleWhen:0};
    const ready=await chrome.tabs.sendMessage(id,"pin-ready",{documentId:doc});
    if(!ready?.ok||!api.validWindows(ready.windows,Date.now()))return false;
    const fresh=await chrome.tabs.get(id);
    if(!matches(p,fresh)||!fresh.active||fresh.status!=="complete"||!await enabled())return false;
    p.used=ready.windows.map(w=>w.used);
    p.resets=ready.windows.map(w=>w.reset);
    await session.set({usagePin:p});
    try{
      const started=await chrome.tabs.sendMessage(id,"pin-start",{documentId:doc});
      if(started?.ok)return true;
    }catch{}
    await release(id);
    return false;
  });
}
async function halt(){
  try{
    for(const tab of await chrome.tabs.query({url:pattern})){
      if(!tab.incognito&&api.slot(tab.url)!==null){
        await chrome.tabs.sendMessage(tab.id,"stop-usage",{frameId:0}).catch(()=>{});
      }
    }
  }catch{}
}
export async function switchUsage(on,force=false){
  if(on&&!await chrome.permissions.contains(quotaAccess))return false;
  const was=!!(await local.get("usageEnabled")).usageEnabled;
  if(!on)closeButton();
  await local.set({usageEnabled:on});
  if(!on||force){
    await endPin();await halt();
    await local.set({usageSlot:null,restorePin:false});
    await session?.remove("restoringPin");
    await session?.remove("usageFeedback");
  }
  if(was!==on||force)await serial(()=>notify(on?"enabled":"paused"));
  if(on){await connectButton().catch(()=>{});await inspectActive();}
  return true;
}
// A separate opt-in can passively reattach to a page *Chrome itself restored*.
// Never create, refresh, wake a discarded tab, or pick between two possible profiles.
export async function rememberPin(on){
  const {usageSlot,usageStatus}=await local.get(["usageSlot","usageStatus"]);
  if(on&&(!await enabled()||!Number.isInteger(usageSlot)||usageStatus!=="synced"))return false;
  await local.set({restorePin:on});
  if(!on)await session?.remove("restoringPin");
  else await restoreExisting(true);
  return true;
}
export function restoreExisting(start=false){
  return serial(async()=>{
    if(!session||!await enabled()||await binding()||await pending())return false;
    const {restorePin,usageSlot,usageStatus}=await local.get(["restorePin","usageSlot","usageStatus"]);
    if(!restorePin||usageStatus!=="synced"||!Number.isInteger(usageSlot))return false;
    if(start)await session.set({restoringPin:Date.now()});
    const {restoringPin}=await session.get("restoringPin");
    if(!unexpired(restoringPin))return false;
    const possible=(await chrome.tabs.query({pinned:true,url:pattern})).filter(t=>
      !t.incognito&&t.pinned&&api.slot(t.url)!==null);
    if(possible.length!==1)return false;
    const tab=possible[0];
    if(!target(tab,usageSlot)||!usable(tab)||tab.status!=="complete")return false;
    const ticket={slot:usageSlot,tabId:tab.id,at:Date.now()};
    if(!(await local.get("restorePin")).restorePin||!await enabled())return false;
    await session.remove("restoringPin");
    await session.set({usageNavigation:ticket});
    await feedback("loading");
    if(await attach(ticket))return true;
    await cancel(tab.id,"unexpected");
    return false;
  });
}
export async function restoreUsage(){
  if(!(await local.get("usageEnabled")).usageEnabled)return;
  if(!await enabled())return switchUsage(false);
  await connectButton().catch(()=>{});
  if(!await restoreExisting(true))await inspectActive();
}
export async function usageRemoved(change){
  if((change.origins?.includes(pattern)||change.permissions?.includes("scripting"))&&
     (await local.get("usageEnabled")).usageEnabled)await switchUsage(false);
}
const keys=(obj,names)=>Object.keys(obj).length===names.length&&names.every(k=>Object.hasOwn(obj,k));
async function source(sender,bg){
  const tab=sender.tab;
  if(sender.id!==chrome.runtime.id||sender.frameId!==0||sender.origin!=="https://gemini.google.com"||
     !usable(tab)||api.slot(sender.url)!==api.slot(tab.url)||
     (sender.documentLifecycle&&sender.documentLifecycle!=="active")||!await enabled())return null;
  const pin=await binding();
  if(bg&&!pin)return null;
  if(pin?.requested&&!unexpired(pin.requested)){await cancel(pin.tabId,"timeout");return null;}
  const current=await chrome.tabs.get(tab.id);
  if(!usable(current)||api.slot(current.url)!==api.slot(tab.url)||!await enabled())return null;
  if(!bg&&(!tab.active||!current.active))return null;
  if(pin&&(!matches(pin,tab)||!matches(pin,current)||current.status!=="complete"||
    sender.documentId!==pin.documentId||sender.documentLifecycle!=="active"))return null;
  // Only count a change observed while the tab is actually in the background.
  // Returning to the tab during an in-flight check cannot count as a background sync.
  if(bg&&(tab.active||current.active))return {pause:true};
  return {slot:api.slot(current.url),pin};
}
export function quotaMessage(msg,sender,reply){
  if(!msg||typeof msg!=="object"||!["check-usage","usage-missing","usage-cards"].includes(msg.action))return false;
  serial(async()=>{
    const bg=msg.background===true;
    const fields=bg?["action","background"]:["action"];
    if(!keys(msg,msg.action==="usage-cards"?[...fields,"windows"]:fields))return {stop:true};
    const src=await source(sender,bg);
    if(!src)return {stop:true};
    if(src.pause)return {pause:true};
    const {slot,pin}=src;
    if(msg.action==="check-usage")return {allowed:true,background:bg};
    if(msg.action==="usage-missing"){
      if(pin?.requested){
        await cancel(pin.tabId,"missing");
        return {stop:true};
      }
      if(bg)return {stop:true};
      await notify("unreadable");return {ok:true};
    }
    if(!api.validWindows(msg.windows,Date.now()))return {stop:true};
    // Keep all tab, document and observation metadata inside Chrome.
    const windows=msg.windows.map(w=>({used:w.used,reset:w.reset}));
    const changed=!!pin?.used&&windows.some((w,i)=>pin.used[i]!==w.used);
    const newClock=!!pin?.resets&&windows.some((w,i)=>w.reset!==null&&w.reset!==pin.resets[i]);
    if(bg&&!pin?.requested&&!changed&&!newClock)return {ok:true,unchanged:true};
    const outcome=await notify("sample",{slot,windows});
    if(outcome==="synced"){await local.set({usageSlot:slot});if(!desktopPort)await connectButton().catch(()=>{});}
    if(pin?.requested&&outcome!=="synced"){
      await cancel(pin.tabId,"failed");
      return {stop:true};
    }
    if(pin&&outcome==="synced"){
      if(pin.requested){
        delete pin.requested;
        await feedback("sampled");
        await finishButton(pin.click,"sampled");delete pin.click;
      }
      pin.used=windows.map(w=>w.used);
      pin.resets=windows.map(w=>w.reset);
      if(bg&&changed){pin.changes++;pin.when=Date.now();}
      else if(changed)pin.visibleWhen=Date.now();
      else if(bg&&newClock)pin.clockWhen=Date.now();
      await session.set({usagePin:pin});
    }
    const stop=["blocked","other-profile","changed","paused"].includes(outcome);
    if(pin&&stop)await release(pin.tabId);
    return {ok:outcome==="synced",stop};
  }).then(reply,()=>reply({stop:true}));
  return true;
}
