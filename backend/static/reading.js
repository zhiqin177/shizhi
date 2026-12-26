"use strict";
// The desktop and read-only page render precisely the same server projection.
const ReadingView = (() => {
  const clock=new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
  const day=new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",month:"numeric",day:"numeric"});
  const date=new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit"});
  const fmt=stamp=>stamp?day.format(stamp)+" "+clock.format(stamp):"尚无同步记录";
  const names={grok_daily:"Grok Bot 日报",manual:"本人导入",reports:"报告收件箱",orca:"Orca",grok:"Grok Bot"};
  const types={question:"研究问答",competitor:"竞品分析",investigation:"项目调研",report:"研究报告"};
  const reasons={answer:"已补答",manual:"本人更正",update:"来源更新"};
  const title=item=>item.kind==="noon"?"午报":"晚报";
  const node=(tag,className="",...children)=>{
    const el=document.createElement(tag);
    if(className) el.className=className;
    el.append(...children.filter(item=>item!=null));
    return el;
  };
  function control(label,fn,cls=""){
    const el=node("button",cls,label);
    el.type="button";
    el.onclick=()=>fn();
    return el;
  }
  function menu(data,select) {
    const bar=node("nav","reading-tabs");
    bar.setAttribute("aria-label","简报期次");
    function add(label,value){
      const button=control(label,()=>select({cutoff:value,offset:0}),"reading-tab");
      if((data.issue?.cutoff??null)===value) button.setAttribute("aria-current","page");
      bar.append(button);
    }
    add("实时摘要",null);
    const recent=data.history.slice(0,2);
    for(const item of recent) add(title(item)+" "+clock.format(item.cutoff),item.cutoff);
    if(data.history.length>2 || data.more_history || !recent.some(r=>r.cutoff===data.latest?.cutoff) && data.latest){
      const older=node("details","earlier",node("summary","","往期"));
      const panel=node("div","earlier-links");
      if(data.latest && data.history[0]?.cutoff!==data.latest.cutoff){
        panel.append(control("回到最近一期",()=>select({cutoff:data.latest.cutoff,reset:true})));
      }
      for (const item of data.history) {
        const button=control(date.format(item.cutoff)+" "+title(item),()=>select({cutoff:item.cutoff,offset:0}));
        if(data.issue?.cutoff===item.cutoff)button.setAttribute("aria-current","page");
        panel.append(button);
      }
      if(data.more_history) panel.append(control("更早的简报",()=>select({before:data.history.at(-1).cutoff,older:true})));
      older.append(panel);
      bar.append(older);
    }
    return bar;
  }
  function actionCard(action, now){
    const due=action.due;
    const today=date.format(now).replaceAll("/","-");
    const dueText=due===today?"今天到期":due?Number(due.slice(5,7))+" 月 "+Number(due.slice(-2))+" 日截止":"期限未定";
    const status=action.near||due && due<=today?"read-flag attention":"read-flag";
    const tag=due && due<today?"已逾期 · "+dueText:action.near?"临期 · "+dueText:dueText;
    const line=node("div","reading-between",node("h3","",action.name),node("span",status,tag));
    const row=node("article","action-note",line,node("p","read-step",action.next_step||"待补充下一步"));
    if(action.risk) row.append(node("p","attention","留意 · "+action.risk));
    row.append(node("p","reading-meta",[action.stage, "本人已确认", fmt(action.confirmed_at)].filter(Boolean).join(" · ")));
    return row;
  }
  function material(item){
    if(item.state!=="available"){
      return node("article","material notice-item",node("strong","",item.state==="corrected"?"这条资料已更正":"这条资料已撤回"),
        node("p","reading-meta",item.state==="corrected"?"旧摘录已隐藏，请在后续简报或电脑资料库查看修订。":"原文和旧摘录已移除。"));
    }
    const meta=node("div","item-meta",node("span","type-name",types[item.category]),
      node("span","",item.sources.map(k=>names[k]).join("、")||"资料库"),
      node("span","",fmt(item.published_at)));
    if(item.late) meta.append(node("span","read-flag attention","迟到收录"));
    if(reasons[item.revision])meta.append(node("span","read-flag",reasons[item.revision]));
    const row=node("article","material",meta,node("h3","",item.title),
      node("p",item.missing?"reading-meta":"note-text",item.missing?"只有问题，尚无可靠回答。":item.excerpt));
    if(item.late||reasons[item.revision])row.append(node("p","reading-meta","本机收录于 "+fmt(item.received_at)));
    return row;
  }
  function press(data,select){
    const kinds={announcement:"官方发布",benchmark:"独立评测",feedback:"个别反馈",practice:"产品方法",lead:"待核对线索"};
    const layer=node("section","reading-paper press",
      node("div","reading-between",node("h2","","资讯与方法"),node("span","reading-meta",data.news_total+" 条")));
    layer.append(node("p","reading-meta","由 Grok Bot 日报整理，原文未经拾知联网核实。"));
    for(const item of data.news){
      if(item.state!=="available"){
        layer.append(material(item));continue;
      }
      const meta=node("div","item-meta",node("span","type-name",kinds[item.kind]),
          node("span","",item.stated_date?"原文日期 "+day.format(item.published_at):"日报 "+fmt(item.published_at)));
      if(item.late)meta.append(node("span","read-flag attention","迟到收录"));
      const article=node("article","material",meta,node("h3","",item.title));
      if(item.excerpt!==item.title)article.append(node("p","note-text",item.excerpt));
      if(item.step)article.append(node("div","method-tip",node("strong","","可试的方法 · "+item.method),node("p","",item.step)));
      const source=!item.url?"原文链接缺失":item.url.startsWith("https://fixture.example/")?"虚构示例，原件可在电脑资料库查看。":item.url;
      article.append(node("details","press-trace",node("summary","","查看出处"),node("p","reading-meta",item.source+" · 收录于 "+fmt(item.received_at)),node("p","reading-meta",source)));
      layer.append(article);
    }
    const controls=node("div","reading-between");
    if(data.news_offset)controls.append(control("前一页资讯",()=>select({news_offset:Math.max(data.news_offset-12,0)})));
    if(data.news_offset+data.news.length<data.news_total)controls.append(control("下一页资讯",()=>select({news_offset:data.news_offset+data.news.length})));
    if(controls.childElementCount)layer.append(controls);
    return layer;
  }
  function render(container,data,select){
    const issue=data.issue, lead=node("div","reading-lead");
    const heading=issue?day.format(issue.cutoff)+" · "+title(issue):"实时摘要";
    lead.append(node("div","reading-between",node("h2","",heading),node("span","read-flag",issue?(issue.catch_up?"补发":"已出刊"):"本机摘录")));
    if(issue){
      lead.append(node("p","reading-meta",fmt(issue.start_at)+" — "+fmt(issue.cutoff)+" 前"),
        node("p","reading-meta","实际生成 "+fmt(issue.created_at)+" · "+(data.synced_at?"最近同步 "+fmt(data.synced_at):"当时尚无同步记录")));
    }else{
      lead.append(node("p","reading-meta",fmt(data.start_at)+" 起 · 下期 "+fmt(data.next_at)),
        node("p","reading-meta",data.last_success?"电脑最近同步成功 "+fmt(data.last_success):"电脑尚无成功同步记录"));
      if(data.generating)lead.append(node("p","read-hint","新一期正在生成，稍后刷新即可查看。"));
      else if(data.latest)lead.append(control("最近一期 · "+fmt(data.latest.cutoff)+" "+title(data.latest)+"  ›",()=>select({cutoff:data.latest.cutoff,reset:true}),"latest-issue"));
      else lead.append(node("p","reading-meta","首次出刊前，先看已收录的资料。"));
    }
    const actions=node("section","reading-paper",
      node("div","reading-between",node("h2","","接下来要做"),node("span","reading-meta",data.actions.length+" 个项目")));
    if(data.pending) actions.append(node("p","read-hint",issue
      ? "本期截止时有 "+data.pending+" 条进度待电脑核对。"
      : data.pending+" 条进度待电脑核对，仍按已确认安排显示。"));
    for(const action of data.actions)actions.append(actionCard(action,issue?.cutoff??data.as_of));
    if(!data.actions.length) actions.append(node("p","read-empty","暂无已确认跟进的项目。"));
    const items=node("section","reading-paper",
      node("div","reading-between",node("h2","","研究与报告"),node("span","reading-meta",data.total+" 条")));
    if(data.incomplete)items.append(node("p","read-hint",data.incomplete+" 个来源同步不完整，请在电脑上检查。"));
    for(const item of data.items)items.append(material(item));
    if(!data.total)items.append(node("p","read-empty",issue?"这一时段没有新资料。":"本时段暂无增量，往期仍可阅读。"));
    const pages=node("div","reading-between");
    if(data.offset) pages.append(control("上一页",()=>select({offset:Math.max(data.offset-20,0)})));
    if(data.total>data.offset+data.items.length)pages.append(control("下一页",()=>select({offset:data.offset+data.items.length})));
    if(pages.childElementCount)items.append(pages);
    container.replaceChildren(menu(data,select),lead,actions,...(data.news_total?[press(data,select)]:[]),items);
  }
  function query(previous,change){
    const params=change.reset?{}:{...previous};
    if("cutoff" in change)params.cutoff=change.cutoff;
    if("before" in change)params.before=change.before;
    if(change.older)delete params.cutoff;
    const newIssue="cutoff" in change||change.older||change.reset;
    params.offset=change.offset??(newIssue?0:params.offset||0);
    params.news_offset=change.news_offset??(newIssue?0:params.news_offset||0);
    return Object.fromEntries(Object.entries(params).filter(([,v])=>v!=null));
  }
  return {render,fmt,node,control,query};
})();
