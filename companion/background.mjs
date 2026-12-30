import {pattern, conversation, hex, localRoute, clickPair} from "./route.mjs";
import {inspect, inspectActive, quotaMessage, switchUsage, usageRemoved, restoreUsage, rememberPin, restoreExisting, pinTransition, endPin, setPin, requestUsageRefresh} from "./usage-worker.mjs";
import {inspectSidebar,inspectCurrent,removeChat,switchChat,switchQuestions,switchTasks,switchAuto,mirrorMessage,checkMirror} from "./chat-worker.mjs";
const host = "local.webagy.companion";
const menus = "pair-webagy";
const store = chrome.storage.local;
const rights = {origins:[pattern]};
let queue = Promise.resolve();
let generation = 0;
let last = "";
async function setStatus(status) {
  await store.set({status});
  const badge = {conflict:"!", invalid:"!", unavailable:"!", paired:"✓"}[status] || "";
  await chrome.action.setBadgeText({text:badge});
}
async function allowed() {
  return (await store.get("enabled")).enabled && await chrome.permissions.contains(rights);
}
async function emit(type, key, ticket, at, gen) {
  let {secret, profile, seq} = await store.get(["secret","profile","seq"]);
  secret ??= hex(crypto.getRandomValues(new Uint8Array(32)));
  profile ??= hex(crypto.getRandomValues(new Uint8Array(12)));
  seq = (seq || 0) + 1;
  const route = await localRoute(secret, key);
  if (gen !== undefined && gen !== generation) return;
  await store.set({secret,profile,seq});
  const payload = {type,route,profile,seq,at};
  if (ticket) payload.ticket = ticket;
  const res = await chrome.runtime.sendNativeMessage(host,payload);
  last = route;
  await setStatus(res.status);
}
function enqueue(task) {
  queue = queue.then(task).catch(() => setStatus("unavailable")).catch(() => {});
  return queue;
}
function update(force = false) {
  const gen = ++generation;
  enqueue(async () => {
    if (gen !== generation || !(await allowed())) return;
    const win = await chrome.windows.getLastFocused();
    const [tab] = win.focused ? await chrome.tabs.query({active:true,windowId:win.id,url:pattern}) : [];
    if (gen !== generation) return;
    const key = tab && !tab.incognito ? conversation(tab.url) : null;
    if (!force && !key && last === "") return;
    await emit("view",key,null,Date.now(),gen);
  });
}
async function setup() {
  await store.setAccessLevel({accessLevel:"TRUSTED_CONTEXTS"});
  await chrome.contextMenus.removeAll();
  if (await allowed()) {
    chrome.contextMenus.create({id:menus, title:"在 WebAGY 关联此对话", contexts:["link"],
      documentUrlPatterns:[pattern], targetUrlPatterns:["https://pair.webagy.invalid/*"]});
    update(true);
  }
}
async function startup(){
  await setup();
  await restoreUsage();
  await inspectCurrent().catch(()=>{});
}
chrome.runtime.onInstalled.addListener(startup);
chrome.runtime.onStartup.addListener(startup);
chrome.commands?.onCommand.addListener(name=>{
  if(name==="refresh-usage")requestUsageRefresh().catch(()=>{});
});
chrome.permissions.onRemoved.addListener(async changed => {
  await usageRemoved(changed);
  await removeChat(changed);
  if (changed.origins?.includes(pattern)&&(await store.get("enabled")).enabled)await follow(false);
  await trimRights();
});
chrome.tabs.onActivated.addListener(() => {update(true);inspectActive().catch(()=>{});inspectCurrent().catch(()=>{});});
chrome.tabs.onUpdated.addListener((_tab, info, tab) => {
  const settled=pinTransition(_tab,info);
  if(info.status==="complete"&&tab?.pinned)settled.then(()=>restoreExisting()).catch(()=>{});
  if ("url" in info || info.status === "complete") {update();settled.then(()=>inspect(tab)).catch(()=>{});inspectSidebar(tab).catch(()=>{});}
  else settled.catch(()=>{});
});
chrome.tabs.onRemoved.addListener(id => {endPin(id).catch(()=>{});update(true);});
chrome.tabs.onReplaced.addListener((_,id) => {endPin(id).catch(()=>{});update(true);});
chrome.windows.onFocusChanged.addListener(id => {
  // Switching to WebAGY itself must leave time for an explicit pairing decision.
  if (id !== chrome.windows.WINDOW_ID_NONE) { update(true);inspectCurrent().catch(()=>{}); }
});
chrome.contextMenus.onClicked.addListener((info,tab) => {
  if (info.menuItemId !== menus) return;
  const pair = clickPair(info,tab);
  if (!pair) { setStatus("invalid"); return; }
  const at = Date.now();
  enqueue(async () => {
    if (!(await allowed())) return;
    const current = await chrome.tabs.get(tab.id);
    if (!current.active || conversation(current.url) !== pair.key) return setStatus("stale");
    await emit("pair",pair.key,pair.ticket,at);
  });
});
async function follow(on) {
  if(on&&!await chrome.permissions.contains(rights))return false;
  const previously=!!(await store.get("enabled")).enabled;
  ++generation;
  await store.set({enabled:on});
  await setup();
  if(previously&&!on)await enqueue(()=>emit("view",null,null,Date.now()));
  await queue;
  return true;
}
async function trimRights(){
  if(!chrome.permissions.remove)return;
  const {enabled,usageEnabled,chatEnabled}=await store.get(["enabled","usageEnabled","chatEnabled"]);
  const script={permissions:["scripting"]};
  if(!usageEnabled&&!chatEnabled&&await chrome.permissions.contains(script))await chrome.permissions.remove(script);
  if(!enabled&&!usageEnabled&&!chatEnabled&&await chrome.permissions.contains(rights))await chrome.permissions.remove(rights);
}
async function command(msg){
  if(msg==="auto-on"||msg==="auto-off")return switchAuto(msg==="auto-on");
  if(msg==="tasks-on"||msg==="tasks-off")return switchTasks(msg==="tasks-on");
  if(msg==="questions-on"||msg==="questions-off")return switchQuestions(msg==="questions-on");
  if(msg==="mirror-status")return checkMirror();
  if(msg==="mirror-refresh"){await inspectCurrent();return true;}
  if(msg==="refresh-usage")return requestUsageRefresh();
  if(msg==="remember-on"||msg==="remember-off")return rememberPin(msg==="remember-on");
  if(msg==="pin-off")return setPin(null);
  if(/^pin-on:\d{1,10}$/.test(msg))return setPin(Number(msg.slice(7)));
  if(msg==="refresh"){await setup();await queue;return true;}
  let ok;
  if(msg==="follow-on"||msg==="follow-off")ok=await follow(msg==="follow-on");
  else if(msg==="mirror-on"||msg==="mirror-off")ok=await switchChat(msg==="mirror-on");
  else if(msg==="usage-on"||msg==="usage-off")ok=await switchUsage(msg==="usage-on");
  else if(msg==="usage-retry"){
    if(!(await store.get("usageEnabled")).usageEnabled)return false;
    ok=await switchUsage(true,true);
  }else if(msg==="revoke"){
    await switchChat(false);
    await switchUsage(false);
    ok=await follow(false);
  }else return false;
  await trimRights();
  return ok;
}
let commands=Promise.resolve();
chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if(sender.id!==chrome.runtime.id)return false;
  if(sender.tab&&(msg?.action==="mirror"||msg?.action==="mirror-missing"))return mirrorMessage(msg,sender,respond);
  if(sender.tab||sender.url!==chrome.runtime.getURL("popup.html"))return quotaMessage(msg,sender,respond);
  if(typeof msg!=="string")return false;
  commands=commands.then(()=>command(msg)).then(ok=>respond({ok}),()=>respond({ok:false})).catch(()=>{});
  return true;
});
