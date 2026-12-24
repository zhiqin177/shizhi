"use strict";
const BriefDesk=(()=>{
  let version=0, timer, current={}, page, devicesBox, lastDeviceState;
  const {node,control,fmt}=ReadingView;
  function stop(){
    version++;
    clearTimeout(timer);
    current={};
    lastDeviceState="";
    page=null; devicesBox=null;
  }
  async function read(change={}){
    const ticket=version;
    const params=ReadingView.query(current,change);
    const data=await api("briefs?"+new URLSearchParams(params));
    if(ticket!==version)return;
    current=params;
    if(change.older && data.history.length){
      current.cutoff=data.history[0].cutoff;
      return read(current);
    }
    ReadingView.render(page,data,next=>run(null,()=>read(next)));
  }
  async function updateDevices(){
    const ticket=version;
    const data=await api("phones");
    if(ticket!==version)return;
    const state=JSON.stringify(data);
    if(state!==lastDeviceState){
      renderDevices(data);
      lastDeviceState=state;
    }
    clearTimeout(timer);
    if(data.grant || data.devices.some(item=>item.state==="active")){
      timer=setTimeout(()=>run(null,updateDevices),data.grant?1800:12000);
    }
  }
  function action(label,task,cls="primary"){
    const button=control(label,()=>run(button,async()=>{
      const ticket=version;
      try { await task(); }
      finally{if(version===ticket)await updateDevices();}
    }),cls);
    return button;
  }
  function renderDevices(data){
    const grant=data.grant;
    const label={disabled:"未开启",preview:"本机模拟",relay:"临时中继",trusted:"本人中继"}[data.mode];
    devicesBox.replaceChildren(node("div","reading-between",node("h2","","手机阅读"),badge(label)));
    if(data.mode==="disabled"){
      devicesBox.append(node("p","device-note","手机入口当前关闭。个人资料只留在本机。可双击「体验简报」，用虚构数据模拟配对。"));
    }else if(!grant){
      const input=node("input","phone-name");
      input.type="text"; input.autocomplete="off"; input.maxLength=30; input.value="我的手机";
      input.setAttribute("aria-label","设备名称");
      devicesBox.append(node("p","device-note",data.mode==="preview"?
        "用另一个窗口模拟手机。此入口只在本机有效。":data.mode==="trusted"?
        "请核对中继地址 "+data.url+"，仅为自己的手机授权阅读个人摘要。":"请用自己的手机扫码，核对数字后才能只读访问。本次中继只提供虚构体验。"),
        input,action(data.mode==="preview"?"开始模拟配对":"生成配对二维码",async()=>{
          if(!input.value.trim())throw new Error("请填写设备名称。");
          if(!await ask("为「"+input.value.trim()+"」发起配对？","有效期 5 分钟。请只核对自己手机上显示的数字，勿转发配对页面。","发起配对"))return;
          await api("phones/code","POST",{label:input.value.trim(),confirm:true});
        },"primary full"));
    }else{
      const small=node("p","reading-meta",grant.label+" · "+fmt(grant.expires_at)+" 前有效");
      if(grant.requested){
        const input=node("input","pair-digits");
        input.type="password";input.autocomplete="off"; input.inputMode="numeric";
        input.maxLength=6; input.placeholder="输入手机上的 6 位数字";
        input.setAttribute("aria-label","手机核对数字");
        const approve=action("确认并允许只读",async()=>{
          const digits=input.value; input.value="";
          if(!/^[0-9]{6}$/.test(digits))throw new Error("请输入手机上的六位数字。");
          await api("phones/confirm","POST",{grant_id:grant.id,confirm:true,digits});
          notify("已配对。手机可以查看简报。");
        },"primary full");
        input.onkeydown=e=>{ if(e.key==="Enter")approve.click(); };
        devicesBox.append(node("p","device-note","已收到配对请求。请核对自己的手机，若非本人扫码，请立即取消。"),
          small,input,approve);
      }else if(data.mode==="preview"){
        const link=node("a","local-phone","打开模拟手机 ↗");
        link.href=grant.url; link.target="_blank";link.rel="noreferrer noopener";
        devicesBox.append(node("p","device-note","在本机打开只读页，把页面上的六位数字填回这里。"),small,link);
      }else{
        const image=node("img","device-qr");
        image.src="/api/v1/phones/qr/"+grant.id+".png";
        image.alt="用系统相机扫描，再在电脑核对手机显示的数字";
        devicesBox.append(node("p","device-note",data.mode==="relay"?"关闭手机 Wi-Fi，用系统相机扫码。若出现 Pinggy 提示，核对来源后可选择 Enter site。无需输入账号或密码。":"关闭手机 Wi-Fi，用系统相机扫码，在手机浏览器打开。"),image,small);
      }
      devicesBox.append(action("取消本次配对",async()=>{
        await api("phones/code","DELETE",{confirm:true,grant_id:grant.id});
      },"text danger"));
    }
    const records=node("div","device-records",node("h3","","我的设备"));
    if(!data.devices.length)records.append(node("p","device-note","还没有配对设备。"));
    for(const device of data.devices){
      const active=device.state==="active";
      const stamp=fmt(device.revoked_at||device.expires_at);
      const row=node("div","device-record",node("div","",node("strong","",device.label),
        node("p","reading-meta",stamp+({expired:" 已到期",active:" 到期",revoked:" 已撤销"}[device.state]))));
      if(active)row.append(action("撤销",async()=>{
        if(!await ask("撤销「"+device.label+"」？","撤销后，旧会话不能继续查看简报。下次需要重新配对。","确认撤销"))return;
        await api("phones/"+device.id,"DELETE",{confirm:true});
        notify("已撤销该设备的阅读权限。");
      },"text danger"));
      records.append(row);
    }
    devicesBox.append(records);
  }
  async function open(parent){
    stop();
    page=node("div","reading");
    devicesBox=node("aside","panel device-panel");
    const refresh=control("刷新摘要",()=>run(refresh,()=>Promise.all([read(current),updateDevices()])),"secondary");
    parent.replaceChildren(node("div","headline",node("div","",node("h1","","每日简报"),
      node("p","","上海时间 12:00、18:00 出刊。刷新只读已有结果。")), refresh),
      node("div","desk-grid",page,devicesBox));
    await Promise.all([read(),updateDevices()]);
  }
  return {open,stop};
})();
