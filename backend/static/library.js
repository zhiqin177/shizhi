"use strict";
// This desktop inspection surface has no persistent browser storage and never calls a model.
const Workspace = (() => {
  const titles = {news:"资讯与方法",methods:"产品方法",saved:"知识库收藏",preferences:"阅读偏好",briefs:"每日简报",library:"资料库", projects:"项目跟进", sources:"来源管理", models:"模型接入"};
  const formats = {question:"研究问答", competitor:"竞品分析", investigation:"项目调研", report:"其他报告"};
  const origins = {grok_daily:"Grok Bot 日报",orca:"Orca", grok:"Grok Bot", reports:"报告收件箱", manual:"手动导入"};
  const sourceNames = {grok_file:"Grok Bot 日报文件",grok_folder:"Grok Bot 日报文件夹",grok_daily:"Grok Bot 本机日报缓存",orca:"Orca 本机历史", grok:"Grok Bot 本机缓存", orca_export:"Orca 导出文件",
    grok_export:"Grok Bot 导出文件", reports:"报告收件箱", progress_file:"指定进度文件", progress_drop:"进度投递目录"};
  const fieldNames = {stage:"当前阶段", next_step:"下一步", due:"截止日", risk:"风险"};
  const phases = {active:"跟进中", candidate:"候选", paused:"已暂停", completed:"已完成"};
  const buckets = {overdue:"已逾期", today:"今天到期", upcoming:"未来 7 天", later:"更晚", undated:"日期未定"};
  const reasons = {import:"首次收录", answer:"补齐回答", update:"来源更新", manual:"本人修订"};
  const gaps = {no_answer:"还没有对应回答", unlinked:"不能确认回答属于这一轮", ambiguous:"有多个可能的回答",
    unsafe_answer:"回答含有敏感内容或不适合收录的指令", incomplete:"回答尚不完整"};
  const runNames = {queued:"排队中",running:"同步中",done:"已同步",partial:"部分完成",failed:"同步失败",
    interrupted:"上次中断",paused:"同步已暂停"};
  const actions = {candidate:"出现候选", follow:"开始跟进", active:"确认跟进", edit:"本人编辑",
    paused:"已暂停",completed:"已完成",corroborated:"增加进度依据", accepted:"采纳建议", edited:"修改后采纳", ignored:"忽略建议"};
  const resultNames = {added:"已添加到资料库",updated:"同名报告已更新，旧版本仍可查阅",duplicates:"已收录过，保留一条",
    removed:"这份报告曾被移除，已跳过",ignored:"已保留较新的版本"};
  let active = false, currentPage = "", revision = 0, monitor, demonstration = false;
  let projects = [], filters = {}, offset = 0, panelTicket = 0;
  const pageSize = 12;
  const fmt = new Intl.DateTimeFormat("zh-CN",{year:"numeric",month:"2-digit",day:"2-digit",
      hour:"2-digit",minute:"2-digit",hourCycle:"h23",timeZone:"Asia/Shanghai"});
  const stamp = time => time ? fmt.format(new Date(time)) : "尚无记录";
  const text = (copy, cls = "") => element("p",copy,cls);
  const small = copy => element("span",copy,"fine");
  const section = copy => element("h3",copy,"subheading");
  const consent = row => ({confirm:true,version:row.version});
  const idOf = id => projects.find(p => p.id === id)?.name || "项目";
  const obs = x => x.label + " · " + stamp(x.observed_at);
  const sourceSummary = row => [...new Set(row.sources.map(x=>origins[x.source]))].join(" / ");
  function icon(id) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns,"svg"), use = document.createElementNS(ns,"use");
    use.setAttribute("href","#"+id);
    svg.setAttribute("aria-hidden","true");
    svg.append(use);
    return svg;
  }
  function button(title,callback,cls="secondary",symbol=null) {
    const b=element("button",title,cls);
    b.type="button";
    if (cls.split(" ").includes("tag") && !cls.includes("project-tag")) b.setAttribute("aria-label","按主题筛选 "+title);
    if (symbol) b.prepend(icon(symbol));
    b.onclick=()=>run(b,callback);
    return b;
  }
  function controls(...items) {return group("controls",...items);}
  function more(title,...children) {
    const node=element("details");
    node.append(element("summary",title),...children);
    return node;
  }
  function input(id,value="",type="text",limit=100) {
    const node=element("input");
    node.id=id; node.autocomplete="off"; node.type=type; node.value=value || ""; node.maxLength=limit;
    return node;
  }
  function select(id,options,value="") {
    const node=element("select");
    node.id=id;
    for (const [k,v] of Object.entries(options)) node.append(new Option(v,k));
    if (Object.hasOwn(options,value)) node.value=value;
    return node;
  }
  function formField(label,control) {
    const item=element("label",label,"form-field");
    item.htmlFor=control.id;
    return group("entry-field",item,control);
  }
  function check(id,title,value) {
    const box=input(id,"","checkbox");
    box.checked=!!value;
    const label=element("label",null,"toggle");
    label.append(box,title);
    return label;
  }
  function form(title,action,...contents) {
    const node=element("form");
    node.autocomplete="off";
    const b=element("button",title,"primary");
    b.type="submit";
    node.onsubmit=event=>{event.preventDefault();run(b,action);};
    node.append(...contents,group("sheet-actions",button("取消",closeSheet),b));
    return node;
  }
  function heading(title,subtitle,...buttons) {
    return group("headline",group("",element("h1",title),text(subtitle)),controls(...buttons));
  }
  function blank(title,description,svg,...buttons) {
    return group("blank",group("blank-symbol",icon(svg)),element("h2",title),text(description),controls(...buttons));
  }
  function closeSheet() {
    panelTicket++;
    if ($("#inspector").open) $("#inspector").close();
    $("#sheet-body").replaceChildren();
    $("#sheet-title").textContent="";
    $("#sheet-notice").hidden=true;
  }
  function sheet(title,...contents) {
    const modal=$("#inspector");
    panelTicket++;
    $("#sheet-notice").hidden=true;
    $("#sheet-title").textContent=title;
    $("#sheet-body").replaceChildren(...contents);
    if (!modal.open) modal.showModal();
    modal.scrollTop=0;
    $("#dismiss").focus({preventScroll:true});
  }
  function clear() {
    BriefDesk.stop();
    insights.clear();
    active=false;
    revision++;
    clearTimeout(monitor);
    closeSheet();
    $("#sections").hidden=$("#desk").hidden=true;
    $("#page-body").replaceChildren();
    $("#confirm-body").textContent="";
    $("#notice").hidden=true;
    $("#notice").textContent=$("#sheet-notice").textContent="";
    document.title="拾知 · 个人助手";
    projects=[]; filters={}; offset=0; currentPage="";
  }
  async function open() {
    active=true;
    $("#sections").hidden=false;
    $("#dismiss").onclick=closeSheet;
    $("#inspector").oncancel=e=>{e.preventDefault();closeSheet();};
    demonstration=(await api("workspace")).demonstration;
    $("#demo-banner").hidden=!demonstration;
    $("a[href='#models']").hidden=demonstration;
    await navigate();
  }
  function go(page) {
    if (location.hash==="#"+page) return navigate();
    location.hash=page;
  }
  async function navigate() {
    if (!active) return;
    closeSheet();
    BriefDesk.stop();
    const key=location.hash.slice(1);
    currentPage=Object.hasOwn(titles,key) && !(demonstration && key==="models") ? key : "library";
    $("#work").hidden=currentPage!=="models";
    $("#desk").hidden=currentPage==="models";
    document.title="拾知 · "+titles[currentPage];
    for (const link of document.querySelectorAll("#sections a")){
      if (link.hash==="#"+(insights.pages[currentPage]?"news":currentPage)) link.setAttribute("aria-current","page");
      else link.removeAttribute("aria-current");
    }
    window.scrollTo(0,0);
    $("#page-body").replaceChildren();
    await refresh();
  }
  window.addEventListener("hashchange",()=>run(null,navigate));
  async function refresh() {
    clearTimeout(monitor);
    const ticket=++revision;
    if (!active || currentPage==="models") return;
    if (currentPage==="briefs") return BriefDesk.open($("#page-body"));
    const [schedule,content]=await Promise.all([
      api("projects"), currentPage==="library" ? api("library?"+new URLSearchParams({...filters,offset,limit:pageSize}))
        : currentPage==="sources" ? api("sources") : null,
    ]);
    if (ticket!==revision) return;
    projects=schedule.projects;
    buckets.upcoming="未来 "+schedule.horizon_days+" 天";
    if(insights.pages[currentPage])return insights.open(currentPage,projects,()=>active&&ticket===revision,demonstration);
    if (currentPage==="library" && offset>=content.total && offset) {
      offset=Math.max(0,offset-pageSize);
      return refresh();
    }
    if (currentPage==="library") renderLibrary(content);
    if (currentPage==="projects") renderProjects(schedule);
    if (currentPage==="sources") renderSources(content);
  }
  async function search(next={}) {
    filters=Object.fromEntries(Object.entries(next).filter(([,value])=>value));
    offset=0;
    if (currentPage!=="library") return go("library");
    const pane=$("#page-body");
    pane.inert=true;
    try {
      await refresh();
    } finally {
      pane.inert=false;
    }
  }
  function renderLibrary(data) {
    const title=heading("资料库","找回研究问答、竞品分析和调研报告。",button("来源管理",()=>go("sources"),"secondary","sources-icon"),
      demonstration ? button("核对项目进度",()=>go("projects"),"primary","projects-icon") : button("导入报告",importReport,"primary","upload-icon"));
    const q=input("query",filters.q,"search",140);
    q.placeholder="搜索概念或资料，例如「什么是 RAG」";
    q.setAttribute("aria-label","搜索资料");
    const source=select("filter-source",{"":"全部来源",...origins},filters.source);
    const project=select("filter-project",{"":"全部项目",...Object.fromEntries(projects.filter(r=>r.state!=="candidate").map(r=>[r.id,r.name]))},filters.project_id);
    source.setAttribute("aria-label","按来源筛选"); project.setAttribute("aria-label","按项目筛选");
    const submit=element("button","搜索","primary");submit.prepend(icon("find"));
    const lookup=element("form",null,"lookup");
    const favorite=check("filter-favorite","只看收藏",filters.favorite);
    const missing=check("filter-missing","仅问题",filters.missing);
    function apply(extra={}) {
      return search({...filters,q:q.value.trim(),source:source.value,project_id:project.value,
        favorite:$("#filter-favorite").checked,missing:$("#filter-missing").checked,...extra});
    }
    lookup.onsubmit=e=>{e.preventDefault();run(submit,()=>apply());};
    lookup.append(q,source,project,submit);
    for (const control of [source,project,favorite,missing]) control.onchange=()=>run(null,()=>apply());
    const typeRow=group("type-row");
    for (const [value,label] of Object.entries({"":"全部",...formats})){
      const b=button(label,()=>apply({category:value,missing:value==="question" && $("#filter-missing").checked}),"filter-tab");
      b.setAttribute("aria-pressed",String((filters.category||"")===value));typeRow.append(b);
    }
    const options=controls(favorite,missing);
    if (Object.keys(filters).length) options.append(button("清除筛选",()=>{q.value="";source.value="";project.value="";$("#filter-favorite").checked=$("#filter-missing").checked=false;return search();},"text"));
    const list=group("panel library-list",lookup,group("line filter-row",typeRow,options));
    const status=group("list-summary",small("共 "+data.total+" 条资料"));
    if (filters.tag) status.append(button(filters.tag+" ×",()=>apply({tag:""}),"tag selected"));
    list.append(status);
    if (!data.items.length) {
      list.append(Object.keys(filters).length ? blank("没有找到匹配资料","清除筛选条件，或换一个关键词。","find",
          button("查看全部",()=>search())) :
        blank("从一份报告开始","可以先导入一个文件，或单独开启你想收集的来源。","library-icon",
          button("选择文件",importReport,"primary"),button("选择来源",()=>go("sources"))));
    }
    for (const row of data.items) list.append(libraryRow(row));
    if (offset || data.total>pageSize){
      const prev=button("上一页",()=>{offset-=pageSize;return refresh();});
      prev.disabled=!offset;
      const next=button("下一页",()=>{offset+=pageSize;return refresh();});
      next.disabled=offset+pageSize>=data.total;
      list.append(group("line pagination",prev,small("第 "+(1+offset/pageSize)+" 页"),next));
    }
    const tags=group("tag-cloud");
    for (const tag of data.available_tags) tags.append(button(tag,()=>apply({tag:tag===filters.tag ? "" : tag}),
      "tag"+(filters.tag===tag?" selected":"")));
    if (!data.available_tags.length) tags.append(text("收录后可按主题筛选。","hint"));
    const tracked=group("panel tracked",group("line",element("h2","跟进项目"),button("管理",()=>go("projects"),"text")));
    const activeProjects=projects.filter(r=>r.state==="active");
    if (!activeProjects.length) tracked.append(text("先选择要跟进的项目，再关联资料。","hint"));
    for (const p of activeProjects.slice(0,6)){
      const b=button(p.name,()=>apply({project_id:p.id}),"project-filter");
      b.append(small(p.linked+" 条"));tracked.append(b);
    }
    const side=group("column",group("panel",element("h2","知识库收藏"),text("查看已保存的资讯、方法与项目关联。","hint"),button("我的资讯与方法",()=>insights.savedFor(filters.project_id),"text","bookmark")),group("panel",element("h2","按主题查找"),tags),tracked,
      group("note",icon("lock"),element("span","资料保存在本机。移除后原文件仍在原处。")));
    $("#page-body").replaceChildren(title,group("desk-grid",list,side));
  }
  function libraryRow(row) {
    const kind=badge(formats[row.category],row.category);
    const meta=controls(kind,small(sourceSummary(row)),small(formatTime(row.published_at)));
    if (row.missing) meta.append(badge("仅问题","warning"));
    if (row.corrected) meta.append(badge("已修订"));
    if (row.related.length) meta.append(badge((row.related.length+1)+" 条一组"));
    const save=button("",()=>toggleSave(row),"bookmark"+(row.favorite?" marked":""),"bookmark");
    save.title=row.favorite?"取消收藏":"收藏";save.setAttribute("aria-label",save.title);
    const title=button(row.title,()=>entryDetail(row.id),"entry-title");
    const summary=text(row.excerpt || gaps[row.missing] || "无可用正文","snippet");
    const tags=group("inline-tags");
    for (const tag of row.tags.slice(0,5)) tags.append(button(tag,()=>search({...filters,tag}),"tag"));
    for (const pid of row.project_ids) tags.append(button(idOf(pid),()=>search({project_id:pid}),"tag project-tag","projects-icon"));
    return group("library-row",group("line",meta,save),title,summary,tags);
  }
  async function toggleSave(row,inSheet=false) {
    const next=await api("library/"+row.id,"PATCH",{...consent(row),favorite:!row.favorite});
    if (inSheet) await entryDetail(next.id);
    await refresh();
  }

  function importReport() {
    if (demonstration) throw new Error("虚构体验使用预置材料，导入功能在个人模式中开放。");
    const picker=input("report-file","","file");
    picker.accept=".docx,.pdf,.md,.markdown,.txt,.html,.htm,.csv"; picker.required=true;
    const kind=select("report-type",{"":"根据内容分类",competitor:formats.competitor,investigation:formats.investigation,report:formats.report});
    sheet("导入报告",form("导入本机",async()=>{
      const file=picker.files[0];
      if (!file || !file.size) throw new Error("请选择有内容的报告。");
      if (file.size>5*1024*1024) throw new Error("请选择 5 MB 以内的报告。");
      const ticket=panelTicket;
      const content=await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(String(reader.result).split(",")[1]);
        reader.onerror=()=>reject(new Error("读取失败，请重新选择。"));
        reader.readAsDataURL(file);
      });
      if (ticket!==panelTicket) return;
      const result=await api("library/import","POST",{filename:file.name,content,category:kind.value||null,confirm:true});
      closeSheet();
      await search();
      if (result.entry) await entryDetail(result.entry.id);
      notify(resultNames[result.action]);
    },text("只将这一个文件的文字保存在拾知里。再次导入同名文件会保留先前版本。","lead"),
      formField("报告文件",picker),text("单份不超过 5 MB，支持可选中文字的 PDF、DOCX、Markdown、TXT、HTML 和 CSV。","hint"),
      formField("报告类型",kind)));
  }
  function entryMeta(row) {
    const meta=controls(badge(formats[row.category],row.category),small(sourceSummary(row)),small(stamp(row.published_at)));
    if (row.corrected) meta.append(badge("已修订","ready"));
    return meta;
  }
  async function entryDetail(id,history=null) {
    const ticket=++panelTicket;
    const row=await api("library/"+id);
    if (ticket!==panelTicket) return;
    const head=group("detail-lead",entryMeta(row),element("h2",row.title,"document-title"));
    const tags=group("inline-tags",...row.tags.map(tag=>element("span",tag,"tag")));
    const content=row.body ? element("div",row.body,"paper-text") :
      text((gaps[row.missing]||"没有可靠回答")+"。这条记录可以检索，暂时不能用来证明结论。","alert");
    const editionList=group("edition-list");
    const versions=more("查看原文和修订记录（"+row.versions.length+(row.has_earlier?"+":"")+"）",editionList);
    const route="library/"+id+"/versions";
    let lookup=0;
    async function showVersions(cursors) {
      const request=++lookup, before=cursors.at(-1);
      const page=before?await api(route+"?before="+before):row;
      if (request!==lookup || !editionList.isConnected) return;
      if (page.id!==id || page.version!==row.version || (before && !page.versions.length)) {
        editionList.replaceChildren(button("资料已变化，重新读取",()=>entryDetail(id)));
        return;
      }
      editionList.replaceChildren();
      if (before) editionList.append(button("较新记录",()=>showVersions(cursors.slice(0,-1))));
      if (page.has_earlier) editionList.append(button("更早记录",()=>showVersions([...cursors,page.versions.at(-1).id])));
      for (const item of page.versions) {
        const btn=button(reasons[item.reason]+" · "+stamp(item.observed_at),async()=>{
          const token=++lookup;
          const data=await api(route+"/"+item.id);
          if (token!==lookup || !editionList.isConnected || data.id!==item.id) return;
          sheet("查看历史版本",element("h2",data.title,"document-title"),small(stamp(data.observed_at)),
            element("div",data.body || "这一版只有问题。","paper-text"),
            button("返回资料",()=>entryDetail(id,{version:row.version,cursors})));
        },"version-button");
        btn.append(icon("arrow")); editionList.append(btn);
      }
    }
    const trace=group("trace-list");
    for (const item of row.sources) {
      trace.append(group("trace",element("strong",item.locator),small(stamp(item.observed_at)+(item.size?" · "+Math.ceil(item.size/1024)+" KB":""))));
    }
    const links=group("inline-tags");
    for (const pid of row.project_ids) {
      links.append(button(idOf(pid)+" ×",()=>changeLink(row,pid,false),"tag project-tag"));
    }
    const options=projects.filter(p=>p.state==="active"&&!row.project_ids.includes(p.id));
    if (options.length) {
      const selector=select("link-project",{"":"选择跟进项目",...Object.fromEntries(options.map(p=>[p.id,p.name]))});
      selector.setAttribute("aria-label","选择跟进项目");
      links.append(group("select-pair",selector,button("关联",()=>changeLink(row,selector.value,true))));
    } else if (!row.project_ids.length) links.append(button("先选择要跟进的项目",()=>go("projects"),"text","projects-icon"));
    const additional=group("relations");
    if (row.related.length){
      additional.append(section("同组资料"));
      for (const key of row.related) {
        const b=button("查看同组资料",()=>entryDetail(key),"version-button");
        additional.append(b);
        run(null,async()=>{const other=await api("library/"+key); b.textContent=other.title;});
      }
    }
    const tools=controls(button("修订资料",()=>editEntry(row),"secondary","edit-icon"),
      button(row.favorite?"取消收藏":"收藏",()=>toggleSave(row,true),"secondary","bookmark"),
      button(row.group_id?"拆出这条":"合并显示",()=>manageGroup(row)));
    const del=button("移除资料",async()=>{
      const impact=row.sources.some(s=>s.source==="grok_daily")?"仅源自这份日报的资讯、收藏和你整理的方法也会移除。":"";
      if (!await ask("移除这条资料","将移除拾知中的正文、所有版本及项目关联。"+impact+"原文件不动，后续同步也会跳过这条资料。此操作无法撤销。","确认移除")) return;
      await api("library/"+row.id,"DELETE",consent(row));closeSheet();await refresh();notify("已移除，原文件未改变。");
    },"text danger");
    sheet("资料详情",head,tags,content,section("关联项目"),links,section("原始出处"),trace,
      versions,additional,
      group("line detail-actions",tools,del));
    versions.open=!!history;
    await showVersions(history?.version===row.version?history.cursors:[]);
  }
  async function changeLink(row,projectId,linked) {
    if (!projectId) throw new Error("请选择一个跟进项目。");
    if (!await ask(linked?"关联项目":"解除关联",row.title+"\n"+idOf(projectId)+"\n只调整归属，不会开通项目进度读取。",linked?"确认关联":"解除关联"))return;
    await api("library/"+row.id+"/project","PUT",{...consent(row),project_id:projectId,linked});
    await entryDetail(row.id); await refresh();
  }
  function editEntry(row) {
    const name=input("edit-title",row.title,"text",300);name.required=true;
    const content=element("textarea");content.id="edit-body";content.maxLength=120000;content.value=row.body;
    content.rows=8;
    const kind=select("edit-category",{competitor:formats.competitor,investigation:formats.investigation,report:formats.report},row.category);
    const labels=input("edit-tags",row.tags.join("，"),"text",550);
    const fields=[formField("标题",name),formField(row.category==="question"?"回答":"正文",content),
      formField("主题，用逗号分开",labels)];
    if(row.category!=="question") fields.push(formField("报告类型",kind));
    sheet("修订资料",form("保存修订",async()=>{
      const patch={};
      if (name.value.trim()!==row.title) patch.title=name.value.trim();
      if (content.value.trim()!==row.body) patch.body=content.value.trim();
      const tags=labels.value.split(/[,，]/).map(v=>v.trim()).filter(Boolean);
      if (JSON.stringify(tags)!==JSON.stringify(row.tags)) patch.tags=tags;
      if (row.category!=="question" && kind.value!==row.category) patch.category=kind.value;
      if (!Object.keys(patch).length) return entryDetail(row.id);
      await api("library/"+row.id,"PATCH",{...consent(row),...patch});
      await entryDetail(row.id);await refresh();
    },text("以后同步时，改过的字段沿用你的修订。新原文仍可在版本记录中查看。","lead"),...fields));
  }
  async function manageGroup(row) {
    const save=async other=>{
      const values=other ? {other_id:other.id,other_version:other.version} : {};
      await api("library/"+row.id+"/group","PUT",{...consent(row),...values});
      await entryDetail(row.id);await refresh();
    };
    if (row.group_id) {
      if (await ask("拆出这条资料",row.title+" 将重新单独显示。","确认拆出")) await save(null);
      return;
    }
    const q=input("group-query");
    q.placeholder="搜索另一条资料";
    const list=group("related-options");
    async function lookup(){
      const data=await api("library?"+new URLSearchParams({q:q.value.trim(),limit:25}));
      const results=data.items.filter(item=>item.id!==row.id);
      list.replaceChildren();
      if (!results.length) list.append(text("没找到其他资料。","hint"));
      for (const item of results){
        const b=button(item.title,async()=>{
          if (await ask("把两条资料放到一组",row.title+"\n"+item.title+"\n保留各自的原文和修订，可以随时拆开。","确认合并")) await save(item);
        },"version-button");
        b.append(icon("plus"));list.append(b);
      }
    }
    const searchForm=element("form",null,"select-pair");
    searchForm.append(q,element("button","搜索","secondary"));
    searchForm.onsubmit=e=>{e.preventDefault();run(null,lookup);};
    sheet("合并显示",text("选择另一条资料，合并后列表只显示一条。","lead"),searchForm,list);
    await lookup();
  }

  function renderProjects(data) {
    const title=heading("项目跟进","上海时间 "+data.today+" · 日程只展示已确认的下一步和截止日。",
      button("管理进度来源",()=>go("sources"),"secondary","sources-icon"),
      button("建立项目",()=>projectEditor(),"primary","plus"));
    const activeRows=projects.filter(p=>p.state==="active");
    const main=group("panel schedule",group("line",element("h2","今日安排"),small(activeRows.length+" 个跟进项目")));
    for (const [bucket,name] of Object.entries(buckets)){
      const rows=activeRows.filter(p=>p.bucket===bucket);
      if(!rows.length) continue;
      const items=group("date-group",group("bucket-name "+bucket,icon("date-icon"),element("strong",name)));
      for (const row of rows){
        const name=button(row.name,()=>projectDetail(row.id),"entry-title");
        const meta=controls(badge(row.stage||"阶段待补充"),small(row.linked+" 条关联资料"));
        if(row.pending) meta.append(badge(row.pending+" 条待核对","warning"));
        const info=group("schedule-info",meta,name,text(row.next_step||"下一步待补充","next-step"));
        const time=group("due "+bucket,element("strong",row.due||"待补充"),small("截止日"));
        items.append(group("schedule-row",info,time,button("查看",()=>projectDetail(row.id),"text","arrow")));
      }
      main.append(items);
    }
    if (!activeRows.length) main.append(blank("还没有跟进项目","从候选里选择，或手动建立一个项目。","projects-icon",
      button("建立第一个项目",()=>projectEditor(),"primary")));
    const pending=group("panel pending",element("h2","待核对进度"));
    const changes=activeRows.filter(p=>p.pending);
    if (!changes.length) pending.append(text("发现改期或新进度时，可以在这里核对。","hint"));
    for (const item of changes){
      const b=button(item.name,()=>projectDetail(item.id),"project-filter");
      b.append(badge(item.pending+" 条","warning"));pending.append(b);
    }
    const side=group("column",pending);
    for (const phase of ["candidate","paused","completed"]){
      const items=projects.filter(p=>p.state===phase);
      if(!items.length && phase!=="candidate")continue;
      const panel=group("panel",group("line",element("h2",phase==="candidate"?"候选项目":phases[phase]),small(items.length+" 个")));
      if(phase==="candidate") panel.append(text("选择跟进后才会进入日程。","hint"));
      for (const row of items) {
        const detail=button(row.name,()=>projectDetail(row.id),"side-name");
        const action=phase==="candidate" ? button("跟进",()=>projectEditor(row,true),"text") :
          button("查看",()=>projectDetail(row.id),"text");
        panel.append(group("line candidate",detail,action));
      }
      side.append(panel);
    }
    $("#page-body").replaceChildren(title,group("desk-grid",main,side));
  }
  function projectEditor(row=null,activate=false,change=null) {
    const values={...row,...change?.fields};
    const name=input("project-name",values.name);
    name.required=true;
    const stage=input("project-stage",values.stage,"text",140);
    const next=input("project-next",values.next_step,"text",800);
    const due=input("project-due",values.due,"date");
    const risk=input("project-risk",values.risk,"text",500);
    const mode=select("project-state",{candidate:"先放入候选",active:"现在跟进"},"candidate");
    const fields=[];
    if (!change) fields.push(formField("项目名",name));
    if (!row) fields.push(formField("跟进方式",mode));
    fields.push(group("paired-fields",formField("当前阶段",stage),formField("截止日，可留空",due)),
      formField("下一步",next),formField("已知风险",risk));
    const title=change?"编辑后采纳":activate?"确认跟进":row?"编辑项目":"建立项目";
    const submit=change?"确认采纳":activate?"确认跟进":"保存项目";
    sheet(title,form(submit,async()=>{
      const incoming={stage:stage.value.trim(),next_step:next.value.trim(),due:due.value||null,risk:risk.value.trim()};
      const progress=Object.fromEntries(Object.entries(incoming).filter(([k,v])=>{
        if(change && Object.hasOwn(change.fields,k))return true;
        return row ? row[k]!==v : v;
      }));
      let result;
      if (change) {
        if(!await ask("更新已确认的项目进度",changeText(row,progress),"确认更新"))return;
        result=await review(row,change,"edit",progress);
      } else if(row) {
        const patch={...consent(row),progress};
        if (name.value.trim()!==row.name) patch.name=name.value.trim();
        if (activate) patch.state="active";
        result=await api("projects/"+row.id,"PATCH",patch);
      } else {
        result=await api("projects","POST",{confirm:true,name:name.value.trim(),follow:mode.value==="active",...progress});
      }
      await refresh();await projectDetail(result.id);
    },text(change?"已填入建议值，可在采纳前修改。":"没有明确期限时留空。跟进项目不会自动开启任何文件读取。","lead"),...fields));
  }
  function changeText(row,fields) {
    return [row.name,...Object.entries(fields).map(([k,v])=>fieldNames[k]+"　"+(row[k]||"待补充")+" → "+(v||"待补充"))].join("\n");
  }
  function review(row,change,action,progress=null) {
    return api("changes/"+change.id+"/review","POST",{...consent(change),project_version:row.version,action,progress});
  }
  async function makeDecision(row,change,action) {
    const ignore=action==="ignore";
    const title=ignore?"忽略这条建议":"采纳这条进度";
    if (!await ask(title,ignore?"会保留项目当前的阶段、下一步和截止日。":changeText(row,change.fields),
        ignore?"确认忽略":"确认采纳"))return;
    await review(row,change,action);await refresh();await projectDetail(row.id);
  }
  function proposal(row,change) {
    const card=group("proposal",group("line",element("strong","进度有变化"),badge("等待你核对","warning")));
    const diff=group("diff",small("字段"),small("已确认"),small("新建议"));
    for (const [k,v] of Object.entries(change.fields)) {
      diff.append(small(fieldNames[k]),element("span",row[k]||"待补充"),element("strong",v||"待补充"));
    }
    card.append(diff);
    for (const e of change.evidence) card.append(text(sourceNames[e.kind]+" · "+obs(e),"evidence"));
    card.append(controls(button("采纳",()=>makeDecision(row,change,"accept"),"primary"),
      button("编辑后采纳",()=>projectEditor(row,false,change)),button("忽略",()=>makeDecision(row,change,"ignore"),"text")));
    return card;
  }
  async function setPhase(row,state) {
    const choice={completed:"标记完成",paused:"暂停跟进",active:"恢复跟进"}[state];
    if (!await ask(choice,state==="active"?"项目将回到日程。进度来源需另行启用。":
      "项目将从日程中移出，相关的进度读取会暂停。历史和资料仍保留。",choice)) return;
    await api("projects/"+row.id,"PATCH",{...consent(row),state});await refresh();await projectDetail(row.id);
  }
  async function projectDetail(id) {
    const ticket=++panelTicket;
    const row=await api("projects/"+id);
    if (ticket!==panelTicket) return;
    const chosen=row.state==="active", candidate=row.state==="candidate";
    const content=group("project-detail",controls(badge(phases[row.state],chosen?"ready":""),small(stamp(row.updated_at)+" 更新")),
      element("h2",row.name,"document-title"));
    const fields=group("confirmed-fields");
    for (const [k,v] of Object.entries(fieldNames)) {
      const values=group("field-value",small(v),element("strong",row[k]||"待补充"));
      if(row.provenance[k]?.length) values.append(more("查看依据",...row.provenance[k].map(e=>text(obs(e)))));
      fields.append(values);
    }
    content.append(fields);
    if (chosen && row.changes.length) {
      content.append(section("待核对 · 确认前沿用当前安排"));
      for (const change of row.changes) content.append(proposal(row,change));
    }
    if (chosen){
      content.append(section("资料和进度"),controls(
        button("关联资料 "+row.linked+" 条",()=>{closeSheet();return search({project_id:id});},"secondary","library-icon"),
        ...(demonstration ? [button("查看示例来源",()=>go("sources"))] : [button("选择进度文件",()=>addSource("progress_file",id)),
        button("添加投递目录",()=>addSource("progress_drop",id))])));
    }
    const history=group("event-list");
    for (const event of row.events){
      const block=group("event",group("line",element("strong",actions[event.action]||"进度记录"),small(stamp(event.created_at))));
      if (event.previous) {
        for (const [k,label] of Object.entries({name:"项目名",...fieldNames})) {
          if (event.current[k]!==event.previous[k]) block.append(text(label+"　"+(event.previous[k]||"待补充")+" → "+(event.current[k]||"待补充")));
        }
      }
      for (const ev of event.evidence) block.append(text(obs(ev),"evidence"));
      history.append(block);
    }
    content.append(more("查看变更历史（"+row.events.length+"）",history));
    if(!candidate)content.append(button("查看此项目的资讯和方法",()=>{closeSheet();return insights.savedFor(row.id);},"text","bookmark"));
    const buttons=controls();
    if (candidate) buttons.append(button("选择跟进",()=>projectEditor(row,true),"primary"));
    else if (chosen) buttons.append(button("编辑项目",()=>projectEditor(row),"primary","edit-icon"),
       button("暂停跟进",()=>setPhase(row,"paused")),button("标记完成",()=>setPhase(row,"completed")));
    else buttons.append(button("恢复跟进",()=>setPhase(row,"active"),"primary"));
    content.append(group("detail-actions",buttons));
    sheet("项目详情",content);
  }

  const dailySource=kind=>["grok_daily","grok_file","grok_folder"].includes(kind);
  const descriptions={
    grok_file:"只查看选中的 Grok Bot 本地日报文件。支持 Markdown、TXT、JSON 和 JSONL。可用固定文件名每天覆盖。",
    grok_folder:"只检查专用文件夹第一层的 Markdown、TXT 和 JSON 类文件。请让 Grok Bot 在日报标题写明日期和「每日资讯」。",
    grok_daily:"检查 Grok Bot 本地对话缓存中可识别的完整日报。会在本机筛选缓存中的消息，只收日报。若只想读取一个文件，请选「Grok Bot 日报文件」。",
    orca:"读取这台 Mac 上已建立索引的历史会话，筛选研究问答。未建索引、截断和无法配对的记录可能缺失。",
    grok:"读取这台 Mac 上可识别的对话缓存，按请求编号配对。云端历史和未缓存内容不在读取范围内。",
    orca_export:"只读你选择的 JSON 或 JSONL 文件。每条消息应有会话、角色、时间、正文，建议提供请求编号。",
    grok_export:"只读你选择的 JSON 或 JSONL 文件。问题与回答使用相同请求编号，没有编号时保留为仅问题。",
    reports:"只读该文件夹第一层的报告。支持文字 PDF、DOCX、Markdown、TXT、HTML 和 CSV。请选择专用文件夹。",
    progress_file:"为选中的 Orca 项目指定一个 Markdown、TXT 或 JSON 进度文件。若有「当前阶段」等章节，只取当前部分。任何变化都由你确认。",
    progress_drop:"只读专用目录第一层的进度文件。由原工具自行投递。本机不会替你设置其他工具的定时任务。"
  };
  function addSource(kind,projectId="") {
    if (demonstration) throw new Error("虚构体验只使用已准备的来源。");
    const native=["orca","grok","grok_daily"].includes(kind);
    const daily=dailySource(kind);
    const dir=["reports","progress_drop","grok_folder"].includes(kind);
    const progress=kind.startsWith("progress");
    const path=input("source-path","","text",1024);
    path.placeholder="点击右侧选择，或粘贴本机绝对路径";
    const candidates=projects.filter(p=>p.state==="active");
    const project=select("source-project",{"":"请选择项目",...Object.fromEntries(candidates.map(p=>[p.id,p.name]))},projectId);
    const automatic=check("source-auto","拾知运行时，每 5 分钟自动检查一次",false);
    const fields=[text(descriptions[kind],"lead")];
    if (progress) {
      if (!candidates.length){
        sheet(sourceNames[kind],text("请先在项目跟进中选择要跟进的项目。","lead"),
          button("前往项目跟进",()=>go("projects"),"primary"));return;
      }
      project.required=true;fields.push(formField("跟进项目",project));
    }
    if (!native) {
      const choose=button(dir?"选择文件夹":"选择文件",async()=>{
        const result=await api("sources/pick","POST",{kind});
        path.value=result.location;
      });
      path.required=true;
      const label=element("label",dir?"专用文件夹":"文件位置","form-field");
      label.htmlFor=path.id;
      fields.push(label,group("select-pair location",path,choose));
    }
    if(daily){
      fields.push(dailyGuide(),switchRow(false,async()=>{
        let location=path.value.trim();
        if(!native&&!location){
          location=(await api("sources/pick","POST",{kind})).location;
          path.value=location;
        }
        await api("sources","POST",{confirm:true,kind,location,automatic:true});
        closeSheet();await refresh();notify("已开启，之后不再每天询问。");
      },sourceNames[kind]));
      sheet(sourceNames[kind],...fields);
      return;
    }
    if(progress) {
      const sample=element("pre");
      const updateSample=()=>{sample.textContent="项目名称："+(project.value?idOf(project.value):"项目甲")+"\n当前阶段：样本验证\n下一步：回访 3 位参与者\n截止日：2026-12-27\n风险：两份反馈未收齐";};
      project.onchange=updateSample;
      updateSample();
      fields.push(more("查看进度文件示例",sample,
        text("项目名须匹配。保留需要更新的字段即可。用 YYYY-MM-DD 表示日期。")));
    }
    fields.push(automatic,group("note",icon("lock"),element("span","结果保存在当前本机资料库。暂停后停止收集，已收录的内容可以单独移除。")));
    sheet("添加"+sourceNames[kind],form("确认范围",async()=>{
      const auto=byId("source-auto").checked;
      const location=path.value.trim();
      const project_id=progress ? project.value : null;
      const scope=[sourceNames[kind],progress?idOf(project_id):"",native?descriptions[kind]:location,
        auto?"现在同步，之后每 5 分钟自动检查。":"只同步一次，以后点「立即同步」才会再读取。","不调用模型，不向外发送资料。"].filter(Boolean).join("\n");
      if (!await ask("允许读取这个来源",scope,"允许并同步")) return;
      const source=await api("sources","POST",{confirm:true,kind,location,project_id,automatic:auto});
      closeSheet();
      if(currentPage!=="sources") go("sources");
      await sync(source);
    },...fields));
  }
  async function sync(row) {
    try {await api("sources/"+row.id+"/sync","POST",consent(row));}
    finally {await refresh();}
  }
  async function adjust(row,enabled,automatic=false) {
    const mode=!enabled?"暂停读取":!row.enabled?"恢复读取":automatic?"开启自动检查":"改为手动同步";
    if (!await ask(mode,[row.label,row.location,
      !enabled?"正在同步的任务将停止，已收录资料仍在本机。":
      automatic?(dailySource(row.kind)?"运行时每天上海时间 09:00 检查本地日报。":"拾知运行时每 5 分钟检查一次。"):"只在点击「立即同步」时读取。"].filter(Boolean).join("\n"),mode))return;
    await api("sources/"+row.id,"PATCH",{...consent(row),enabled,automatic});
    await refresh();
  }
  const busy = row=>["running","queued"].includes(row.recent?.state);
  function dailyGuide(){
    return more("日报格式与补查时间",text("拾知运行期间每天 09:00 读取。未收到当日结果会在 09:10、09:30、10:00 补查。休眠后重新打开可补读。"),
      element("pre","# Grok Bot 每日资讯 · 2026-12-23\n- 【官方发布】弦音 2.0｜增加实时字幕｜2026-12-22｜https://release.example/news\n- 【网评】弦音 2.0｜地铁里漏字｜https://user.example/post"));
  }
  function switchRow(on,toggle,name){
    const control=button("",toggle,"daily-switch");
    control.setAttribute("role","switch");
    control.setAttribute("aria-label","每天 09:00 自动读取 · "+name);
    control.setAttribute("aria-checked",String(on));
    control.append(element("span",null,"switch-knob"));
    const state=group("line",element("strong","每天 09:00 自动读取"),controls(small(on?"已开启":"已关闭"),control));
    return group("daily-toggle",state,text("拾知运行时按上海时间检查。打开即持续授权，重启后仍有效，关闭就停止。","hint"));
  }
  function dailyControl(row){
    const on=row.enabled&&row.automatic;
    const name=row.location ? row.location.split("/").pop() : row.label;
    return switchRow(on,async()=>{
      await api("sources/"+row.id,"PATCH",{...consent(row),enabled:!on,automatic:!on});
      await refresh();notify(on?"已关闭，停止读取此位置。":"已开启，之后不再每天询问。");
    },name);
  }
  function sourceCard(row) {
    const data=row.recent;
    const name=row.location ? row.location.split("/").pop() : row.label;
    const state=!row.enabled?"已暂停":data?runNames[data.state]:"等待同步";
    const status=!row.enabled?"":data?.state==="done"?"ready":data && !busy(row)?"warning":"";
    const head=group("line",element("h3",name),badge(state,status));
    const subtype=[row.location?row.label:"",row.project_id?idOf(row.project_id):"",
      !row.enabled?"停止读取":row.automatic?(dailySource(row.kind)?"每日 09:00 · 上海时间":"每 5 分钟检查"):"手动同步"].filter(Boolean);
    const card=group("source-card",head,small(subtype.join(" · ")));
    if(dailySource(row.kind)){
      card.classList.add("daily-grant");
      card.append(dailyControl(row));
    }
    if (data) {
      const stats=data.stats;
      const counts=group("summary-numbers");
      for (const [id,label] of Object.entries({added:row.project_id?"新建议":"新增",updated:"更新",duplicates:"重复",filtered:"过滤",
          missing:"仅问题",removed:"已移除",ignored:"跳过旧版",failed:"异常"})){
        if (stats[id])counts.append(small(label+" "+stats[id]));
      }
      if(!counts.children.length) counts.append(small(busy(row)?"正在检查本机资料…":data.state==="done"?"没有新内容":"本轮未新增资料"));
      card.append(counts);
      if(data.message && row.enabled)card.append(text(data.message,"alert"));
    }
    const last=small("上次完整同步　"+stamp(row.last_success));
    card.append(last,more("读取范围和时间",text(row.location||descriptions[row.kind]),
      text("最近尝试　"+stamp(row.last_attempt)),...(data?[text("本轮检查了 "+data.stats.checked+" 份文件或会话。")]:[])));
    if (row.enabled) {
      const start=button(busy(row)?"同步中":"立即同步",()=>sync(row),"secondary","refresh");start.disabled=busy(row);
      if(dailySource(row.kind)){
        card.append(controls(start,button("查看资讯",()=>go("news"),"text","arrow")),dailyGuide());
        return card;
      }
      card.append(controls(start,button(row.automatic?"改为手动":"开启自动检查",()=>adjust(row,true,!row.automatic),"text"),
        button("暂停",()=>adjust(row,false),"text danger")));
    } else if(!dailySource(row.kind)) {
      card.append(controls(button("恢复读取",()=>adjust(row,true))));
    }
    return card;
  }
  function renderSources(rows) {
    const authorized=rows.filter(row=>row.enabled).length;
    const title=heading("来源管理","所有来源默认关闭。每个位置单独授权，范围外的文件不会收录。",
      button("刷新状态",refresh,"secondary","refresh"));
    const main=group("panel grants",group("line",element("h2","已添加来源"),small(authorized+" 个已开启")));
    if (!rows.length)main.append(blank("尚未授权任何来源","可先单独导入一个报告，或选择右侧的读取范围。","sources-icon",
      button("去资料库",()=>go("library"))));
    for (const row of [...rows].sort((a,b)=>Number(dailySource(b.kind))-Number(dailySource(a.kind)))) main.append(sourceCard(row));
    const add=group("panel source-options",element("h2","添加来源"));
    if(demonstration) add.append(text("体验期间只使用示例，不能增加真实来源。","hint"));
    for(const [title,choices] of [["每日 09:00 · Grok Bot",["grok_file","grok_folder","grok_daily"]],["本机研究",["orca","grok"]],["手动导出",["orca_export","grok_export"]],
        ["Orca 项目与报告",["progress_file","progress_drop","reports"]]]){
      add.append(section(title));
      for (const kind of choices) {
        const exists=["orca","grok","grok_daily"].includes(kind)&&rows.some(s=>s.kind===kind);
        const b=button(sourceNames[kind],()=>addSource(kind),"source-option");
        b.id="add-"+kind;
        b.disabled=exists || demonstration;
        b.append(exists?small("已添加"):icon("plus"));add.append(b);
      }
    }
    const side=group("column",add,group("note",icon("shield"),element("span","授权只用于收集资料。任何进度变化都要由你确认。")));
    $("#page-body").replaceChildren(title,group("desk-grid",main,side));
    if (rows.some(busy)) monitor=setTimeout(()=>run(null,refresh),600);
  }
  const insights=createInsights({button,text,small,section,controls,more,input,select,formField,form,heading,blank,closeSheet,sheet,go,refresh,entryDetail,stamp,icon,dailyControl,addSource});
  return {open,clear};
})();
