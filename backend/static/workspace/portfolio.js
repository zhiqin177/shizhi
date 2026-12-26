/* The inventory is read only on demand. It has no access to follow, adoption, or personal data. */
"use strict";
window.projectShelf = ({api,$,dom,box,line,label,glyph,request,toast,redraw,showChat,canEdit,hasProgress,progressHints,moveFocus})=>{
  const root=$("shelf"), dash=$("content");
  let model=null,tab="now",selected=null,query="",showHidden=false,currentMode=false,previousTab="now";
  const info=()=>model?.snapshot;
  const areas=()=>info()?.areas||[];
  const pinned=()=>model?.selected||[];
  const milestones=()=>model?.milestones||[];
  // Local to this shelf and one response. Even a reload with the same revision
  // replaces the index; searches and cancelled dialogs leave it untouched.
  let index, picked;
  function buildIndex(){
    const byId=new Map(),members=new Map(),independent=[];
    const pins=new Map(),names=new Map(),unavailable=new Set(model?.unavailable);
    const peers=new Map(),twins=new Map();
    const held=[],byArea=new Map(),byGroup=new Map(),order=new Map();
    function add(map,key,value){
      if(!map.has(key))map.set(key,[]);
      map.get(key).push(value);
    }
    for(const a of areas()){
      byId.set(a.id,a);
      add(members,a.group,a);
      if(a.independent)independent.push(a);
      if(a.hidden||a.archived)continue;
      const title=name(a);
      names.set(title,(names.get(title)||0)+1);
      add(peers,JSON.stringify([a.parent,a.name,!!a.independent]),a);
    }
    // Only indistinguishable rows need a temporary visual reference. It is
    // looked up by the existing key, never used to resolve or submit a target.
    let reference=0;
    const cue=a=>[!!a.current,!!a.main,a.condition||"unknown",Math.floor(a.last/60000)].join("/");
    for(const group of peers.values()){
      if(group.length<2)continue;
      const counts=new Map();
      for(const a of group)counts.set(cue(a),(counts.get(cue(a))||0)+1);
      for(const a of group)twins.set(a.id,counts.get(cue(a))>1?++reference:0);
    }
    for(const a of pinned())pins.set(a.id,a);
    const history=milestones(),current=areas().find(a=>a.current),past=[];
    for(let i=history.length-1;i>=0;i--){
      const m=history[i];
      if(m.resumed_at!=null){
        if(current&&covers(m,current))past.push(m);
        continue;
      }
      order.set(m,held.length);
      held.push(m);
      if(m.group!=null)add(byGroup,m.group,m);
      else add(byArea,m.area,m);
    }
    return {byId,members,independent,pins,names,twins,unavailable,held,byArea,byGroup,order,current,past};
  }
  const done=m=>m.status==="finished"?"已完成":"暂时完成";
  const localDay=new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Shanghai"}).format;
  const localTime=new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).format;
  const today=()=>localDay(Date.now());
  let shownDay;
  const currentDay=()=>index.observedDay===shownDay;
  function stamp(t){
    if(!t)return "暂无活动时间";
    const day=localDay(t);
    return (day===shownDay&&currentDay()?"今天":day)+" "+localTime(t);
  }
  function timeLabel(t){
    const node=dom("time","",stamp(t));
    if(t)node.dataset.stamp=t;
    return node;
  }
  const isPinned=a=>index.pins.has(a.id);
  const covers=(m,a)=>m.group!=null?m.group===a.group:m.area===a.id;
  function records(a){
    const own=index.byArea.get(a.id),group=index.byGroup.get(a.group);
    if(!own||!group)return own||group||[];
    // A move can leave both scopes active. Preserve the original reverse
    // history order, including ties, without privileging either scope.
    return own.concat(group).sort((x,y)=>index.order.get(x)-index.order.get(y));
  }
  const known=id=>index.byId.get(id)||index.pins.get(id);
  const current=()=>index.current;
  const name=a=>a.parent&&(a.main||a.folder)?a.parent:a.name;
  const sub=a=>a.independent?"独立文件夹":name(a)===a.name?a.parent:a.name;
  const full=a=>name(a)+(sub(a)&&sub(a)!==name(a)?" · "+sub(a):"");
  const unmatched=()=>currentMode&&!!selected&&!index.byId.has(selected);
  const otherKey=()=>selected&&known(selected)&&current()?.id!==selected?selected:"";
  const panel=()=>tab==="now"||tab==="detail";
  const localContext=()=>currentMode&&!!info()&&(!panel()||!!otherKey());
  // A missing progress card should leave the current area's inventory available
  // for questions without taking over the progress retry button.
  function askKey(){
    const other=otherKey();
    if(other||!panel()||hasProgress())return other;
    const here=current();
    return here&&!here.hidden&&!here.archived?here.id:"";
  }
  const inventoryChat=()=>currentMode&&!!info()&&(!panel()||!!askKey());
  const toggle=(btn,checked)=>{btn.setAttribute("aria-pressed",String(checked));return btn;};
  function btn(text,act,id="",cls="pAct",icon=""){
    const el=dom("button",cls,icon?glyph(icon):null,text);
    el.type="button";el.dataset.pick=act;el.dataset.key=id;
    if(picked?.dataset.pick===act&&picked.dataset.key===id&&$("prompt").open)markSource(el);
    return el;
  }
  function markSource(el){
    picked?.classList.remove("pPicked");
    picked=el;
    picked?.classList.add("pPicked");
  }
  $("prompt").addEventListener("close",()=>{if(!$("prompt").open)markSource(null);});
  function execution(a){
    const state=a.condition||"unknown";
    const status={working:"执行中",waiting:"等待处理",idle:"本轮执行结束",unknown:"没有可核对的执行状态"};
    const hints={working:"有执行中记录",waiting:"有等待记录",idle:"有结束记录",unknown:"未读到状态"};
    return info().activity_complete?"读取时 · "+status[state]:"执行记录不完整 · "+hints[state];
  }
  function clue(a){
    const ref=index.twins.get(a.id);
    return dom("span","pClue",ref?dom("strong","pMatch","临时对照 "+ref):"同名",
      a.current?" · 当前工作区":"",a.main?" · 主工作区":""," · ",timeLabel(a.last)," · "+execution(a));
  }
  function summary(a,mark){
    if(mark)return done(mark);
    if(a.archived)return "已归档";
    if(a.hidden)return "侧栏已隐藏";
    if(index.unavailable.has(a.id))return "待重新匹配";
    return isPinned(a)?"在做":"未标记";
  }
  function chip(a){
    const mark=records(a)[0],text=summary(a,mark);
    return label(text,"pBadge"+(text==="在做"?" pDoing":mark?" pDone":""));
  }
  function itemMenu(a){
    const inactive=a.hidden||a.archived||index.unavailable.has(a.id)||!!model.issue;
    const buttons=box("pMenu");
    const matches=records(a);
    if(matches.length){
      if(!inactive&&matches.length===1)buttons.append(btn("重新开始","resume",a.id));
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
    open.append(heading,line([compact?"":(sub(a)||"工作区")+"　",index.twins.has(a.id)?clue(a):timeLabel(a.last)],"micro"));
    return box("pRow",open,itemMenu(a));
  }
  function releaseLine(m){
    return [m.release,m.released?"已上线":"",m.note].filter(Boolean).join(" · ");
  }
  function milestoneRow(m){
    const top=box("pNames",dom("b","",m.name),label(done(m),"pBadge pDone"));
    const body=box("mileText",top,releaseLine(m)?line(releaseLine(m),"releaseCopy"):null,
        line([(m.group?"项目":"工作区")+" · 本人确认于 ",timeLabel(m.confirmed_at)],"micro"));
    const controls=box("pMenu");
    // The workspace used to record a project decision can move or disappear.
    // A saved selection or an identical display name cannot replace membership.
    const candidates=m.group!=null?index.members.get(m.group)||[]:[index.byId.get(m.area)];
    const valid=candidates.filter(a=>a&&!a.archived&&!a.hidden);
    const original=valid.find(a=>a.id===m.area&&records(a).length===1);
    const targets=original?[original]:valid.filter(a=>records(a).length===1);
    if(!targets.length){
      controls.append(label(valid.length?"完成范围重叠，保留原记录":"暂无可用工作区","micro"));
    }else{
      const list=targets.length>1?dom("details","explainer",dom("summary","","选择工作区")):controls;
      if(list!==controls)controls.append(list);
      for(const a of targets){
        const actions=box("pMenu");
        if(!original)actions.append(label(a.name,"micro"));
        else{
          const project=a.parent&&(!m.group||a.parent!==m.name)?"当前项目 · "+a.parent:"";
          const area=m.group||m.name!==a.name?"工作区 · "+a.name:"";
          if(project||area)body.append(line([project,area].filter(Boolean).join("　"),"micro"));
        }
        if(index.twins.has(a.id))(original?body:actions).append(clue(a));
        actions.append(btn("查看","view",a.id));
        if(!model.issue)actions.append(btn("重新开始","resume",a.id));
        list.append(actions);
      }
    }
    return box("pRow",body,controls);
  }
  const readStamp=()=>index.observedDay+" "+localTime(info().observed);
  const partialActivity=()=>!!model.issue||!info().activity_complete;
  function activityButton(){
    // Suggested IDs already exclude selections, dismissals and completions.
    const count=model.suggested.length;
    let title=count?"今天另有 "+count+" 项活动":"今日活动";
    if(!currentDay())title="今日活动 · 清单待更新";
    else if(partialActivity())title+=" · 记录不全";
    return btn(title,"today","","pMore","right");
  }
  function activityList(){
    const area=box("pCatalog",box("sectionTitle",dom("h2","","今天有活动的工作区"),btn("返回在做","tab","now")));
    if(!currentDay()){
      area.append(line("清单读取于 "+stamp(info().observed)+"，无法确认今天的活动。可点「更新清单」核对。","muted"));
      return area;
    }
    const recent=areas().filter(a=>a.last&&!a.archived&&!a.hidden&&!a.independent&&localDay(a.last)===shownDay);
    const known=recent.length?"已知 "+recent.length+" 个，可能有遗漏。":"记录不完整，无法确认今天是否有活动。";
    const count=partialActivity()?known:"共 "+recent.length+" 个。";
    area.append(line(count+"这里只记录活动，已完成的项目不会自动恢复。","muted"));
    recent.forEach(a=>area.append(areaRow(a)));
    return area;
  }
  function selectList(){
    const tickets=box("pWork");
    const curr=current();
    for(const a of pinned()){
      const el=btn("","view",a.id,"pTicket");
      const active=selected?selected===a.id:curr?.id===a.id;
      toggle(el,active);
      el.append(label("","pDot"),label(name(a),"pName"));
      if((index.names.get(name(a))>1||index.unavailable.has(a.id))&&sub(a))el.append(label(sub(a),"micro"));
      if(index.unavailable.has(a.id))el.append(label(summary(a),"pBadge"));
      if(index.twins.has(a.id))el.append(clue(a));
      el.title=full(a)+" · "+stamp(a.last);
      tickets.append(el);
    }
    if(!pinned().length)tickets.append(line("还没有标为在做的项目。从全部项目里选取即可。","micro"));
    if(curr&&!isPinned(curr)&&!selected){
      tickets.append(btn("当前工作区 · "+name(curr),"view",curr.id,"pCurrent"));
    }
    tickets.append(activityButton());
    return tickets;
  }
  function groupRows(target){
    const all=info().groups;
    const text=query.trim().toLowerCase();
    const match=s=>(s||"").toLowerCase().includes(text);
    const grouped=index.members;
    const sorted=all.slice().sort((a,b)=>(grouped.get(b.id)?.[0]?.last||0)-(grouped.get(a.id)?.[0]?.last||0));
    const list=box("pList");
    let matches=0;
    sorted.forEach(g=>{
      if(g.hidden&&!showHidden)return;
      const rows=(grouped.get(g.id)||[]).filter(a=>!a.independent&&(showHidden||!a.hidden));
      const items=match(g.name)?rows:rows.filter(a=>match(a.name));
      if(!items.length&&!match(g.name))return;
      matches++;
      const here=items.filter(isPinned).length;
      const meta=box("pGroupMeta",label(items.length+" 个工作区","micro"));
      if(g.hidden)meta.prepend(label("已隐藏","pBadge"));
      const mark=index.byGroup.get(g.id)?.[0];
      if(here)meta.prepend(label(here+" 项在做","pBadge pDoing"));
      else if(mark)meta.prepend(label(done(mark),"pBadge pDone"));
      const summary=dom("summary","",glyph("folder"),dom("b","",g.name),meta,glyph("down"));
      const group=dom("details","pGroup",summary);
      group.open=!!text||!!here;
      if(!items.length)group.append(line("当前没有可显示的工作区。","micro"));
      items.forEach(s=>group.append(areaRow(s,true)));
      list.append(group);
    });
    const loose=index.independent.filter(x=>match(x.name));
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
  function appendHistory(target,a){
    const before=a.current?index.past:milestones().filter(x=>x.resumed_at!=null&&covers(x,a)).reverse();
    if(!before.length)return;
    const older=dom("details","explainer",dom("summary","","过去的版本记录"));
    before.forEach(x=>older.append(line([timeLabel(x.confirmed_at),"　"+(releaseLine(x)||done(x))])));
    target.append(older);
  }
  function detail(a){
    const matches=records(a);
    const buttons=itemMenu(a);
    const hero=dom("section","cover metadata",box("topline",label(a.independent?"独立工作区":"模拟工作区"),chip(a)),
      dom("h1","",name(a)),line(sub(a)||"本机工作区","summary"),buttons);
    const left=dom("section","timeline",dom("h2","","进度记录"));
    const right=dom("section","basis",dom("h2","","识别依据"));
    if(matches.length){
      for(const m of matches)left.append(dom("h3","pMileTitle",releaseLine(m)||done(m)),
        line(["本人确认 · ",timeLabel(m.confirmed_at)," · "+(m.group?"整个项目":"这个工作区")],"micro"));
      if(matches.length>1)left.append(line("工作区和项目各有完成记录，请先从同一项目的其他工作区核对项目记录。","micro"));
    }else{
      left.append(line(isPinned(a)?"你已确认正在做这个项目。":"该工作区尚未标为在做。","muted"),
        line("暂未接入进度文档，无法核实阶段、下一步和期限。","muted"));
    }
    appendHistory(left,a);
    if(index.twins.has(a.id))buttons.before(clue(a));
    right.append(line(["最近活动 · ",timeLabel(a.last)],"muted"),
      line(execution(a),"muted"),
      line("只使用模拟清单和你的确认。执行结束不能证明项目交付。","micro"));
    return box("pDetails",hero,box("panels",box("left",left),box("right",right)));
  }

  const readAt=()=>currentDay()?localTime(info().observed)+" 读取":localDay(info().observed);
  function header(){
    const tabs=box("pTabs");
    [["now","在做",pinned().length],["finished","已完成",index.held.length],["all","全部项目",info().groups.length]].forEach(([id,text,total])=>{
      const b=btn(text,"tab",id,"pTab");
      b.append(label(String(total),"pNum"));
      tabs.append(toggle(b,(tab==="detail"?previousTab:tab)===id));
    });
    const refresh=localContext()?label(readAt(),"micro pReadAt"):btn("更新清单","update","","pSync");
    const top=box("pHeader",tabs,refresh);
    return top;
  }
  function draw(mode){
    currentMode=mode==="current";
    shownDay=today();
    dash.hidden=false;
    root.hidden=!currentMode;
    root.replaceChildren();
    if(!currentMode)return;
    if(model?.issue){
      const reasons={offline:"模拟清单暂不可用",incomplete:"项目清单没有读全",mismatch:"项目记录暂时无法匹配",busy:"正在读取",unavailable:"暂时无法核对模拟清单"};
      root.append(line((reasons[model.issue]||"本次未读取成功")+"。"+(info()?"保留上次清单（"+readStamp()+"）。":"请稍后重试。"),"warning"));
    }
    if(!info()){
      if(model&&model.issue!=="unavailable")root.append(box("pBegin",line("只在查看当前项目。可从虚构清单中选择其他项目。","micro"),btn("查看模拟项目","update")));
      return;
    }
    root.append(header());
    if(!model.issue&&!info().activity_complete)
      root.append(line(readStamp()+" 读取 · 执行记录不完整，活动和独立工作区可能有遗漏。","micro"));
    else if(!model.issue&&!localContext()){
      const date=line("清单读取于 "+readStamp(),"micro pSnapshotDate");
      date.hidden=currentDay();
      root.append(date);
    }
    dash.hidden=!panel()||!!otherKey();
    if(tab==="now")root.append(selectList());
    if(tab==="all")root.append(allList());
    if(tab==="today")root.append(activityList());
    if(tab==="finished"){
      const section=box("pCatalog",line("只列出你确认过的完成记录。之后有新活动，也会保留原状态。","muted"));
      if(!index.held.length)section.append(line("暂时没有完成记录。","muted"));
      index.held.forEach(m=>section.append(milestoneRow(m)));
      root.append(section);
    }
    if(tab==="detail"){
      root.append(box("pBack",btn("返回清单","tab",previousTab,"pAct","back")));
    }
    if(panel()){
      const a=known(selected)||current();
      if(unmatched()){
        root.append(box("pManage",line(full(a)+" · 待重新匹配","micro"),btn("移出在做","remove",a.id,"pAct mutedAct")));
      }else if(a&&!a.current)root.append(detail(a));
      else if(a&&a.current){
        const manage=box("pManage",line((isPinned(a)?"已标为在做":"尚未标为在做")+" · "+a.name,"micro"),itemMenu(a));
        const matches=records(a);
        if(matches.length)manage.firstChild.textContent=matches.map(m=>
          (matches.length>1?(m.group?"整个项目 · ":"工作区 · "):"")+done(m)+"　"+releaseLine(m)).join("　");
        if(index.twins.has(a.id))manage.firstChild.append(clue(a));
        root.append(manage);
        if(!a.hidden)appendHistory(root,a);
      }
    }
    if(!panel()){
      const more=dom("details","explainer pCaution",dom("summary","","清单范围与设置"));
      more.append(line("只展示模拟项目的名称、标识、归档与执行状态、活动时间。没有后台扫描，不读其他项目文件和聊天正文。标记在做不等于授权跟进。"),
        line("同一登记项目可以有多个工作区。项目总数含隐藏项，不含独立工作区。"),btn("清除模拟清单","clear","","pAct mutedAct"));
      root.append(box("pTail",line(["快照 · ",timeLabel(info().observed)],"micro"),more));
    }
    if(info().other_hosts)root.append(line("仅列出这台 Mac 的记录。","micro"));
  }
  // Refresh labels in place. Keep the filter, expanded groups and any
  // unsubmitted decision intact. This never reads a new inventory.
  function refreshDay(){
    if(!currentMode||!info())return false;
    const day=today();
    if(shownDay===day)return false;
    shownDay=day;
    const at=root.querySelector(".pReadAt");
    if(at)at.textContent=readAt();
    const date=root.querySelector(".pSnapshotDate");
    if(date)date.hidden=currentDay();
    if(tab==="today")root.querySelector(".pCatalog")?.replaceWith(activityList());
    if(tab==="now"){
      root.querySelector(".pMore")?.replaceWith(activityButton());
      for(const el of root.querySelectorAll(".pTicket")){
        const a=index.pins.get(el.dataset.key);
        if(a)el.title=full(a)+" · "+stamp(a.last);
      }
    }
    for(const node of root.querySelectorAll("time[data-stamp]"))node.textContent=stamp(Number(node.dataset.stamp));
    return true;
  }
  const clearContext=()=>{selected=null;tab="now";query="";showHidden=false;};
  function set(next,readOnly=false){
    // A retained page may still have an active search (including selection
    // or composition). Only keep the live controls of the same valid listing.
    const keepControls=readOnly&&currentMode&&root.contains(document.activeElement)&&
      info()&&!model.issue&&!next.issue&&next.revision===model.revision&&
      next.snapshot?.observed===info().observed&&next.suggested.length===model.suggested.length;
    model=next;
    index=buildIndex();
    if(info())index.observedDay=localDay(info().observed);
    if(!info()||(selected&&!known(selected)))clearContext();
    return keepControls;
  }
  function reset(){set(null);currentMode=false;root.replaceChildren();root.hidden=true;dash.hidden=false;}
  // Stage the response until the progress result can be drawn alongside it.
  async function load(){
    try{return await api("portfolio");}
    catch(e){
      if(e.status&&e.status<500)throw e;
      return {...model,issue:"unavailable"};
    }
  }
  function title(){
    return inventoryChat()?(askKey()?name(known(askKey())):tab==="finished"?"完成记录":"项目清单"):"";
  }
  function context(){
    if(!inventoryChat())return "";
    const id=askKey();
    return "portfolio-"+(id?id+"-"+(known(id).group||"independent"):tab);
  }
  // The current workspace shares its screen with the progress card. Keep a
  // single status question scoped without rerouting stage or review questions.
  const statusWords=/在做|完成|上线|上架|发布/;
  function currentSubject(question){
    if(localContext()||!statusWords.test(question)||/阶段|验收|自检|下一步|采纳|忽略|进度|风险|截止/.test(question))return null;
    const explicit=/这个|这项|选中|(?:当前的?|该|本|此)(?:项目|工作区)/.test(question);
    if(!explicit&&!selected)return null;
    const here=current();
    return here&&(explicit||selected===here.id)?here.id:null;
  }
  // Only a complete, direct question about progress outranks name lookup.
  // Leave the original wording intact for other names and ambiguous scopes.
  function currentProgress(text){
    const owner=/^(?:请问[，,\s]*)?(?:我的?|现在|目前)?(?:当前(?:选中)?的?|选中的?|这[个项]|本|该|此)(?:项目|工作区)的?/.exec(text);
    const rest=(owner?text.slice(owner[0].length):text).replace(/^(?:现在|目前|当前)的?/,"");
    if(!owner&&rest===text)return false;
    if(progressHints.includes(rest))return true;
    if(owner&&/^(?:最近|上次)验收了哪个阶段$/.test(rest))return true;
    const topic=rest
      .replace(/^(?:处于|在|到了?|有(?:什么|哪些|没有)?|是否|已经|已)?(?:哪个|什么|第几)?/,"")
      .replace(/(?:是否|有没有)?(?:已经|已)?(?:通过|过|完成|如何|怎么样|到哪(?:一步)?|是(?:什么时候|什么|哪天|几号)|有哪些|要?做什么)?了?[吗呢]?$/,"");
    const field=/^(?:阶段|进度|进展|(?:阶段已?)?(?:验收|自检)|风险|截止(?:日期?)?|期限|下一步|识别依据)(?:情况|记录|结果)?$/;
    return topic.split(/和|与|及|、/).every(t=>field.test(t));
  }
  function route(question){
    if(!currentMode||!info())return false;
    if(inventoryChat())return true;
    const text=question.trim().replace(/[？?。]$/,"");
    if(progressHints.includes(text)||currentProgress(text))return false;
    if(currentSubject(question))return true;
    if(statusWords.test(question)&&/哪些|多少|几个|几项|有没有.*(?:项目|工作区)/.test(question))return true;
    if(/项目总数|一共|总体|全部项目|多少个项目|多少.*工作区|在做什么|正在做|在做的项目|在做项目|几个项目|今日活动|今天.*(?:活动|更新|做过)/.test(question))return true;
    return milestones().some(m=>question.includes(m.name))||
      areas().some(a=>!a.current&&!a.hidden&&a.name.length>=2&&question.includes(a.name));
  }
  // A rejected preview stays unusable for current answers even if load() must
  // reuse it. Only a server response can confirm the revision again.
  async function submit(path,body){
    try{return await api("portfolio/"+path,body);}
    catch(e){
      if(e.status===409&&e.code==="stale_preview"&&body.revision===model?.revision){
        model={...model,previewRejected:true};
        showChat();
      }
      throw e;
    }
  }
  const isPrevious=revision=>model?.previewRejected||revision!==model?.revision;
  async function ask(question){
    const reply=await submit("ask",{revision:model.revision,area:askKey()||currentSubject(question),question});
    // Use the day evaluated by the service, even if the response arrives
    // after midnight. Only the activity summary has dated evidence.
    const activityDay=reply.evidence.match(/^上海日期 (\d{4}-\d{2}-\d{2}) · /)?.[1];
    return {...reply,activityDay};
  }
  function commit(path,body,result){
    const revision=model.revision;
    return async()=>{
      const data=typeof body==="function"?body():body;
      const out=await submit(path,{...data,revision,confirm:true});
      set(out);
      if(path==="update"&&out.issue){redraw(true);return;}
      if(path==="finish"){tab="finished";selected=null;}
      if(path==="resume"){tab="now";selected=data.area;}
      if(path==="select"&&data.action==="remove"&&tab==="now")selected=null;
      if(path==="clear")clearContext();
      redraw(!["finish","resume","clear"].includes(path),path==="clear");
      toast(path==="update"&&!info().activity_complete?"清单已更新，执行记录不完整":result);
    };
  }
  // The only distinguishing character can be anywhere in either name.
  function target(a,scope,mark){
    const project=a.parent?"项目　"+a.parent:a.independent?"独立文件夹":"未提供项目名";
    const block=box("pTarget",line(project),line("工作区　"+a.name));
    if(index.unavailable.has(a.id))block.prepend(line("上次选择的记录","micro"));
    if(index.twins.has(a.id))block.append(clue(a));
    if(index.twins.get(a.id))block.append(line("同名项的临时标记仅供对照点选，无法确定实际归属。","pDoubt"));
    if(mark){
      block.append(line(["原记录",done(mark),mark.release||"未记录版本",mark.released?"已上线":""].filter(Boolean).join(" · "),"pOriginal"));
      if(index.twins.has(a.id))block.append(line(["本人确认于 ",timeLabel(mark.confirmed_at)],"micro"));
    }
    const range=dom("strong","pScope",scope);
    range.setAttribute("aria-live","polite");
    block.append(range);
    return block;
  }
  function confirmTarget(title,copy,apply,context,form){
    context.id="pTarget";
    request(title,copy,apply,form?[form,context]:[context]);
    const button=$("prompt").querySelector('[data-action="confirm"]');
    button.setAttribute("aria-describedby",context.id);
    return button;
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
    const canGroup=a.group&&index.members.get(a.group)?.length>1;
    const contents=box("pForm",
      dom("label","pLabel","状态",status),dom("label","pLabel","版本",version),
      dom("label","pCheck",released,"这个版本已上线"),dom("label","pLabel","更新说明",note),
      canGroup?dom("label","pCheck",group,"应用到"+(a.parent&&a.parent.length<=20?"「"+a.parent+"」":"此项目")+"的全部工作区"):null);
    const context=target(a,"仅此工作区");
    group.addEventListener("change",()=>{
      context.querySelector(".pScope").textContent=group.checked?"整个项目 · 全部工作区":"仅此工作区";
    });
    const confirm=confirmTarget(a.name.length<=20?"记录「"+a.name+"」的完成状态":"记录完成状态","保存后从在做列表移出。未填写的版本和内容保留为空，仅在这台 Mac 生效。",
      commit("finish",()=>({area:a.id,status:status.value,release:version.value.trim(),note:note.value.trim(),
        released:released.checked,project_wide:!!group.checked}),"完成记录已保存在本机"),context,contents);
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
      const matches=records(a);
      if(matches.length!==1)return;
      const m=matches[0];
      const scope=m.group?"这会解除"+(m.name===a.parent&&m.name.length>20?"整个项目":"项目「"+m.name+"」")+"的完成状态。":"这会解除该工作区的完成状态。";
      const item=a.name.length<=20?"「"+a.name+"」":"所选工作区";
      confirmTarget("重新开始"+item+"？",scope+"保留版本历史，将"+item+"列为在做，不会开启跟进或读取文件。",
        commit("resume",{area:a.id,confirmed_at:m.confirmed_at},"已加入在做，原版记录已保留"),
        target(a,m.group?"解除整个项目的完成状态，仅此项列为在做":"仅重新开始此工作区",m));return;
    }
    const add=action==="include";
    confirmTarget((add?"标为在做":"移出在做")+(full(a).length<=26?" · "+full(a):"")+"？","只改变你在本机看到的在做列表。不修改实际项目，不读取项目资料，也不改变跟进授权。",
      commit("select",{action:add?"include":"remove",areas:[a.id]},add?"已标为在做":"已从在做移出"),target(a,"仅此工作区"));
  }
  // After a redraw only a live, exact workspace key may lead back to a row.
  // Neither its name nor its temporary comparison label identifies a target.
  function focusTarget(origin,result){
    const {pick,key}=origin.dataset;
    const fallback=()=>root.querySelector('.pTab[aria-pressed="true"],.pBegin button');
    if(result==="stale"||model?.issue)return fallback();
    if(origin===$("retry"))return origin;
    if(pick==="today")return root.querySelector(".pCatalog h2");
    if(pick==="view"&&tab==="detail")return root.querySelector(".pBack button");
    if(pick==="tab")return fallback();
    if(pick==="update")return root.querySelector(".pSync")||fallback();
    const area=index.byId.get(key);
    if(!area||area.hidden||area.archived||index.unavailable.has(key))return fallback();
    const next={include:"remove",remove:"include",finish:"view",resume:"view"};
    const action=result==="done"&&next[pick]||pick;
    const target=root.querySelector('[data-pick="'+action+'"][data-key="'+key+'"]');
    if(!target)return fallback();
    const group=target.closest("details.pGroup");
    if(group)group.open=true;
    return target.closest("details:not([open])")?fallback():target;
  }
  root.addEventListener("click",e=>{
    const b=e.target.closest("button[data-pick]");
    if(!b)return;
    e.preventDefault();run(b.dataset.pick,b.dataset.key);
    if($("prompt").open&&$("pTarget"))markSource(b);
    else if(!b.isConnected)moveFocus(()=>focusTarget(b,"navigate"));
  });
  return {draw,load,set,reset,context,title,route,ask,localContext,unmatched,refreshDay,today,isPrevious,focusTarget,revision:()=>model?.revision,update:()=>run("update","")};
};
