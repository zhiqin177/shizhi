"use strict";
(()=>{
  const $=s=>document.querySelector(s);
  const fragment=location.hash;
  // Remove the pairing link from history before making an application request.
  if(fragment) history.replaceState(null,"",location.pathname);
  const offer=/^#pair=([a-f0-9]{32})\.(B[A-Za-z0-9_-]{86})$/.exec(fragment);
  const encoder=new TextEncoder(), decoder=new TextDecoder();
  const binary=s=>Uint8Array.from(atob(s.replaceAll("-","+").replaceAll("_","/")),ch=>ch.charCodeAt(0));
  const base=bytes=>btoa(String.fromCharCode(...new Uint8Array(bytes))).replaceAll("+","-").replaceAll("/","_").replaceAll("=","");
  let pair, query={}, lastRead=0, pending=false, busy=false, retry, ticket=0, db;

  function storage(){
    return new Promise((ok,fail)=>{
      const open=indexedDB.open("shizhi-reading",1);
      open.onupgradeneeded=()=>open.result.createObjectStore("device");
      open.onsuccess=()=>ok(open.result);
      open.onerror=()=>fail(new Error("storage"));
    });
  }
  function stored(operation,value){
    return new Promise((ok,fail)=>{
      const tx=db.transaction("device",operation==="get"?"readonly":"readwrite");
      const store=tx.objectStore("device");
      const action=operation==="put"?store.put(value,"active"):store[operation]("active");
      tx.oncomplete=()=>ok(action.result);
      tx.onabort=tx.onerror=()=>fail(new Error("storage"));
    });
  }
  async function post(path,payload){
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),10000);
    try{
      const result=await fetch("/api/v1/"+path,{
        method:"POST",headers:{"X-Shizhi-Action":"1","Content-Type":"application/json"},
        credentials:"same-origin",cache:"no-store",redirect:"error",referrerPolicy:"no-referrer",
        body:JSON.stringify(payload),signal:controller.signal,
      });
      if(!result.ok) throw new Error(result.status===401?"denied":result.status===429?"rate":"offline");
      return await result.json();
    }finally{clearTimeout(timer);}
  }
  async function unpack(session,response,iv){
    if(response.id!==session.id)throw new Error("mismatch");
    const aad=encoder.encode("reply:"+session.id+":"+iv);
    const plain=await crypto.subtle.decrypt({name:"AES-GCM",iv:binary(response.iv),additionalData:aad},
      session.inbound,binary(response.encrypted));
    return JSON.parse(decoder.decode(plain));
  }
  async function exchange(){
    const [,id,publicKey]=offer;
    const params={name:"ECDH",namedCurve:"P-256"};
    const kp=await crypto.subtle.generateKey(params,false,["deriveBits"]);
    const remote=await crypto.subtle.importKey("raw",binary(publicKey),params,false,[]);
    const shared=await crypto.subtle.deriveBits({name:"ECDH",public:remote},kp.privateKey,256);
    const hk=await crypto.subtle.importKey("raw",shared,"HKDF",false,["deriveBits"]);
    const keys=await crypto.subtle.deriveBits({
      name:"HKDF",hash:"SHA-256",salt:encoder.encode(id),info:encoder.encode("shizhi/reader/v1/session")
    },hk,512);
    const outbound=await crypto.subtle.importKey("raw",keys.slice(0,32),"AES-GCM",false,["encrypt"]);
    const inbound=await crypto.subtle.importKey("raw",keys.slice(32),"AES-GCM",false,["decrypt"]);
    const session={id,outbound,inbound};
    const mobile=await crypto.subtle.exportKey("raw",kp.publicKey);
    const challenge=await unpack(session,await post("pair",{id,public_key:base(mobile)}),"pair");
    if(!/^[0-9]{6}$/.test(challenge.digits))throw new Error("mismatch");
    await stored("put",session);
    pair=session;pending=true;
    promptUser("在电脑上核对","请在拾知的「每日简报」输入下方数字。请勿转发，确认后这里会自动打开。");
    $("#digits").textContent=challenge.digits;
    $("#digits").hidden=false;
  }
  async function request(operation,params={}){
    const session=pair;
    const iv=crypto.getRandomValues(new Uint8Array(12));
    const encrypted=await crypto.subtle.encrypt({name:"AES-GCM",iv,
      additionalData:encoder.encode("request:"+session.id)}, session.outbound,
      encoder.encode(JSON.stringify({operation,...params})));
    const result=await post("reading",{id:session.id,iv:base(iv),encrypted:base(encrypted)});
    return unpack(session,result,base(iv));
  }
  function promptUser(title,text){
    $("#reader").replaceChildren();
    $("#reader").hidden=$("#exit-reader").hidden=$("#reload").hidden=true;
    $("#digits").hidden=true; $("#digits").textContent="";
    $("#welcome").hidden=false;$("#try-again").hidden=true;
    $("#state").textContent=title;$("#hint").textContent=text;
    $("#freshness").textContent="";
    $("#connection").hidden=true;
  }
  async function clearDevice(message){
    clearTimeout(retry);ticket++;pair=null;pending=false;query={};lastRead=0;
    promptUser(message,"需要阅读时，请在电脑的「每日简报」重新发起配对。");
    if(db)await stored("delete").catch(()=>{});
  }
  function disconnected(error){
    const message=error?.message==="rate"?"请求较多，请稍后再试。":"连接中断，请检查电脑和网络。";
    $("#connection").textContent=message+(lastRead?" 仍显示 "+ReadingView.fmt(lastRead)+" 读到的内容。":"");
    $("#connection").hidden=false;
    $("#try-again").hidden=false;
  }
  async function attempt(task){
    if(busy)return;
    busy=true; $("#reload").disabled=true;
    clearTimeout(retry);
    try{
      await task();
    }catch(err){
      if(err.message==="denied")await clearDevice("配对已失效或被撤销");
      else if(err.message==="storage"){
        promptUser("无法保存设备权限","请使用允许本地存储的系统浏览器重新扫码，勿使用隐私浏览。");
      }else if(err.message==="mismatch"||err.name==="OperationError"){
        await clearDevice("无法核对本次连接");
      }else disconnected(err);
    }finally{
      busy=false;$("#reload").disabled=false;
      if(pair && !document.hidden){
        retry=setTimeout(()=>attempt(check),pending?2000:18000);
      }
    }
  }
  async function read(change={}){
    const run=ticket;
    const params=ReadingView.query(query,change);
    let data=await request("read",params);
    if(change.older&&data.history.length){
      params.cutoff=data.history[0].cutoff;
      data=await request("read",params);
    }
    if(run!==ticket)return;
    pending=false;query=params;lastRead=data.as_of;
    ReadingView.render($("#reader"),data,next=>attempt(()=>read(next)));
    $("#digits").textContent="";
    $("#digits").hidden=$("#welcome").hidden=$("#connection").hidden=true;
    $("#reader").hidden=$("#reload").hidden=$("#exit-reader").hidden=false;
    $("#freshness").textContent="上次读取 "+ReadingView.fmt(data.as_of);
    if("cutoff" in change||change.older)window.scrollTo(0,0);
  }
  async function check(){
    if(!pair)return;
    const result=await request("status");
    if(result.paired){
      if(pending || !lastRead || !$("#connection").hidden) await read(query);
    }else{
      pending=true;
      if($("#digits").hidden)promptUser("等待电脑确认","如果已丢失核对数字，请在电脑取消后重新扫码。");
    }
  }
  async function start(){
    if(!window.isSecureContext || !crypto.subtle){
      promptUser("需要安全连接","请在系统浏览器里打开电脑上最新的配对二维码。");return;
    }
    if(!db)db=await storage();
    if(offer && !pair)await exchange();
    else if(!pair)pair=await stored("get");
    if(!pair)promptUser("扫码连接拾知","请在电脑打开「每日简报」，用系统相机扫描配对二维码。");
    else await check();
  }
  $("#reload").onclick=()=>attempt(()=>read(query));
  $("#try-again").onclick=()=>attempt(start);
  $("#exit-reader").onclick=()=>attempt(async()=>{
    if(!confirm("退出后，需在电脑重新配对。确定退出？"))return;
    await request("logout");await clearDevice("已退出并撤销此设备");
  });
  window.addEventListener("offline",()=>disconnected());
  window.addEventListener("online",()=>{if(pair)attempt(check);});
  document.addEventListener("visibilitychange",()=>{
    if(document.hidden)clearTimeout(retry);
    else if(pair)attempt(check);
  });
  window.addEventListener("pagehide",()=>{
    clearTimeout(retry);ticket++;lastRead=0;
    promptUser("正在核对设备","请稍候…");
  });
  window.addEventListener("pageshow",e=>{if(e.persisted && pair)attempt(check);});
  attempt(start);
})();
