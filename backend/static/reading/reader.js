(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const el = (tag, klass, ...items) => {
    const n = document.createElement(tag);
    if (klass) n.className = klass;
    n.append(...items.flat().filter(x => x !== null && x !== undefined && x !== false));
    return n;
  };
  const span = (t, cls) => el("span", cls, t);
  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const n = document.createElementNS(ns, "svg");
    n.setAttribute("class", "ic");
    n.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", "/reader-assets/icons.svg#" + name);
    n.append(use);
    return n;
  }
  function button(label, action, value = "", cls = "link", glyph = "") {
    const b = el("button", cls, glyph ? icon(glyph) : null, label);
    b.type = "button";
    b.dataset.action = action;
    b.dataset.value = String(value);
    return b;
  }
  const tool = (alt, glyph, action, cls = "square") => {
    const b = button("", action, "", cls, glyph);
    b.setAttribute("aria-label", alt);
    return b;
  };
  const tag = a => span(a.tag, "label " + ({"开源":"code","交互":"ui","技术":"tech"}[a.tag] || "base"));
  const destination = {home:"选读",notes:"摘记",sources:"来源"};
  const scroll = $("scroll"), input = $("input"), sheet = $("sheet"), dialog = $("dialog");
  const pageView = $("page"), shell = $("shell");
  const phone = () => $("surface").clientWidth <= 700;
  const randomID = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");
  let storageKey = "sz-trial-v1";
  function recall(k,fallback=null) {
    try {return JSON.parse(sessionStorage.getItem(storageKey+k)) ?? fallback;} catch {return fallback;}
  }
  function remember(k,val) {
    try {sessionStorage.setItem(storageKey+k,JSON.stringify(val));} catch { /* session-only fallback */ }
  }
  let data, page = "home", simulate = false, talking = false, loading = false, showingExamples=false;
  let clicked=null, frozen=null, sheetAnchor=null, ignored=false, lastArticle="", previous="";
  let scrollFrame=0, toastTimer=0, pinTimer=0, currentPreview=null, latestRef="", posting=false;
  let sourceBusy=false, keyboardMode=false;
  let preserved=null;
  const jobs=new Map(), handled=new Set(), localDrafts=new Map();
  let initialized=false;
  const article = key => data?.articles.find(a=>a.key===key);
  const historyFor = key => data.turns.filter(t=>t.page===key);
  const entry = id => data.turns.find(t=>t.id===id)||data.notes.find(t=>t.id===id);
  const focusedEntry = id => !id ? null : data.sources.find(s=>s.key===id &&
    (page==="sources"||(page==="notes"&&s.state==="active"&&s.kind==="research")))||
    (page==="notes"&&data.notes.find(n=>n.id===id))||null;
  const prefix = () => simulate ? "/phone" : "";
  function href(p) {
    const sub = p==="home" ? "" : destination[p] ? "/"+p : "/story/"+p;
    return (prefix()+sub)||"/";
  }
  async function api(path, body) {
    const opt={method:body ? "POST":"GET",cache:"no-store",credentials:"same-origin",redirect:"error",signal:AbortSignal.timeout(16000)};
    if(body) {
      opt.headers={"Content-Type":"application/json","X-Shizhi-Action":"1"};
      opt.body=JSON.stringify(body);
    }
    let res;
    try {res=await fetch("/trial/"+path,opt);} catch {
      throw new Error("连接中断。保留了草稿，请检查试读窗口后重试。");
    }
    const value=await res.json();
    if (!res.ok) throw Object.assign(new Error(value.error?.message || "这次操作没有完成。"),{code:value.error?.code});
    return value;
  }
  function tell(msg, act) {
    clearTimeout(toastTimer);
    $("toast").replaceChildren(span(msg),...(act ? [act] : []));
    $("toast").hidden=false;
    toastPosition();
    toastTimer=setTimeout(()=>$("toast").hidden=true,4000);
  }
  function toastPosition(){
    if($("toast").hidden)return;
    const y=Math.min($("agent").offsetHeight+8,shell.clientHeight-$("toast").offsetHeight-5);
    shell.style.setProperty("--toast-y",Math.max(5,y)+"px");
  }
  new ResizeObserver(toastPosition).observe($("agent"));
  function error(err){tell(err.message || "请稍后重试。");}
  function closeDialog(){
    if(dialog.open) dialog.close();
    currentPreview=null;
  }
  function openDialog(title,body,buttons=[]) {
    const top=el("div","modalHead",el("h2","",title),tool("关闭","close","closeDialog"));
    top.firstChild.id="dialogTitle";
    dialog.replaceChildren(top,el("section","confirmBody",body),el("div","footAction",buttons));
    if(!dialog.open)dialog.showModal();
    dialog.querySelector(".confirmBody").scrollTop=0;
  }
  function explain(){
    openDialog("独立试读",[
      el("p","","文章、应用活动和项目均为虚构样例。这里不会扫描你的电脑，也不会更改正式版或手机配对。"),
      el("p","","在文章里点一段或选中文字。底部会出现引用，直接问问题，或说“记下这句”。输入后可继续上下翻阅，引用会保留。"),
      el("p","","本次试读在本机查找原文和记录。点「示例问答」可试用文内查找。"),
      el("p","notice","试读记录保存在电脑的隔离库，当前浏览器可回看。请勿在试读中输入私密信息。")
    ],[button("知道了","closeDialog","","primary")]);
  }
  function nav(p) {
    const b=button(destination[p],"go",p,"navItem",p);
    if(p===page)b.setAttribute("aria-current","page");
    if(p==="sources"&&data.sources.some(s=>s.kind!=="unavailable"&&s.state==="pending")) b.append(span("","unread"));
    if(p==="notes"&&data.notes.length)b.append(span(String(data.notes.length),"badge"));
    return b;
  }
  function chrome() {
    const a=article(page);
    $("navigation").replaceChildren(...Object.keys(destination).map(nav));
    const top=$("top");
    top.classList.toggle("detail",Boolean(a));
    if(a) {
      const back=button("返回","back","","back","back");
      const tools=el("div","articleActions",span("虚构试读","caption"),button("摘记","go","notes","link","notes"));
      top.replaceChildren(back,tools);
    } else {
      const title=button("拾知","info","","brand");
      const logo=el("img"); logo.src="/reader-assets/logo.svg";logo.alt="";
      title.prepend(logo);
      title.setAttribute("aria-label","拾知 · 试读说明");
      top.replaceChildren(title,el("div","navbar",Object.keys(destination).map(nav)));
    }
    document.title=(a?.title || destination[page] || "试读")+" · 拾知";
  }
  function feed() {
    const header=el("div","issue", el("h1","","今日选读"),el("p","",span("12 月 24 日"),span("虚构试读")));
    const items=data.articles.map(a=>{
      const box=el("article","post");
      box.dataset.key=a.key;
      const open=button("","go",a.key,"postBody");
      const meta=el("div","postMeta", a.source, span("·"),a.date,el("span","read","阅读全文",icon("right")));
      open.append(el("div","postHeading",tag(a),el("h2","",a.title)),el("p","excerpt",a.paragraphs[0]),meta);
      open.setAttribute("aria-label", "阅读全文，"+a.title);
      box.append(open);
      return box;
    });
    return [header,...items];
  }
  function detail(a) {
    const story=el("article","story",
      el("div","articleMeta",tag(a),a.source,span("·"),a.date),
      el("h1","",a.title));
    a.paragraphs.forEach((text,i)=>{
      const p=el("p","paragraph",text);
      p.dataset.paragraph=String(i+1);
      story.append(p);
    });
    story.append(el("div","storyFoot",span("虚构文章 · "+a.source),
      button("示例问答","examples","","link","spark")));
    return [story];
  }
  function notes() {
    const title=el("div","pageTitle",el("h1","","我的摘记"),el("p","","只保存在本机试读库，可以回到当时的段落。"));
    const items=data.notes.map(n=>{
      const a=article(n.article);
      const stamp=new Date(n.time).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false});
      const provenance=n.from_answer?(n.model?" · ChatGPT 回答":" · 文内回答"):"";
      const row=el("article","item",el("div","tagline",icon("notes"),stamp+provenance),el("p","noteText",n.note));
      row.dataset.focus=n.id;
      if(n.quote && n.note!==n.quote) row.append(el("blockquote","",n.quote));
      row.append(el("div","noteActions",a?button(a.title+(n.paragraph ? " · 第 "+n.paragraph+" 段" : ""),"cite",n.id,"link","link"):span("独立想法","notice"),
        button("撤销摘记","undo",n.id,"mutebtn")));
      return row;
    });
    const saved=data.sources.filter(s=>s.state==="active"&&s.kind==="research").map(s=>{
      const row=el("article","item",el("div","tagline",icon("link"),"已确认研究 · "+s.name),
        el("h2","",s.nameplate),el("p","",s.content));
      row.dataset.focus=s.key;
      return row;
    });
    if(!items.length&&!saved.length) items.push(el("div","empty",icon("notes"),el("h2","","还没有摘记"),
      el("p","","选中文章里的一句话，告诉拾知「记下这句」，或直接写「记下」和你的想法。"),button("去选读","go","home","secondary")));
    return [title,...items,...saved];
  }
  function sources() {
    const header=el("div","pageTitle",el("h1","","自动识别"),
      el("p","","试读使用虚构活动。用途已识别，确认后才在这里使用。"));
    const rows=data.sources.map(s=>{
      const active=s.state==="active", skip=s.state==="ignored";
      const state=s.kind==="unavailable"?"":active?" · 已确认":skip?" · 已忽略":" · 待确认";
      const row=el("section","item",el("div","rowTitle",el("h2","",s.name),span(s.label+state,"kind")),el("p","",s.detail));
      row.dataset.source=s.key;
      row.dataset.focus=s.key;
      if(s.kind==="unavailable")return row;
      row.append(el("p","evidence",s.evidence));
      if(!skip) {
        const facts=el("div","facts",s.nameplate);
        if(s.kind==="project" && s.content)facts.append(el("div","","下一步 · "+s.content));
        row.append(facts);
        if(!active)row.append(el("p","notice",s.effect));
      }
      const set= (t,action,cls)=>button(t,"source",s.key+"|"+action,cls);
      if(active) {
        const dest=s.kind==="research"?"notes":s.kind==="news"?data.articles.find(a=>a.extra===s.key)?.key:"home";
        row.append(el("div","actions",button(s.kind==="research"?"查看研究":s.kind==="news"?"阅读新增资讯":"查看选读","go",dest,"secondary"),
          set("撤销确认","pending","quiet")));
      } else if(skip) row.append(el("div","actions",set("重新核对","pending","secondary")));
      else row.append(el("div","actions",set(s.kind==="project"?"确认跟进":s.kind==="news"?"确认接收":"确认收录","active","primary"),
        set("暂时忽略","ignored","quiet")));
      return row;
    });
    return [header,...rows];
  }
  function paint() {
    chrome();
    pageView.replaceChildren(...(article(page)?detail(article(page)):page==="notes"?notes():page==="sources"?sources():feed()));
  }
  function rememberView() {
    if (!data)return;
    remember("scroll-"+page,preserved?.initial??scroll.scrollTop);
    if(input.value) {
      const value={text:input.value,context:frozen||context(),ignored};
      localDrafts.set(page,value);
      remember("draft-"+page,value);
    } else {localDrafts.delete(page);remember("draft-"+page,null);}
  }
  function cleanSelection() {
    const sel=window.getSelection();
    if(sel?.anchorNode&&pageView.contains(sel.anchorNode)) sel.removeAllRanges();
  }
  function route(place, {restore=false, segment=0, via="", focus=false}={}) {
    clearTimeout(pinTimer); clearTimeout(toastTimer);$("toast").hidden=true;
    closeDialog();
    if(initialized)rememberView();
    initialized=true;
    cleanSelection();
    const old=page;
    const valid=article(place)||destination[place];
    page=valid ? place : "home";
    if(!valid)history.replaceState({},"",href(page));
    const a=article(page);
    if(a && page!==lastArticle) {
      previous=lastArticle;
      remember("Prev-"+page,previous);
      lastArticle=page;remember("Last",page);
    } else previous=recall("Prev-"+page,"");
    if(!article(previous))previous="";
    input.blur();
    const draft=localDrafts.get(page)||recall("draft-"+page);
    const ok=draft && (!draft.context?.article||article(draft.context.article)?.version===draft.context.version)
      && (!draft.context?.focus||focusedEntry(draft.context.focus));
    input.value=ok?draft.text:"";
    frozen=ok?draft.context:null;
    ignored=!!(ok&&draft.ignored);
    clicked=null; sheetAnchor=null;preserved=null;latestRef="";showingExamples=false;
    if(segment && a) clicked={paragraph:segment,article:a.key,quote:"",version:a.version};
    const stay=talking&&!phone()&&!("notes"===old&&a);
    talking=false;
    sheet.hidden=true;shell.classList.remove("talking");$("sheetLabel").textContent="";
    paint();
    scroll.scrollTop=restore ? (recall("scroll-"+page,0)||0):0;
    if(stay)expand(false);
    updateInput();
    updateRef();
    if(segment&&a)focusParagraph(segment);
    if(focus)scroll.focus({preventScroll:true});
    if(via)tell(via);
  }
  function move(place,opts={}) {
    if(place===page&&!opts.segment) {
      collapse();
      scroll.scrollTop=0;
      return;
    }
    const url=href(place);
    if(place!==page)history.pushState({from:page},"",url);
    route(place,{restore:place==="home",...opts});
  }
  function routeURL(restore=true) {
    const parts=location.pathname.split("/").filter(Boolean);
    simulate=parts[0]==="phone";
    if(simulate)parts.shift();
    $("stage").classList.toggle("simulate",simulate);
    $("phoneTools").hidden=!simulate;
    route(parts[0]==="story"?parts[1]:(parts[0]||"home"),{restore});
  }
  function back() {
    if(history.state?.from)history.back();
    else move("home");
  }
  function layout() {
    rememberView();
    simulate=!simulate;
    history.replaceState(history.state,"",href(page));
    routeURL();
  }
  function visibleNode(selector,fraction) {
    const box=scroll.getBoundingClientRect();
    const atEnd=scroll.scrollTop>5&&scroll.scrollHeight-scroll.clientHeight-scroll.scrollTop<3;
    const anchor=box.top+box.height*(atEnd ? .94 : fraction);
    let nearest=null,dist=Infinity;
    pageView.querySelectorAll(selector).forEach(n=>{
      const r=n.getBoundingClientRect();
      if(r.bottom<=box.top||r.top>=box.bottom)return;
      const d=Math.max(0,r.top-anchor,anchor-r.bottom);
      if(d<dist){nearest=n;dist=d;}
    });
    return nearest;
  }
  function autoContext() {
    let a=article(page);
    let paragraph=0;
    if(page==="home")a=article(visibleNode(".post",0.35)?.dataset.key);
    else if(a && scroll.scrollTop>14)paragraph=Number(visibleNode("[data-paragraph]",.40)?.dataset.paragraph||0);
    const focus=(page==="notes"||page==="sources") ? visibleNode("[data-focus]",0.34)?.dataset.focus||"" : "";
    return {article:a?.key||"",version:a?.version||"",paragraph,quote:"",focus};
  }
  function context() {
    if(ignored)return {article:"",version:"",paragraph:0,quote:""};
    if(frozen?.focus&&!focusedEntry(frozen.focus))frozen=null;
    if(clicked?.focus&&!focusedEntry(clicked.focus))clicked=null;
    if(sheetAnchor?.focus&&!focusedEntry(sheetAnchor.focus))sheetAnchor=null;
    return frozen||clicked||sheetAnchor||autoContext();
  }
  function pickItem(key){
    if(!focusedEntry(key))return;
    ignored=false;
    clicked=clicked?.focus===key?null:{article:"",version:"",paragraph:0,quote:"",focus:key};
    frozen=input.value?clicked:null;sheetAnchor=null;
    updateRef(true);
    if(input.value)rememberView();
  }
  function focusParagraph(index) {
    const node=pageView.querySelector('[data-paragraph="'+index+'"]');
    if(!node)return;
    const box=scroll.getBoundingClientRect(), rect=node.getBoundingClientRect();
    if(rect.top<box.top+5||rect.bottom>box.bottom-5){
      scroll.scrollTop+=rect.top-box.top-Math.max(20,(box.height-rect.height)*.35);
    }
    node.classList.add("focused");
    clearTimeout(pinTimer);pinTimer=setTimeout(()=>node.classList.remove("focused"),2200);
  }
  function chooseParagraph(index,quote="") {
    const a=article(page);
    if(!a || !a.paragraphs[index-1])return;
    ignored=false;
    sheetAnchor=null;
    clicked=clicked?.paragraph===index && !quote&&!clicked.quote && !input.value?null:
      {paragraph:index,article:a.key,version:a.version,quote};
    frozen=input.value?clicked:null;
    if(!quote)cleanSelection();
    updateRef(true);
    if(input.value)rememberView();
  }
  function quoteText(){
    const sel=window.getSelection();
    if(!sel||sel.isCollapsed||!article(page))return;
    const p=sel.anchorNode?.parentElement?.closest("[data-paragraph]");
    const q=sel.toString().trim();
    if(!p||!pageView.contains(p)||!p.contains(sel.focusNode)||!q||!p.textContent.includes(q))return;
    chooseParagraph(+p.dataset.paragraph,q);
  }
  function updateRef(force=false) {
    if(!data)return;
    const ctx=context(), a=article(ctx.article);
    const key=JSON.stringify([page,ctx,ignored,talking,!!frozen]);
    if(key===latestRef&&!force)return;
    latestRef=key;
    const ref=$("reference");
    const item=focusedEntry(ctx.focus);
    let label=a?.title||({notes:"我的摘记",sources:"来源与项目",home:"本期选读"}[page]||"当前文章");
    if(ignored) label="恢复当前页引用";
    else if(item)label=item.kind==="note"?"摘记 · "+item.note:item.label+" · "+item.name;
    else if(ctx.quote)label="选中 · "+ctx.quote;
    else if(ctx.paragraph)label="第 "+ctx.paragraph+" 段 · "+a.paragraphs[ctx.paragraph-1];
    else if(a)label=(page==="home"?"正在看 · ":"本文 · ")+a.title;
    const main=button(span(label),"ref","","refMain",ignored?"link":"quote");
    main.setAttribute("aria-label",label);
    ref.replaceChildren(main);
    if(a||item) {
      if(!talking && article(page) && document.activeElement!==input && !input.value)
        ref.append(button("示例问答","examples","","refExamples"));
      ref.append(tool(clicked||frozen?.quote?"取消指定引用":"关闭当前引用","close","clearRef","refClose"));
    }
    if(!a && !item && !ignored && page!=="home")ref.append(button("试读说明","info","","mutebtn"));
    const marked=clicked||frozen||sheetAnchor;
    pageView.querySelectorAll("[data-focus]").forEach(n=>n.classList.toggle("aimed",!ignored&&marked?.focus===n.dataset.focus));
    pageView.querySelectorAll("[data-paragraph]").forEach(n=>{
      n.classList.toggle("active",!ignored && marked?.paragraph===+n.dataset.paragraph);
    });
    input.placeholder=ignored?"问拾知，或记录想法":ctx.quote?"问这句话，或说「记下」":ctx.paragraph?"问这段，或说「记下…」":
      page==="notes"?"写下想法，或问摘记":page==="sources"?"问项目进度，或记录想法":"问拾知，或说「记下…」";
    if(talking){
      if(showingExamples||!historyFor(page).length)renderLog();
      else chips();
    }
  }
  function removeRef(){
    sheetAnchor=null;
    if(clicked||frozen?.quote) {
      clicked=null;frozen=null;ignored=false;
      if(input.value)frozen=autoContext();
    }else {ignored=!ignored;frozen=null;}
    cleanSelection();updateRef(true);rememberView();
  }
  function viewRef() {
    if(ignored){removeRef();return;}
    const c=context(),a=article(c.article);
    const item=focusedEntry(c.focus);
    if(item){
      const title=item.note?"当前摘记":item.name;
      const body=[el("p","",item.note||item.detail)];
      if(item.quote&&item.note!==item.quote)body.push(el("p","mark",item.quote));
      if(item.nameplate)body.push(el("p","",item.nameplate));
      if(item.content)body.push(el("p","",item.content));
      const actions=[button("关闭引用","dropRef","","quiet")];
      if(item.id&&item.article)actions.push(button("回到原文","cite",item.id,"secondary"));
      actions.push(button("问这一条","askFocus","","primary"));
      openDialog(title,body,actions);return;
    }
    if(!a){expand(true);return;}
    const text=c.quote || a.paragraphs[Math.max(0,c.paragraph-1)];
    const body=[el("p","mark",a.title+(c.paragraph?" · 第 "+c.paragraph+" 段":" · 当前文章")),
      el("p","",text),el("p","mark","仅在拾知内识别位置。可以改选段落或关闭引用。")];
    const apps=[button("关闭引用","dropRef","","quiet"),button("记下这段","clip","","secondary")];
    if(page==="home")apps.push(button("阅读全文","go",a.key,"primary"));
    else if(c.paragraph)apps.push(button("回到段落","jump",c.paragraph,"primary"));
    openDialog("当前引用",body,apps);
  }
  function heightInput(){
    input.style.height="auto";
    input.style.height=Math.min(input.scrollHeight,96)+"px";
  }
  function updateInput() {
    $("send").disabled=posting||!input.value.trim();
    heightInput();
    $("suggest").replaceChildren();
    if(!talking&&document.activeElement===input&&!input.value.trim()){
      $("suggest").append(...localChips());
    }
  }
  function localChips() {
    const c=context();
    if(c.article){
      const own=article(c.article), first=own?.questions?.[1];
      const buttons=[button("示例问答","examples")];
      if(c.paragraph && data.available[c.article]?.includes(c.paragraph+2)) buttons[0]=button("解释这段","sample",c.paragraph+2);
      else if(!c.paragraph && data.available[c.article]?.includes(1)&&first) buttons[0]=button(first,"sample",1);
      buttons.push(button(c.quote?"记下这句":"记下这段","clip"));
      return buttons;
    }
    const item=focusedEntry(c.focus);
    if(page==="sources"&&item?.kind!=="project")return [button("这里能读取什么？","local","这里能读取什么？"),button("项目下一步是什么？","local","项目下一步是什么？")];
    if(page==="sources")return [button("项目下一步是什么？","local","项目下一步是什么？"),button("怎么合并的？","local","怎么合并的？")];
    if(page==="notes"&&item)return [button("这一条讲了什么？","local","这一条讲了什么？"),button(item.article?"原文是什么？":"最近记了什么？","local",item.article?"这条的原文是什么？":"最近记了什么？")];
    if(page==="notes")return [button("最近记了什么？","local","最近记了什么？"),button("写下我的想法","prefill","记下：")];
    return [button("记录想法","prefill","记下：")];
  }
  function chips(){
    const a=article(context().article);
    const list=$("choices");list.replaceChildren();
    if(!a){list.append(...localChips());return;}
    const last=historyFor(page).at(-1);
    const choices=[button("示例问答","examples"),button(context().quote?"记下这句":"记下这段","clip")];
    if(last?.kind==="model" && last.choice!==2 && last.article===a.key)choices.unshift(button("还有哪些局限？","sample",2));
    else if(previous && previous!==a.key && article(page))choices.unshift(button("对比上一篇","local","这和上一篇有什么区别？"));
    else choices.unshift(button("查文内数据","local","文章里的测试数据是什么？"));
    list.append(...choices);
  }
  function messageNode(t){
    const node=el("div","message",el("div","bubble",t.text));
    const line=t.kind==="model"?(t.matched?"ChatGPT · 本机匹配示例":"ChatGPT · 已生成的示例"):t.kind==="note"?"本机摘记":t.kind==="clarify"?"拾知":t.article?"文内查找 · 仅本机":"拾知 · 仅本机";
    node.append(el("div","byline",icon(t.kind==="note"?"notes":"spark"),line),
      ...(t.matched?[el("p","notice","示例问题 · "+t.matched)]:[]),
      el("p","answer",t.answer));
    const controls=el("div","noteActions");
    if(t.saved){
      node.append(el("blockquote","",t.note));
      controls.append(button("查看摘记","go","notes","link"),button("撤销","undo",t.id,"mutebtn"));
    } else if(t.kind==="clarify"){
      controls.append(button("记下我的想法","saveTurn",t.id,"link","notes"));
    } else if(t.kind!=="note" && t.article && t.paragraph && article(t.article)){
      if(t.kind==="model")node.append(el("blockquote","",t.quote));
      controls.append(button("原文第 "+t.paragraph+" 段","cite",t.id,"link","link"));
      controls.append(button("记下原句","citeClip",t.id,"link","notes"));
      if(t.kind==="model") controls.append(button("记下回答","keepAnswer",t.id,"link"));
    }
    node.append(controls);
    if(t.suggestion!=null&&data.live&&article(t.article)){
      const prompt=article(t.article).questions[t.suggestion]||"解释第 "+(t.suggestion-2)+" 段";
      const b=button("试问固定示例 · "+prompt,"sample",t.suggestion,"sampleLink","spark");
      b.dataset.paper=t.article;
      node.append(b);
    }
    return node;
  }
  function examples(c) {
    const p=article(c.article);
    const body=el("div","examples");
    if(!p){
      body.append(...localChips());
      return body;
    }
    const indexes=c.paragraph?[c.paragraph+2,1,0,2]:[1,0,2];
    indexes.forEach(n=>{
      const available=data.available[p.key]?.includes(n);
      const text=p.questions[n] || "解释第 "+(n-2)+" 段";
      const b=button(span(text),"sample",n,"");
      b.dataset.paper=p.key;
      b.append(el("small","",available?"看回答":data.live?"发送前预览":"文内查找"),icon("right"));
      body.append(b);
    });
    return body;
  }
  function renderLog(toEnd=true) {
    const log=$("log"), conversations=historyFor(page);
    const c=context(), a=article(c.article);
    const activeJob=jobs.get(page);
    const choosing=showingExamples||!conversations.length;
    $("sheetLabel").textContent=choosing&&a?"示例问答":destination[page]||"随文对话";
    log.replaceChildren();
    if(choosing && !activeJob) {
      if(showingExamples&&conversations.length)log.append(button("回到对话","returnLog","","mutebtn","back"));
      const copy=a?"试问这一篇 · "+a.title:
        page==="sources"?"可以问项目进度，来源变更由你确认。":page==="notes"?"可以记下新想法，或回看之前的记录。":"告诉我想记下什么。";
      log.append(el("div","agentIntro",copy),examples(c));
      log.append(el("p","notice",a?"试读问题只在本机查找原文。":"只处理试读内容。"));
      $("choices").replaceChildren();
    } else {
      conversations.forEach(t=>log.append(messageNode(t)));
      if(activeJob)log.append(el("div","message",el("div","bubble",activeJob.question),
        el("div","busy","ChatGPT 正在阅读虚构文章…")));
      chips();
    }
    if(toEnd)log.scrollTop=choosing&&!activeJob?0:log.scrollHeight;
  }
  function expand(focus=false,show=false){
    if(!data)return;
    $("toast").hidden=true;
    const justOpened=!talking, initial=scroll.scrollTop;
    if(!talking&&!ignored&&!clicked)sheetAnchor={...context()};
    showingExamples=show;
    talking=true;
    sheet.hidden=false;
    shell.classList.add("talking");
    updateRef(true);
    renderLog();
    if(focus)input.focus({preventScroll:true});
    updateInput();
    if(justOpened)frameSelection(initial);
    requestAnimationFrame(()=>updateRef());
  }
  function frameSelection(initial){
    const c=context();
    let node=null;
    if(c.paragraph)node=pageView.querySelector('[data-paragraph="'+c.paragraph+'"]');
    else if(c.focus)node=pageView.querySelector('[data-focus="'+CSS.escape(c.focus)+'"]');
    else if(page==="home"&&c.article)node=pageView.querySelector('[data-key="'+CSS.escape(c.article)+'"]');
    if(!node)return;
    const box=scroll.getBoundingClientRect(), r=node.getBoundingClientRect();
    if(box.height>60&&(r.top<box.top||r.bottom>box.bottom)){
      scroll.scrollTop+=r.top-box.top-Math.max(5,(box.height-r.height)*.42);
      preserved={initial,pinned:scroll.scrollTop};
    }
  }
  function collapse() {
    input.blur();
    sheetAnchor=null;
    talking=false;showingExamples=false;sheet.hidden=true;
    shell.classList.remove("talking");
    if(preserved){scroll.scrollTop=preserved.initial;preserved=null;}
    updateInput();updateRef(true);
  }
  function requestContext(c=context(),location=page){
    return {request:randomID(),page:location,article:c.article||"",version:c.version||"",
      paragraph:c.paragraph||0,quote:c.quote||"",focus:c.focus||"",previous:previous||""};
  }
  async function refresh() {
    const value=await api("state");
    if(value.scope!==data.scope)throw new Error("试读身份已变更，请刷新页面。");
    data=value;chrome();
    if(page==="notes"||page==="sources") {
      const y=scroll.scrollTop;paint();scroll.scrollTop=y;
    }
  }
  function clearDraft(loc){
    localDrafts.delete(loc);remember("draft-"+loc,null);
    if(loc===page){
      input.value="";frozen=null;
      input.blur();updateInput();updateRef(true);
    }
  }
  async function submit(text, params={}, clear=false,quiet=false) {
    if(posting||!data)return;
    const formed={...requestContext(),text,...params};
    const from=formed.page;
    if(clear) {
      const pending=recall("pending-"+from);
      if(pending&&pending.text===text&&pending.article===formed.article&&pending.version===formed.version&&pending.paragraph===formed.paragraph&&pending.quote===formed.quote&&pending.focus===formed.focus&&pending.previous===formed.previous){
        formed.request=pending.request;
      }
      remember("pending-"+from,formed);
    }
    posting=true;updateInput();
    try{
      const t=await api("talk",formed);
      await refresh();
      if(clear) {
        remember("pending-"+from,null);
        if((from===page?input.value:localDrafts.get(from)?.text)?.trim()===text)clearDraft(from);
      }
      if(quiet&&(from!==page||!talking)){
        tell("示例回答已就绪",button("回看","resumeAnswer",from,""));
      }else if(from===page) {
        if(t.saved&&!talking) {
          tell("已记到「摘记」",button("撤销","undo",t.id,""));
          if(!input.value) {clicked=null;frozen=null;updateRef(true);}
        } else {
          expand(false);
        }
      }else tell(t.saved?"摘记已保存":"示例已回答");
    }finally {posting=false;updateInput();}
  }
  async function saveClip(c=context(),loc=page){
    closeDialog();
    if(!c.article){tell("请先点选一段文字。");return;}
    const p=article(c.article);
    const target={...c,version:p.version,paragraph:c.paragraph||1};
    return submit(c.quote?"记下这句":"记下这段",{...requestContext(target,loc),intent:"clip"});
  }
  function atTurn(t) {
    const a=article(t.article);
    return a ? {article:a.key,paragraph:t.paragraph,version:a.version,quote:t.quote}:null;
  }
  function cite(t) {
    closeDialog();
    const c=atTurn(t); if(!c)return;
    collapse();
    if(page!==t.article) move(t.article,{segment:t.paragraph});
    else {
      if(!input.value){clicked=c;ignored=false;frozen=null;}
      focusParagraph(t.paragraph);updateRef(true);
    }
  }
  async function undo(id) {
    if(!id)return;
    $("toast").hidden=true;
    const y=scroll.scrollTop;
    data=await api("undo",{id,confirm:true});
    chrome();if(page==="notes"){paint();scroll.scrollTop=y;}
    updateRef(true);
    if(talking)renderLog();
    tell("已撤销摘记");
  }
  async function decide(key,action) {
    if(sourceBusy)return;
    sourceBusy=true;
    try {
      const y=scroll.scrollTop;
      data=await api("source",{key,action,version:data.revision,confirm:true});
      paint();scroll.scrollTop=y;
      updateRef(true);
      if(talking)renderLog();
      tell(action==="active"?"已在试读版确认":action==="ignored"?"已暂时忽略":"已恢复待确认");
    }catch(e){
      if(e.code==="stale_preview")await refresh();
      error(e);
    }finally{sourceBusy=false;}
  }
  function resultParams(run, origin) {
    const p=article(run.article);
    if(!p)return null;
    return {request:"answer-"+run.id,article:p.key,version:p.version,paragraph:0,quote:"",focus:"",page:origin,
      previous:"",example:run.choice};
  }
  async function displayAnswer(run, origin, current=false) {
    const c=resultParams(run,origin);
    if(!c)return;
    if(!current)c.request=randomID();
    if(posting){await refresh(); tell("回答已保留，点示例问答查看。");return;}
    await submit("",c,false,current);
  }
  async function sample(n,slug=context().article) {
    if(!slug||loading)return;
    const location=page, a=article(slug);
    if(!a)return;
    if(data.available[slug]?.includes(n)){
      return submit("",{article:slug,version:a.version,paragraph:0,quote:"",example:n});
    }
    if(!data.live)return submit(a.questions[n] || "解释第 "+(n-2)+" 段",{article:slug,version:a.version});
    if(jobs.has(location)) {showingExamples=false;expand();return;}
    loading=true;
    try{
      const run=await api("preview",{article:slug,choice:n});
      if(page!==location)return;
      if(run.state==="done"){await displayAnswer(run,location);return;}
      if(["queued","running"].includes(run.state)){track(run,location);return;}
      if(run.error){tell(run.error);return;}
      currentPreview={run,location};
      const detail=el("details","",el("summary","","核对本次发送的全部文字"));
      const names={A0:"虚构标题",H1:"前一个示例问题",Q1:"当前示例问题"};
      run.materials.forEach(m=>detail.append(el("p","",el("strong","",(names[m.ref]||("第 "+m.ref.slice(1)+" 段"))+"　"),m.text)));
      openDialog("用 ChatGPT 试问",[
        el("p","question",run.question),
        el("p","","只发送虚构文章《"+a.title+"》和固定示例问题，使用现有订阅额度。"),
        detail,
        el("p","mark","不会发送你的输入、摘记、项目或浏览记录。不会改用按量服务。")
      ],[button("取消","closeDialog","","quiet"),button("确认发送示例","approve","","primary")]);
    } finally{loading=false;}
  }
  async function approve(){
    if(!currentPreview||loading)return;
    const {run,location}=currentPreview;
    if(page!==location){closeDialog();return;}
    loading=true;
    try {
      const result=await api("confirm",{id:run.id,revision:run.revision,confirm:true});
      closeDialog(); track(result,location);
    }catch(e){
      closeDialog();error(e);
    }finally{loading=false;}
  }
  function track(run,origin){
    if(handled.has(run.id))return;
    handled.add(run.id);jobs.set(origin,run);
    remember("origin-"+run.id,origin);
    if(page===origin)expand(false);
    async function check(){
      try {
        const next=await api("jobs/"+run.id);
        if(["queued","running"].includes(next.state)){
          setTimeout(check,900);return;
        }
        jobs.delete(origin);
        if(next.state==="done")await displayAnswer(next,origin,true);
        else {
          if(page===origin)renderLog();
          tell(next.error||"本次没有得到有效回答，仍可查看原文。");
        }
      }catch(e){
        jobs.delete(origin);
        if(page===origin)renderLog();
        tell("暂时无法查看结果。刷新后可继续查看，不会重新发送。");
      }
    }
    setTimeout(check,500);
  }
  function act(b) {
    const {action:a,value:v,paper}=b.dataset;
    if(!(data||a==="retry"))return;
    if(a==="go"){closeDialog();return move(v);}
    if(a==="back")return back();
    if(a==="layout")return layout();
    if(a==="expand")return talking?collapse():expand(false);
    if(a==="collapse")return collapse();
    if(a==="examples"){input.blur();return expand(false,true);}
    if(a==="returnLog")return expand(false);
    if(a==="resumeAnswer"){
      if(page!==v)move(v,{restore:true});
      return expand(false);
    }
    if(a==="ref")return viewRef();
    if(a==="askFocus"){closeDialog();return expand(true);}
    if(a==="dropRef"){closeDialog();ignored=true;clicked=null;frozen=null;cleanSelection();rememberView();return updateRef(true);}
    if(a==="clearRef")return removeRef();
    if(a==="jump"){closeDialog();collapse();return focusParagraph(+v);}
    if(a==="sample")return sample(+v,paper||context().article);
    if(a==="local")return submit(v);
    if(a==="clip")return saveClip();
    if(a==="cite")return cite(entry(v));
    if(a==="keepAnswer"){
      const t=entry(v), target=atTurn(t);
      if(target)return submit("记下这条回答",{...requestContext(target,t.page),intent:"answer",reply_to:t.id});
    }
    if(a==="citeClip"){
      const t=entry(v), target=atTurn(t);
      if(target)return saveClip(target,t.page);
    }
    if(a==="saveTurn"){
      const t=entry(v);
      return submit(t.text,{...requestContext(atTurn(t)||{},t.page),intent:"note"});
    }
    if(a==="prefill"){
      input.value=v;freeze();input.focus({preventScroll:true});updateInput();rememberView();return;
    }
    if(a==="undo")return undo(v);
    if(a==="source")return decide(...v.split("|"));
    if(a==="info")return explain();
    if(a==="closeDialog")return closeDialog();
    if(a==="approve")return approve();
    if(a==="retry")return load();
  }
  document.addEventListener("click",e=>{
    const b=e.target.closest("button[data-action]");
    if(b&&!b.disabled) {
      e.preventDefault();
      Promise.resolve().then(()=>act(b)).catch(error);return;
    }
    if(!data)return;
    const item=e.target.closest("[data-focus]");
    if(item&&window.getSelection()?.isCollapsed){pickItem(item.dataset.focus);return;}
    const p=e.target.closest("[data-paragraph]");
    if(p) {
      if(window.getSelection()?.isCollapsed)chooseParagraph(+p.dataset.paragraph);
      else quoteText();
    }
  });
  document.addEventListener("selectionchange",()=>{
    if(window.getSelection()?.isCollapsed)return;
    requestAnimationFrame(quoteText);
  });
  dialog.addEventListener("cancel",()=>{currentPreview=null;});
  $("compose").addEventListener("submit",e=>{
    e.preventDefault();
    const txt=input.value.trim();
    if(txt && !posting && !keyboardMode)submit(txt,{},true).catch(error);
  });
  input.addEventListener("compositionstart",()=>{keyboardMode=true;});
  input.addEventListener("compositionend",()=>{keyboardMode=false;});
  input.addEventListener("keydown",e=>{
    if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229&&!keyboardMode){
      e.preventDefault();$("compose").requestSubmit();
    }
  });
  document.addEventListener("keydown",e=>{
    if(dialog.open)return;
    if(e.key==="Escape"){
      if(talking)collapse();
      else if(document.activeElement===input)input.blur();
      else if(clicked)removeRef();
      else if(article(page))back();
    }
    if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="j"){
      e.preventDefault();if(talking)collapse();else expand(true);
    }
  });
  function freeze(){
    if(!frozen)frozen={...context()};
    updateRef();
  }
  input.addEventListener("focus",()=>{
    if(!data)return;
    freeze();updateInput();
  });
  input.addEventListener("input",()=>{
    if(input.value)freeze();
    else if(!clicked){frozen=null;updateRef();}
    updateInput();
    rememberView();
  });
  input.addEventListener("blur",()=>{
    setTimeout(()=>{
      if(document.activeElement!==input) {
        if(!input.value) {frozen=null;updateRef(true);}
        updateInput();
      }
    },160);
  });
  scroll.addEventListener("scroll",()=>{
    if(!data||scrollFrame)return;
    scrollFrame=requestAnimationFrame(()=>{
      scrollFrame=0;
      if(preserved&&Math.abs(scroll.scrollTop-preserved.pinned)>2)preserved=null;
      if(!preserved&&sheetAnchor && !frozen)sheetAnchor=null;
      remember("scroll-"+page,preserved?.initial??scroll.scrollTop);
      updateRef();
    });
  },{passive:true});
  window.addEventListener("pagehide",rememberView);
  history.scrollRestoration="manual";
  window.addEventListener("popstate",()=>{if(data)routeURL(true);});
  function viewport(){
    const v=window.visualViewport;
    if(v&&v.scale===1){
      $("stage").style.height=Math.ceil(v.height)+"px";
      $("stage").style.top=Math.round(v.offsetTop)+"px";
    }
    if(data){
      updateInput();
      updateRef();
    }
  }
  window.visualViewport?.addEventListener("resize",viewport);
  window.visualViewport?.addEventListener("scroll",viewport);
  window.addEventListener("resize",viewport);
  async function load() {
    try{
      data=await api("state");
      storageKey="sz-trial-v1-"+data.scope+"-";
      lastArticle=recall("Last","");
      routeURL();
      viewport();
      if(data.interrupted.some(id=>!recall("seen-"+id))){
        tell("上次试问被中断，未自动重发。");
        data.interrupted.forEach(id=>remember("seen-"+id,true));
      }
      for(const j of data.unfinished){
        const place=recall("origin-"+j.id,j.article);
        track({...j,question:article(j.article)?.questions[j.choice]||"解释当前段落"},place);
      }
    }catch(err) {
      pageView.replaceChildren(el("div","empty",el("h2","","试读暂时无法打开"),el("p","",err.message),button("重试","retry","","primary")));
    }
  }
  load();
})();
