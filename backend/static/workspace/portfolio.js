/* The inventory is read only on demand. It has no access to follow, adoption, or personal data. */
"use strict";
window.projectShelf = ({api,$,dom,box,line,label,glyph,request,toast,redraw,canEdit})=>{
  const root=$("shelf"), dash=$("content");
  let model=null,tab="now",selected=null,query="",showHidden=false,currentMode=false,previousTab="now";
  const info=()=>model?.snapshot;
  const areas=()=>info()?.areas||[];
  const pinned=()=>model?.selected||[];
  const milestones=()=>model?.milestones||[];
  const held=()=>milestones().filter(m=>!m.resumed_at).slice().reverse();
  const done=m=>m.status==="finished"?"已完成":"暂时完成";
  const localDay=t=>new Date(t).toLocaleDateString("sv-SE",{timeZone:"Asia/Shanghai"});
  const activity=()=>areas().filter(a=>a.last&&!a.archived&&!a.hidden&&!a.independent&&localDay(a.last)===localDay(Date.now()));
  const stamp=t=>!t?"暂无活动时间":(localDay(t)===localDay(Date.now())?"今天 ":localDay(t)+" ")+
      new Date(t).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
  const isPinned=a=>pinned().some(x=>x.id===a.id);
  const mark=a=>held().find(m=>m.area===a.id||(m.group&&m.group===a.group));
  const known=id=>areas().find(a=>a.id===id)||pinned().find(a=>a.id===id);
  const current=()=>areas().find(a=>a.current);
  const name=a=>a.parent&&(a.main||a.folder)?a.parent:a.name;
  const sub=a=>a.independent?"独立文件夹":name(a)===a.name?a.parent:a.name;
  const full=a=>name(a)+(sub(a)&&sub(a)!==name(a)?" · "+sub(a):"");
  const askKey=()=>selected&&known(selected)&&!known(selected).current?selected:"";
  const panel=()=>tab==="now"||tab==="detail";
  const localContext=()=>currentMode&&!!info()&&(!panel()||!!askKey());
  const toggle=(btn,checked)=>{btn.setAttribute("aria-pressed",String(checked));return btn;};
  function btn(text,act,id="",cls="pAct",icon=""){
    const el=dom("button",cls,icon?glyph(icon):null,text);
    el.type="button";el.dataset.pick=act;el.dataset.key=id;
    return el;
  }
  function summary(a){
    if(mark(a))return done(mark(a));
    if(a.archived)return "已归档";
    if(a.hidden)return "侧栏已隐藏";
    if(model.unavailable.includes(a.id))return "待重新匹配";
    return isPinned(a)?"在做":"未标记";
  }
  function chip(a){
    const text=summary(a);
    return label(text,"pBadge"+(text==="在做"?" pDoing":mark(a)?" pDone":""));
  }
  function itemMenu(a){
    const inactive=a.hidden||a.archived||model.unavailable.includes(a.id)||!!model.issue;
    const buttons=box("pMenu");
    if(mark(a)){
      if(!inactive)buttons.append(btn("重新开始","resume",a.id));
    }else{
      if(isPinned(a))buttons.append(btn("移出在做","remove",a.id,"pAct mutedAct"));
      else if(!inactive)buttons.append(btn("标为在做","include",a.id));
      if(!inactive)buttons.append(btn("记录完成","finish",a.id,"pAct mutedAct"));
    }
    return buttons;
  }
  function areaRow(a,compact=false){
    const open=btn("","view",a.id,"pSelect");
    const heading=box("pNames",dom("b","",compact?a.name:name(a)),chip(a));
    open.append(heading,line((compact?"":(sub(a)||"工作区")+"　")+stamp(a.last),"micro"));
    return box("pRow",open,itemMenu(a));
  }
  function releaseLine(m){
    return [m.release,m.released?"已上线":"",m.note].filter(Boolean).join(" · ");
  }
  function milestoneRow(m){
    const a=known(m.area);
    const top=box("pNames",dom("b","",m.name),label(done(m),"pBadge pDone"));
    const body=box("mileText",top,releaseLine(m)?line(releaseLine(m),"releaseCopy"):null,
        line((m.group?"项目":"工作区")+" · 本人确认于 "+stamp(m.confirmed_at),"micro"));
    const controls=box("pMenu");
    if(a)controls.append(btn("查看","view",a.id),itemMenu(a));
    return box("pRow",body,controls);
  }
  function selectList(){
    const tickets=box("pWork");
    const curr=current();
    for(const a of pinned()){
      const el=btn("","view",a.id,"pTicket");
      const active=selected?selected===a.id:a.current;
      toggle(el,active);
      el.append(label("","pDot"),label(name(a),"pName"));
      if(pinned().filter(v=>name(v)===name(a)).length>1)el.append(label(sub(a)||"","micro"));
      el.title=full(a)+" · "+stamp(a.last);
      tickets.append(el);
    }
    if(!pinned().length)tickets.append(line("还没有标为在做的项目。从全部项目里选取即可。","micro"));
    if(curr&&!isPinned(curr)&&!selected){
      tickets.append(btn("当前工作区 · "+name(curr),"view",curr.id,"pCurrent"));
    }
    const count=model.suggested.length;
    tickets.append(btn(count?"今天另有 "+count+" 项活动":"今日活动","today","","pMore","right"));
    return tickets;
  }
  function groupRows(target){
    const all=info().groups;
    const text=query.trim().toLowerCase();
    const match=s=>(s||"").toLowerCase().includes(text);
    const grouped=new Map(),orphan=[];
    for(const s of areas()){
      if(s.independent){orphan.push(s);continue;}
      if(!grouped.has(s.group))grouped.set(s.group,[]);
      grouped.get(s.group).push(s);
    }
    const sorted=all.slice().sort((a,b)=>(grouped.get(b.id)?.[0]?.last||0)-(grouped.get(a.id)?.[0]?.last||0));
    const list=box("pList");
    let matches=0;
    sorted.forEach(g=>{
      if(g.hidden&&!showHidden)return;
      const rows=(grouped.get(g.id)||[]).filter(a=>showHidden||!a.hidden);
      const items=match(g.name)?rows:rows.filter(a=>match(a.name));
      if(!items.length&&!match(g.name))return;
      matches++;
      const here=items.filter(isPinned).length;
      const meta=box("pGroupMeta",label(items.length+" 个工作区","micro"));
      if(g.hidden)meta.prepend(label("已隐藏","pBadge"));
      if(here)meta.prepend(label(here+" 项在做","pBadge pDoing"));
      else if(held().some(m=>m.group===g.id))meta.prepend(label(done(held().find(m=>m.group===g.id)),"pBadge pDone"));
      const summary=dom("summary","",glyph("folder"),dom("b","",g.name),meta,glyph("down"));
      const group=dom("details","pGroup",summary);
      group.open=!!text||!!here;
      if(!items.length)group.append(line("当前没有可显示的工作区。","micro"));
      items.forEach(s=>group.append(areaRow(s,true)));
      list.append(group);
    });
    const loose=orphan.filter(x=>match(x.name));
    if(loose.length){
      const details=dom("details","pGroup pOrphan",dom("summary","",glyph("folder"),
          dom("b","","独立工作区"),label(loose.length+" 个","micro pFiller"),glyph("down")));
      details.open=!!text;
      details.append(line("只有独立文件夹标识，没有关联的登记项目。这里的条目不计入项目总数。","micro"));
      loose.forEach(a=>details.append(areaRow(a,true)));
      list.append(details);
    }
    if(!matches&&!loose.length)list.append(line("没有匹配的项目或工作区。","muted"));
    target.replaceChildren(list);
  }
  function allList(){
    const search=dom("input","pSearch");
    search.type="search";search.setAttribute("aria-label","搜索项目和工作区");search.placeholder="搜索项目和工作区";search.value=query;search.maxLength=120;
    const results=box("pResults");
    search.addEventListener("input",()=>{query=search.value;groupRows(results);});
    const header=box("pSearchRow",search);
    const n=info().groups.filter(g=>g.hidden).length;
    if(n){
      const checkbox=dom("input","");
      checkbox.type="checkbox";checkbox.checked=showHidden;
      checkbox.addEventListener("change",()=>{showHidden=checkbox.checked;groupRows(results);});
      header.append(dom("label","pCheck",checkbox,"显示侧栏隐藏项（"+n+"）"));
    }
    groupRows(results);
    return box("pCatalog",header,line("模拟登记 "+info().groups.length+" 个项目，关联 "+areas().filter(a=>!a.independent).length+
      " 个工作区。点项目名展开，按实际工作区标记在做。","muted"),results);
  }
  function detail(a){
    const m=mark(a);
    const buttons=itemMenu(a);
    const hero=dom("section","cover metadata",box("topline",label(a.independent?"独立工作区":"模拟工作区"),chip(a)),
      dom("h1","",name(a)),line(sub(a)||"本机工作区","summary"),buttons);
    const left=dom("section","timeline",dom("h2","","进度记录"));
    const right=dom("section","basis",dom("h2","","识别依据"));
    if(m){
      left.append(dom("h3","pMileTitle",releaseLine(m)||done(m)),
        line("本人确认 · "+stamp(m.confirmed_at)+" · "+(m.group?"整个项目":"这个工作区"),"micro"));
    }else{
      left.append(line(isPinned(a)?"你已确认正在做这个项目。":"该工作区尚未标为在做。","muted"),
        line("暂未接入进度文档，无法核实阶段、下一步和期限。","muted"));
    }
    const before=milestones().filter(x=>x.resumed_at&&(x.area===a.id||(x.group&&x.group===a.group)));
    if(before.length){
      const older=dom("details","explainer",dom("summary","","过去的版本记录"));
      before.slice().reverse().forEach(x=>older.append(line(stamp(x.confirmed_at)+"　"+(releaseLine(x)||done(x)))));
      left.append(older);
    }
    const status={working:"执行中",waiting:"等待处理",idle:"本轮执行结束",unknown:"没有可核对的执行状态"};
    right.append(line("最近活动 · "+stamp(a.last),"muted"),line("读取时 · "+status[a.condition],"muted"),
      line("只使用本机清单和你的确认。执行结束不能证明项目交付。","micro"));
    return box("pDetails",hero,box("panels",box("left",left),box("right",right)));
  }

  function header(){
    const tabs=box("pTabs");
    [["now","在做",pinned().length],["finished","已完成",held().length],["all","全部项目",info().groups.length]].forEach(([id,text,total])=>{
      const b=btn(text,"tab",id,"pTab");
      b.append(label(String(total),"pNum"));
      tabs.append(toggle(b,(tab==="detail"?previousTab:tab)===id));
    });
    const time=stamp(info().observed);
    const refresh=localContext()?label(time.slice(-5)+" 读取","micro pReadAt"):btn("更新清单","update","","pSync");
    const top=box("pHeader",tabs,refresh);
    return top;
  }
  function draw(mode){
    currentMode=mode==="current";
    dash.hidden=false;
    root.hidden=!currentMode;
    root.replaceChildren();
    if(!currentMode)return;
    if(model?.issue){
      const reasons={offline:"暂时联系不到 Orca",incomplete:"项目清单没有读全",mismatch:"项目记录暂时无法匹配",busy:"正在读取"};
      root.append(line((reasons[model.issue]||"本次未读取成功")+"。"+(info()?"保留上次清单，请稍后更新。":"请稍后重试。"),"warning"));
    }
    if(!info()){
      if(model)root.append(box("pBegin",line("只在查看当前项目。可从虚构清单中选择其他项目。","micro"),btn("查看模拟项目","update")));
      return;
    }
    root.append(header());
    dash.hidden=!panel()||!!askKey();
    if(tab==="now")root.append(selectList());
    if(tab==="all")root.append(allList());
    if(tab==="today"){
      const recent=activity();
      const area=box("pCatalog",box("sectionTitle",dom("h2","","今天有活动的工作区"),btn("返回在做","tab","now")));
      area.append(line("共 "+recent.length+" 个。这里只记录活动，已完成的项目不会自动恢复。","muted"));
      recent.forEach(a=>area.append(areaRow(a)));
      root.append(area);
    }
    if(tab==="finished"){
      const section=box("pCatalog",line("只列出你确认过的完成记录。之后有新活动，也会保留原状态。","muted"));
      if(!held().length)section.append(line("暂时没有完成记录。","muted"));
      held().forEach(m=>section.append(milestoneRow(m)));
      root.append(section);
    }
    if(tab==="detail"){
      root.append(box("pBack",btn("返回清单","tab",previousTab,"pAct","back")));
    }
    if(panel()){
      const a=known(selected)||current();
      if(a&&!a.current)root.append(detail(a));
      if(a&&a.current){
        const manage=box("pManage",line((isPinned(a)?"已标为在做":"尚未标为在做")+" · "+a.name,"micro"),itemMenu(a));
        if(mark(a))manage.firstChild.textContent=done(mark(a))+"　"+releaseLine(mark(a));
        root.append(manage);
      }
    }
    if(!panel()){
      const more=dom("details","explainer pCaution",dom("summary","","清单范围与设置"));
      more.append(line("只读模拟项目的名称、标识、归档与执行状态、活动时间。没有后台扫描，不读其他项目文件和聊天正文。标记在做不等于授权跟进。"),
        line("同一登记项目可以有多个工作区。项目总数含隐藏项，不含独立工作区。"),btn("清除本机清单","clear","","pAct mutedAct"));
      root.append(box("pTail",line("快照 · "+stamp(info().observed),"micro"),more));
    }
    if(!info().activity_complete||info().other_hosts)
      root.append(line((!info().activity_complete?"执行状态不完整。":"")+(info().other_hosts?"仅列出这台 Mac 的记录。":""),"micro"));
  }
  const clearContext=()=>{selected=null;tab="now";query="";showHidden=false;};
  function set(next){
    model=next;
    if(!info()||(selected&&!known(selected)))clearContext();
  }
  function reset(){set(null);currentMode=false;root.replaceChildren();root.hidden=true;dash.hidden=false;}
  async function load(){set(await api("portfolio"));}
  function title(){
    return localContext()?(askKey()?name(known(askKey())):tab==="finished"?"完成记录":"项目清单"):"";
  }
  function context(){
    if(!localContext())return "";
    return "portfolio-"+(askKey()||tab);
  }
  function route(question){
    if(!currentMode||!info())return false;
    if(localContext())return true;
    if(/项目总数|一共|总体|全部项目|多少个项目|多少.*工作区|哪些.*(?:完成|在做|上线)|在做哪些|在做什么|正在做|在做的项目|在做项目|几个项目|今日活动|今天.*(?:活动|更新|做过)|完成.*哪些/.test(question))return true;
    return milestones().some(m=>question.includes(m.name))||
      areas().some(a=>!a.current&&!a.hidden&&a.name.length>=2&&question.includes(a.name));
  }
  async function ask(question){
    return await api("portfolio/ask",{revision:model.revision,area:askKey()||null,question});
  }
  function commit(path,body,result){
    const revision=model.revision;
    return async()=>{
      const data=typeof body==="function"?body():body;
      const out=await api("portfolio/"+path,{...data,revision,confirm:true});
      set(out);
      if(out.issue){redraw(true);return;}
      if(path==="finish"){tab="finished";selected=null;}
      if(path==="resume"){tab="now";selected=data.area;}
      if(path==="select"&&data.action==="remove"&&tab==="now")selected=null;
      if(path==="clear")clearContext();
      redraw(!["finish","resume","clear"].includes(path),path==="clear");
      toast(result);
    };
  }
  function finish(a){
    const status=dom("select","pInput");
    for(const [k,t] of [["finished","已完成"],["settled","暂时完成"]]){
      const op=dom("option","",t);op.value=k;status.append(op);
    }
    const version=dom("input","pInput");version.placeholder="例如 V1.1（可选）";version.maxLength=32;
    const released=dom("input","");released.type="checkbox";
    const note=dom("textarea","pInput");note.placeholder="这次改了什么（可选）";note.maxLength=220;note.rows=2;
    const group=dom("input","");group.type="checkbox";
    const canGroup=a.group&&areas().filter(x=>x.group===a.group).length>1;
    const contents=box("pForm",
      dom("label","pLabel","状态",status),dom("label","pLabel","版本",version),
      dom("label","pCheck",released,"这个版本已上线"),dom("label","pLabel","更新说明",note),
      canGroup?dom("label","pCheck",group,"应用到「"+a.parent+"」的全部工作区"):null);
    request("记录「"+a.name+"」的完成状态","保存后从在做列表移出。未填写的版本和内容保留为空，仅在这台 Mac 生效。",
      commit("finish",()=>({area:a.id,status:status.value,release:version.value.trim(),note:note.value.trim(),
        released:released.checked,project_wide:!!group.checked}),"完成记录已保存在本机"),[contents]);
    const confirm=$("prompt").querySelector("[data-action=confirm]");
    function validate(){
      const invalid=version.value.trim()&&!/^[vV]?\d+(?:\.\d+){0,4}(?:[-+][A-Za-z0-9.]{1,14})?$/.test(version.value.trim());
      version.setCustomValidity(invalid?"请填写版本号，如 V1.1":"");
      confirm.disabled=!!invalid;
      if(invalid)version.reportValidity();
    }
    version.addEventListener("input",validate);
  }
  function run(action,id){
    if(!canEdit())return;
    if(action==="tab"||action==="today"){
      tab=action==="today"?"today":id;selected=null;
      if(tab!=="all"){query="";showHidden=false;}
      redraw(false);return;
    }
    if(action==="update"){
      request("更新模拟项目清单？","仅模拟核对项目和工作区的名称、标识、归档及执行状态、最近活动时间。不读取其他项目内容，不自动跟进，不发给模型。",commit("update",{},"清单已更新，保留你确认的状态"));return;
    }
    if(action==="clear"){
      request("清除本机项目清单？","将移除这个验收库中的清单、在做选择和完成记录。无法恢复。不会改变 Orca、项目进度或正式个人库。",commit("clear",{},"本机清单已清除"));return;
    }
    const a=known(id);if(!a)return;
    if(action==="view"){
      if(tab!=="now"||!isPinned(a)){
        if(tab!=="detail")previousTab=tab;
        tab="detail";
      }
      selected=a.id;redraw(false);return;
    }
    if(action==="finish"){finish(a);return;}
    if(action==="resume"){
      const m=mark(a);
      request("重新开始「"+name(a)+"」？","之前的完成记录会保留。只把当前工作区加入在做，不会开启跟进或读取文件。",
        commit("resume",{area:a.id,confirmed_at:m.confirmed_at},"已加入在做，原版记录已保留"));return;
    }
    const add=action==="include";
    request((add?"标为在做":"移出在做")+" · "+full(a)+"？","只改变你在本机看到的在做列表。不修改 Orca，不读取项目资料，也不改变跟进授权。",
      commit("select",{action:add?"include":"remove",areas:[a.id]},add?"已标为在做":"已从在做移出"));
  }
  root.addEventListener("click",e=>{
    const b=e.target.closest("button[data-pick]");
    if(!b)return;
    e.preventDefault();run(b.dataset.pick,b.dataset.key);
  });
  return {draw,load,reset,context,title,route,ask,localContext,update:()=>run("update","")};
};
