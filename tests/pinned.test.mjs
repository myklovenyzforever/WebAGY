import {test} from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

const origin="https://gemini.google.com",url=origin+"/u/2/usage",host=origin+"/*";
const id="extension-fixture",doc="simulated-document",extension="chrome-extension://"+id+"/";
const popup={id,url:extension+"popup.html"};
const pair=(used=1200)=>[{used,reset:null},{used:6000,reset:null}];
const sample=(used=1300)=>({action:"usage-cards",background:true,windows:pair(used)});
const begin="pin-on:7";
const emptyTab=()=>({id:7,pinned:true,status:"complete",url,title:"should not escape",active:true,incognito:false});
let tab=emptyTab(),allow=true,documentId=doc,ready=true,start=true,hostStatus="synced",beforeReady=null;
let memory={},store={usageEnabled:true,usageStatus:"synced"};
const events={},sent=[],messages=[];
const ev=k=>({addListener:f=>{events[k]=f;}});
const area=get=>({get:async()=>structuredClone(get()),set:async o=>Object.assign(get(),structuredClone(o)),
  remove:async k=>{delete get()[k];},setAccessLevel:async()=>{}});
const sender=(opts={})=>({id,origin,frameId:0,documentLifecycle:"active",documentId:doc,url:tab.url,tab:{...tab},...opts});
const request=(msg,source=popup)=>new Promise(resolve=>{
  if(events.message(msg,source,resolve)!==true)resolve(false);
});
const wait=()=>new Promise(resolve=>setTimeout(resolve,18));
const reset=()=>{
  tab=emptyTab();memory={};store={usageEnabled:true,usageStatus:"synced"};allow=ready=start=true;
  documentId=doc;beforeReady=null;hostStatus="synced";sent.length=messages.length=0;
};
globalThis.chrome={
  storage:{local:area(()=>store),session:area(()=>memory)},permissions:{onRemoved:ev("revoke"),contains:async()=>allow},
  runtime:{id,getURL:path=>extension+path,onMessage:ev("message"),onStartup:ev("startup"),onInstalled:ev("installed"),
    sendNativeMessage:async (h,v)=>{assert.equal(h,"local.webagy.companion");sent.push(v);return {status:hostStatus};}},
  scripting:{executeScript:async()=>[{frameId:0,documentId}]},
  tabs:{get:async n=>({...tab,id:n}),query:async()=>[{...tab}],
    sendMessage:async(t,msg,opts)=>{
      messages.push([t,msg,opts]);
      if(msg==="pin-ready"){beforeReady?.();return {ok:ready,windows:pair()};}
      if(msg==="pin-start")return {ok:start};
    },
    onUpdated:ev("update"),onRemoved:ev("close"),onActivated:ev("focus"),onReplaced:ev("replace")},
  windows:{onFocusChanged:ev("focused")},contextMenus:{onClicked:ev("click")}
};
await import("../companion/background.mjs");
async function arm(){
  assert.ok((await request(begin)).ok);
  assert.deepEqual(messages.slice(-2).map(x=>x[2]),[{documentId:doc},{documentId:doc}]);
  tab.active=false;
}
test("A visible, pinned, matching tab and a fresh foreground pair are necessary",async()=>{
  reset();
  assert.equal(await request(begin,sender()),false);
  assert.equal(await request(begin,{...popup,id:"other"}),false);
  for(const change of [{pinned:false},{active:false},{incognito:true},{discarded:true},{frozen:true},
    {pendingUrl:origin+"/app/hidden"},{status:"loading"},{url:origin+"/app/chat"},{id:8}]){
    tab={...emptyTab(),...change};
    assert.equal((await request(begin)).ok,false);
  }
  tab=emptyTab();ready=false;
  assert.equal((await request(begin)).ok,false);
  ready=true;documentId=undefined;
  assert.equal((await request(begin)).ok,false);
  documentId=doc;start=false;
  assert.equal((await request(begin)).ok,false);
  assert.ok(!memory.usagePin);
  start=true;beforeReady=()=>{tab.url=origin+"/u/3/usage";};
  assert.equal((await request(begin)).ok,false);
  assert.ok(!memory.usagePin&&!sent.length);
});
test("Pin stays bound to one top document and never sends tab data to the native host",async()=>{
  reset();tab.active=false;
  assert.ok((await request(sample(),sender())).stop);
  tab.active=true;await arm();
  assert.equal((await request(begin)).ok,false);
  for(const d of [{documentId:"other"},{documentId:undefined},{frameId:1},{documentLifecycle:"prerender"},
    {documentLifecycle:"cached"},{documentLifecycle:undefined},{origin:"null"},{url:origin+"/usage"},{url:origin+"/app/chat"},
    {tab:{...tab,id:8}},{tab:{...tab,pinned:false}},{tab:{...tab,incognito:true}}]){
    assert.ok((await request(sample(),sender(d))).stop);
  }
  const old=sender();
  for(const d of [{discarded:true},{pinned:false},{frozen:true},{url:origin+"/u/1/usage"},{url:origin+"/app/chat"},
    {incognito:true},{status:"loading"},{pendingUrl:origin+"/app/other"}]){
    tab={...old.tab,...d};
    assert.ok((await request(sample(),old)).stop);
  }
  tab={...old.tab,active:true};
  assert.ok((await request(sample(),old)).pause);
  assert.ok((await request({action:"usage-cards",windows:pair()},sender({tab:{...tab,id:8}}))).stop);
  tab={...old.tab};
  for(const invalid of [{...sample(),url},{...sample(),background:1},{action:"usage-missing",background:true},
    {...sample(),windows:[{used:300,reset:null,id:"raw"},pair()[1]]}]){
    assert.ok((await request(invalid,sender())).stop);
  }
  assert.equal(sent.length,0);
  assert.ok((await request({action:"check-usage",background:true},sender())).allowed);
  assert.ok((await request(sample(),sender())).ok);
  assert.ok((await request(sample(),sender())).unchanged);
  assert.equal(sent.length,1);assert.equal(sent[0].slot,2);
  assert.deepEqual(sent[0].windows,pair(1300));
  assert.deepEqual(Object.keys(sent[0]).sort(),["at","event","profile","seq","slot","type","windows"]);
  assert.equal(memory.usagePin.changes,1);
  assert.doesNotMatch(JSON.stringify([store,sent]),/simulated-document|should not escape|https:|usagePin/);
  assert.doesNotMatch(JSON.stringify(memory),/should not escape|https:/);
});
test("Pin survives only worker suspension, not a discarded tab, navigation or browser restart",async()=>{
  reset();await arm();
  const worker=await import("../companion/usage-worker.mjs?new-worker");
  const send=msg=>new Promise(resolve=>worker.quotaMessage(msg,sender(),resolve));
  assert.ok((await send(sample())).ok);
  assert.equal(memory.usagePin.changes,1);
  memory={};
  assert.ok((await send(sample(1400))).stop);
  for(const eject of [()=>events.update(7,{url:origin+"/app/chat"},tab),()=>events.update(7,{pinned:false},tab),
    ()=>events.update(7,{discarded:true},tab),()=>events.update(7,{status:"loading"},tab),
    ()=>events.close(7),()=>events.replace(8,7)]){
    reset();await arm();events.close(17);await wait();assert.ok(memory.usagePin);
    eject();await wait();assert.ok(!memory.usagePin);
    assert.ok((await request(sample(),sender())).stop);
    assert.equal(sent.length,0);
  }
});
test("Explicit pin stop, site revoke, local block, retry and full pause drop the grant",async()=>{
  for(const stop of [async()=>{await request("pin-off");},async()=>{await request("usage-off");},
    async()=>{await request("usage-retry");},async()=>{allow=false;await events.revoke({origins:[host]});},
    async()=>{allow=false;await events.revoke({permissions:["scripting"]});},
    async()=>{hostStatus="blocked";assert.ok((await request(sample(),sender())).stop);}]){
    reset();await arm();await stop();
    assert.ok(!memory.usagePin);
    const count=sent.length;
    assert.ok((await request(sample(),sender())).stop);
    assert.equal(sent.length,count);
  }
});
test("Only a local user-request port, no polling, new host grants or activity simulation",async()=>{
  const read=name=>readFile(new URL("../companion/"+name,import.meta.url),"utf8");
  const m=JSON.parse(await read("manifest.json"));
  assert.equal(m.minimum_chrome_version,"106");
  assert.equal(m.incognito,"not_allowed");
  assert.deepEqual(m.permissions.sort(),["contextMenus","nativeMessaging","storage"]);
  assert.deepEqual(m.optional_permissions,["scripting"]);
  assert.deepEqual(m.optional_host_permissions,[host]);
  for(const f of ["usage-reader.js","usage-worker.mjs","background.mjs","popup.mjs","quota-dom.js"]){
    let source=await read(f);
    if(f==="usage-worker.mjs"){
      // Allow one named local subscription, never a command line or target URL.
      assert.ok(source.includes('const host="local.webagy.companion";'));
      assert.ok(source.includes('port.postMessage({type:"watch-usage",profile});'));
      assert.ok(source.includes('msg?.type!=="quota-button"||Object.keys(msg).length!==1'));
      assert.ok(source.includes('sendNativeMessage(host,{type:"claim-refresh",profile,slot})'));
      assert.equal(source.match(/\.connectNative\s*\(/g)?.length,1);
      source=source.replace("const port=chrome.runtime.connectNative(host);","");
    }
    assert.doesNotMatch(source,/setInterval|chrome\.(alarms|offscreen|cookies|debugger|webRequest|history)|\.reload\(|\.focus\(|\.click\(|\bfetch\s*\(|\.connectNative\(|\.tabs\.(create|update|reload|discard|move|remove)\(/);
  }
});
