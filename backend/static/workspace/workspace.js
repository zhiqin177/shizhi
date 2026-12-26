(() => {
  "use strict";
  const $=id=>document.getElementById(id);
  const dom=(tag,cls,...children)=>{
    const n=document.createElement(tag);
    if(cls)n.className=cls;
    n.append(...children.flat().filter(v=>v!=null && v!==false));
    return n;
  };
  const box=(cls,...children)=>dom("div",cls,...children);
  const line=(text,cls="")=>dom("p",cls,text);
  const label=(t,cls="")=>dom("span",cls,t);
  const heading=t=>dom("h2","",t);
  function glyph(name){
    const ns="http://www.w3.org/2000/svg";
    const svg=document.createElementNS(ns,"svg"),use=document.createElementNS(ns,"use");
    svg.setAttribute("class","ic");svg.setAttribute("aria-hidden","true");
    use.setAttribute("href","/project-assets/icons.svg#"+name);
    svg.append(use);return svg;
  }
  function button(t,action,value="",cls="soft",ico=""){
    const b=dom("button",cls,ico?glyph(ico):null,t);b.type="button";
    b.dataset.action=action;b.dataset.value=value;return b;
  }
  const states={candidate:"待确认跟进",active:"跟进中",hidden:"暂不跟进",paused:"已暂停",completed:"已完成"};
  const flow={not_started:"待开工",doing:"进行中",checking:"自检通过，待本人验收",failed:"自检未通过",completed:"标记为完成",accepted:"标记为完成",unknown:"待核对"};
  const flowLabel=f=>f.phase==="完成"?"流程终点":flow[f.state]||flow.unknown;
  const mentionsGate=text=>/验收|自检|上线|发布|上架|已通过|已完成/.test(text);
  const fields={stage:"阶段",next_step:"下一步",due:"截止日期",risk:"风险"};
  const historyNames={candidate:"识别为候选",active:"确认跟进",paused:"暂停跟进",accepted:"采纳",ignored:"忽略",hide:"暂不跟进",restore:"恢复候选",reopen:"恢复建议",edited:"修改"};
  const tips={index_off:"本机未开启会话索引，仅依据项目文件。",unavailable:"当前无法核实会话，仍可核对项目文件。",
    partial:"会话记录不完整，仅计已读部分。",index_busy:"索引仍在更新，仅统计已落盘的记录。",
    scope_only:"工作区级会话只作活动线索，不判定项目进度。",no_index:"没有可核对的会话索引。"};
  const faults={stale_preview:"进度预览已失效",wrong_project:"文档归属与当前产品不同",stale:"这份记录早于上次核对",changed:"读取时文件发生了变化",
    invalid_text:"当前状态的字段不完整或有歧义",sensitive:"本轮发现敏感字段，已跳过",no_fields:"当前段没有可靠的进度信息",
    invalid_path:"来源位置不符合授权范围",unsafe_file:"来源文件不符合读取要求",unreadable:"暂时读不到项目状态",
    too_large:"状态文件超过核对范围",unavailable:"暂时无法读取完整依据"};
  const confirmData={
    follow:["确认跟进","先加入虚构演示库，再逐项核对进度。不会写入正式个人库，也不会向模型发送项目。"],
    hide:["暂不跟进","停止重新读取这个候选。你可以随时恢复。"],
    restore:["恢复候选","重新读取当前产品的交接信息，保留为候选。"],
    pause:["暂停跟进","保留已采纳的记录，停止重新读取，直到你恢复。"],
    resume:["恢复跟进","重新核对这一个项目。新变化仍需你确认。"],
    reopen:["恢复已忽略的建议","把当前仍然适用的建议放回待核对列表。"]
  };
  const modal=$("prompt"),view=$("view"),field=$("ask");
  let mode=location.pathname==="/example"?"example":"current";
  let board=null,card=null,busy=false,continueAction=null,timer;
  let away=false,checkOnReturn=false,keyboard=false;
  document.addEventListener("keydown",()=>{keyboard=true;},true);
  document.addEventListener("pointerdown",()=>{keyboard=false;},true);
  const newPage=()=>({conversations:new Map(),drafts:new Map(),preview:null});
  const pages={current:newPage(),example:newPage()};
  const progressHints=["做到哪了","下一步呢","怎么识别的"];
  const shelf=window.projectShelf?.({api,$,dom,box,line,label,glyph,toast,progressHints,showChat,moveFocus,canEdit:()=>!busy,hasProgress:()=>!!card,
    request:(title,copy,action,before)=>request(title,copy,action,before,true),
    redraw:(keep,cleared=false)=>{
      if(cleared)pages.current=newPage();
      toggleChat(false);render(board,keep);
    }});
  const subject=()=>shelf?.unmatched()?null:shelf?.context()||card?.id;
  const subjectName=()=>shelf?.title()||card?.name;
  const phase=x=>x.replace(/^阶段/,"阶段 ");
  const clock=ms=>new Date(ms).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false});
  async function api(path,value){
    let response;
    try{
      response=await fetch("/api/v1/workspace/"+path,{method:value?"POST":"GET",
        headers:value?{"X-Shizhi-Action":"1","Content-Type":"application/json"}:{},
        body:value?JSON.stringify(value):undefined,cache:"no-store",credentials:"same-origin",
        signal:AbortSignal.timeout(16000),redirect:"error"});
    }catch{
      throw new Error("连接暂时中断。内容已留在屏幕上，恢复后请重新识别。");
    }
    const out=await response.json();
    if(!response.ok)throw Object.assign(new Error(out.error?.message||"操作未完成，请重新核对。"),
      {status:response.status,code:out.error?.code,path});
    return out;
  }
  function toast(s){
    clearTimeout(timer);
    $("notice").textContent=s;$("notice").hidden=false;
    timer=setTimeout(()=>$("notice").hidden=true,4500);
  }
  function showMode(){
    document.querySelectorAll("nav button").forEach(b=>b.setAttribute("aria-current",b.dataset.value===mode?"page":"false"));
  }
  function setBusy(v){
    busy=v;
    $("retry").querySelector("span").textContent=v?"核对中…":shelf?.localContext()?"更新清单":"重新识别";
    $("retry").disabled=v;
    $("content").setAttribute("aria-busy",String(v));
    $("send").disabled=v||!field.value.trim();
  }
  function empty(title,copy,act=false){
    const area=box("empty",glyph("folder"),dom("h1","",title),line(copy),act?button("重新尝试","refresh","","primary"):null);
    $("content").replaceChildren(area);
    $("open").hidden=$("assistant").hidden=true;
    card=null;
  }
  function locked(){
    discardPrompt();
    board=card=null;
    shelf?.reset();
    pages.current=newPage();pages.example=newPage();toggleChat(false);
    clearTimeout(timer);$("notice").hidden=true;
    $("log").replaceChildren();field.value="";
    empty("请在这台 Mac 上打开拾知","请重新运行 scripts/demo_workspace.py 进入虚构演练。",true);
  }
  function header(c){
    const sample=c.mode==="example";
    const lead=box("topline",label(sample?"虚构演练":"模拟工作区"),label(states[c.status],"pill "+c.status));
    const actions=box("actions");
    const on=(id,cls="primary")=>{
      const b=button(confirmData[id][0],"decision",id,cls);
      if(id==="follow"&&c.error)b.disabled=true;
      actions.append(b);
    };
    if(c.status==="candidate"){on("follow");on("hide","quiet");}
    if(c.status==="hidden")on("restore");
    if(c.status==="active")on("pause","border");
    if(c.status==="paused")on("resume");
    return dom("section","cover",lead,dom("h1","",c.name),line(c.facts.direction||"项目方向待核对","summary"),actions);
  }
  function rehearsal(){
    const group=box("scenarios");
    for(const [kind,t] of [["start","初始记录"],["change","下一步变更"],["conflict","记录冲突"]]){
      const b=button(t,"scenario",kind,"segment");
      b.setAttribute("aria-pressed",String(board.scenario===kind));
      b.disabled=["paused","hidden"].includes(card.status);
      group.append(b);
    }
    return box("rehearsal",label("试着切换来源记录"),group);
  }
  function recap(c){
    // Show the current action in its own step. Preserve the complete source under details.
    const f=c.facts;
    const text=(f.last||"").replace(/(^|[。；， ])下一步[ \t：:为是]+.+$/, "$1").trim();
    // A source can repeat a pending or ignored field in its free-form recap.
    if(["risk","due","next_step"].some(key=>{
      const value=f.progress[key];
      return value&&value!==c.saved[key]&&text.includes(value);
    }))return "";
    return text;
  }
  function progressField(c,key){
    const saved=c.saved[key];
    const pending=c.pending.some(p=>p.field===key);
    if(saved){
      const state=pending?"已采纳，另有待核对建议":saved===c.facts.progress[key]?"已采纳":"上次采纳";
      return {value:saved,state};
    }
    if(c.facts.conflicts.length||c.dismissed.includes(key))return {};
    return {value:c.facts.progress[key],state:pending?"待核对":"尚未采纳"};
  }
  function timeline(c){
    const f=c.facts;
    const verified=f.accepted&&f.accepted_on&&f.accepted_to;
    const previous=f.accepted?phase(f.accepted):"暂无验收记录";
    const title=mentionsGate(f.progress.stage)?"":f.progress.stage;
    const current=f.conflicts.length?"阶段待核对":f.phase==="完成"?"流程结束":title||phase(f.phase||f.recorded_phase)||"待核对";
    const summary=recap(c);
    const note=mentionsGate(summary)?"文档摘录 · "+summary:summary;
    function stop(name,value,detail,cls){
      return box("stop "+cls,box("marker",cls==="past"&&verified?glyph("tick"):null),
        box("stopText",label(name,"stepLabel"),dom("h3","",value),detail?line(detail,"desc"):null));
    }
    const section=dom("section","timeline",box("sectionTitle",heading("进度概览"),
      label("来源记录"+(f.updated?" · "+f.updated:""),"micro")));
    if(f.conflicts.length){
      section.append(box("warning",dom("strong","","两份阶段记录不一致"),line("项目文档写的是"+phase(f.recorded_phase)+"，流程记录为"+phase(f.phase)+"。已暂停建议，保留你采纳过的进度。")));
    }
    const next=progressField(c,"next_step"),due=progressField(c,"due"),risk=progressField(c,"risk");
    const snapshot=c.status==="paused"?"暂停前记录":c.status==="hidden"?"暂不跟进前记录":
      c.error||board.warning?"上次核对":"";
    const when=f.conflicts.length?(snapshot?snapshot+" · ":"")+"记录冲突":
      (snapshot||"现在")+(f.phase==="完成"?"":" · "+flowLabel(f));
    section.append(box("stops",
      stop(f.accepted&&!verified?"旧记录":"最近验收",previous,verified?(f.accepted_on.slice(0,10)+"  ·  本人确认通过"):f.accepted?"验收去向待核对。":"只根据明确的验收记录判断。","past"),
      stop(when,current,f.conflicts.length?"两份记录一致后再更新。":note,"now"),
      stop((snapshot||f.conflicts.length?"下一步":"接下来")+(next.value?" · "+next.state:""),next.value||"暂未明确",
        due.value?"截止日期 · "+due.state+"　"+due.value:f.conflicts.length?"":"没有明确截止日期","next")));
    if(risk.value)section.append(line("风险 · "+risk.state+"　"+risk.value,"warning"));
    return section;
  }
  // Compare what the answer reports, not refresh time, row order or duplicate mirrors.
  function activityKey(a){
    return JSON.stringify([!!a.workspace_match,
      a.runners.map(r=>[r.engine,r.sessions]).sort(),
      a.runners.reduce((n,r)=>n+r.direct,0),
      [...new Set(a.notices)].filter(k=>k!=="scope_only").sort()]);
  }
  function provenance(c){
    const a=c.activity;
    const total=a.runners.reduce((n,r)=>n+r.sessions,0);
    const direct=a.runners.reduce((n,r)=>n+r.direct,0);
    const limits=a.notices.filter(k=>k!=="scope_only").map(k=>tips[k]).join("");
    const pane=dom("section","basis",heading("识别依据"));
    const item=(title,copy,icon)=>box("basisRow",glyph(icon),box("",dom("h3","",title),line(copy,"micro")));
    pane.append(item(a.workspace_match?"模拟工作区已匹配":"模拟项目交接",a.workspace_match?"工作区与产品身份共同确定归属。":"只用当前产品的标识和状态记录。","folder"));
    if(total){
      pane.append(item("工作区已知 "+total+" 个会话",a.runners.map(x=>x.engine+" "+x.sessions+" 个").join(" · "),"sources"));
      pane.append(line(!direct?"都只定位到工作区，无法归给具体项目。":total===direct?"均能定位到当前产品。":direct+" 个定位到当前产品，其余只定位到工作区。","micro offset"));
      if(limits)pane.append(line(limits,"micro offset"));
    }else{
      const unavailable=a.notices.some(k=>["index_off","unavailable","no_index"].includes(k));
      const empty=unavailable?"":limits?"已读部分未找到匹配的会话。":"本次索引中未找到匹配的会话。";
      pane.append(item("工作区会话",limits+empty,"sources"));
    }
    pane.append(item("阶段与验收分开核对","当前进度来自项目状态，验收以流程历史为准。","notes"));
    const extra=dom("details","explainer",dom("summary","","核对来源与范围"));
    const f=c.facts;
    if(f.accepted&&f.accepted_on)extra.append(line("流程历史 · "+f.accepted_on+" "+phase(f.accepted)+
      (f.accepted_to?"验收通过 → "+phase(f.accepted_to):" · 旧记录去向待核对")));
    if(f.phase)extra.append(line("流程状态 · "+phase(f.phase)+" · "+flowLabel(f)));
    if(mentionsGate(f.progress.stage))extra.append(line("项目文档原文 · "+f.progress.stage));
    if(f.last&&recap(c)!==f.last)extra.append(line("上次停在原文 · "+f.last));
    if(f.updated)extra.append(line("项目状态 · 当前阶段更新于 "+f.updated));
    extra.append(line(c.mode==="example"?"本页为虚构资料。相同执行器中，镜像与原会话按同一编号合并。":"当前项目和活动记录都是虚构示例。不会扫描本机工作区或读取对话。"));
    if(a.notices.includes("scope_only"))extra.append(line(tips.scope_only));
    extra.append(line("上次识别　"+clock(c.observed_at)+" · 上海时间"));
    pane.append(extra);
    return pane;
  }
  function updateBasis(reply){
    // Another page may have refreshed the same progress version. Keep the preview intact.
    if(reply.observed_at===card.observed_at&&activityKey(reply.activity)===activityKey(card.activity))return;
    const previous=$("content").querySelector(".basis");
    card.activity=reply.activity;
    card.observed_at=reply.observed_at;
    const next=provenance(card);
    next.querySelector("details").open=previous.querySelector("details").open;
    previous.replaceWith(next);
  }
  function comparison(c,checked){
    const section=dom("section","compare");
    const title=box("sectionTitle",heading("进度核对"));
    if(c.pending.length)title.append(label(c.pending.length+" 项待核对","pill candidate"));
    section.append(title);
    if(c.status==="candidate"||c.status==="hidden"){
      section.append(line("跟进后可逐项核对阶段、下一步和日期。未经你采纳，进度不会自动写入。","muted"));
      return section;
    }
    if(c.status==="paused")section.append(line("已暂停读取。下面是暂停前的记录。","muted"));
    if(c.pending.length){
      section.append(line("勾选要处理的变化。替换旧值或新增日期需要你主动选中。","muted"));
      for(const d of c.pending){
        const check=dom("input","choose");
        check.type="checkbox";check.value=d.id;check.checked=checked.get(d.id)??(!d.changed&&d.field!=="due");
        const text=box("diffBody",box("sectionTitle",dom("strong","",fields[d.field]),label(d.changed?"有变化":"新增","micro")));
        if(d.before)text.append(line("已采纳　"+d.before,"old"));
        text.append(line(d.proposed,"proposed"),line(d.evidence,"micro"));
        section.append(dom("label","change",check,text));
      }
      section.append(box("actions",button("采纳所选","review","accept","primary"),button("忽略所选","review","ignore","quiet")));
    }else if(c.status==="active"){
      section.append(line(c.error||c.facts.conflicts.length?"核对来源后再处理新进度。":"当前没有待处理的变化。","muted"));
    }
    if(c.dismissed.length){
      const b=button("重新核对","decision","reopen","quiet");
      b.disabled=!!c.error||!!c.facts.conflicts.length||c.status!=="active";
      section.append(box("restore",label("已忽略　"+c.dismissed.map(k=>fields[k]).join("、")),b));
    }
    return section;
  }

  function saved(c){
    const list=dom("section","saved",heading("我已采纳的进度"));
    const keys=Object.keys(fields).filter(k=>!!c.saved[k]);
    keys.forEach(k=>list.append(box("savedItem",label(fields[k],"micro"),line(c.saved[k]))));
    if(!keys.length)list.append(line("尚未采纳进度。","muted"));
    const history=dom("details","explainer history",dom("summary","","核对记录"));
    for(const [i,h] of c.history.entries()){
      const previous=c.history[i+1]?.action;
      let action=historyNames[h.action]||"核对进度";
      if(h.action==="active"&&previous==="paused")action="恢复跟进";
      if(h.action==="active"&&!previous)action="跟进中";
      const title=action+(h.fields.length?" · "+h.fields.map(k=>fields[k]).join("、"):"");
      history.append(line(clock(h.time)+"　"+title));
      if(["accepted","edited"].includes(h.action))h.fields.forEach(k=>{
        if(h.after[k])history.append(line((h.before[k]?h.before[k]+" → ":"")+h.after[k],"historyValue"));
      });
    }
    list.append(history);
    return list;
  }
  function proof(){
    const sheet=dom("details","proof",dom("summary","","查看虚构文章的 5 组问答"));
    sheet.append(line("ChatGPT 已生成 · 本机回看不调用模型。这里只回答虚构文章的固定问题，不读取当前项目。","micro"));
    board.examples.forEach(x=>sheet.append(box("proofPoint",dom("h3","",x.question),line(x.answer),dom("blockquote","","原文 · "+x.quote))));
    return sheet;
  }
  function count(){
    if(!card)return;
    const n=document.querySelectorAll(".choose:checked").length;
    document.querySelectorAll('[data-action="review"]').forEach(b=>{
      b.disabled=!n;b.textContent=(b.dataset.value==="accept"?"采纳所选":"忽略所选")+(n?"（"+n+"）":"");
    });
  }
  function render(out,keep=false,keepShelf=false){
    const y=keep?view.scrollTop:0;
    const next=out.cards[0],root=$("content");
    // Keep only the selections for the exact preview left on each page.
    if(card?.pending.length)pages[mode].preview={id:card.id,version:card.version,
      checked:new Map(Array.from(root.querySelectorAll(".choose"),e=>[e.value,e.checked]))};
    const preview=pages[out.mode].preview;
    const same=preview&&next&&preview.id===next.id&&preview.version===next.version;
    const checked=same?preview.checked:new Map();
    // A transport failure hides the preview until a fresh response verifies its identity.
    if(!out.warning)pages[out.mode].preview=null;
    if(mode!==out.mode){clearTimeout(timer);$("notice").hidden=true;}
    board=out;mode=out.mode;card=next;
    showMode();
    root.replaceChildren();
    if(!keepShelf)shelf?.draw(mode);
    $("retry").querySelector("span").textContent=shelf?.localContext()?"更新清单":"重新识别";
    if(!card){
      empty(out.warning?"暂时无法核对进度":"还没有识别到项目",faults[out.warning]||"没有找到有效交接信息。",true);
      renderChat();return;
    }
    if(mode==="example")root.append(rehearsal());
    if(out.warning||card.error)root.append(line((faults[out.warning||card.error]||"未能核对来源")+"。仅展示上次记录（"+clock(card.observed_at)+"），恢复后请重新识别。","warning"));
    root.append(header(card));
    const left=box("left",timeline(card),comparison(card,checked));
    if(board.examples.length)left.append(proof());
    const right=box("right",provenance(card),saved(card));
    root.append(box("panels",left,right));
    root.append(line(mode==="example"?"虚构资料 · 仅用于试验核对流程":"仅在虚构演示库生效 · 不读取工作区或对外发送项目资料","footer"));
    count();view.scrollTop=y;
    renderChat();
  }
  function renderChat(){
    if(!subject()){
      toggleChat(false);$("open").hidden=$("assistant").hidden=true;
      $("log").replaceChildren();field.value="";return;
    }
    $("ref").textContent=subjectName()+"　·　仅在本机回答";
    $("open").hidden=$("assistant").hidden=false;
    field.value=pages[mode].drafts.get(subject())||"";
    const wide=!!shelf?.context();
    field.placeholder=wide?"问在做的项目或版本记录":"问进度、下一步或依据";
    const hints=wide?["在做哪些","哪些已完成","今天有更新吗"]:progressHints;
    $("suggestions").querySelectorAll("button").forEach((b,i)=>{b.textContent=hints[i]+"？";});
    $("send").disabled=busy||!field.value.trim();
    showChat();
  }
  function showChat(){
    shelf?.refreshDay();
    if(!subject())return;
    const today=shelf?.today();
    const basis=card&&activityKey(card.activity);
    const messages=pages[mode].conversations.get(subject())||[];
    const log=$("log");log.replaceChildren();
    if(!messages.length)log.append(line("正在看「"+subjectName()+"」。"+(shelf?.context()?"可问在做的项目、版本记录或今天的活动。":"你可以问阶段、验收、下一步或清单。"),"muted"));
    messages.forEach(t=>{
      const older=t.inventory
        ?shelf.isPrevious(t.version)||(t.activityDay&&t.activityDay!==today)
        :t.version!==card?.version||!!board.warning||(t.activity&&activityKey(t.activity)!==basis);
      const prefix=older?"此前记录 · "+(t.activityDay?t.activityDay+" · ":""):"";
      log.append(box("msg",line(t.text,"bubble"),line(prefix+t.answer),line("依据 · "+t.evidence,"micro")));
    });
    log.scrollTop=log.scrollHeight;
  }
  function checkDay(){
    if(shelf?.refreshDay())showChat();
  }
  function toggleChat(active,focus=false){
    $("assistant").classList.toggle("chatting",active);
    $("thread").hidden=!active;
    $("open").classList.toggle("inUse",active);
    if(active){
      showChat();
      if(focus)field.focus({preventScroll:true});
    }else field.blur();
  }
  function moveFocus(find){
    // Native dialog cancellation already restores a surviving opener. Never
    // take focus back from another control while a request was in flight.
    const active=document.activeElement;
    // WebKit can still report a child of the closed dialog after its opener was replaced.
    if(!keyboard||modal.open||(active!==document.body&&!modal.contains(active)))return;
    const node=find();
    if(!node?.isConnected||node.disabled||node.closest("[hidden],[inert]"))return;
    if(node.matches("h2"))node.tabIndex=-1;
    node.focus({preventScroll:true});
    node.scrollIntoView?.({block:"nearest",inline:"nearest"});
  }
  function restoreFocus(pending,result){
    if(!pending||pending.mode!==mode)return;
    moveFocus(()=>{
      const {origin,inventory,project}=pending;
      if(inventory)return shelf.focusTarget(origin,result)||$("retry");
      const area=$("content");
      if(!card||card.id!==project||area.hidden)return $("retry");
      const review=area.querySelector(".compare h2");
      if(result==="stale"||card.error||board.warning)return review;
      const {action,value}=origin.dataset;
      if(result==="cancel"||result==="return"){
        if(origin.matches(".choose"))return Array.from(area.querySelectorAll(".choose")).find(e=>e.value===origin.value)||review;
        return area.querySelector('[data-action="'+action+'"][data-value="'+value+'"]:enabled')||review;
      }
      if(value==="ignore")return area.querySelector(".restore button:enabled")||review;
      if(value==="follow"||value==="accept"||value==="reopen"){
        const choices=area.querySelectorAll(".choose");
        const restored=value==="reopen"?card.pending.findIndex(item=>pending.ignored.includes(item.field)):0;
        return choices[restored]||choices[0]||review;
      }
      return area.querySelector(".cover [data-action=decision]:enabled")||review;
    });
  }
  function request(title,copy,action,before=[],inventory=false){
    const q=dom("h2","",title);q.id="question";
    modal.replaceChildren(q,line(copy,"muted"),...before,box("actions",button("取消","cancel","","quiet"),button("确认","confirm","","primary")));
    continueAction={action,inventory,origin:document.activeElement,mode,project:card?.id,ignored:card?.dismissed||[]};
    modal.showModal();
  }
  function close(){
    modal.close();continueAction=null;
  }
  function cancelPrompt(){
    const pending=continueAction;
    close();
    restoreFocus(pending,"cancel");
  }
  function discardPrompt(){
    close();modal.replaceChildren();
  }
  async function sync(m=mode,keep=true,readOnly=false){
    const listing=m==="current"&&shelf?await shelf.load():null;
    let state;
    try{
      state=readOnly?await api("state?mode="+m):await api("refresh",{mode:m,confirm:true});
    }catch(e){
      if((!listing&&board?.mode!==m)||(e.status&&e.status<500))throw e;
      // Keep only the last displayed progress, without actionable stale proposals.
      const previous=board?.mode===m?board.cards:[];
      state={mode:m,warning:"unavailable",examples:[],
        cards:previous.map(c=>({...c,error:"unavailable",pending:[]}))};
    }
    if(readOnly&&modal.open){
      const next=state.cards[0];
      const stale=continueAction?.inventory
        ?!listing||listing.issue==="unavailable"||listing.revision!==shelf.revision()
        :state.warning||!next||next.id!==card?.id||next.version!==card.version;
      if(stale){
        discardPrompt();
        toast("原预览已失效，请重新核对。");
      }
    }
    // Check where the user is now, after both reads. They may have moved or
    // continued typing while the requests were in flight.
    const origin=document.activeElement;
    const progress=readOnly&&keyboard&&!modal.open&&card&&
      origin?.matches("#content .choose,#content [data-action=review],#content [data-action=decision]")
      ?{origin,mode,project:card.id,version:card.version}:null;
    const keepShelf=listing&&shelf.set(listing,readOnly);
    render(state,keep,keepShelf);
    if(progress)restoreFocus(progress,card?.version===progress.version?"return":"stale");
    return state;
  }
  async function load(){
    const access=await api("access");
    if(!access.ready){locked();return;}
    await sync(mode,false);
  }
  function actionData(){
    return {id:card.id,version:card.version,confirm:true};
  }
  // A retained page can outlive its session or another page's decision.
  // Only read authenticated saved state here, never refresh a source.
  function returned(){
    if(document.visibilityState==="hidden")return;
    checkDay();
    // Visibility, pageshow and focus can all fire for one departure.
    if(!away)return;
    away=false;
    if(!board)return;
    if(busy)checkOnReturn=true;
    else dispatch("revalidate");
  }
  async function revalidate(){
    const confirm=modal.open&&modal.querySelector('[data-action="confirm"]');
    const focused=confirm&&modal.contains(document.activeElement)?document.activeElement:null;
    const disabled=confirm?.disabled;
    if(confirm){modal.inert=true;confirm.disabled=true;}
    try{await sync(mode,true,true);}
    catch(e){discardPrompt();throw e;}
    finally{
      modal.inert=false;
      if(confirm)confirm.disabled=disabled;
      if(keyboard&&modal.open&&focused?.isConnected&&document.activeElement===document.body)
        focused.focus({preventScroll:true});
    }
  }
  async function dispatch(action,value){
    if(busy)return;
    if(action==="cancel"){cancelPrompt();return;}
    if(action==="refresh"&&shelf?.localContext()){shelf.update();return;}
    if(action==="chat"||action==="closeChat"){
      toggleChat(action==="chat"&&$("thread").hidden,true);return;
    }
    if(action==="decision"){
      const [title,description]=confirmData[value];
      const params={...actionData(),action:value};
      request(title+"「"+card.name+"」？",description,async()=>{
        render(await api("decide",params),true);
        toast(value==="follow"?"已跟进。下一步可核对具体字段。":"已更新核对状态");
        if(value==="follow")document.querySelector(".compare").scrollIntoView({block:"center"});
      });return;
    }
    if(action==="review"){
      const ids=Array.from(document.querySelectorAll(".choose:checked"),el=>el.value);
      const list=card.pending.filter(d=>ids.includes(d.id));
      if(!list.length)return;
      const params={...actionData(),action:value,changes:ids};
      const accept=value==="accept";
      request((accept?"采纳这 ":"忽略这 ")+list.length+" 项变化？",accept?
        "只更新虚构演示库内选中的字段。其他项继续保留。":"保留上次采纳的值。再次读取同一版进度时，不再提示这些建议。点「重新核对」可恢复仍适用的建议。",
        async()=>{
          render(await api("review",params),true);
          toast(accept?"已采纳 "+ids.length+" 项进度":"已忽略所选变化");
        },list.map(d=>box("reviewItem",dom("strong","",fields[d.field]),line((d.before?d.before+" → ":"")+d.proposed))));
      return;
    }
    const pending=modal.open?continueAction:null;
    let outcome="stale";
    setBusy(true);
    try{
      if(action==="revalidate"){
        await revalidate();
      }else if(action==="confirm"){
        const fn=continueAction?.action;close();
        if(fn){await fn();outcome="done";}
      }else if(action==="refresh"){
        if(!card){await load();return;}
        const old=card.version;
        const out=await sync();
        if(!out.warning&&card)toast(["paused","hidden"].includes(card.status)?"当前已停用，未重新读取":old===card.version?"项目进度没有新变化":"已更新来源，待你核对");
      }else if(action==="mode"){
        if(value===mode)return;
        toggleChat(false);
        await sync(value,false);
        history.replaceState(null,"",value==="example"?"/example":"/today");
      }else if(action==="scenario"){
        render(await api("scenario",{confirm:true,example:value,version:card.version}),false);
      }else if(action==="ask"){
        checkDay();
        const text=value||field.value.trim();
        const ctx=subject();
        if(!text||!ctx)return;
        const inventory=shelf?.route(text);
        if(!inventory&&!card)return;
        const version=inventory?shelf.revision():card.version;
        const {conversations,drafts}=pages[mode];
        const response=inventory?await shelf.ask(text):await api("ask",{id:card.id,version,question:text});
        if(!inventory&&response.activity)updateBasis(response);
        // Older running services return only the evidence label. Track the displayed basis locally.
        else if(!inventory&&/^工作区与产品标识(?:$| · 上次核对 )/.test(response.evidence))response.activity=card.activity;
        const messages=conversations.get(ctx)||[];
        conversations.set(ctx,[...messages,{...response,text,version,inventory}].slice(-12));
        if(!value&&field.value.trim()===text){field.value="";drafts.delete(ctx);}
        toggleChat(true);field.blur();
      }
    }catch(e){
      if(e.status===401){locked();return;}
      if(e.status===409&&e.code==="completion_overlap"){toast(e.message);return;}
      if(e.status===409&&board){
        // A rejected progress preview is already stale while the independent inventory loads.
        if(["stale_version","stale_preview"].includes(e.code)&&["ask","review","decide","scenario"].includes(e.path)){
          render({...board,warning:"stale_preview",cards:board.cards.map(c=>({...c,error:"stale_preview",pending:[]}))},true);
        }
        try{await sync(mode,true,true);}
        catch(next){
          if(next.status===401){locked();return;}
          toast(next.message);return;
        }
        toast("记录已变化，请重新核对后再确认。");
      }else if(!card&&!shelf?.context())empty("暂时无法打开",e.message,true);
      else toast(e.message);
    }finally{
      setBusy(false);
      if(pending&&!modal.open)restoreFocus(pending,outcome);
      if(checkOnReturn){
        checkOnReturn=false;
        if(board&&!away)dispatch("revalidate");
      }
    }
  }
  document.addEventListener("click",e=>{
    const b=e.target.closest("button[data-action]");
    if(!b||b.disabled)return;
    e.preventDefault();
    dispatch(b.dataset.action,b.dataset.action==="ask"?b.textContent:b.dataset.value);
  });
  document.addEventListener("change",e=>{if(e.target.matches(".choose"))count();});
  document.addEventListener("visibilitychange",()=>{
    if(document.visibilityState==="hidden")away=true;
    else returned();
  });
  $("shelf").addEventListener("input",checkDay,true);
  window.addEventListener("pagehide",()=>{away=true;});
  window.addEventListener("blur",()=>{away=true;});
  window.addEventListener("pageshow",returned);
  window.addEventListener("focus",returned);
  modal.addEventListener("cancel",e=>{e.preventDefault();cancelPrompt();});
  document.addEventListener("keydown",e=>{
    if(modal.open||!subject())return;
    if(e.key==="Escape")toggleChat(false);
    if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="j"){e.preventDefault();toggleChat($("thread").hidden,true);}
  });
  $("compose").addEventListener("submit",e=>{e.preventDefault();dispatch("ask","");});
  field.addEventListener("input",()=>{if(subject())pages[mode].drafts.set(subject(),field.value);$("send").disabled=busy||!field.value.trim();});
  const viewport=()=>{
    const v=window.visualViewport;
    if(v&&v.scale===1){
      $("frame").style.height=Math.ceil(v.height)+"px";
      $("frame").style.top=Math.round(v.offsetTop)+"px";
    }
  };
  window.visualViewport?.addEventListener("resize",viewport);
  window.visualViewport?.addEventListener("scroll",viewport);
  viewport();
  showMode();
  if(mode==="example")$("content").querySelector(".load").textContent="正在核对虚构演练…";
  dispatch("refresh");
})();
