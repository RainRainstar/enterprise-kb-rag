"use strict";
const $ = id => document.getElementById(id);
const paths = {
  grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  table:"M3 4h18v16H3zM3 9h18M3 14h18M10 9v11",
  spark:"M10 3Q10 12 2 12Q10 12 10 21Q10 12 18 12Q10 12 10 3ZM19 2v6m-3-3h6",
  book:"M4 20V4q4-2 8 1q4-3 8-1v16q-4-2-8 1q-4-3-8-1zM12 5v16",
  refresh:"M20 5v6h-6M20 11a8 8 0 1 0-1 6",
  upload:"M12 16V3m-5 5 5-5 5 5M4 14v6h16v-6",
  search:"M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0m-2 5 6 6",
  send:"M2 10 22 2l-8 20-3-9zM11 13 22 2",
  users:"M14 8a4 4 0 1 1-8 0a4 4 0 1 1 8 0M2 21a8 7 0 0 1 16 0M17 5q6 3 0 6m1 4q4 1 4 6",
  pin:"M20 10q0 5-8 12Q4 15 4 10a8 8 0 1 1 16 0M15 10a3 3 0 1 0-6 0a3 3 0 1 0 6 0",
  chart:"M4 19V9m7 10V4m7 15v-7",
  pie:"M10 3a9 9 0 1 0 11 11H10zM14 2v8h8a9 9 0 0 0-8-8z",
  user:"M16 8a4 4 0 1 1-8 0a4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0"
};
function node(tag, text="", cls=""){
  const el=document.createElement(tag);
  el.className=cls;
  el.textContent=text;
  return el;
}
function icon(name, size=18){
  const el=node("i");
  el.innerHTML='<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/></svg>';
  return el;
}
document.querySelectorAll("[data-i]").forEach(el=>el.replaceWith(icon(el.dataset.i)));

const sampleCities=["上海","北京","杭州","深圳","青岛","广州"];
const sampleNames="林晓 陈宇 周宁 许嘉 沈月 张晨 王璐 李航 刘洋 郑妍 孙悦 吴凡".split(" ");
const demo=Array.from({length:128},(_,i)=>{
  const age=i%13===0?19:18+((i*13)%22)+((i*31)%19)+(i%7===0?9:0);
  const city=sampleCities[[0,1,2,3,4,5,0,1,2,3,0,1,2,0,1,0][i%16]];
  return [1001+i,i<12?sampleNames[i]:"赵钱孙李周吴郑王冯陈褚卫"[i%12]+"辰宁珂阳铭琳祺岚安舟言"[Math.floor(i/12)],age,city,age<30?"30以下":"30以上"];
});
let token=sessionStorage.getItem("kbToken"), profile=null, data=[], page=0, registering=false;
let current="overview", limit=6, revision=0;
const menus=[...document.querySelectorAll("[data-page]")];
const fmt=n=>Number(n).toLocaleString("zh-CN",{maximumFractionDigits:1});
function notice(text="",bad=false){
  $("notice").hidden=!text;
  $("notice").className=bad?"bad":"";
  $("notice").textContent=text;
}
async function api(url,options={}){
  const active=token;
  const headers=new Headers(options.headers);
  if(active) headers.set("Authorization","Bearer "+active);
  let res;
  try{res=await fetch(url,{...options,headers,cache:"no-store"});}
  catch{throw Error("连接失败，请检查服务后重试");}
  const result=await res.json().catch(()=>({}));
  if(!res.ok){
    if(res.status===401 && active && active===token){
      signOut();
      notice("登录已过期，请重新登录",true);
    }
    const detail=result.detail;
    throw Error(typeof detail==="string"?detail:"请求未通过校验，请检查输入或文件内容");
  }
  return result;
}
function chart(){
  const cities=new Map(), groups=[0,0,0,0,0,0];
  let sum=0,young=0,valid=0;
  for(const [, ,age,city] of data){
    cities.set(city,(cities.get(city)||0)+1);
    if(!Number.isFinite(age)) continue;
    valid++;
    if(age<30) young++;
    sum+=age;
    groups[Math.max(0,Math.min(5,Math.floor(age/10)-1))]++;
  }
  $("metrics").replaceChildren();
  for(const [label,value,symbol,color] of [
    ["人员总数",fmt(data.length),"users","#6258da"],["覆盖城市",fmt(cities.size),"pin","#028878"],
    ["平均年龄",valid?fmt(sum/valid)+" 岁":"—","chart","#3975d7"],["30 岁以下占比",valid?fmt(100*young/valid)+"%":"—","pie","#cb7420"]
  ]){
    const tile=node("div",label,"metric");
    tile.style.setProperty("--fg",color);
    tile.style.setProperty("--bg",color+"16");
    tile.append(icon(symbol,21),node("strong",value));
    $("metrics").append(tile);
  }
  const axis=node("div","","axis"),plot=node("div","","plot");
  const step=Math.max(1,Math.ceil(Math.max(...groups)/4));
  for(let i=0;i<=4;i++){
    const tick=node("span",fmt(step*i),"tick");
    tick.style.bottom=i*25+"%";
    axis.append(tick);
  }
  groups.forEach((n,i)=>{
    const col=node("div","","column"),bar=node("div","","bar");
    bar.style.height=n*25/step+"%";
    bar.append(node("span",fmt(n)));
    col.append(bar,node("small",["<20","20–29","30–39","40–49","50–59","60+"][i]));
    plot.append(col);
  });
  $("bars").replaceChildren(...(valid?[axis,plot]:[node("p","暂无有效年龄数据","empty")]));
  const entries=[...cities].sort((a,b)=>b[1]-a[1]);
  $("filter").replaceChildren(new Option("全部城市",""),...entries.map(([name])=>new Option(name,name)));
  if(!data.length){$("cities").replaceChildren(node("p","暂无城市数据","empty"));return;}
  const ring=node("div","","ring"),center=node("div","","center"),legend=node("div","","legend");
  center.append(node("strong",fmt(cities.size)), "个城市");
  ring.append(center);
  const parts=entries.length>6?entries.slice(0,5):entries;
  if(entries.length>6) parts.push(["其他城市",entries.slice(5).reduce((n,e)=>n+e[1],0)]);
  let offset=0;
  const stops=parts.map(([name,count],i)=>{
    const color=["#625ce0","#32b8a6","#73a6fb","#f6b261","#aa8be7","#cdd5e3"][i];
    const percent=count*100/data.length;
    const line=node("div"),dot=node("i");
    dot.style.background=color;
    line.title=name+" · "+count+" 人";
    line.append(dot,node("span",name),node("b",fmt(percent)+"%"));
    legend.append(line);
    const start=offset;
    offset+=percent;
    return color+" "+start+"% "+offset+"%";
  });
  ring.style.background="conic-gradient("+stops.join(",")+")";
  $("cities").replaceChildren(ring,legend);
}
function table(reset=true){
  if(reset) page=0;
  const q=$("query").value.trim().toLowerCase(),city=$("filter").value;
  const items=data.filter(r=>(!city||city===r[3])&&[r[0],r[1],r[3]].some(x=>String(x).toLowerCase().includes(q)));
  $("rows").replaceChildren();
  for(const r of items.slice(page*limit,(page+1)*limit)){
    const row=node("tr");
    for(const v of r.slice(0,4)) row.append(node("td",v??"—"));
    const td=node("td");
    td.append(node("span",r[2]==null?"未知":r[2]<30?"30 岁以下":"30 岁及以上",r[2]<30?"tag mint":"tag"));
    row.append(td);
    $("rows").append(row);
  }
  if(!items.length){
    const td=node("td",data.length?"没有匹配记录":"暂无人员数据，等待管理员导入 CSV","empty");
    td.colSpan=5;
    const row=node("tr");
    row.append(td);
    $("rows").append(row);
  }
  const pages=Math.max(1,Math.ceil(items.length/limit));
  $("count").textContent="共 "+items.length+" 条";
  $("page").textContent=(page+1)+" / "+pages;
  $("prev").disabled=page===0;
  $("next").disabled=page+1>=pages;
}
$("query").oninput=()=>table();
$("filter").onchange=()=>table();
$("next").onclick=()=>{page++;table(false);};
$("prev").onclick=()=>{page--;table(false);};
function navigate(id){
  current=id;
  notice();
  for(const menu of menus){
    const selected=menu.dataset.page===id;
    menu.setAttribute("aria-current",selected?"page":"false");
    if(selected) $("heading").textContent=$("crumb").textContent=menu.textContent;
  }
  $("overview").hidden=id!=="overview";
  $("people").hidden=id==="chat";
  $("chat").hidden=id!=="chat";
  $("reload").hidden=id==="chat"||!profile;
  $("upload").hidden=!!profile&&profile.role!=="admin";
  $("upload").replaceChildren(icon("upload"),id==="chat"?"上传文档":"导入 CSV");
  $("mode").textContent=profile?(profile.role==="admin"?"管理员":"普通用户"):(id==="chat"?"未登录":"示例数据");
  $("account").replaceChildren(icon("user"),profile?profile.username+" · 退出":"登录 / 注册");
  limit=id==="people"?15:6;
  table();
}
menus.forEach(m=>m.onclick=()=>navigate(m.dataset.page));
function resetChat(){
  const empty=node("div","","empty");
  empty.append(icon("spark",36),node("h2","向知识库提问"),node("p",profile?"回答将附带检索到的文档片段。":"登录后可根据已上传的文档提问。"));
  $("messages").replaceChildren(empty);
  $("ask").reset();
  send.disabled=false;
}
function signOut(){
  revision++;
  sessionStorage.removeItem("kbToken");
  token=profile=null;
  data=demo;
  $("query").value="";
  $("modal").close();
  chart();
  resetChat();
  navigate(current);
}
async function refresh(){
  const id=++revision;
  $("reload").disabled=true;
  try{
    const result=await api("/people");
    if(id!==revision) return;
    data=result.rows;
    chart();
    table();
    notice();
  }catch(err){if(id===revision)notice(err.message,true);}
  finally{$("reload").disabled=false;}
}
$("reload").onclick=refresh;
async function connect(){
  profile=await api("/me");
  sessionStorage.setItem("kbToken",token);
  data=[];
  $("query").value="";
  chart();
  resetChat();
  navigate(current);
  await refresh();
}
function authMode(register){
  registering=register;
  $("caption").textContent=register?"创建账号":"登录知序";
  $("auth").querySelector(".primary").textContent=register?"注册并登录":"登录";
  $("toggle").textContent=register?"已有账号，返回登录":"创建普通用户账号";
  const pw=$("auth").elements.password;
  pw.autocomplete=register?"new-password":"current-password";
  pw.placeholder=register?"至少 6 个字符":"请输入密码";
  pw.minLength=register?6:1;
  $("error").textContent="";
}
function openDialog(upload=false){
  $("auth").hidden=upload;
  $("importer").hidden=!upload;
  $("error").textContent="";
  if(upload){
    const doc=current==="chat";
    $("caption").textContent=doc?"上传知识库文档":"导入人员数据";
    $("hint").textContent=doc?"TXT、MD 或 PDF，最大 10 MiB。同名文档将被替换。":"UTF-8 CSV，最大 5 MiB。表头为 id,name,age,city。已有 ID 冲突会取消整批。";
    $("file").accept=doc?".txt,.md,.pdf":".csv";
    $("importer").reset();
  }else{
    $("auth").reset();
    authMode(false);
  }
  $("modal").showModal();
}
$("account").onclick=()=>profile?signOut():openDialog();
$("upload").onclick=()=>openDialog(!!profile);
$("toggle").onclick=()=>authMode(!registering);
const close=$("modal").querySelector(".close");
close.onclick=()=>$("modal").close();
$("modal").oncancel=e=>{if(close.disabled)e.preventDefault();};
async function submitDialog(task){
  const buttons=$("modal").querySelectorAll("button");
  buttons.forEach(b=>b.disabled=true);
  $("error").textContent="处理中…";
  try{await task();$("error").textContent="";}
  catch(err){$("error").textContent=err.message;}
  finally{buttons.forEach(b=>b.disabled=false);}
}
function jsonPost(url,data){
  return api(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
}
$("auth").onsubmit=e=>{
  e.preventDefault();
  const form=new FormData(e.currentTarget);
  submitDialog(async()=>{
    if(registering){
      await jsonPost("/register",Object.fromEntries(form));
      authMode(false);
    }
    const login=await api("/login",{method:"POST",body:new URLSearchParams(form)});
    token=login.access_token;
    try{await connect();}catch(err){token=null;throw err;}
    $("auth").reset();
    $("modal").close();
  });
};
$("importer").onsubmit=e=>{
  e.preventDefault();
  const form=new FormData(e.currentTarget);
  submitDialog(async()=>{
    const doc=current==="chat";
    const result=await api(doc?"/knowledge/upload":"/upload",{method:"POST",body:form});
    $("modal").close();
    if(!doc){
      $("query").value="";
      await refresh();
      if(!$("notice").hidden)return;
    }
    notice(doc?result.doc+" 已入库，共 "+result.chunks+" 个片段":"成功导入 "+result.rows+" 条记录");
  });
};
const box=$("ask").querySelector("textarea"),send=$("ask").querySelector("button");
box.onkeydown=e=>{
  if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){
    e.preventDefault();
    if(!send.disabled)$("ask").requestSubmit();
  }
};
$("ask").onsubmit=async e=>{
  e.preventDefault();
  if(!profile){openDialog();return;}
  const question=box.value.trim(),owner=token;
  if(!question||send.disabled)return;
  const messages=$("messages");
  messages.querySelector(".empty")?.remove();
  const answer=node("div","正在检索文档…","bubble");
  messages.append(node("div",question,"bubble mine"),answer);
  messages.scrollTop=messages.scrollHeight;
  box.value="";
  send.disabled=true;
  try{
    const result=await jsonPost("/chat",{question,top_k:Number($("ask").querySelector("select").value)});
    if(token!==owner)return;
    answer.textContent=result.answer;
    for(const source of result.sources){
      const details=node("details");
      details.append(node("summary",source.doc+" · 第 "+(source.chunk+1)+" 段"),node("p",source.preview));
      answer.append(details);
    }
  }catch(err){
    answer.textContent=err.message;
    if(token===owner&&!box.value)box.value=question;
  }finally{
    if(token===owner)send.disabled=false;
    messages.scrollTop=messages.scrollHeight;
  }
};
if(token){
  $("account").disabled=true;
  $("upload").disabled=true;
  connect().catch(err=>{signOut();notice(err.message,true);}).finally(()=>{
    $("account").disabled=false;
    $("upload").disabled=false;
  });
}
else signOut();
