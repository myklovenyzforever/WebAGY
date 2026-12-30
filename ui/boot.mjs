// Catch module linkage and startup errors before the desktop bridge is ready.
import("./app.mjs").catch(e=>{
  if(location.search==="?smoke=1"){
    window.chrome.webview.postMessage({id:0,method:"finished",args:{ok:false,error:String(e),stack:e.stack}});
  }else{
    document.querySelector("#feed").textContent="工作台加载失败，请重新打开 WebAGY。"+String(e);
  }
});
