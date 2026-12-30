import {pattern,hex} from "./route.mjs";
const store=chrome.storage.local;
const access={origins:[pattern],permissions:["scripting"]};
const origin="https://gemini.google.com";
const id=/^[a-zA-Z0-9_-]{8,100}$/;
const op=/^(?:entry_[a-zA-Z0-9_-]{24}|(?:wa_|wgt_)[0-9a-f]{20})$/;
const reasons=new Set(["cannot-read","missing","switching","loading","wrong-slot","no-title","no-link","too-many","waiting"]);
let generation=0,tail=Promise.resolve();
const locks=new Map();
export function locationOf(raw){
  try{
    if(typeof raw!=="string"||!raw.startsWith(origin+"/"))return null;
    const url=new URL(raw);
    if(url.origin!==origin||raw.split(/[?#]/,1)[0]!==origin+url.pathname||url.searchParams.has("authuser"))return null;
    const m=url.pathname.match(/^\/(?:u\/(\d{1,3})\/)?app(?:\/([a-zA-Z0-9_-]{8,100}))?\/?$/);
    return m?{slot:m[1]??"default",active:m[2]||""}:null;
  }catch{return null;}
}
const safeTab=tab=>tab?.active===true&&tab.incognito===false&&!tab.pendingUrl&&!tab.discarded&&!tab.frozen&&
  Number.isInteger(tab.id)&&tab.id>=0&&tab.status==="complete"&&locationOf(tab.url);
const enabled=async()=>!!(await store.get("chatEnabled")).chatEnabled&&await chrome.permissions.contains(access);
const note=async chatState=>store.set({chatState,chatStateAt:Date.now()});
const same=(a,b)=>!!a&&!!b&&a.slot===b.slot&&a.active===b.active;
const hash=async str=>hex(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(str))));
export const routeFor=(slot,key)=>hash("webagy:mirror:v1|"+slot+"|"+key);
async function foreground(){
  const [tab]=await chrome.tabs.query({url:pattern,active:true,lastFocusedWindow:true});
  if(tab)return safeTab(tab)?tab:null;
  // Do not accept a different window or an arbitrary Gemini tab when the
  // extension pop-up owns focus. Verify the sole active tab in its normal parent.
  const w=await chrome.windows.getLastFocused({windowTypes:["normal"]}).catch(()=>null);
  if(!w||w.incognito!==false||w.type!=="normal"||!Number.isInteger(w.id)||w.id<0)return null;
  const list=await chrome.tabs.query({url:pattern,active:true,windowId:w.id});
  return list.length===1&&list[0].windowId===w.id&&safeTab(list[0])?list[0]:null;
}
function enqueue(work){
  const p=tail.then(work);
  tail=p.catch(()=>{});
  return p;
}
let requestId=0,pending=null;
function timeout(p,ms){
  let timer;
  return Promise.race([p,new Promise(resolve=>{timer=setTimeout(()=>resolve({error:"timeout"}),ms);})])
    .finally(()=>clearTimeout(timer));
}
async function readTab(tab,doc,here,gen,seq){
  const current=()=>gen===generation&&seq===requestId&&locks.get(tab.id)===doc;
  const prefs=await store.get(["chatTasks","chatQuestions","chatAuto"]);
  if(!current()||!await enabled())return;
  const result=await timeout(chrome.tabs.sendMessage(tab.id,{action:"sidebar-read",active:here.active,slot:here.slot,
    tasks:prefs.chatTasks===true,questions:prefs.chatQuestions===true,automatic:prefs.chatQuestions===true&&prefs.chatAuto!==false},{documentId:doc}),6600);
  if(!current())return;
  if(!result?.packet){
    const err=result?.error;
    return note(["switching","waiting","unstable","timeout"].includes(err)?err:"cannot-read");
  }
  // The reply came from our isolated reader in the exact top-level document.
  // Revalidate focus and the live address twice, including after hashing.
  await enqueue(async()=>{
    if(!current())return;
    const reply=await acceptReport(result.packet,tab,doc,gen,current);
    if(!reply?.ok&&current()&&!reply?.stop)await note("switching");
  });
}
export async function inspectSidebar(tab){
  const gen=generation,here=safeTab(tab);
  if(!here||!await enabled())return;
  const current=await foreground();
  if(gen!==generation||current?.id!==tab.id||!same(here,safeTab(current)))return;
  if(pending?.gen===gen&&pending.tab===tab.id&&same(here,pending.here)&&Date.now()-pending.at<5800)return;
  const seq=++requestId;
  pending={gen,seq,tab:tab.id,here,at:Date.now()};
  const close=()=>{if(pending?.seq===seq)pending=null;};
  const fail=async()=>{if(gen===generation&&seq===requestId&&await enabled())await note("cannot-read");};
  try{
    await note("checking");
    const frames=await timeout(chrome.scripting.executeScript({target:{tabId:tab.id,frameIds:[0]},world:"ISOLATED",
      files:["chat-dom.js","chat-reader.js"]}),2600);
    if(gen!==generation||!await enabled()){
      await chrome.tabs.sendMessage(tab.id,"end-mirror",{frameId:0}).catch(()=>{});
      close();return;
    }
    if(seq!==requestId){close();return;}
    const doc=Array.isArray(frames)&&frames.find(f=>f.frameId===0)?.documentId;
    if(!doc){close();await fail();return;}
    locks.set(tab.id,doc);
    if(locks.size>64)locks.delete(locks.keys().next().value);
    // The popup must be free to close or revoke consent during the stable read.
    void readTab(tab,doc,here,gen,seq).catch(fail).finally(close);
  }catch{close();await fail();}
}
export async function inspectCurrent(){
  if(!await enabled())return;
  const t=await foreground();
  if(t)return inspectSidebar(t);
  requestId++;pending=null;
  await note("waiting");
}
export const switchQuestions=on=>switchDetail("chatQuestions","questions",on);
export const switchAuto=on=>switchDetail("chatAuto","auto",on);
export const switchTasks=on=>switchDetail("chatTasks","tasks",on);
async function switchDetail(key,mode,on){
  if(!await enabled())return false;
  generation++;
  await store.set({[key]:on});
  if(!on){
    for(const t of await chrome.tabs.query({url:pattern}).catch(()=>[])){
      if(!t.incognito&&locationOf(t.url))await chrome.tabs.sendMessage(t.id,"sync-"+mode+"-off",{frameId:0}).catch(()=>{});
    }
  }
  await tail;await inspectCurrent();return true;
}
export async function switchChat(on){
  if(on&&!await chrome.permissions.contains(access))return false;
  generation++;locks.clear();
  await store.set({chatEnabled:on,chatState:on?"waiting":"off",...(!on?{chatQuestions:false,chatTasks:false}:{})});
  if(on)await inspectCurrent();
  else {
    for(const t of await chrome.tabs.query({url:pattern}).catch(()=>[])){
      if(!t.incognito&&locationOf(t.url))await chrome.tabs.sendMessage(t.id,"end-mirror",{frameId:0}).catch(()=>{});
    }
    await tail;
  }
  return true;
}
export async function removeChat(change){
  if((change.origins?.includes(pattern)||change.permissions?.includes("scripting"))&&
    (await store.get("chatEnabled")).chatEnabled)await switchChat(false);
}
function shape(msg,here){
  const enhanced=Object.hasOwn(msg,'turns');
  const withText=Object.hasOwn(msg,"questions"),observing=Object.hasOwn(msg,"observation");
  if(observing){
    const o=msg.observation,t=Date.now();
    if(!enhanced||!here?.active||!Array.isArray(msg.turns)||!o||typeof o!=="object"||
      Object.keys(o).length!==6||typeof o.nonce!=="string"||!/^[a-f0-9]{32}$/.test(o.nonce)||
      !Number.isSafeInteger(o.start)||!Number.isSafeInteger(o.edge)||o.start<t-2700000||o.edge>t+1000||
      o.start>o.edge||typeof o.end!=="boolean"||!Number.isInteger(o.anchor)||o.anchor<-1||o.anchor>=msg.turns.length||
      typeof o.text!=="string"||!o.text||o.text.length>3200||Array.from(o.text).length>1600||
      /[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(o.text))return false;
  }
  if(withText&&(!enhanced||!Array.isArray(msg.questions)||!Array.isArray(msg.turns)||
      msg.questions.length!==msg.turns.length||msg.questions.length>320||
      !msg.questions.every(s=>typeof s==="string"&&s.length<=3200&&Array.from(s).length<=1600&&!/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(s))||
      new TextEncoder().encode(JSON.stringify(msg.questions)).length>34000))return false;
  const taskOnly=msg.items===null&&enhanced&&msg.partial===true&&!!here?.active&&Array.isArray(msg.receipts)&&
    (observing||msg.receipts.length>0)&&msg.receipts.every(s=>typeof s==="string"&&s.startsWith("wgt_"));
  if(!here||Object.keys(msg).length!==(withText?8:enhanced?7:5)+Number(observing)||msg.active!==here.active||msg.slot!==here.slot||
    (!taskOnly&&(!Array.isArray(msg.items)||msg.items.length>160))||!Array.isArray(msg.receipts)||msg.receipts.length>320||
    !msg.receipts.every(s=>typeof s==="string"&&op.test(s))||new Set(msg.receipts).size!==msg.receipts.length||
    (!here.active&&msg.receipts.length))return false;
  if(enhanced){
    if(typeof msg.partial!=="boolean"||!Array.isArray(msg.turns)||msg.turns.length>320||msg.partial&&!here.active)return false;
    const resolved=new Set();let n=0;
    for(const g of msg.turns){
      if(!Array.isArray(g)||!g.length||new Set(g).size!==g.length)return false;
      for(const i of g){
        if(!Number.isInteger(i)||i<0||i>=msg.receipts.length||++n>640)return false;
        resolved.add(i);
      }
    }
    if(resolved.size!==msg.receipts.length)return false;
  }
  if(taskOnly)return true;
  const seen=new Set();
  for(const entry of msg.items){
    if(!Array.isArray(entry)||entry.length!==2||typeof entry[0]!=="string"||!id.test(entry[0])||seen.has(entry[0])||
      typeof entry[1]!=="string"||!entry[1].trim()||Array.from(entry[1]).length>120||
      /[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(entry[1]))return false;
    seen.add(entry[0]);
  }
  return !here.active||seen.has(here.active);
}
async function accept(msg,sender,gen){
  const tab=sender.tab,here=safeTab(tab);
  const stop={stop:true};
  if(!here||sender.id!==chrome.runtime.id||sender.frameId!==0||sender.origin!==origin||
    typeof sender.documentId!=="string"||!sender.documentId||sender.documentLifecycle!=="active"||
    !await enabled())return stop;
  const from=locationOf(sender.url);
  if(!same(from,here)){
    // A stale sender's body is never used. Ask the active document for fresh data.
    if(from?.slot===here.slot&&locks.get(tab.id)===sender.documentId)
      void inspectSidebar(tab).catch(()=>{});
    return {ok:false};
  }
  return acceptReport(msg,tab,sender.documentId,gen);
}
async function acceptReport(msg,tab,docId,gen,currentRequest=()=>true){
  const here=safeTab(tab),stop={stop:true};
  const valid=async()=>{
    if(!here||gen!==generation||!currentRequest()||!await enabled())return false;
    const doc=locks.get(tab.id);
    if(doc&&doc!==docId)return false;
    const current=await chrome.tabs.get(tab.id);
    if(!same(here,safeTab(current))||current.windowId!==tab.windowId)return false;
    const active=await foreground();
    return gen===generation&&currentRequest()&&active?.id===tab.id&&same(here,safeTab(active));
  };
  if(!await valid())return {ok:false};
  if(msg.action==="mirror-missing"&&Object.keys(msg).length<=2){
    const reason=reasons.has(msg.reason)?msg.reason:"missing";
    await note(reason);return {ok:true};
  }
  if(msg.action!=="mirror"||!shape(msg,here)){
    await note("bad-shape");return stop;
  }
  const local=await store.get(["chatSalt","chatSeq","usageEnabled","usageSlot","chatQuestions","chatTasks","chatAuto"]);
  if(msg.questions&&local.chatQuestions!==true)return stop;
  if(msg.observation&&(!local.chatQuestions||local.chatAuto===false))return stop;
  if(msg.receipts.some(x=>x.startsWith("wgt_"))&&(local.chatTasks!==true||!msg.turns))return stop;
  const slot=here.slot==="default"?-1:Number(here.slot);
  if(local.usageEnabled&&Number.isInteger(local.usageSlot)&&local.usageSlot!==slot){
    await note("other-profile");return stop;
  }
  const salt=local.chatSalt||hex(crypto.getRandomValues(new Uint8Array(24)));
  const items=msg.items===null?null:await Promise.all(msg.items.map(async ([key,title])=>[await routeFor(here.slot,key),title]));
  const active=here.active?await routeFor(here.slot,here.active):"";
  const profile=await hash("webagy:profile:v1|"+salt+"|"+here.slot);
  const seq=(local.chatSeq||0)+1;
  if(!await valid())return {ok:false};
  await store.set({chatSalt:salt,chatSeq:seq,chatPeer:profile});
  if(gen!==generation||!currentRequest()||!await enabled())return stop;
  const frame={type:"sidebar",profile,seq,at:Date.now(),active,items,receipts:msg.receipts,...(msg.turns?{turns:msg.turns,partial:msg.partial}:{})};
  if(msg.observation)frame.observation=msg.observation;
  if(msg.questions&&local.chatQuestions){
    frame.questions=msg.questions;
    if(new TextEncoder().encode(JSON.stringify(frame)).length>128*1024)delete frame.questions;
  }
  if(new TextEncoder().encode(JSON.stringify(frame)).length>128*1024)delete frame.observation;
  const r=await timeout(chrome.runtime.sendNativeMessage("local.webagy.companion",frame),7500);
  if(gen!==generation||!currentRequest())return stop;
  const ok=r?.status==="mirrored";
  const result=frame.observation?"observed":msg.items===null?"task-only":msg.partial?"partial":"mirrored";
  const error=["other-profile","stale","need-sidebar"].includes(r?.status)?r.status:r?.error==="timeout"?"unavailable":"invalid";
  await note(ok?result:error);
  return {ok,stop:!ok};
}
export async function checkMirror(){
  if(!await enabled())return {status:"off"};
  const {chatPeer}=await store.get("chatPeer");
  if(!chatPeer)return {status:"unconfirmed"};
  try{
    const res=await chrome.runtime.sendNativeMessage("local.webagy.companion",{type:"mirror-status",profile:chatPeer});
    return res||{status:"unavailable"};
  }catch{return {status:"unavailable"};}
}
export function mirrorMessage(msg,sender,reply){
  const gen=generation;
  tail=tail.then(()=>accept(msg,sender,gen)).then(reply,async()=>{
    if(gen===generation)await note("unavailable");
    reply({stop:true});
  }).catch(()=>{});
  return true;
}
