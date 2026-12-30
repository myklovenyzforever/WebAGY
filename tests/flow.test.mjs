import {test} from "node:test";
import assert from "node:assert/strict";
import {capability,canPair,compose,network,readiness,taskText,scopeText} from "../ui/flow.mjs";
import {quotaView,setLastCall,usageShortcut} from "../ui/quota.mjs";
import {meterHint,amounts} from "../ui/ledger.mjs";
import {attachCompleted,session} from "../ui/terminal.mjs";

const t=1700000000000;
const b={available:true,configured:true,running:true,connected:true,grants:1,bound:true,expires:t+20000};
const base={id:"work_synthetic",access:"http",mode:"read",rev:0,expires:t+4000,root:"do-not-copy",summary:"private"};
const prompt=(w)=>compose({...base,...w},"",t);
test("official page shortcut requires direct Ctrl-click outside the test and secondary panes",()=>{
  const click={isTrusted:true,ctrlKey:true,button:0};
  assert.equal(usageShortcut(click),true);
  for(const e of [{isTrusted:false},{button:2},{ctrlKey:false},{metaKey:true},{altKey:true},{shiftKey:true}])
    assert.equal(usageShortcut({...click,...e}),false);
  assert.equal(usageShortcut(click,true),false);
});
test("distinguish local transport, connection and specific project authorization",()=>{
  assert.equal(network({...b,running:false},t).label,"MCP 离线");
  assert.equal(network({...b,connected:false},t).label,"MCP 连接中");
  assert.equal(network({...b,grants:0},t).label,"MCP 待授权");
  assert.equal(network({...b,expires:t},t).ok,undefined);
  assert.equal(network({...b,available:false},t).ok,undefined);
  assert.ok(readiness(base,b,t).ok);
  assert.ok(!readiness({...base,mode:"project"},{...b,bound:false},t).ok);
  assert.equal(readiness({...base,access:"stdio"},b,t).do,"access");
  assert.equal(readiness(null,b,t).do,"new");
});
test("a read-only, closed or spent task never requests mutation",()=>{
  for(const diff of [{},{mode:"loop",auto_left:0},{mode:"project",direct_closed:1}]){
    const text=prompt(diff);
    assert.match(text,/只读/);
    assert.doesNotMatch(text,/propose_patch|apply_project_patch|run_check|run_project_tests|request_test|private|do-not-copy/);
    assert.match(taskText(1,{...base,...diff},t),/仅给出建议/);
  }
  assert.equal(prompt({access:"stdio"}),"");
  assert.equal(prompt({access:"local"}),"");
  assert.equal(prompt({expires:t}),"");
});
test("template and task adapt to automatic, review and project modes",()=>{
  const auto={...base,mode:"auto",auto_left:2,auto_until:t+40};
  assert.equal(capability(auto,t),"auto");
  assert.equal(capability(auto,t+40),"review");
  assert.match(prompt(auto),/自动应用/);
  assert.match(prompt({...auto,auto_left:0}),/本机审查/);
  assert.match(prompt({mode:"project"}),/apply_project_patch/);
  assert.match(prompt({mode:"project"}),/close_on_pass=true/);
  assert.match(prompt({mode:"loop",auto_left:1,auto_until:t+2}),/propose_patch/);
  assert.equal(scopeText({...base,expires:t},t),"授权已到期");
});
test("pair receipts cannot be requested from direct projects or test loops",()=>{
  for(const mode of ["loop","project"]){
    assert.equal(canPair({...base,mode},t),false);
    assert.equal(compose({...base,mode},"receipt",t,true),"");
  }
  assert.equal(canPair(base,t),true);
  assert.equal(canPair({...base,linked:1},t),false);
});
test("new local calls mark the older Chrome reading without predicting the balance",()=>{
  const account={status:"synced",at:t,host:"registered",windows:[{used:1500,reset:t+60000},{used:0,reset:null}]};
  setLastCall(t+2);
  const q=quotaView(account,t+10);
  assert.ok(q.newer&&q.stale);
  assert.equal(q.rows[0].remaining,"85%");
  assert.equal(quotaView(account,t+60000).rows[0].remaining,"—");
  assert.equal(quotaView({...account,at:t+10},t+11).newer,false);
  assert.equal(quotaView({...account,status:"blocked"},t+11).newer,false);
  setLastCall(0);
});
test("measured traffic and unknown traffic are distinct",()=>{
  assert.equal(amounts({origin:"local"}),"");
  assert.equal(amounts({origin:"http",chars:null}),"");
  assert.match(meterHint({origin:"http",chars:17,sent:6,received:22}),/参数 6 B · 结果 22 B/);
});
test("remote terminal results append once, respecting history selection and work identity",()=>{
  const term=session();
  term.job="selected";
  const completed={id:"remote",state:"failed",origin:"http",work:"w1",kind:"native_unittest",rev:8};
  const batch=[completed,{...completed,id:"unrelated",work:"w2"},{...completed,id:"own",origin:"local"}];
  attachCompleted(term,[],batch,"w1");
  attachCompleted(term,[],batch,"w1");
  attachCompleted(term,batch,batch,"w1");
  assert.equal(term.job,"selected");
  assert.deepEqual(term.log.map(t=>t.job.id),["remote"]);
  assert.match(term.log[0].cmd,/HTTP MCP/);
});

import {displayPrompt,exchange} from "../ui/chat-turn.mjs";
test("chat bubbles remove a duplicated collapsed preview only for a repeated prefix",()=>{
  const stem="请核对压力单位和进料浓度，然后运行对应的测试";
  assert.equal(displayPrompt("你说 "+stem+"..."+stem+"。不要联网。"),stem+"。不要联网。");
  assert.equal(displayPrompt("You said: "+stem+"… 下一步"),stem+"… 下一步");
  assert.equal(displayPrompt("慢慢来…慢慢来，别急"),"慢慢来…慢慢来，别急");
});
test("chat round escapes prompt and file markup and never fabricates an assistant message",()=>{
  const rows=[{seq:1,roundCount:1,at:t,op:"create_file",state:"done",kind:"change",paths:["X:/demo/<svg onload=oops>.txt"],details:{}}];
  const html=exchange({rows,id:1,question:'<iframe src="https://example.invalid">',kind:"第 1 轮",time:"",context:"",shown:"",progress:"",content:"",details:{}});
  assert.ok(!html.includes("<iframe")&&!html.includes("<svg onload="));
  assert.match(html,/&lt;iframe/);
  assert.match(html,/&lt;svg onload=/);
  assert.match(html,/本机执行记录/);
  assert.doesNotMatch(html,/思考了|Gemini 回答/);
});
test("replays in a filtered turn cannot be counted as new tests or actual changes",()=>{
  const rows=[{seq:11,roundCount:4,at:t,op:"run_pytest",state:"done",kind:"reuse",request:3,paths:[],details:{request:"replay"}}];
  const html=exchange({rows,id:3,kind:"第 3 轮",time:"",context:"",shown:"",progress:"",content:"",details:{}});
  assert.match(html,/复用了已有操作/);assert.match(html,/部分记录/);
  assert.doesNotMatch(html,/已写回|独立检查结果|补丁验证通过/);
});
