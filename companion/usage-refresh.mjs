// Only a popup action, Chrome command or a verified one-shot desktop click can launch.
// No website message, timer or arbitrary navigation target is accepted.
import "./quota-core.js";
import {pattern} from "./route.mjs";
const api=globalThis.WebAGYQuota;
const session=chrome.storage.session;
const origin="https://gemini.google.com";
const interval=15000;
export const ttl=45000;
export const fresh=(t,now=Date.now())=>Number.isSafeInteger(t)&&now>=t&&now-t<ttl;

// Reuse only canonical usage pages. Never copy query strings from a tab to a new URL.
export function destination(raw){
  const slot=api.slot(raw);
  if(slot===null||raw.includes("#"))return null;
  const q=new URL(raw).searchParams;
  if(q.getAll("hl").length>1)return null;
  for(const [key,value] of q){
    if(key==="authuser")continue; // slot() checked uniqueness and the numeric position.
    if(key!=="hl"||!/^[a-z]{2,3}(-[a-z0-9]{2,8}){0,2}$/i.test(value))return null;
  }
  return slot;
}
export const target=(tab,slot)=>!!tab&&Number.isInteger(tab.id)&&tab.id>=0&&tab.pinned===true&&
  tab.incognito===false&&!tab.pendingUrl&&slot!==null&&destination(tab.url)===slot;

export async function feedback(code){
  if(session)await session.set({usageFeedback:{code,at:Date.now()}});
}

// Use one explicit pin in preference to any other pinned page. No automatic retry.
export async function launch(pin,enabled){
  if(!session||!await enabled())return {error:"off"};
  const t=Date.now();
  const {usageGestureAt}=await session.get("usageGestureAt");
  if(usageGestureAt&&t>=usageGestureAt&&t-usageGestureAt<interval)return {error:"cooldown"};
  const {usageSlot,usageStatus}=await chrome.storage.local.get(["usageSlot","usageStatus"]);
  if(["blocked","other-profile","changed","paused"].includes(usageStatus))return {error:"check-source"};
  // The extension popup owns focus while a button is pressed. A normal parent
  // window can legitimately report focused:false. Validate its kind, not focus.
  const win=await chrome.windows.getLastFocused({windowTypes:["normal"]});
  if(!win||win.incognito!==false||(win.type&&win.type!=="normal")||
    !Number.isInteger(win.id)||win.id<0)return {error:"window"};
  const known=Number.isInteger(usageSlot)&&usageSlot>=-1&&usageSlot<=999?usageSlot:null;
  const possible=pin?[await chrome.tabs.get(pin.tabId).catch(()=>null)]:
    (await chrome.tabs.query({pinned:true,url:pattern})).filter(tab=>
      !tab.incognito&&tab.pinned&&api.slot(tab.url)!==null&&(known===null||api.slot(tab.url)===known));
  if(possible.length>1)return {error:"ambiguous"};
  const slot=known??pin?.slot??destination(possible[0]?.url)??-1;
  const existing=possible[0];
  if((pin&&pin.slot!==slot)||(possible.length&&!target(existing,slot)))return {error:"unexpected"};
  if(!await enabled())return {error:"off"};
  const at=Date.now();
  await session.set({usageGestureAt:at});
  let id;
  if(existing){
    const tab=await chrome.tabs.get(existing.id);
    if(!target(tab,slot)||tab.id!==existing.id||tab.status==="loading")return {error:"unexpected"};
    // Provide an explicit ID. Omitting it would reload the active conversation.
    await chrome.tabs.reload(tab.id,{bypassCache:false});
    id=tab.id;
  }else{
    const url=slot===-1?origin+"/usage":origin+"/u/"+slot+"/usage";
    const tab=await chrome.tabs.create({active:false,pinned:true,windowId:win.id,url});
    if(!tab||!Number.isInteger(tab.id)||tab.id<0||tab.incognito===true)return {error:"unexpected"};
    id=tab.id;
  }
  return {tabId:id,slot,at,created:!existing};
}
