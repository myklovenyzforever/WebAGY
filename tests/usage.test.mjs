import {test} from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import "../companion/quota-core.js";
const q=globalThis.WebAGYQuota;
const origin="https://gemini.google.com",usage=origin+"/usage",pattern=origin+"/*";
const date=(...a)=>+new Date(...a);
const at=date(2026,11,30,22,50);
const cases=[{used:700,reset:null},{used:6200,reset:null}];
test("usage matches a dedicated page only, no account strings or mixed slots",()=>{
  for(const [suffix,slot] of [["",-1],["/",-1],["?hl=en",-1],["?authuser=3",3]])assert.equal(q.slot(usage+suffix),slot);
  assert.equal(q.slot(origin+"/u/0/usage"),0);
  assert.equal(q.slot(origin+"/u/10/usage/?authuser=10"),10);
  for(const raw of [null,false,origin,origin+"/app/01234",origin+"/app?usage",origin+"/u/1/app",
    usage+"-limits",origin+"/usage/app",origin+"/u/01/usage",origin+"/u/2/usage?authuser=3",
    usage+"?authuser=me%40test.com",usage+"?authuser=0&authuser=0",origin+"/../usage",
    origin+"/app/%2e%2e/usage",usage.replace("com","com.invalid"),usage.replace("https:","http:"),
    usage.replace("//","//test@"),origin+"/u/me@example.invalid/usage",origin+"/share/123"]){
    assert.equal(q.slot(raw),null);
  }
});
test("English and Chinese labels require a definite direction and one value",()=>{
  for(const label of ["Current usage","5-hour limit","5 hours","当前用量","目前的使用量","5 小时用量限额"])assert.equal(q.label(label),0);
  for(const label of ["Weekly limit","Weekly usage","每周限额","每週用量","周上限","本周使用上限"])assert.equal(q.label(label),1);
  for(const label of ["AI credits","usage limits","Current usage example","每周限额由你决定"])assert.equal(q.label(label),-1);
  for(const [text,used] of [["17% used",1700],["100% left",0],["used: 0%",0],["67.28% remaining",3272],
    ["已使用了 ７２％",7200],["5% 已用",500],["还剩 9%",9100],["100% used",10000]])assert.equal(q.percentage(text),used);
  for(const text of ["-1% used","0.555% used","90%","百分之三","0% used 9% left","<1% used",
    "101% used","-.5% used","used 20% remaining","used 4% 2%","-8% remaining"])assert.equal(q.percentage(text),null);
});
test("reset timestamps respect local midnight, calendar year, missing dates and rounding",()=>{
  for(const [text,i,end] of [
    ["Current usage 12.5% used · Resets at 11:35 PM",0,date(2026,11,30,23,35)],
    ["Resets at 12:06 a.m.",0,date(2026,11,31,0,6)],["将于 凌晨 1:25 重置",0,date(2026,11,31,1,25)],
    ["Weekly limit 41% used Resets Jan 2 at 3:20 PM",1,date(2027,0,2,15,20)],
    ["1月2日 下午3:20 重置",1,date(2027,0,2,15,20)],
    ["12 月 31 日 中午 12：35 重置",1,date(2026,11,31,12,35)],
    ["Resets 2 January 2027 14:03",1,date(2027,0,2,14,3)],
    ["Resets on Friday at 6:10 pm",1,date(2027,0,1,18,10)],
    ["星期五上午 9:29 重置",1,date(2027,0,1,9,29)],
    ["明天 1:10 重置",0,date(2026,11,31,1,10)],
    ["Resets in 1 day, 4 hours and 25 minutes",1,at+102300000],
    ["还有 3 小时 20 分钟后重置",0,at+12000000],["Resets in 32m",0,at+1920000],
    ["Resets at 11:30 PM",1,null],["Resets 14:20",0,null],["Resets Jan 14 at 2:10 PM",1,null],
    ["Resets in 12 h",0,null],["Jan 2 at 3:20 PM",1,null],["Resets 24:26",0,null],
    ["Resets 23:33 UTC",0,null],["Resets 23:33 23:50",0,null],["尚未使用",1,null]
  ])assert.equal(q.reset(text,i,at),end,text);
  assert.equal(q.reset("",0,at,new Date(at+60000).toISOString()),at+60000);
});
test("no blanket injection or network channel in the packaged extension",async()=>{
  const load=name=>readFile(new URL("../companion/"+name,import.meta.url),"utf8");
  const m=JSON.parse(await load("manifest.json"));
  assert.deepEqual(m.optional_permissions,["scripting"]);
  for(const field of ["content_scripts","externally_connectable","host_permissions","web_accessible_resources"])assert.equal(m[field],undefined);
  assert.deepEqual(m.optional_host_permissions,[pattern]);
  for(const name of ["background.mjs","usage-worker.mjs","usage-reader.js","quota-core.js","quota-dom.js","popup.mjs"]){
    const text=await load(name);
    assert.doesNotMatch(text,/\bfetch\s*\(|XMLHttpRequest|WebSocket|sendBeacon|document\.cookie|webRequest|debugger|\.innerHTML|\.innerText|document\.body\.|localStorage|chrome\.cookies|chrome\.tabs\.(?:create|update|reload)|world:\s*["']MAIN|insertCSS|\.click\(/);
  }
});
const events={},listen=tag=>({addListener(fn){events[tag]=fn;}});
const id="lnljodmjeadbmcjnfohncfmhbmeimgjg";
const store={},sent=[],injected=[],stopped=[];
let current={active:true,incognito:false,id:1,url:usage,title:"test-secret"};
let grantSite=false,grantScript=false;
const pause=()=>new Promise(r=>setTimeout(r,15));
const addon="chrome-extension://"+id+"/";
const popup={id,url:addon+"popup.html"};
const source=()=>({id,url:current.url,tab:{...current},frameId:0,origin,documentLifecycle:"active"});
const request=(msg,sender=popup)=>new Promise(resolve=>{
  if(events.message(msg,sender,resolve)!==true)resolve(false);
});
function setup(){
  globalThis.chrome={
    storage:{local:{get:async()=>({...store}),set:async o=>Object.assign(store,o),setAccessLevel:async()=>{}}},
    action:{setBadgeText:async()=>{}},
    runtime:{id,onMessage:listen("message"),onStartup:listen("startup"),onInstalled:listen("installed"),
      getURL:u=>addon+u,sendNativeMessage:async(h,msg)=>{
        assert.equal(h,"local.webagy.companion");sent.push(msg);
        return {status:msg.type!=="quota"?"clear":({sample:"synced",paused:"paused",enabled:"waiting",unreadable:"unreadable"})[msg.event]};
      }},
    permissions:{onRemoved:listen("removed"),contains:async r=>(!r.origins||grantSite)&&(!r.permissions||grantScript),
      remove:async r=>{if(r.origins)grantSite=false;if(r.permissions)grantScript=false;await events.removed(r);return true;}},
    contextMenus:{onClicked:listen("clicked"),removeAll:async()=>{},create:()=>{}},
    tabs:{get:async()=>current,query:async()=>[current],sendMessage:async(...args)=>{stopped.push(args);},
      onUpdated:listen("updated"),onActivated:listen("active"),onRemoved:listen("closed"),onReplaced:listen("replaced")},
    windows:{onFocusChanged:listen("focused"),WINDOW_ID_NONE:-1,getLastFocused:async()=>({focused:true,id:1})},
    scripting:{executeScript:async v=>{injected.push(v);}}
  };
}
test("MV3 opt-in, tab changes, sender revalidation, minimal frames and revocation",async()=>{
  setup();await import("../companion/background.mjs");
  await events.startup();events.updated(1,{url:usage},current);await pause();
  assert.deepEqual(sent,[]);assert.deepEqual(injected,[]);
  assert.equal((await request("usage-on")).ok,false);
  grantSite=grantScript=true;
  await request("usage-on",source());
  assert.equal(sent.length,0);
  assert.equal((await request("usage-on")).ok,true);
  assert.equal(sent[0].event,"enabled");
  assert.deepEqual(injected[0],{target:{tabId:1,frameIds:[0]},world:"ISOLATED",files:["quota-core.js","quota-dom.js","usage-reader.js"]});
  assert.equal(injected.length,1);
  for(const bad of [{url:origin+"/app/id"},{incognito:true},{active:false},{url:origin+"/share"}]){
    events.updated(1,{status:"complete"},{...current,...bad});
  }
  await pause();assert.equal(injected.length,1);
  const msg={action:"usage-cards",windows:cases};
  for(const fake of [{id:"wrong"},{frameId:9},{origin:"null"},{documentLifecycle:"prerender"},
    {url:origin+"/app/123"},{url:origin+"/u/3/usage"},{tab:{...current,incognito:true}},{tab:{...current,active:false}}]){
    const r=await request(msg,{...source(),...fake});assert.ok(!r||r.stop);
  }
  const old=source();current.url=origin+"/app/12345678";
  assert.ok((await request(msg,old)).stop);
  current.url=usage;
  for(const malformed of [{...msg,url:usage},{...msg,windows:[cases[0]]},
    {...msg,windows:[{...cases[0],email:"test"},cases[1]]},{...msg,windows:[{used:-1,reset:null},cases[1]]}]){
    assert.ok((await request(malformed,source())).stop);
  }
  assert.equal(sent.length,1);
  assert.ok((await request({action:"check-usage"},source())).allowed);
  assert.ok((await request(msg,source())).ok);
  assert.equal(sent.length,2);
  assert.equal(sent[1].slot,-1);
  assert.deepEqual(Object.keys(sent[1]).sort(),["at","event","profile","seq","slot","type","windows"]);
  assert.deepEqual(sent[1].windows,cases);
  assert.equal(sent[0].profile,sent[1].profile);
  await request({action:"usage-missing"},source());
  assert.equal(sent[2].event,"unreadable");
  assert.equal((await request("usage-off")).ok,true);
  assert.equal(sent[3].event,"paused");assert.ok(stopped.length);
  assert.equal(grantScript||grantSite,false);
  assert.ok((await request(msg,source())).stop);
  assert.equal(sent.length,4);assert.ok(sent.every(x=>x.type==="quota"));
  assert.doesNotMatch(JSON.stringify({sent,store}),/test-secret|https:|12345678|@/);
});
test("independent usage and conversation grants, external site revoke, no re-enabling",async()=>{
  grantSite=grantScript=true;
  await request("usage-on");
  assert.ok((await request("follow-on")).ok);
  await request("usage-off");
  assert.equal(grantScript,false);assert.ok(grantSite&&store.enabled);
  grantScript=true;
  await request("usage-on");
  await request("follow-off");
  assert.ok(grantSite&&grantScript&&store.usageEnabled&&!store.enabled);
  grantSite=false;
  await events.removed({origins:[pattern]});
  assert.ok(!store.usageEnabled&&!store.enabled&&!grantScript);
  await events.startup();assert.equal((await request("usage-retry")).ok,false);
  grantSite=grantScript=true;await request("usage-on");
  assert.ok((await request("revoke")).ok);
  assert.ok(!grantSite&&!grantScript&&!store.enabled&&!store.usageEnabled);
});
