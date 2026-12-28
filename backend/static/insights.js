"use strict";
// This inspection module receives only local DTOs. It never requests remote content.
function createInsights({button,text,small,section,controls,more,input,select,formField,form,heading,blank,closeSheet,sheet,go,refresh,entryDetail,stamp,icon,dailyControl,addSource}) {
  const pages={news:"版本与资讯",methods:"产品方法",saved:"知识库收藏",preferences:"阅读偏好"};
  const roles={announcement:"官方发布",benchmark:"独立评测",feedback:"个人反馈",practice:"产品方法",lead:"待核对线索"};
  const fieldNames={scope:"适用范围",task:"任务 / 场景",conditions:"条件",comparison:"比较对象",result:"结果",limitation:"局限"};
  const channels={official:"announcement",independent:"benchmark",community:"feedback"};
  const rolesOrder=["announcement","benchmark","feedback","practice","lead"];
  const action=(row)=>({version:row.version,confirm:true});
  let filters,selected,projects;
  function clear(){
    filters={news:{q:"",offset:0},methods:{q:""},saved:{q:"",offset:0,project_id:""}};
    selected={news:null,methods:null};
    projects=[];
  }
  clear();
  const line=(...nodes)=>group("line",...nodes);
  function link(url,name="打开原文 ↗"){
    if(!url) return small("原文链接缺失");
    let parsed;
    try{parsed=new URL(url);}catch{return small("原文链接不可用");}
    if(parsed.hostname.endsWith(".example"))return small("虚构原文 · 见日报");
    if(parsed.protocol!=="https:"||parsed.username||parsed.password)return small("链接不可用");
    const a=element("a",name,"external");
    a.rel="noopener noreferrer nofollow";a.target="_blank";a.referrerPolicy="no-referrer";
    a.href=url;
    return a;
  }
  function area(id,value,rows=4){
    const node=element("textarea");node.id=id;node.rows=rows;node.maxLength=1200;
    node.value=value||"";node.required=true;return node;
  }
  function picker(id,value,all=false){
    const list=projects.filter(p=>p.state==="active"||(all&&p.state!=="candidate")||p.id===value);
    return select(id,{"":all?"全部项目":"暂不关联",...Object.fromEntries(list.map(p=>[p.id,p.name]))},value);
  }
  function savedFor(id=""){
    filters.saved={q:"",offset:0,project_id:id||""};
    return go("saved");
  }
  function tabs(page){
    const bar=group("insight-tabs");
    for(const [key,title] of Object.entries(pages)){
      const b=button(title,()=>go(key),"filter-tab");
      b.setAttribute("aria-pressed",String(key===page));bar.append(b);
    }
    return bar;
  }
  function search(page,placeholder,extra){
    const form=element("form",null,"insight-search");
    const q=input(page+"-query",filters[page].q,"search",140);
    q.placeholder=placeholder; q.setAttribute("aria-label","搜索"+pages[page]);
    const submit=element("button","查找","primary");submit.prepend(icon("find"));
    const choose=async(value)=>{
      filters[page].q=value.trim();
      if("offset" in filters[page])filters[page].offset=0;
      selected[page]=null;
      if(extra)filters[page].project_id=extra.value;
      await refresh();
    };
    form.onsubmit=ev=>{ev.preventDefault();run(submit,()=>choose(q.value));};
    form.append(q);
    if(extra){
      extra.setAttribute("aria-label","按项目筛选收藏");
      extra.onchange=()=>run(null,()=>choose(q.value));form.append(extra);
    }
    form.append(submit);
    if(filters[page].q)form.append(button("清除",()=>choose(""),"text"));
    return form;
  }
  function pager(page,total,step){
    const {offset}=filters[page];
    if(!offset && total<=step)return [];
    const move=delta=>{filters[page].offset=Math.max(0,offset+delta);selected[page]=null;return refresh();};
    const prev=button("上一页",()=>move(-step),"text");
    const next=button("下一页",()=>move(step),"text");
    prev.disabled=offset===0;next.disabled=offset+step>=total;
    return [group("line pagination",prev,small(Math.floor(offset/step)+1+" / "+Math.ceil(total/step)),next)];
  }
  function bookmark(row,asRecipe=false,existing=null){
    const article=!!row.kind;
    const target=article?row.id:row.key;
    const project=picker("bookmark-project",row.project_id);
    const fields=[text(row.title,"lead"),formField("关联到已跟进的项目",project)];
    const recipe={};
    if(asRecipe){
      fields.unshift(text("根据原文填写自己的步骤。保留资讯出处，不改变原始资料。","note"),
        text(row.excerpt,"lead"));
      for(const [key,label] of Object.entries({title:"方法名",applies:"什么时候用",limit:"什么时候不适用",steps:"步骤（每行一步，2 至 8 步）",example:"使用示例",template:"可复制模板"})){
        const value=existing?.[key]??(key==="title"?row.title:"");
        const field=["steps","template"].includes(key)?area("recipe-"+key,Array.isArray(value)?value.join("\n"):value):input("recipe-"+key,value,"text",300);
        field.required=true;recipe[key]=field;fields.push(formField(label,field));
      }
    }
    const title=asRecipe?"保存为方法":row.saved_version?"更新收藏":"收藏到知识库";
    sheet(title,form("确认保存",async()=>{
      const payload={version:row.saved_version,project_id:project.value||null,confirm:true};
      if(article)payload.article_version=row.version;
      else if(row.article_version)payload.article_version=row.article_version;
      if(asRecipe){
        payload.recipe=Object.fromEntries(Object.entries(recipe).map(([k,v])=>[k,v.value.trim()]));
        payload.recipe.steps=payload.recipe.steps.split("\n").map(x=>x.trim()).filter(Boolean);
        if(payload.recipe.steps.length<2||payload.recipe.steps.length>8||payload.recipe.steps.some(s=>s.length>300))throw new Error("请逐行填写 2 至 8 步，每步最多 300 字。");
        if(payload.recipe.template.length<8)throw new Error("请补充可复制模板，至少 8 个字符。");
      }
      await api("bookmarks/"+target,"PUT",payload);
      closeSheet();await refresh();notify(asRecipe?"方法已存入知识库。":"已保存，可从资料库查看收藏。");
    },...fields));
  }
  function review(row){
    const kind=channels[row.channel];
    const topic=input("review-topic",row.topic,"text",84);
    topic.required=true;
    const contents=[text("以日报所列原文为准，仅核对一个明确版本。不会把另一版本的结果合并进来。","lead"),text(row.excerpt),link(row.url),formField("模型与版本",topic)];
    const fields={};
    for(const [key,name] of Object.entries(fieldNames)){
      if(kind!=="benchmark"&&["comparison","conditions"].includes(key)) continue;
      const field=input("fact-"+key,row.facts[key],"text",240);
      field.required=key==="result"||(key==="task"&&kind==="benchmark");
      fields[key]=field;contents.push(formField(name+(field.required?"（必填）":""),field));
    }
    sheet("核对"+roles[kind],form("保存核对结果",async()=>{
      const facts=Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value.trim()]));
      await api("news/"+row.id+"/evidence","PUT",{...action(row),kind,topic:topic.value.trim(),facts});
      closeSheet();await refresh();notify("已保存。旧简报中的过时摘录已隐藏。");
    },...contents));
  }
  function evidence(row,index){
    const key=element("span",String(index+1).padStart(2,"0"),"story-number");
    const title=row.title===row.excerpt?"":row.title;
    const meta=controls(key,badge(roles[row.kind],"role-"+row.kind),small((row.stated_date?"原文日期 ":"日报时间 ")+(row.stated_date?stamp(row.published_at).split(" ")[0]:stamp(row.published_at))));
    meta.append(small(row.source || "每日资讯"));
    if(row.archived)meta.append(badge("旧版本 · 日报已修订","warning"));
    if(row.reviewed)meta.append(badge("本人已核对","ready"));
    const card=group("story",meta);
    if(title)card.append(element("h3",title));
    card.append(text(row.excerpt,"story-copy"));
    const facts=Object.entries(row.facts).filter(([,v])=>v);
    if(facts.length){
      const grid=element("dl",null,"story-facts");
      for(const [k,v] of facts)grid.append(element("dt",fieldNames[k]),element("dd",v));
      card.append(grid);
    }
    if(!row.stated_date)card.append(text("原始发布日期未注明。","hint"));
    const actions=controls(link(row.url),button(row.saved_version?"已收藏 · 编辑":"收藏",()=>bookmark(row),"text","bookmark"));
    if(row.kind==="practice"&&!row.saved_version)actions.append(button("整理为方法",()=>bookmark(row,true),"text"));
    if(!row.archived&&channels[row.channel]&&row.url)actions.append(button("核对证据",()=>review(row),"text"));
    const extra=more("出处与移除",small("本机收录于 "+stamp(row.received_at)),
      controls(...row.origin_ids.map((id,i)=>button(row.origin_ids.length===1?"查看日报原文":"查看日报 "+(i+1),()=>entryDetail(id),"text","doc")),
        button("移除此条资讯",async()=>{
          if(!await ask("移除此条资讯","这条资讯、相应收藏和本人整理的方法会移除，简报不再显示其摘录。原日报仍在知识库，原文件不变。","确认移除"))return;
          await api("news/"+row.id,"DELETE",action(row));closeSheet();await refresh();notify("已移除此条资讯。");
        },"text danger")));
    actions.append(extra);card.append(actions);
    return card;
  }
  function topicDetail(topic){
    const detail=group("panel story-panel");
    detail.append(line(element("h2",topic.label),badge(topic.total+" 条依据")),
      text("来源类别沿用日报标注，各条出处见下方。拾知未联网核实。","hint"));
    const rows=[...topic.evidence].sort((a,b)=>rolesOrder.indexOf(a.kind)-rolesOrder.indexOf(b.kind));
    const refs=rows.flatMap((r,i)=>topic.references.includes(r.id)?[String(i+1).padStart(2,"0")]:[]);
    const suggestion=group("story-suggestion",line(element("strong","给 PM 的建议"),small("依据 "+refs.join("、"))),text(topic.suggestion));
    if(topic.gaps.length)suggestion.append(controls(...topic.gaps.map(g=>badge(g,"warning"))));
    detail.append(suggestion,...rows.map(evidence));
    let seen=rows.length;
    if(topic.total>seen){
      const load=button("继续看本版本的依据",async()=>{
        const next=await api("news/"+rows[0].id+"?offset="+seen);
        for(const row of next.evidence)load.before(evidence(row,seen++));
        if(seen>=next.total)load.remove();
      },"secondary full");
      detail.append(load);
    }
    return detail;
  }
  function newsroom(data,sources,demo){
    const source=sources.filter(r=>["grok_file","grok_folder","grok_daily"].includes(r.kind));
    const enabled=source.filter(row=>row.enabled);
    const last=Math.max(0,...source.map(r=>r.last_success||0));
    const auto=enabled.some(s=>s.automatic);
    const state=auto?"每日 09:00 · 上海时间":enabled.length?"手动同步":source.length?"已暂停":"尚未授权";
    const info=group("panel daily-status",line(element("strong","本机每日资讯"),icon("sources-icon")));
    if(source.length===1){
      const row=source[0];
      info.append(text(row.location?row.location.split("/").pop():row.label),dailyControl(row));
      if(!auto)info.append(small(state+" · "));
    }else{
      info.append(text(state));
      if(!source.length&&!demo)info.append(button("选择本地日报文件",()=>addSource("grok_file"),"secondary"));
    }
    info.append(small("最近成功  "+stamp(last)));
    for(const row of enabled){
      if(row.recent?.message)info.append(text(row.recent.message,"hint danger"));
    }
    info.append(button("管理来源",()=>go("sources"),"text","arrow"));
    const container=group("column",info);
    const list=group("panel news-list",line(element("h2","资料分组"),small(data.total+" 组")),search("news","查模型、版本或场景"));
    if(data.personalized)list.append(text("已应用本机阅读偏好。","hint"));
    if(!data.groups.length){
      container.append(list,...pager("news",data.total,8));
      return group("read-layout",container,group("panel",blank("暂无匹配的资讯",filters.news.q?"请换一个词，或清除筛选。":"先选择已保存的本地日报。拾知不会自行检索网络。","sources-icon",button("查看来源",()=>go("sources")))));
    }
    const id=x=>x.topic||x.evidence[0].id;
    const topic=data.groups.find(g=>id(g)===selected.news)||data.groups[0];
    const detail=group("topic-content",topicDetail(topic));
    for(const row of data.groups){
      const evidenceTypes=[...new Set(row.evidence.map(v=>v.kind))].sort((a,b)=>rolesOrder.indexOf(a)-rolesOrder.indexOf(b));
      const entry=button("",()=>{
        selected.news=id(row);
        for(const option of list.querySelectorAll(".insight-choice"))option.setAttribute("aria-pressed",String(option===entry));
        detail.replaceChildren(topicDetail(row));
        if(window.innerWidth<=820)detail.scrollIntoView({block:"start"});
      },"insight-choice");
      entry.setAttribute("aria-pressed",String(id(row)===id(topic)));
      entry.append(line(element("strong",row.label),small(row.total+" 条")),small(evidenceTypes.map(type=>roles[type]).join(" · ")));
      list.append(entry);
    }
    list.append(...pager("news",data.total,8));container.append(list);
    return group("read-layout",container,detail);
  }
  function methodDetail(item){
    const steps=element("ol",null,"method-steps");
    for(const step of item.steps)steps.append(element("li",step));
    const template=element("pre",item.template,"method-template");
    const copy=button("复制模板",async()=>{
      try{
        await navigator.clipboard.writeText(item.template);
        copy.textContent="已复制";notify("模板已复制到剪贴板。");
      }catch{
        const range=document.createRange();range.selectNodeContents(template);
        window.getSelection().removeAllRanges();window.getSelection().addRange(range);
        notify("已选中模板，请按 ⌘C 复制。");
      }
    },"secondary");
    const info=group("panel method-panel",line(element("h2",item.title),
      button(item.saved_version?"更新收藏":"收藏到知识库",()=>bookmark(item),"secondary","bookmark")),
      group("method-use",text("适用　"+item.applies),text("限制　"+item.limit)),
      section("操作步骤"),steps,group("method-example",element("strong","例子"),text(item.example)),
      line(section("可复制模板"),copy),template,controls(small("参考"),link(item.url,item.source+" ↗")));
    if(item.project_id) info.append(badge("已关联 · "+projects.find(p=>p.id===item.project_id)?.name,"ready"));
    return info;
  }
  function methods(data){
    const list=group("panel news-list",element("h2","按任务找方法"),search("methods","例如，怎么做用户访谈"));
    const suggestions=group("suggestions");
    for(const q of ["上线评估","需求判断","用户访谈","竞品分析","模型选型","上线复盘"]){
      suggestions.append(button(q,()=>{filters.methods.q=q;selected.methods=null;return refresh();},"tag"));
    }
    list.append(suggestions);
    if(!data.items.length)return group("read-layout",list,group("panel",blank("缺少匹配的方法",data.note,"find",
      button("查看全部方法",()=>{filters.methods.q="";return refresh();}))));
    const active=data.items.find(m=>m.key===selected.methods)||data.items[0];
    const detail=group("topic-content",methodDetail(active));
    for(const m of data.items){
      const entry=button("",()=>{
        selected.methods=m.key;
        for(const option of list.querySelectorAll(".insight-choice"))option.setAttribute("aria-pressed",String(option===entry));
        detail.replaceChildren(methodDetail(m));
        if(window.innerWidth<=820)detail.scrollIntoView({block:"start"});
      },"insight-choice");
      entry.setAttribute("aria-pressed",String(active.key===m.key));
      entry.append(element("strong",m.title),small((m.saved_version?"已收藏 · ":"")+m.source));list.append(entry);
    }
    list.append(text(data.note,"hint"));
    return group("read-layout",list,detail);
  }
  function shelf(data){
    const list=group("panel",search("saved","查收藏、方法和项目",picker("saved-project",filters.saved.project_id,true)),
      line(element("h2","我的收藏"),small(data.total+" 条")));
    if(!data.items.length)list.append(blank("未找到相关收藏","在资讯或方法里点「收藏」，再选择要关联的项目。","bookmark",button("去找方法",()=>go("methods"))));
    for(const record of data.items){
      const meta=controls(badge({article:"资讯",method:"内置方法",recipe:"本人整理"}[record.kind],"ready"),
        small(record.source),small(record.project_name?"已关联 · "+record.project_name:"未关联项目"));
      if(record.evidence?.archived)meta.append(badge("原日报已修订 · 保留本人收藏","warning"));
      const row=group("saved-record",meta,element("h3",record.title),text(record.excerpt));
      const actions=controls(button("编辑关联",()=>bookmark(record.evidence||record.method),"text"));
      if(record.method)actions.append(button("使用方法",()=>sheet("已收藏的方法",methodDetail(record.method)),"text","doc"));
      if(record.evidence){
        actions.append(button("查看资讯",()=>sheet("原始资讯",evidence(record.evidence,0)),"text"));
        if(record.evidence.kind==="practice")actions.append(button(record.method?"编辑方法":"整理为方法",()=>bookmark(record.evidence,true,record.method),"text"));
      }
      actions.append(button("取消收藏",async()=>{
        if(!await ask("取消收藏",record.kind==="recipe"?"会同时移除本人整理的步骤和模板，原始日报保留。":"取消收藏并解除项目关联，原资料仍保留。","确认取消"))return;
        await api("bookmarks/"+record.target,"DELETE",action(record));
        closeSheet();await refresh();
      },"text danger"));
      row.append(actions);list.append(row);
    }
    list.append(...pager("saved",data.total,20));
    return list;
  }
  function preferences(data,brief){
    const paused=data.state==="paused",fresh=data.state==="empty";
    const status=fresh?"尚未设置":paused?"已暂停":"生效中";
    const main=group("panel preferences",line(element("h2","我确认的偏好"),badge(status,fresh?"":paused?"warning":"ready")));
    if(!fresh)main.append(text(data.basis+" 上次确认于 "+stamp(data.confirmed_at)+"。","hint"));
    const prefer=input("priority",data.prefer.join("，"),"text",200);
    prefer.placeholder="例如，语音模型";
    const reduce=input("less",data.reduce.join("，"),"text",200);
    reduce.placeholder="例如，图像理解";
    const days=input("ahead",data.days==null?"":String(data.days),"number");
    days.placeholder="默认提前 "+data.default_days+" 天";days.min=0;days.max=30;days.step=1;
    const edit=element("form");
    edit.append(formField("优先看",prefer),formField("减少推荐",reduce),
        text("用逗号分隔，每栏至多 6 个主题。减少推荐的内容仍可找到。","hint"),
        formField("项目临期提示（0 至 30 天）",days),text("0 表示只标记今天到期或已逾期的项目。截止日期不变。","hint"));
    const values=node=>node.value.split(/[,，]/).map(v=>v.trim()).filter(Boolean);
    const save=element("button",paused?"保存并恢复":"保存偏好","primary");
    const buttons=controls(save);
    edit.onsubmit=event=>{event.preventDefault();run(save,async()=>{
      const high=values(prefer),low=values(reduce);
      if(!high.length&&!low.length&&days.value==="")throw new Error("请填一个主题或提前天数。要删除设置，请用「清空偏好」。");
      if(high.length>6||low.length>6||[...high,...low].some(x=>x.length>32))throw new Error("每栏至多 6 个主题，每个主题最多 32 个字符。");
      const terms=[...high,...low].map(x=>x.normalize("NFKC").toLowerCase());
      if(terms.length!==new Set(terms).size)throw new Error("同一主题只需填一次，请检查两栏。");
      if(!await ask("保存阅读偏好","只影响本机阅读排序和临期提示。不会改变已出刊简报、研究收集范围或项目日期。","确认保存"))return;
      await api("preferences","PUT",{...action(data),prefer:high,reduce:low,days:days.value===""?null:Number(days.value)});
      await refresh();notify("已保存，右侧为当前顺序。");
    });};
    if(!fresh){
      buttons.append(button(paused?"恢复使用":"暂停使用",async()=>{
        if(!await ask(paused?"恢复使用":"暂停使用",paused?"重新按已保存的主题和提前量阅读。":"恢复默认顺序与 7 天提示，保留设置。",paused?"确认恢复":"确认暂停"))return;
        await api("preferences/pause","POST",{...action(data),paused:!paused});
        await refresh();
      }),button("清空偏好",async()=>{
        if(!await ask("清空所有偏好","移除已保存的阅读主题和临期设置。研究、收藏和已出刊内容仍保留。","确认清空"))return;
        await api("preferences","DELETE",action(data));await refresh();notify("已清空，恢复默认设置。");
      },"text danger"));
    }
    edit.append(buttons);main.append(edit);
    const preview=group("panel live-order",line(element("h2","实时摘要的阅读顺序"),button("打开简报",()=>go("briefs"),"text","arrow")),
      text(!fresh&&!paused?"按你确认的设置展示。":"当前采用默认顺序。","hint"));
    const list=element("ol",null,"ranked-items");
    for(const row of brief.news)list.append(element("li",row.title));
    if(list.children.length)preview.append(list);else preview.append(text("当前时段暂无资讯。","hint"));
    preview.append(section("项目日期"));
    if(!brief.actions.length)preview.append(text("暂无跟进中的项目。","hint"));
    for(const p of brief.actions)preview.append(line(element("strong",p.name),badge((p.near?"临期 · ":"")+(p.due||"期限未定"),p.near?"warning":"")));
    preview.append(text("本时段另有 "+brief.total+" 条研究与报告。搜索时仍按你的关键词检索。","hint"));
    return group("pref-grid",main,group("column",preview,group("note",icon("shield"),text("提问、搜索和点击不会自动变成偏好。概念解释可随时在资料库里查回。"))));
  }
  async function open(page,available,isCurrent,demo){
    projects=available;
    const params=new URLSearchParams(Object.entries(filters[page]||{}).filter(([,v])=>v));
    const [data,extra]=await Promise.all([api((page==="saved"?"bookmarks":page)+"?"+params),page==="news"?api("sources"):page==="preferences"?api("briefs"):null]);
    if(!isCurrent())return;
    if(filters[page]?.offset>=data.total&&filters[page]?.offset){
      filters[page].offset=0;return refresh();
    }
    const view=page==="news"?newsroom(data,extra,demo):page==="methods"?methods(data):page==="saved"?shelf(data):preferences(data,extra);
    const titles={news:"按模型版本查看发布、实测与反馈。",methods:"输入要解决的问题，找到步骤、示例与模板。",saved:"原始出处、自己的方法和项目关联都保存在本机。",preferences:"自己决定先看什么，何时留意项目期限。"};
    const head=heading("资讯与方法",titles[page],button("刷新本机结果",refresh,"secondary","refresh"));
    $("#page-body").replaceChildren(head,tabs(page),view);
  }
  return {pages,clear,open,savedFor};
}
