import {test} from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

const origin="https://gemini.google.com",url=origin+"/usage",url2=origin+"/u/2/usage";
const id="offline",ext="chrome-extension://"+id+"/",popup={id,url:ext+"popup.html"};
const event={},listen=k=>({addListener:fn=>{event[k]=fn;}});
const clone=structuredClone;
let local,session,tabs,launches,frames,sent,allowed,win,doc,tick,swap,reply,sendOK;
const pinned=(n=7,uri=url)=>({id:n,url:uri,active:false,pinned:true,status:"complete",incognito:false});
const area=read=>({get:async()=>clone(read()),set:async obj=>Object.assign(read(),clone(obj)),
  remove:async k=>{delete read()[k];},setAccessLevel:async()=>{}});
const pause=()=>new Promise(r=>setTimeout(r,25));
const reset=()=>{
  local={usageEnabled:true,usageStatus:"synced"};session={};tabs=[];launches=[];frames=[];sent=[];
  allowed=true;win={id:3,focused:true,incognito:false};doc="doc-one";swap=null;reply="synced";sendOK=true;
  tick=1850000000000;
};
reset();
Date.now=()=>tick;
const find=id=>tabs.find(tab=>tab.id===id);
const get=async n=>{const t=find(n);if(!t)throw Error("closed");return clone(t);};
globalThis.chrome={
  storage:{local:area(()=>local),session:area(()=>session)},
  permissions:{contains:async()=>allowed,onRemoved:listen("removed")},
  runtime:{id,getURL:s=>ext+s,onMessage:listen("message"),onInstalled:listen("installed"),onStartup:listen("startup"),
    sendNativeMessage:async(h,msg)=>{assert.equal(h,"local.webagy.companion");sent.push(msg);return {status:reply};}},
  commands:{onCommand:listen("key")},
  windows:{getLastFocused:async()=>win,onFocusChanged:listen("focus")},
  contextMenus:{onClicked:listen("menu"),removeAll:async()=>{}},
  tabs:{
    query:async q=>tabs.filter(t=>(!q.pinned||t.pinned)&&(!q.active||t.active)).map(t=>clone(t)),
    get,
    create:async opts=>{
      launches.push(["create",opts]);
      const tab={...pinned(99,opts.url),status:"loading"};
      tabs.push(tab);
      return clone(tab);
    },
    reload:async(n,props)=>{launches.push(["reload",n,props]);find(n).status="loading";},
    sendMessage:async(n,what,opts)=>what==="pin-refresh"?{ok:sendOK&&opts.documentId===doc}:undefined,
    onUpdated:listen("updated"),onActivated:listen("activated"),onRemoved:listen("closed"),onReplaced:listen("replace")
  },
  scripting:{executeScript:async args=>{frames.push(args);if(swap)swap();return [{frameId:0,documentId:doc}];}}
};
await import("../companion/background.mjs");
const worker=await import("../companion/usage-worker.mjs");
const {destination}=await import("../companion/usage-refresh.mjs");
function send(msg,from=popup){
  return new Promise(resolve=>{if(event.message(msg,from,resolve)!==true)resolve(false);});
}
const shortcut=async()=>{event.key("refresh-usage");await pause();};
const click=()=>send("refresh-usage");
const source=(n=99)=>({id,url:find(n).url,origin,frameId:0,documentId:doc,documentLifecycle:"active",tab:clone(find(n))});
const sample=(v=1540)=>({action:"usage-cards",background:true,windows:[{used:v,reset:null},{used:3500,reset:null}]});
const finish=async(n=99)=>{
  await worker.pinTransition(n,{status:"loading"});
  find(n).status="complete";
  await worker.pinTransition(n,{status:"complete"});
};
test("Only the Chrome command or exact popup requests navigation; no new permissions or remote channels",async()=>{
  const read=name=>readFile(new URL("../companion/"+name,import.meta.url),"utf8");
  const manifest=JSON.parse(await read("manifest.json"));
  assert.deepEqual(Object.keys(manifest.commands),["refresh-usage"]);
  assert.equal(manifest.commands["refresh-usage"].suggested_key.default,"Ctrl+Shift+Y");
  assert.equal(manifest.commands["refresh-usage"].global,undefined);
  const js=await read("usage-refresh.mjs");
  assert.doesNotMatch(js,/setInterval|setTimeout|fetch\s*\(|XMLHttpRequest|sendBeacon|WebSocket|\.click\(|chrome\.(?:alarms|cookies|offscreen|history|webRequest|debugger)|\.tabs\.(?:update|discard|move|remove)|\.connectNative\(/);
  assert.equal((js.match(/chrome\.tabs\.(?:create|reload)\(/g)||[]).length,2);
  reset();tabs=[pinned()];
  for(const fake of [source(7),{id:"other",url:popup.url},{id,url:ext+"options.html"}]){
    assert.equal(await send("refresh-usage",fake),false);
  }
  await event.startup();
  event.key("other");event.updated(7,{status:"complete"},clone(tabs[0]));event.activated();await pause();
  assert.equal(launches.length,0);
  assert.equal(frames.length,0);
  assert.equal((await send("refresh-usage:https://example.invalid")).ok,false);
});
test("Create in background, survive worker suspension, accept only this new document, then stay passive",async()=>{
  reset();tabs=[{...pinned(1,origin+"/app/elsewhere"),active:true}];
  await shortcut();
  assert.deepEqual(launches,[["create",{active:false,pinned:true,windowId:3,url}]]);
  assert.ok(!frames.length&&!sent.length);
  await shortcut();assert.equal(launches.length,1);
  const resumed=await import("../companion/usage-worker.mjs?resume");
  find(99).status="complete";await resumed.pinTransition(99,{status:"complete"});
  assert.equal(session.usagePin.documentId,doc);assert.ok(!session.usageNavigation);
  assert.equal(frames[0].world,"ISOLATED");assert.deepEqual(frames[0].target,{tabId:99,frameIds:[0]});
  for(const change of [{frameId:1},{documentId:"other"},{url:origin+"/app/unrelated"},{documentLifecycle:"cached"}]){
    assert.ok((await send(sample(),{...source(),...change})).stop);
  }
  assert.ok((await send(sample(),source())).ok);
  assert.equal(session.usageFeedback.code,"sampled");
  assert.equal(sent.length,1);assert.ok(!session.usagePin.requested);
  assert.equal(session.usagePin.changes,0);
  assert.ok((await send(sample(),source())).unchanged);
  assert.equal(sent.length,1);
  assert.ok((await send(sample(1700),source())).ok);assert.equal(session.usagePin.changes,1);
  assert.equal((await click()).ok,false);assert.equal(launches.length,1);
  assert.equal(session.usageFeedback.code,"cooldown");
  assert.equal(JSON.stringify([sent,local,session]).includes("https://"),false);
  assert.equal(JSON.stringify(sent).includes(doc),false);
  assert.deepEqual(Object.keys(sent[0]).sort(),["at","event","profile","seq","slot","type","windows"]);
});
test("Second action reloads only the same pinned page, fresh unchanged sample is accepted, close does not reopen",async()=>{
  reset();tabs=[pinned(7,url2)];await click();await finish(7);
  assert.ok((await send(sample(),source(7))).ok);
  const old=source(7);tick+=15500;await shortcut();
  assert.equal((await send(sample(6000),old)).stop,true);
  doc="new-document";await finish(7);
  assert.ok((await send(sample(),source(7))).ok);
  assert.equal(sent.length,2);assert.equal(local.usageSlot,2);
  assert.deepEqual(launches,[["reload",7,{bypassCache:false}],["reload",7,{bypassCache:false}]]);
  tabs=[];event.closed(7);await pause();
  assert.ok(!session.usagePin&&!session.usageNavigation);assert.equal(launches.length,2);
  tick+=16000;await shortcut();
  assert.equal(launches[2][1].url,url2);
  assert.equal(launches[2][1].active,false);
});
test("Strict usage destinations; no untrusted query, account changes, ambiguity, incognito or pending tabs",async()=>{
  assert.equal(destination(url),-1);assert.equal(destination(url+"?hl=zh-Hans"),-1);
  assert.equal(destination(url2+"?authuser=2"),2);
  for(const u of [url+"#other",url+"?continue=x",url+"?hl=a/b",url+"?hl=en&hl=zh",url2+"?authuser=0",
    origin+"/u/name/usage",origin+"/share/x",url+"?authuser=me%40example.invalid","http://gemini.google.com/usage"]){
    assert.equal(destination(u),null);
  }
  for(const change of [
    ()=>{allowed=false;},()=>{local.usageEnabled=false;},()=>{local.usageStatus="blocked";},
    ()=>{local.usageStatus="changed";},()=>{local.usageStatus="other-profile";},
    ()=>{win.type="devtools";},()=>{win.id=-1;},()=>{win.incognito=true;},()=>{tabs=[pinned(),pinned(8,url2)];},
    ()=>{tabs=[{...pinned(),pendingUrl:origin+"/app/x"}];},()=>{tabs=[pinned(7,url+"?continue=x")];},
    ()=>{tabs=[pinned(7,origin+"/app/chat")];session.usagePin={tabId:7,slot:-1};},
    ()=>{tabs=[pinned(7,url2)];session.usagePin={tabId:7,slot:2};local.usageSlot=1;}
  ]){
    reset();change();assert.ok(!(await click()).ok);
    assert.ok(!frames.length&&!launches.length&&!session.usageNavigation);
  }
});
test("A focused extension popup can create and reload a pin while the ordinary browser window has focused=false",async()=>{
  reset();win={id:4,type:"normal",focused:false,incognito:false};
  assert.equal((await click()).ok,true);
  assert.deepEqual(launches,[["create",{windowId:4,url,pinned:true,active:false}]]);
  await finish();assert.ok((await send(sample(),source())).ok);
  assert.equal(session.usageFeedback.code,"sampled");
  tick+=16000;doc="doc-new";
  assert.equal((await click()).ok,true);
  assert.deepEqual(launches[1],["reload",99,{bypassCache:false}]);
  await finish();assert.ok((await send(sample(2100),source())).ok);
  assert.equal(sent[1].windows[0].used,2100);
});
test("Single-use loading ticket cancels on redirect, unpin, close, replacement, freeze, timeout or permission revocation",async()=>{
  for(const change of [
    async()=>worker.pinTransition(99,{url:origin+"/app/not-usage"}),
    async()=>worker.pinTransition(99,{url:url2}),
    async()=>worker.pinTransition(99,{pinned:false}),
    async()=>worker.pinTransition(99,{discarded:true}),
    async()=>{event.closed(99);await pause();},async()=>{event.replace(12,99);await pause();},
    async()=>{find(99).frozen=true;},async()=>{find(99).incognito=true;},
    async()=>{tick+=45001;},async()=>{allowed=false;},async()=>send("pin-off"),
    async()=>{swap=()=>{find(99).url=origin+"/app/redirect";};},
    async()=>{doc="";},async()=>{sendOK=false;}
  ]){
    reset();await click();await change();await finish();
    assert.ok(!session.usagePin&&!session.usageNavigation);
    assert.ok((await send(sample(),source())).stop);assert.equal(sent.length,0);
    assert.equal(launches.length,1);
  }
});
test("Reject slow or incomplete first samples, mismatched local profiles and a replay of the old document",async()=>{
  for(const mode of ["timeout","missing","changed","previous"]){
    reset();tabs=[pinned()];
    if(mode==="previous")session.usagePin={tabId:7,slot:-1,documentId:doc};
    await click();await finish(7);
    if(mode==="timeout")tick+=50000;
    if(mode==="changed")reply="changed";
    const message=mode==="missing"?{action:"usage-missing",background:true}:sample();
    assert.ok((await send(message,source(7))).stop);
    assert.ok(!session.usageNavigation&&!session.usagePin);
    assert.equal(sent.length,mode==="changed"?1:0);
  }
});
test("Passive restart opt-in attaches a tab restored by Chrome without reloading or creating a page",async()=>{
  reset();tabs=[pinned()];local.usageSlot=-1;
  await event.startup();assert.equal(frames.length,0);
  assert.ok((await send("remember-on")).ok);
  assert.ok(local.restorePin&&session.usagePin);assert.equal(launches.length,0);
  assert.ok((await send(sample(),source(7))).ok);
  session={};doc="restored";await event.startup();
  assert.equal(session.usagePin?.documentId,"restored");assert.equal(launches.length,0);
  assert.ok((await send(sample(2500),source(7))).ok);
  await send("pin-off");assert.equal(local.restorePin,false);
  session={};await event.startup();assert.ok(!session.usagePin);
});
test("Cold start leaves missing, discarded, ambiguous and wrong-slot pages untouched",async()=>{
  for(const list of [[],[pinned(7,url2)],[pinned(7),pinned(8)],[{...pinned(),discarded:true}],[{...pinned(),frozen:true}],[{...pinned(),incognito:true}]]){
    reset();tabs=list;local.usageSlot=-1;local.restorePin=true;
    await event.startup();assert.equal(frames.length,0);assert.equal(launches.length,0);assert.ok(!session.usagePin);
  }
  reset();local.usageSlot=-1;local.restorePin=true;await event.startup();
  tabs=[pinned()];
  event.updated(7,{status:"complete"},tabs[0]);await pause();
  assert.ok(session.usagePin);assert.equal(launches.length,0);
  await send("usage-off");assert.equal(local.restorePin,false);
});
test("Stopping sync erases the last position and pending state, without closing or creating a tab",async()=>{
  reset();local.usageSlot=2;await click();assert.ok(session.usageNavigation);
  assert.equal((await send("usage-off")).ok,true);
  assert.ok(!session.usagePin&&!session.usageNavigation&&!session.usageFeedback&&!local.usageEnabled);
  assert.equal(local.usageSlot,null);
  await finish();await shortcut();
  assert.equal(launches.length,1);assert.equal(frames.length,0);assert.equal(sent.length,1);
  assert.equal(sent[0].event,"paused");
});


test("Desktop button needs a fresh profile-bound ticket, keeps the conversation untouched, waits for a new sample",async()=>{
  reset();
  local.quotaProfile="e".repeat(24);local.usageSlot=-1;
  tabs=[pinned(7),{...pinned(2,origin+"/app/testtest"),pinned:false,active:true}];
  let onSignal,disconnected=false,subscription,ok=false,unspent=true;
  const key="d".repeat(24);
  const before=chrome.runtime.sendNativeMessage;
  chrome.runtime.connectNative=h=>({
    postMessage:x=>{subscription=x;},
    onDisconnect:{addListener:()=>{}},onMessage:{addListener:f=>{onSignal=f;}},
    disconnect:()=>{disconnected=true;}
  });
  chrome.runtime.sendNativeMessage=async(h,f)=>{
    assert.equal(h,"local.webagy.companion");
    if(f.type==="claim-refresh"){
      assert.deepEqual(f,{type:"claim-refresh",profile:local.quotaProfile,slot:-1});
      if(ok&&unspent){unspent=false;return {status:"claimed",key};}
      return {status:"none"};
    }
    sent.push(f);return {status:f.type==="quota"?"synced":"accepted"};
  };
  try{
    await worker.connectButton();
    assert.deepEqual(subscription,{type:"watch-usage",profile:local.quotaProfile});
    onSignal({type:"quota-button",url:"https://example.invalid"});
    onSignal({type:"quota-button"});await pause();
    assert.deepEqual(launches,[]);
    ok=true;
    onSignal({type:"quota-button"});onSignal({type:"quota-button"});await pause();
    assert.deepEqual(launches,[["reload",7,{bypassCache:false}]]);
    assert.equal(sent.length,0);
    await finish(7);
    assert.equal(sent.length,0);
    assert.ok((await send(sample(),source(7))).ok);
    assert.deepEqual(sent.map(m=>m.type),["quota","finish-refresh"]);
    assert.deepEqual(sent.at(-1),{type:"finish-refresh",profile:local.quotaProfile,key,result:"sampled"});
    assert.equal(find(2).active,true);
    await worker.switchUsage(false);assert.ok(disconnected);
    onSignal({type:"quota-button"});await pause();assert.equal(launches.length,1);
  }finally{chrome.runtime.sendNativeMessage=before;delete chrome.runtime.connectNative;}
});
