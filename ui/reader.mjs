import {esc,ib,btn,icon,input,pill,empty} from "./view.mjs";
import {grip} from "./sizing.mjs";

export const basename=p=>p.split("/").at(-1);
const language=p=>p.split(".").at(-1).toLowerCase();
export const fileIcon=p=>{
  const ext=language(p);
  const [im,tone]=/^(py|pyi|js|ts|jsx|tsx|rs|cpp|c|mjs|cjs)$/.test(ext)?["code",ext==="py"?"python":"script"]:
    /^(csv|tsv|xvg|output)$/.test(ext)?["chart","data"]:/^(md|txt)$/.test(ext)?["note","text"]:["file",""];
  return '<span class="ft '+tone+'">'+icon(im,15)+'</span>';
};
export function treeRows(s,files,active){
  const q=s.filter.toLowerCase().trim(),root=new Map();
  for(const path of files){
    if(!path.toLowerCase().includes(q))continue;
    let node=root;
    for(const part of path.split("/")){
      if(!node.has(part))node.set(part,new Map());
      node=node.get(part);
    }
  }
  function walk(node,parent="",depth=0){
    return [...node].sort(([a,u],[b,v])=>Number(!!v.size)-Number(!!u.size)||a.localeCompare(b,"zh-CN",{numeric:true})).map(([name,children])=>{
      const path=parent+name,folder=children.size>0,open=folder&&(q?!s.filteredClosed.has(path):!s.collapsed.has(path));
      const line=`<button class="tree-row${active===path?" selected":""}" data-do="${folder?"desk-dir":"open-file"}"
        data-value="${esc(path)}" role="treeitem" aria-level="${depth+1}" aria-selected="${active===path}" title="${esc(path)}"
        ${folder?`aria-expanded="${!!open}"`:'draggable="true"'}><span class="indent">${"<i></i>".repeat(Math.min(9,depth))}</span>
        ${folder?icon(open?"down":"next",12)+icon(open?"open":"folder",15):'<span class="pad"></span>'+fileIcon(path)}<span class="ell">${esc(name)}</span></button>`;
      return line+(open?walk(children,path+"/",depth+1):"");
    }).join("");
  }
  return walk(root)||'<small class="nothing">没有匹配的文件</small>';
}
export function tree(s,{data,w,name},active){
  return `<div class="explorer">
    <div class="tree-top row"><b class="ell flex" title="${esc(name)}">${esc(name)}</b>
      ${ib("desk-fold","compact","全部折叠或展开")}${ib("search","search","在项目中搜索正文")}${ib("desk-create","add","新建源码文件")}</div>
    <div class="tree-filter">${input("file-filter",s.filter,"筛选文件",420)}${s.filter?ib("desk-clear-filter","close","清空筛选"):""}</div>
    <div id="file-list" role="tree" aria-label="项目文件">${treeRows(s,data.files,active)}</div>
    <div class="tree-foot row"><small class="flex ell">${data.files.length} 个文件 · v${w.rev}</small>
    ${ib("analysis","chart","科研分析")}${w.mode==="project"?ib("access","shield","项目授权"):ib("compare","sync","与目录核对")}</div></div>`;
}
export function source(path,rev="",line=0,tag="",text=null){
  return {path,rev,line,tag,text,scroll:0,x:0,query:"",wrap:true,hits:[],index:-1};
}
function paint(s,ext){
  if(s.length>3500)return esc(s);
  if(ext==="md"&&/^#{1,6}\s/.test(s))return '<b class="tok-k">'+esc(s)+'</b>';
  if(!/^(py|pyi|js|ts|jsx|tsx|mjs|cjs|rs|c|cpp|json)$/.test(ext))return esc(s);
  const re=/(#.*|\/\/.*)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|(\b(?:as|async|await|def|class|for|in|if|else|elif|not|and|or|assert|pass|while|import|from|is|try|except|raise|with|yield|return|export|let|var|const|function|throw|new|fn|pub|match|use|None|True|False|true|false|null)\b)|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_]\w*(?=\())/g;
  let html="",pos=0;
  for(const m of s.matchAll(re)){
    html+=esc(s.slice(pos,m.index))+'<span class="tok-'+(m[1]?"c":m[2]?"s":m[3]?"k":m[4]?"n":"f")+'">'+esc(m[0])+'</span>';
    pos=m.index+m[0].length;
  }
  return html+esc(s.slice(pos));
}
export function findLines(doc,value){
  doc.query=value;doc.hits=[];doc.index=-1;
  if(!value)return;
  const q=value.toLowerCase();
  doc.lines.forEach((s,i)=>{if(s.toLowerCase().includes(q))doc.hits.push(i+1);});
}
export function code(doc){
  const lines=doc.lines;
  const start=1+Math.floor((Math.min(lines.length,doc.line||1)-1)/500)*500;
  const last=Math.min(lines.length,start+499),ext=language(doc.path);
  const text=lines.slice(start-1,last).map((s,i)=>{
    const n=i+start;
    const content=doc.query&&s.toLowerCase().includes(doc.query.toLowerCase())?
      s.split(new RegExp("("+doc.query.replace(/[.*+?^$\x7b}()|[\]\\]/g,"\\$&")+")","ig")).map((part,j)=>j%2?"<mark>"+esc(part)+"</mark>":esc(part)).join(""):paint(s,ext);
    return `<span class="code-line${n===doc.line?" focus":""}" data-line="${n}">${content}</span>`;
  }).join("");
  return `<pre class="source numbered code-view${doc.wrap?"":" nowrap"}" tabindex="0">${text}</pre>
    <div class="reader-foot row">${start>1?ib("desk-line","left","上一页",start-500):""}${btn("desk-goto","",lines.length>500?start+"–"+last+" / "+lines.length+" 行":lines.length+" 行","","line-count")}
    ${last<lines.length?ib("desk-line","right","下一页",last+1):""}<span class="flex"></span><small class="ell">${doc.line?"行 "+doc.line+" · ":""}${esc(ext.toUpperCase())}</small>${ib("desk-wrap","overview",doc.wrap?"关闭自动换行":"开启自动换行")}</div>`;
}
export function reader(doc,index,tab,{w}){
  const current=doc.rev===""&&!doc.tag;
  return `<section class="reader${tab.focus===index?" active":""}" data-reader="${index}">
    <div class="read-head row"><button data-do="desk-reveal" class="ell path" title="${esc(doc.path)}">${esc(doc.path)}</button>
    ${pill(doc.tag||"v"+(doc.rev===""?w.rev:doc.rev))}<span class="flex"></span>
    ${current&&!doc.path.endsWith(".pdf.txt")?btn("desk-edit","edit","编辑",doc.path,"link"):""}${ib("desk-find","search","页内查找 · Ctrl+F")}${ib("desk-read-menu","dots","文件操作")}
    ${tab.peer?ib("desk-unsplit","close","关闭这一分屏",index):ib("desk-split","split","向右拆分 · Ctrl+D")}</div>
    ${doc.find?`<div class="row read-find">${input("reader-q"+index,doc.query,"查找本文件")}<small class="hit-count">${doc.index+1}/${doc.hits.length}</small>${ib("desk-hit","arrowUp","上一个匹配行","-1")}${ib("desk-hit","arrowDown","下一个匹配行","1")}${ib("desk-find","close","结束查找")}</div>`:""}
    <div class="code-area">${code(doc)}</div>
    <div class="reader-tools row">${ib("desk-copy","copy","复制完整内容")}${ib("mention","add","复制文件引用",doc.path)}
      ${current?ib("outline","code","声明与标题",doc.path)+ib("analysis","chart","科研分析",doc.path)+
      (/\.py$/i.test(doc.path)?ib("checks","play","运行检查",doc.path):"")+(w.mode!=="project"&&!doc.path.endsWith(".pdf.txt")?ib("edit","edit","提议修改",doc.path):""):""}
      <span class="flex"></span>${current?"":btn("open-file","","最新版本",doc.path,"link")}</div>
    </section>`;
}
export function filesPage(tab,s,ctx){
  const has=!!tab.doc,show=!has||s.tree;
  const peer=tab.peer;
  return `<div class="files-page${has?" reading":""}${peer?" paired-files":""}">
    ${show?tree(s,ctx,(tab.focus?peer:tab.doc)?.path):""}${show&&has?grip("tree"):""}
    ${has?`<div class="readers${tab.down?" down":""}">${reader(tab.doc,0,tab,ctx)}${peer?grip("reader",tab.down)+reader(peer,1,tab,ctx):""}</div>`:
      `<div class="blank-reader">${empty("open","打开文件","单击预览，双击保留标签。",btn("desk-quick","search","查找文件　 Ctrl+P","","btn"))}</div>`}</div>`;
}
