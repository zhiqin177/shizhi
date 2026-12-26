(() => {
"use strict";
const $ = id => document.getElementById(id);
function node(tag,cls,...children) {
  const n=document.createElement(tag);
  if(cls)n.className=cls;
  n.append(...children.flat().filter(t=>t!=null&&t!==false));
  return n;
}
const div=(cls,...c)=>node("div",cls,...c), p=(t,cls)=>node("p",cls,t), h=(t)=>node("h2","",t);
function btn(t,click,cls="") {
  const b=node("button",cls,t);b.type="button";b.onclick=()=>run(click);return b;
}
function link(t,href,cls="") {
  const a=node("a",cls,t);a.href=href;return a;
}
function input(tag,id,text,max){
  const i=node(tag);i.id=id;i.placeholder=text;i.maxLength=max;i.autocomplete="off";i.setAttribute("aria-label",text);return i;
}
function select(id,opts){
  const n=node("select");n.id=id;
  for(const text of opts)n.add(new Option(text,text));
  return n;
}
function field(label,id){
  const n=node("label","",label);n.htmlFor=id;return n;
}
let timer;
function tell(message){
  if($("panel").open){$("status").textContent=message;return}
  clearTimeout(timer);$("toast").textContent=message;$("toast").hidden=false;
  timer=setTimeout(()=>$("toast").hidden=true,3500);
}
function modal(title,...parts){
  $("panelTitle").textContent=title;$("panelBody").replaceChildren(...parts);
  $("status").textContent="";
  if(!$("panel").open)$("panel").showModal();
  $("panel").scrollTop=0;
}
$("close").onclick=()=>$("panel").close();
async function api(path,body,root="desk/"){
  let response;
  try{
    response=await fetch("/api/v1/workspace/"+root+path,{method:body?"POST":"GET",
      cache:"no-store",credentials:"same-origin",redirect:"error",signal:AbortSignal.timeout(20000),
      headers:body?{"X-Shizhi-Action":"1","Content-Type":"application/json"}:{},
      body:body?JSON.stringify({...body,confirm:true}):undefined});
  }catch{throw Error("连接中断，请检查拾知本机窗口后重试。")}
  const data=await response.json();
  if(!response.ok)throw Error(response.status===401?"请重新运行 scripts/demo_workspace.py。":data.error?.message||"读取失败，请重试。");
  return data;
}
async function run(task){
  try{await task()}
  catch(e){
    if(!$("results").childElementCount&&!$("panel").open){$("failure").textContent=e.message;$("failure").hidden=false}
    tell(e.message);
  }
}
let area="全部",query="",offset=0,feed,project,active,serial=0;
const levels=["全部","模型能力","产品动态","开源技术","产品方法","热议"];
function preview(a){
  // Blog excerpts come from the text itself. Never fill missing space with an instruction.
  const text=(a.category==="博客文章"?a.lead:a.scan||a.lead).trim();
  return text===a.title?"":text;
}
function byline(a,compact=false) {
  let source=a.source;
  if(a.category==="公开回报"&&a.reported_by)source="据报来自 "+a.reported_by;
  else if(a.category==="公开回报"&&source!=="来源待核")source="链接域名 · "+source;
  if(compact&&a.category==="博客文章"){
    if(source==="本机粘贴"&&area==="博客文章")return null;
    return div("byline",node("span","publisher",source==="本机粘贴"?"博客文章":source));
  }
  if(compact&&a.category==="公开回报"){
    source=a.reported_by?"据报来自 "+a.reported_by:a.source;
  }
  const parts=[compact?null:node("span","tag",a.category),node("span","publisher",source),node("time","",a.date)];
  if(a.quality)parts.push(node("span",a.category==="公开回报"?"caution":"origin",a.quality));
  if(a.attention==="热议回看")parts.push(node("span","caution",a.attention));
  if(!compact&&a.mark.decision)parts.push(node("span","tag","我的试用 · "+a.mark.decision));
  if(!compact&&a.mark.note)parts.push("有摘记");
  return div("byline",...parts);
}
function saveButton(a,showText=false){
  const button=btn("",async()=>{
    if(button.disabled)return;
    button.disabled=true;
    try{
      const was=a.mark.saved;
      a.mark=await api("mark",{id:a.id,...a.mark,saved:!was});
      if(feed)feed.saved+=was?-1:1;
      draw();
      if(!active&&area==="已收藏")await browse();
      else if(!active)side();
      tell(was?"已取消收藏，摘记仍保留。":"已加到本机收藏。");
    }finally{button.disabled=false}
  },showText?"btn":"save");
  function draw(){
    const text=a.mark.saved?"已收藏":"收藏";
    button.setAttribute("aria-label",text+" · "+a.title);button.setAttribute("aria-pressed",a.mark.saved);
    button.title=text;
    if(showText)button.textContent=text;
    else button.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M6 3.5h12a1 1 0 0 1 1 1V21l-7-4.5L5 21V4.5a1 1 0 0 1 1-1Z" stroke-linejoin="round"/></svg>';
  }
  draw();return button;
}
function path(key){return "#paper/"+encodeURIComponent(key)}
function go(key){location.hash=path(key)}
async function filter(next,term=""){
  if($("panel").open)$("panel").close();area=next;query=term;offset=0;$("query").value=term;
  if(location.hash) history.replaceState(null,"",location.pathname);
  await browse();window.scrollTo(0,0);
}
function projectStep(){
  if(!project)return "";
  if(project.saved.next_step)return project.saved.next_step;
  if(project.facts.conflicts.length||project.dismissed.includes("next_step"))return "";
  const suggestion=project.facts.progress.next_step;
  if(!suggestion)return "";
  const pending=project.pending.some(p=>p.field==="next_step");
  return (pending?"待核对":"尚未采纳")+"　"+suggestion;
}
function projectSearchLabel(){
  if(projectStep())return "按下一步查资料";
  if(project.facts.direction&&!project.facts.conflicts.length&&!project.dismissed.includes("next_step"))return "按项目方向查资料";
  return "";
}
function projectPanel(){
  const pane=div("card",div("row",node("strong","","当前产品"),link("项目核对 ↗","/today")));
  if(project&&project.status!=="hidden"){
    const f=project.facts;
    const phase=f.conflicts.length?"阶段待核对":f.phase==="完成"?"流程结束":f.phase||"阶段待核对";
    pane.append(h(project.name),p(phase+"　·　"+({active:"跟进中",candidate:"待确认跟进",paused:"已暂停",completed:"已完成"}[project.status]||"待核对"),"meta"));
    if(project.error)pane.append(p("本次未能更新，保留上次的进度。","notice"));
    if(f.accepted&&f.accepted_on)pane.append(p(f.accepted_to?"最近验收　"+f.accepted:"旧记录　"+f.accepted+" · 验收去向待核对"));
    const recap=(f.last||"").replace(/(^|[。；， ])下一步[ \t：:为是]+.+$/, "$1").trim();
    const unapproved=["risk","due","next_step"].some(key=>{
      const value=f.progress[key];
      return value&&value!==project.saved[key]&&recap.includes(value);
    });
    const saved=project.saved.next_step;
    if(saved&&saved!==f.progress.next_step)pane.append(p("上次采纳　"+saved));
    else pane.append(p(projectStep()||(!unapproved&&!f.conflicts.length&&recap)||f.direction||"下一步暂未明确"));
  }else{
    pane.append(h("关联手头的产品"),p("核对模拟工作区的项目进度，再对照今天读到的能力。"));
  }
  if(project&&["candidate","active"].includes(project.status)&&!project.error&&projectSearchLabel()){
    pane.append(btn(projectSearchLabel(),()=>filter("项目相关"),"btn pine"));
  }
  pane.append(link(project?"核对进度和下一步 →":"打开模拟项目 →","/today","btn"));
  return pane;
}
function side(){
  const groups=div("libraryNav");
  for(const [a,n] of [["博客文章",null],["公开回报",feed.imported],["已收藏",feed.saved],["有摘记",null],["待验证",feed.plans],["已验证",null]]){
    const label=({"待验证":"待试用","已验证":"我已验证"})[a]||a;
    const item=btn([label,n?node("span","",String(n)):null],()=>filter(a));
    item.setAttribute("aria-pressed",area===a);groups.append(item);
  }
  const context=div("projectMini",p("当前产品","navlabel"));
  if(project&&["candidate","active"].includes(project.status)&&!project.error){
    const step=projectStep();
    context.append(node("strong","",project.name),p(step||project.facts.direction||"下一步暂未明确","meta"));
    if(projectSearchLabel())context.append(btn(projectSearchLabel(),()=>filter("项目相关"),"projectSearch"));
  }else context.append(link("核对项目进度　↗","/today"));
  $("side").replaceChildren(p("我的资料","navlabel"),groups,context);
}
function renderFeed(){
  $("filters").replaceChildren(...levels.map(t=>{
    const b=btn(t,()=>filter(t));b.setAttribute("aria-pressed",t===area);return b
  }));
  const host=$("results"),rows=feed.rows.slice();
  host.replaceChildren();
  if(area==="项目相关"){
    const reason=project?.saved.next_step?"根据已采纳的下一步":projectStep()?"根据未采纳的建议":"根据项目方向";
    host.append(div("notice",feed.focus.length?reason+"匹配　"+feed.focus.slice(0,5).join(" · "):"请先核对项目的下一步。"));
  }
  if(feed.gaps.length)host.append(div("notice",feed.gaps.slice(0,3).join("　"),"　",btn("补齐资料",showPaste)));
  if(feed.suggested)host.append(p("相关资料 · 回报待核","meta"));
  const feature=area==="全部"&&!query&&!offset&&rows.length&&!rows[0].attention&&rows[0].category!=="公开回报"&&rows[0].category!=="博客文章"?rows.shift():null;
  if(feature){
    host.append(div("hero",byline(feature,true),node("h2","",btn(node("span","twoLines",feature.title),()=>go(feature.id),"featureTitle")),
      p(preview(feature),"scan twoLines"),saveButton(feature)));
  }
  if(!levels.includes(area)||query)host.append(div("row summary",h(query?"搜索结果":({"待验证":"待试用","已验证":"我已验证"})[area]||area),node("span","meta",feed.total+" 篇")));
  if(!feed.total)host.append(div("empty",p(area==="公开回报"?"还没有收到公开回报。":area==="博客文章"?"可收录公开博客或已获授权的文章。":"没有找到匹配的资料。"),btn("查看全部",()=>filter("全部"))));
  for(const a of rows){
    const title=btn(node("span","twoLines",a.title),()=>go(a.id),"headline");
    const excerpt=preview(a),meta=byline(a,true);
    host.append(div(meta?"item":"item plain",meta,title,saveButton(a),excerpt?p(excerpt,"scan twoLines"):null));
  }
  if(offset||offset+feed.rows.length<feed.total){
    const more=btn("下一页　→",()=>page(offset+feed.rows.length),"btn"),prev=btn("←　上一页",()=>page(Math.max(0,offset-8)),"btn");
    prev.disabled=!offset;more.disabled=offset+feed.rows.length>=feed.total;
    host.append(div("row pager",prev,node("small","",String(offset+1)+" – "+(offset+feed.rows.length)+" / "+feed.total),more));
  }
  side();
}
async function page(n){offset=n;await browse();$("filters").scrollIntoView({block:"start"})}
async function browse(){
  const req=++serial;
  const data=await api("search",{area,q:query,offset});
  if(req!==serial)return;
  if(offset&&!data.rows.length){offset=0;return browse()}
  feed=data;active=null;$("failure").hidden=true;
  $("reader").hidden=true;$("browse").hidden=false;renderFeed();
}
$("search").onsubmit=e=>{e.preventDefault();run(()=>filter("全部",$("query").value.trim()))};
$("query").addEventListener("search",()=>{if(!$("query").value)run(()=>filter("全部"))});
function section(title,text,cls=""){
  return div("block "+cls,h(title),p(text));
}
function annotate(a){
  const note=input("textarea","note","留下一句自己的判断或验证办法",800);
  note.value=a.mark.note;
  const decision=select("decision",["未设置","待验证","已验证","暂缓"]);
  decision.value=a.mark.decision||"未设置";
  const save=btn("保存判断",async()=>{
    save.disabled=true;
    try{
      a.mark=await api("mark",{...a.mark,id:a.id,decision:decision.selectedIndex?decision.value:"",note:note.value});
      note.value=a.mark.note;stamp.textContent="已保存到本机";tell("已保存到本机，个人试用不改变消息可信程度。");
    }finally{save.disabled=false}
  },"btn pine");
  const stamp=p("仅记录个人试用，消息的可信程度不会随之改变。","meta");
  const draft=btn("把建议放进摘记",()=>{
    if(!note.value.includes(a.action)){
      const chosen=project&&["active","candidate"].includes(project.status)&&!project.error;
      const line=chosen?("「"+project.name+"」"+projectStep()):"";
      const v=[note.value,line,a.action].filter(Boolean).join("\n");
      if(v.length>800){tell("摘记空间不足，原内容已保留。");return}
      note.value=v;
    }
    decision.value="待验证";note.focus();stamp.textContent="草稿尚未保存";
  });
  note.oninput=decision.onchange=()=>{stamp.textContent="草稿尚未保存"};
  return div("card",h("我的判断"),field("这项能力值得试吗？","decision"),decision,
    field("我的摘记","note"),note,a.category==="博客文章"?null:draft,save,stamp);
}
function askPanel(a){
  const answers=div("answer");
  answers.hidden=true;
  const choices=a.cautions?.length?[]:[["查证据",a.evidence],["看边界",a.limit],["怎么试",a.action]];
  const ask=input("input","askLocal","如「手机端能用吗？」",100);
  const form=node("form","actions",ask);
  const lookup=btn("在这篇里找",()=>answer(ask.value),"btn");
  form.append(lookup);form.onsubmit=e=>{e.preventDefault();answer(ask.value)};
  const reply=(label,detail)=>{
    answers.hidden=false;answers.replaceChildren(node("strong","",!a.wording&&label!=="出处核对"?"未核实的回报 · "+label:label),p(detail));
  };
  function answer(raw){
    const q=raw.trim().replace(/[？?。！!]/g,"");
    if(!q)return ask.focus();
    if(a.cautions?.length)return reply("同一链接有待核的存疑或更正回报","请先在出处旁查看相关回报，暂缓引用。");
    if(/谁发|可靠|可信|权威|能相信|出处|置信|可信度|为什么信/.test(q))return reply("出处核对",a.basis||"仅有本机保存的文字，无法确认发布者身份。");
    if(/边界|限制|局限|不能|不适用/.test(q))return reply("适用边界",a.limit);
    if(/怎么试|怎么用|下一步|怎么验证/.test(q))return reply("可尝试",a.action);
    const chunks=[a.evidence,a.limit,a.lead,a.original].filter(Boolean);
    const terms=q.match(/[a-z0-9.-]+|[\u4e00-\u9fa5]{2,}/ig)||[];
    const found=chunks.find(t=>t.toLowerCase().includes(q.toLowerCase()));
    if(found)return reply("资料中提到",found);
    const keywords=terms.flatMap(term=>term.match(/[a-z0-9]/i)?[term]:Array.from(term.slice(1),(_,i)=>term.slice(i,i+2))).filter(w=>!["可以","能用","什么","这个","这个","怎么","哪些","如何","能否","是否","支持","结果","用吗","有没","没有"].includes(w));
    const match=chunks.find(t=>keywords.some(w=>w.length>=2&&t.toLowerCase().includes(w.toLowerCase())));
    if(match)return reply("相关段落 · 请核对适用条件",match);
    reply("这篇资料里没找到直接依据","可以回看原文，或在 Skill 库里准备公开补查指令。");
  }
  return div("block",h("问这篇资料"),p("本机按词查找原段，问题留在此页。","meta"),
    div("actions",...choices.map(([t,d])=>btn(t,()=>reply(t,d),"btn"))),form,answers);
}
function external(label,url){
  const ext=link(label+" ↗",url);ext.target="_blank";ext.rel="noopener noreferrer";return ext;
}
function sourceBlock(a){
  const trusted=!!a.wording;
  const block=div("sourceText",node("strong","",trusted?"出处与可信范围":"这条消息还需核实"),
    p(a.basis||"这里保留了你提供的文字，来源与内容尚未独立核实。"));
  if(a.url)block.append(external((trusted?"原始资料 · ":"随文链接 · ")+a.source,a.url));
  if(a.context_url)block.append(external(a.context_label,a.context_url));
  if(a.cautions?.length){
    block.append(p("请对照以下回报与原文。","warning"));
    for(const c of a.cautions)block.append(btn(c.title+" · "+c.date+" →",()=>go(c.id),"reviewLink"));
  }else if(trusted){
    const wording=p(a.wording);
    const copy=btn("复制带出处的说法",async()=>{
      const fresh=await api("paper/"+encodeURIComponent(a.id));
      if(!copy.isConnected)return;
      if(fresh.cautions?.length||fresh.wording!==a.wording||fresh.url!==a.url){
        block.replaceWith(sourceBlock(fresh));
        tell("这条消息有新情况，已暂停复制。请先核对出处。");return;
      }
      const t=a.wording+"\n"+a.source+" · "+a.date+"\n"+a.url;
      try{await navigator.clipboard.writeText(t);tell("已复制说法、来源和日期。")}
      catch{const area=input("textarea","manualCopy","含出处的文字",3000);area.value=t;area.readOnly=true;modal("复制含出处的文字",area);area.select()}
    });
    block.append(node("details","",node("summary","","怎么转述更准确？"),wording,copy));
  }else block.append(p("可以保留线索。找到原始声明或独立验证之前，建议暂缓转述。","warning"));
  return block;
}
async function read(key,at){
  const r=++serial;
  const blog=key.startsWith("blog-");
  const [a,page]=await Promise.all([api("paper/"+encodeURIComponent(key)),blog?api("blog/"+key+(at===undefined?"":"?page="+at)):null]);
  if(r!==serial)return;
  active=a;$("browse").hidden=true;$("reader").hidden=false;
  const article=node("article","article",byline(a),node("h1","",a.title));
  const resume=btn("记住这一页",async()=>{
    await api("blog/"+key+"/place",{page:page.page});tell("已记住第 "+(page.page+1)+" 页，下次点标题继续读。");
  });
  if(blog){
    const prev=btn("← 上一页",()=>read(key,page.page-1),"btn");
    const next=btn("下一页 →",()=>read(key,page.page+1),"btn");
    prev.disabled=page.page===0;next.disabled=page.page+1===page.pages;
    article.append(div("row blogbar",p("第 "+(page.page+1)+" / "+page.pages+" 页　·　"+page.chars+" 字","meta"),resume),
      p(page.body,"prose"),div("row pager",prev,node("small","",(page.page+1)+" / "+page.pages),next));
    if(a.url)article.append(external("随文链接 · "+a.source,a.url));
    article.append(p("已收录的原文。发布者身份和内容未经独立核实。","meta"));
  }else{
    if(a.cautions?.length)article.append(p("同一链接有存疑或更正回报，暂缓引用。","notice"));
    else if(!a.wording)article.append(p(a.attention?"热度仅代表关注度。这条说法还没有核实，暂不宜引用。":"以下内容来自外部回报，尚未核实。","notice"));
    article.append(p(a.lead,"intro"),sourceBlock(a),section(a.wording?"依据是什么":"回报中的依据",a.evidence),
       section("结论到哪里为止",a.limit),section("拿到产品里试一次",a.action,"task"));
    if(a.original)article.append(node("details","",node("summary","","回看这条回报原段"),p(a.original)));
    article.append(askPanel(a));
  }
  const details=node("details","readerTools",node("summary","","我的摘记与判断"),annotate(a));
  const write=btn("写下判断",()=>{details.open=true;$("note").focus()},"btn");
  const top=div("row readtop",btn("← 返回研读清单",()=>{history.replaceState(null,"",location.pathname);return browse()},"navback"),
    div("actions",saveButton(a,true),write));
  const tools=div("tools",details,node("details","",node("summary","","对照当前产品"),projectPanel()),
    btn("准备调研指令",()=>showSkills()));
  $("reader").replaceChildren(top,div("columns",article,tools));window.scrollTo(0,0);
}
function showBlog(){
  const title=input("input","blogTitle","文章标题",300),url=input("input","blogUrl","公开 HTTPS 原文链接，可不填",400);
  const body=input("textarea","blogBody","在这里粘贴完整正文",120000);body.removeAttribute("maxlength");
  const agree=node("input");agree.type="checkbox";agree.id="authorizeBlog";
  const label=field("仅导入公开或已获授权的文章，保存到本机。","authorizeBlog");label.prepend(agree);
  const submit=btn("收录并阅读",async()=>{
    if(!agree.checked)return;
    if(body.value.length>120000){tell("内容超过 12 万字符，未截断或保存。请分章节收录。");return}
    submit.disabled=true;
    try{
      const result=await api("blog",{title:title.value,url:url.value,text:body.value});
      $("panel").close();
      if(location.hash===path(result.id))await read(result.id);else go(result.id);
      if(result.duplicate)tell("这篇文章已经收录，已打开原来的版本。");
    }finally{submit.disabled=false}
  },"btn pine");submit.disabled=true;
  agree.onchange=()=>{submit.disabled=!agree.checked};
  for(const e of [title,url,body])e.oninput=()=>{submit.disabled=true;agree.checked=false};
  modal("收录博客文章",btn("← 切换到公开日报",showPaste),field("标题","blogTitle"),title,field("来源","blogUrl"),url,field("正文","blogBody"),body,label,div("actions",submit));
}
function route(){
  const match=location.hash.match(/^#paper\/([a-z0-9-]+)$/);
  return match?read(match[1]):browse();
}
window.addEventListener("hashchange",()=>run(route));
function showPaste(){
  const paste=input("textarea","paste","粘贴含标题、日期、正文和出处的公开日报",120000);
  paste.removeAttribute("maxlength");
  const stamp=p("仅收公开文字。资料不上传，系统不会读取你的剪贴板或打开 Bot。","meta");
  const confirm=node("input");confirm.type="checkbox";confirm.id="scope";
  const label=field("我已确认这是公开资料，同意保存在虚构演示库。","scope");
  label.prepend(confirm);
  const submit=btn("核对并收取",async()=>{
    if(!confirm.checked)return;
    if(paste.value.length>120000){tell("单次最多 12 万字符，内容没有截断。请按主题分次收取。");return}
    submit.disabled=true;
    try{
      const x=await api("receive",{text:paste.value});
      modal(x.duplicate?"已收过，没有重复添加":"已收进本机研读",
        h("解析 "+x.count+" 条，归并后 "+x.unique+" 条"),
        p(x.uncertain?"其中 "+x.uncertain+" 条的日期或链接待核。":"链接与日期已识别，内容仍需对照原文。"),
        x.gap?p(x.gap,"notice"):p("当前没有已知的编号缺口。研究范围仍以来源为准。"),
        div("actions",btn("查看公开回报",()=>{$("panel").close();return filter("公开回报")},"btn pine"),btn("继续收取",showPaste,"btn")));
      if(!active)await browse();
    }finally{submit.disabled=false}
  },"btn pine");
  submit.disabled=true;confirm.onchange=()=>{submit.disabled=!confirm.checked};
  paste.oninput=()=>{confirm.checked=false;submit.disabled=true};
  modal("收取资料",btn("收录博客文章　→",showBlog,"btn"),stamp,node("details","",node("summary","","查看日报格式"),p("首行写 AI 产品经理日报 和实际日期。分次交付时在末尾加上 第1批/共3批 等编号。每条独占一行，尽量保留原始链接。热传消息在标题前标【热传待核】，有疑点或更正分别标【存疑】【更正】。完整指令见 Skill 库。")),
    field("来自资料研究专员的公开回复","paste"),paste,label,div("actions",submit));
}
async function showSkills(data){
  const list=data||await api("skills");
  const content=div("skillList");
  for(const item of list.rows){
    const open=btn([item.title,node("small","",item.route)],()=>skillDetail(item,list.revision));
    open.disabled=!item.enabled;
    const toggle=(enabled,pinned)=>async()=>{
      const now=await api("toggle",{id:item.id,enabled,pinned,revision:list.revision});
      await showSkills(now);
    };
    const pin=btn(item.pinned?"★":"☆",toggle(item.enabled,!item.pinned),"star");
    pin.setAttribute("aria-label","置顶"+item.title);pin.setAttribute("aria-pressed",item.pinned);pin.disabled=!item.enabled;
    const sw=btn("",toggle(!item.enabled,item.pinned));
    sw.setAttribute("aria-label","开启"+item.title);sw.setAttribute("role","switch");sw.setAttribute("aria-checked",item.enabled);
    content.append(div("skill",open,pin,sw));
  }
  modal("产品经理 Skill 库",p("点名称准备指令。星标优先，其他按编辑推荐排序。"),content,p("开关仅对本机研读生效，不会更改外部 Bot 的定时任务。","meta"));
}
function skillDetail(s,revision){
  const pub=s.route.includes("Grok");
  const mode=select("mode",["快讯和深读","只看快讯","只看深读"]);
  const step=select("step",["发现变化","按线索深挖","补齐缺口"]);
  const clue=input("input","clue","只填可以公开的关键词、版本或疑点",180);
  const box=input("textarea","cmd","指令预览",1100);box.readOnly=true;box.hidden=true;
  const payload=()=>({id:s.id,revision,mode:mode.value,step:step.value,clue:clue.value});
  const copy=btn("复制指令",async()=>{
    const result=await api("command",payload());
    if(result.text!==box.value||!box.isConnected||box.hidden)return;
    try{await navigator.clipboard.writeText(result.text);tell("已复制，尚未发送。")}
    catch{box.focus();box.select();tell("已选中指令，可按 ⌘C 复制。")}
  },"btn pine");
  copy.hidden=true;
  const clear=()=>{box.value="";box.hidden=true;copy.hidden=true;$("status").textContent=""};
  mode.onchange=clue.oninput=clear;step.onchange=()=>{clue.value="";clear()};
  const preview=btn("预览本轮指令",async()=>{
    const snap=payload(),result=await api("command",snap);
    if(JSON.stringify(payload())!==JSON.stringify(snap)||!box.isConnected)return;
    box.value=result.text;box.hidden=false;copy.hidden=false;$("status").textContent="";
    copy.scrollIntoView({block:"nearest"});
  },"btn");
  modal(s.title,btn("← 全部 Skill",()=>showSkills()),h(s.question),p(s.route,"tag"),
    ...(pub?[field("这次要做什么","step"),step,field("阅读方式","mode"),mode,field("公开线索","clue"),clue,
      p("请核对接收方为资料研究专员。日常聊天主 Bot 禁用。","meta")]:
      [p(s.route.includes("Orca")?"只给指定开发会话巡查进度。":"仅供本机授权环境，禁止粘贴给外部工具。")]),
      div("actions",preview),box,div("actions",copy));
}
$("more").onclick=()=>{
  const skills=btn("Skill 库",()=>showSkills());skills.id="skills";
  const links=div("menu",skills,btn("核对项目与下一步",()=>modal("当前产品",projectPanel())),btn("博客文章",()=>{$("panel").close();return filter("博客文章")}));
  modal("更多操作",links);
};
$("import").onclick=showPaste;
run(async()=>{
  const access=await api("access",null,"");
  if(!access.ready)throw Error("请从 scripts/demo_workspace.py 进入虚构演练。");
  const board=await api("state?mode=current",null,"");
  project=board.cards[0];
  await route();
});
})();
