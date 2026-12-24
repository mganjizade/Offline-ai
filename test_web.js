// Exercise the injected browser script with local fixtures only (Node 18+).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const location = new URL("http://127.0.0.1:8080/chat/a");
const calls = [];
const element = tag => ({
  style:{}, children:[], append(...nodes){ this.children.push(...nodes); },
  querySelector(){return true;}, insertBefore(){}, focus(){}, remove(){},
  showModal(){ if(tag === "dialog") queueMicrotask(() => this.children.at(-1).onclick()); },
  close(value){this.returnValue=value;this.onclose();}
});
const document={createElement:element,body:element("body"),getElementById:()=>null};
const window={fetch:async (url, init)=>{
  if (url instanceof Request) return (await url.json()).messages.at(-1).content;
  const body=JSON.parse(init.body);
  calls.push(body);
  const reply=url.endsWith("decide")
    ? {context:"cached evidence",note:"منابع جست‌وجو\n[1] Test — https://example.org",excerpts:["test"]}
    : body.message.startsWith("/web ") ? {engine:"Parallel MCP",query:"test",token:"once"} : {};
  return Response.json(reply);
}};
vm.runInNewContext(fs.readFileSync("project_web.js","utf8"),{location,window,document,URL,Request});
function ask(...turns){
  const messages=turns.map(content=>({role:"user",content}));
  return window.fetch(location.origin+"/v1/chat/completions",{
    method:"POST",body:JSON.stringify({model:"code",stream:true,messages})
  });
}
(async()=>{
  const question="/web test", follow="خب چیا هستن؟";
  assert.match(await ask(question),/cached evidence/);
  assert.match(await ask(question,follow),/cached evidence/);
  assert.match(await ask(question,follow,"مقایسه کن"),/cached evidence/);
  assert.equal(calls.length,2);
  assert.deepEqual(calls[1],{token:"once",yes:true});
  location.pathname="/chat/b";
  assert.equal(await ask(question,follow,"مقایسه کن",follow),follow);
  assert.equal(calls.length,3);
  assert.match(await ask(question,follow),/cached evidence/);
  assert.equal(calls[3].message,question);
  assert.equal(calls.length,5);
  assert.equal(await ask(question,follow,"بدون اینترنت"),"بدون اینترنت");
  console.log("Web follow-up checks passed");
})().catch(err=>{console.error(err);process.exitCode=1;});
