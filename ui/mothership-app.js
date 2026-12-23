"use strict";
const $ = (s, r=document) => r.querySelector(s);
const esc = v => String(v == null ? "" : v)
  .replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",
    '"':"&quot;","'":"&#39;"}[c]));
const $$ = (s, r=document) => [...r.querySelectorAll(s)];
/* One writer for dynamic control labels: aria-label and the
   data-tip tooltip always move together, never one stale. */
function setLabel(el,aria,tip){if(!el)return;
  el.setAttribute("aria-label",aria);
  if(tip==null)delete el.dataset.tip;else el.dataset.tip=tip;}
const state = {settings:{language:"English",
  model_provider:"SubQ Savant", approval_mode:"Ask for risky things",
  channels_enabled:[], web_search:true, voice_replies:false,
  voice_speaker:"Synthetic voice 1 (female)",
  media_generation:false, experimental_computer_use:false,
  experimental_voice_control:false,
  experimental_screen_watch:false,
  experimental_browser_control:false,
  experimental_memory_provenance:false,
  experimental_plan_annotation:false,
  experimental_code_graph:false,code_graph_root:"",
  experimental_searxng_local:false,searxng_local_url:"",
  proactive_daemon:false,update_check:true,byok_base_url:"",byok_model:"",
  telegram_chat_allowlist:"",
  slack_allowlist:"", whatsapp_allowlist:"",
  whatsapp_phone_number_id:"",
  fake_ip_hosts:"",
  local_model_enabled:false,
  local_model_base_url:"http://127.0.0.1:11434/v1",
  local_model_model:""},
  channels:{Telegram:false, WhatsApp:false, Slack:false},
  connectors:{}};
/* Connected-mode state (declared early: card renders run before
   the connect code below). connectorServer/vaultKeys mirror the
   loopback API; in demo mode they stay empty and cards are demo. */
let localConnected=false;
/* Last connected version + whether connected/demo status
   paragraphs were already rewritten once, so a language
   switch can re-render them in the new language without
   normalising the authored preview copy on first load. */
let connectedVersion="";
let stateLabelsApplied=false;
let chatBadgeKey="chatBadgeDemo";
/* Chat status is one lamp, not a text badge (Rangga 22 Dec
   2026): the full wording lives in tooltip, aria-label and
   the sr-only span; colour carries the state at a glance. */
function setChatBadge(key){
  chatBadgeKey=key;
  const badge=$("#chat-mode-badge");if(!badge)return;
  const text=uiText(key);
  badge.dataset.state=key==="chatBadgeLive"?"live"
    :key==="chatBadgeDummy"?"wired"
    :key==="chatBadgeDrone"?"drone":"preview";
  badge.setAttribute("aria-label",text);
  badge.dataset.tip=text;
  const sr=$("#chat-mode-text");if(sr)sr.textContent=text;}
let lastProjectView=null;
let lastCheckpointData=null;
let proofBadgeCount=0;
/* Rail wording for the active language, set by applyLanguage
   (I18N is declared further down; setSidebar runs at load). */
let navDict=null;
let connectorServer={};
let vaultKeys=[];
let channelStatus=null;
let toastTimer=null;
function hideToast(){$("#toast").style.display="none";
  document.body.classList.remove("toast-open");}
let toastUndoFn=null;
function toast(text,opts){const t=$("#toast");
  $("#toast-text").textContent=text;
  t.style.display="flex";
  document.body.classList.add("toast-open");
  toastUndoFn=opts&&opts.undo?opts.undo:null;
  const undoBtn=$("#toast-undo");
  if(undoBtn)undoBtn.hidden=!toastUndoFn;
  // A second toast must not be hidden by the first one's timer.
  // Undo toasts get the full 5 second window to act.
  clearTimeout(toastTimer);
  toastTimer=setTimeout(hideToast,toastUndoFn?5000:6000);}
document.addEventListener("click",e=>{
  if(e.target.closest("#toast-undo")&&toastUndoFn){
    const fn=toastUndoFn;toastUndoFn=null;hideToast();fn();return;}
  if(e.target.closest("#toast-close"))hideToast();});
const IDE_MODES={files:{panel:"explorer",
  title:"Files: real workspace",
  hint:"Real files live in the Workspace IDE below, inside "+
   "this app: confined folder, save, terminal, LSP. Your "+
   "local token carries over in this tab session only. The "+
   "recorded workspace is a separate labelled surface, not "+
   "the real editor."},
 editor:{panel:"editor",title:"Editor: real workspace",
  hint:"The real editor is the Workspace IDE below, inside "+
   "this app: open, edit and save real text files in one "+
   "confined folder, with terminal and Python LSP. Your "+
   "local token carries over in this tab session only."},
 terminal:{panel:"terminal",title:"Terminal: real workspace",
  hint:"The real allowlisted terminal lives in the "+
   "Workspace IDE below, inside this app, beside the real "+
   "files and editor. Running workspace code there asks a "+
   "single-use approval. Your local token carries over in "+
   "this tab session only."}};
/* Floating in-place panels (Rangga, 23 Dec 2026): Settings,
   Roles and Artifacts are not page jumps. They open as a
   draggable/resizable/minimizable floating popup over the
   current context, like the Browser float: chat streaming,
   project, page and composer input stay alive underneath,
   close returns to the exact context. One float at a time;
   the section node moves into the float once (never an
   iframe, so no reload/state loss). Mobile: full-screen
   sheet, minimize still docks. The right Activity rail and
   the footer strip stay clear. */
const FLOAT_VIEWS={settings:1,roles:1,artifacts:1};
let floatOpenView=null,floatLastFocus=null;
function floatBoxFor(view){
  let box=$("#ms-float-"+view);
  if(box)return box;
  const section=$("#view-"+view);if(!section)return null;
  box=document.createElement("aside");
  box.className="ms-float";box.id="ms-float-"+view;
  box.hidden=true;box.setAttribute("role","dialog");
  box.setAttribute("aria-modal","false");
  const title=(section.querySelector("h2")||{}).textContent
    ||view;
  box.setAttribute("aria-label",title.trim());
  box.innerHTML=`<div class="ms-float-head">
    <strong class="ms-float-title">${esc(title.trim())}</strong>
    <button type="button" class="hdr-icon-btn ms-float-min"
      aria-label="${esc(uiText("floatMin"))}"
      data-tip="${esc(uiText("floatDock"))}"><svg viewBox="0 0 24 24"
      aria-hidden="true"><path d="M5 19h14"/></svg></button>
    <button type="button" class="hdr-icon-btn ms-float-close"
      aria-label="${esc(uiText("floatClose"))}"
      data-tip="${esc(uiText("closeTip"))}"><svg viewBox="0 0 24 24"
      aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
    </div><div class="ms-float-body"></div>
    <div class="ms-float-resize" role="separator" tabindex="0"
      aria-label="${esc(uiText("floatResize"))}"
      data-tip="${esc(uiText("floatResize"))}"></div>`;
  document.body.appendChild(box);
  box.querySelector(".ms-float-body").appendChild(section);
  section.classList.add("active");
  wireFloat(view,box);
  return box;}
function floatSaved(view){
  try{return JSON.parse(localStorage.getItem(
    "ms-float-"+view+"-v1")||"null");}catch(e){return null;}}
function applyFloatBox(view,box){
  if(innerWidth<=759){box.style.left=box.style.top="";
    box.style.width=box.style.height="";return;}
  const saved=floatSaved(view);
  /* Narrow: default narrower so chat stays usable beside
     the float instead of being covered by it. */
  const defW=innerWidth<=1100?480:560;
  const w=Math.max(420,Math.min(860,innerWidth-140,
    saved&&saved.w?saved.w:Math.min(defW,innerWidth-140)));
  const h=Math.max(360,Math.min(innerHeight-120,
    saved&&saved.h?saved.h:Math.min(720,innerHeight-140)));
  let x=saved&&typeof saved.x==="number"?saved.x
    :innerWidth-w-88;
  let y=saved&&typeof saved.y==="number"?saved.y:64;
  x=Math.max(8,Math.min(innerWidth-w-80,x));
  y=Math.max(56,Math.min(innerHeight-h-56,y));
  box.style.left=x+"px";box.style.top=y+"px";
  box.style.right="auto";
  box.style.width=w+"px";box.style.height=h+"px";}
function saveFloatBox(view,box){
  if(innerWidth<=759||box.classList.contains("minimized"))
    return;
  const r=box.getBoundingClientRect();
  try{localStorage.setItem("ms-float-"+view+"-v1",
    JSON.stringify({x:r.left,y:r.top,w:r.width,
      h:r.height}));}catch(e){}}
function setFloatNav(view,on){
  const b=$(`nav.thumb button[data-view-link="${view}"]`);
  if(!b)return;
  b.setAttribute("aria-pressed",on?"true":"false");
  b.setAttribute("aria-expanded",on?"true":"false");}
function closeFloat(view,restoreFocus){
  const box=$("#ms-float-"+view);if(!box||box.hidden)return;
  box.classList.add("closing");
  const done=()=>{box.hidden=true;
    box.classList.remove("closing","minimized");};
  if(matchMedia("(prefers-reduced-motion: reduce)").matches)
    done();else setTimeout(done,160);
  if(floatOpenView===view){floatOpenView=null;
    document.body.classList.remove("ms-float-open");}
  setFloatNav(view,false);
  if(restoreFocus&&floatLastFocus&&floatLastFocus.focus)
    floatLastFocus.focus({preventScroll:true});}
function openFloat(view){
  if(floatOpenView&&floatOpenView!==view)
    closeFloat(floatOpenView,false);
  const box=floatBoxFor(view);if(!box)return;
  if(box.hidden)floatLastFocus=document.activeElement;
  box.hidden=false;box.classList.remove("minimized","closing");
  floatOpenView=view;setFloatNav(view,true);
  document.body.classList.add("ms-float-open");
  applyFloatBox(view,box);
  requestAnimationFrame(()=>updateFloatScroll(box));
  if(view==="settings"){
    if(typeof loadMcpServers==="function")
      loadMcpServers().catch(()=>{});
    if(typeof loadEgress==="function")
      loadEgress().catch(()=>{});
    if(typeof loadSkills==="function")
      loadSkills().catch(()=>{});
    const s=$("#settings-search");
    if(s)s.focus({preventScroll:true});}
  else{const c=box.querySelector(".ms-float-close");
    if(c)c.focus({preventScroll:true});}}
function updateFloatScroll(box){
  const body=box.querySelector(".ms-float-body");
  if(!body)return;
  const max=body.scrollHeight-body.clientHeight;
  box.classList.toggle("can-scroll",max>4);
  box.classList.toggle("at-bottom",
    body.scrollTop>=max-4);}
function wireFloat(view,box){
  const body=box.querySelector(".ms-float-body");
  body.addEventListener("scroll",
    ()=>updateFloatScroll(box),{passive:true});
  if(window.ResizeObserver){
    const ro=new ResizeObserver(
      ()=>updateFloatScroll(box));
    ro.observe(body);
    if(body.firstElementChild)
      ro.observe(body.firstElementChild);}
  const head=box.querySelector(".ms-float-head");
  head.addEventListener("pointerdown",e=>{
    if(e.target.closest("button")||innerWidth<=759
       ||box.classList.contains("minimized"))return;
    e.preventDefault();
    const r=box.getBoundingClientRect();
    const sx=e.clientX,sy=e.clientY,ox=r.left,oy=r.top;
    const move=ev=>{
      box.style.left=Math.max(8,Math.min(
        innerWidth-r.width-80,ox+ev.clientX-sx))+"px";
      box.style.top=Math.max(56,Math.min(
        innerHeight-r.height-56,oy+ev.clientY-sy))+"px";};
    const up=()=>{document.removeEventListener(
        "pointermove",move);document.removeEventListener(
        "pointerup",up);saveFloatBox(view,box);};
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",up);});
  const corner=box.querySelector(".ms-float-resize");
  corner.addEventListener("pointerdown",e=>{
    if(innerWidth<=759)return;
    e.preventDefault();e.stopPropagation();
    const r=box.getBoundingClientRect();
    const sx=e.clientX,sy=e.clientY,ow=r.width,oh=r.height;
    const move=ev=>{
      box.style.width=Math.max(420,Math.min(860,
        ow+ev.clientX-sx))+"px";
      box.style.height=Math.max(360,Math.min(
        innerHeight-120,oh+ev.clientY-sy))+"px";};
    const up=()=>{document.removeEventListener(
        "pointermove",move);document.removeEventListener(
        "pointerup",up);saveFloatBox(view,box);};
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",up);});
  corner.addEventListener("keydown",e=>{
    const r=box.getBoundingClientRect();let w=r.width,h=r.height;
    if(e.key==="ArrowRight")w+=32;
    else if(e.key==="ArrowLeft")w-=32;
    else if(e.key==="ArrowDown")h+=32;
    else if(e.key==="ArrowUp")h-=32;else return;
    e.preventDefault();
    box.style.width=Math.max(420,Math.min(860,w))+"px";
    box.style.height=Math.max(360,Math.min(
      innerHeight-120,h))+"px";
    saveFloatBox(view,box);});
  box.querySelector(".ms-float-min").addEventListener(
    "click",()=>{
      const min=box.classList.toggle("minimized");
      const b=box.querySelector(".ms-float-min");
      setLabel(b,uiText(min?"floatRestore":"floatMin"),
        uiText(min?"floatRestore":"floatDock"));});
  box.querySelector(".ms-float-close").addEventListener(
    "click",()=>closeFloat(view,true));
  head.addEventListener("dblclick",e=>{
    if(e.target.closest("button"))return;
    box.classList.remove("minimized");});}
document.addEventListener("keydown",e=>{
  if(e.key!=="Escape"||!floatOpenView)return;
  const box=$("#ms-float-"+floatOpenView);
  if(box&&!box.hidden&&box.contains(document.activeElement)){
    e.preventDefault();closeFloat(floatOpenView,true);}});
window.addEventListener("resize",()=>{
  if(floatOpenView){const box=$("#ms-float-"+floatOpenView);
    if(box&&!box.hidden
       &&!box.classList.contains("minimized"))
      applyFloatBox(floatOpenView,box);}});
function show(view){
  /* Floating panels never replace the context underneath. */
  if(FLOAT_VIEWS[view]){openFloat(view);return;}
  if(floatOpenView)closeFloat(floatOpenView,false);
  /* Files/Editor/Terminal are modes of the ONE Workspace
     IDE view (one iframe, one session, one tab state).
     The frame node never moves: moving an iframe reloads
     it in Chromium and would drop the editor state. */
  const ideMode=IDE_MODES[view]?view:null;
  const section=ideMode?"ide":view;
  if(ideMode){
    const host=$("#view-ide"),meta=IDE_MODES[ideMode];
    if(host){host.dataset.panel=meta.panel;
      host.dataset.ideMode=ideMode;}
    const title=$("#ide-title"),hint=$("#ide-hint");
    let ideText=meta;
    try{const d=I18N[state.settings.language]||I18N.English;
      if(d.ide&&d.ide[ideMode])ideText=d.ide[ideMode];}catch(e){}
    if(title)title.textContent=ideText.title;
    if(hint)hint.textContent=ideText.hint;
    $$("[data-ide-demo]").forEach(d=>{
      d.hidden=d.dataset.ideDemo!==ideMode;});}
  $$(".view").forEach(v=>v.classList.toggle(
    "active", v.id==="view-"+section));
  $$("nav.thumb button[data-view-link]").forEach(b=>{
    const on=b.dataset.viewLink===view ||
      (b.dataset.viewLink==="files" &&
       (view==="editor"||view==="terminal"));
    b.setAttribute("aria-pressed", on ? "true":"false");
    if(on)b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");});
  /* Exactly one nav item is active: the Work view above.
     The Proof/surfaces list must not also highlight App. */
  $$(".surfaces a[aria-current]").forEach(a=>
    a.removeAttribute("aria-current"));
  /* Workspace IDE embeds inside the shell (lazy, once per
     frame); chat/status/token context stays alive. */
  $$("#view-"+section+" iframe[data-ide-src]").forEach(f=>{
    if(!f.src)f.src=f.dataset.ideSrc;});

  if(view==="settings"&&typeof loadMcpServers==="function")
    loadMcpServers().catch(err=>{
      const list=$("#mcp-list");
      if(list&&localConnected)list.replaceChildren(
        mcpEl("p","hint","MCP servers not loaded: "+
          err.message+". Use refresh to retry."));});
  if(view==="settings"&&typeof loadEgress==="function")
    loadEgress().catch(err=>{
      const status=$("#egress-status");
      if(status&&localConnected)status.textContent=
        "Egress policy not loaded: "+err.message+
        ". Use refresh to retry.";});
  if(view==="settings"&&typeof loadSkills==="function")
    loadSkills().catch(err=>{
      const list=$("#skills-list");
      if(list&&localConnected)list.replaceChildren(
        mcpEl("p","hint","Browser skills not loaded: "+
          err.message+". Use refresh to retry."));});
  window.scrollTo(0,0);
  const head=$("#view-"+section+" h2, #view-"+section+" h3");
  if(head){head.setAttribute("tabindex","-1");
    head.focus({preventScroll:true});}
  if(ideMode){
    /* Deep-link focus (P2): Files/Editor/Terminal land on
       explorer/code/terminal inside the one IDE frame.
       After the heading focus above, or it steals it back. */
    const frame=$("#ide-frame");
    const focusPanel=()=>{[350,1200,2500].forEach(ms=>
      setTimeout(()=>{try{frame.focus();
        frame.contentWindow.postMessage(
          {type:"ms-focus-panel",panel:IDE_MODES[ideMode].panel},
          location.origin);}catch(e){}},ms));};
    if(frame&&frame.contentWindow)focusPanel();
    if(frame)frame.addEventListener("load",focusPanel,
      {once:true});}
}

/* Retractable sidebar: auto-collapses smooth (Rangga 22 Dec:
   jangan kebuka terus). Default collapsed icon rail; hover or
   keyboard focus expands transiently on desktop, pointer/focus
   leaving collapses after a short grace. The toggle (or [)
   pins it open; pin state is the only persisted state, so a
   transient hover never becomes a permanently open sidebar. */
let sidebarPinned=false,sidebarCollapseTimer=0;
function setSidebar(collapsed,persist){
  document.body.classList.toggle("sidebar-collapsed",collapsed);
  document.body.classList.toggle("sidebar-pinned",sidebarPinned);
  const t=$("#sidebar-toggle");
  if(t){t.setAttribute("aria-expanded",collapsed?"false":"true");
    const d=navDict||{collapse:"Collapse",expand:"Expand",
      collapseSidebar:"Collapse sidebar",
      expandSidebar:"Expand sidebar"};
    setLabel(t,collapsed?d.expandSidebar:d.collapseSidebar,
      (collapsed?d.expandSidebar:d.collapseSidebar)+" ( [ )");
    const tx=$("#sidebar-toggle-text");
    if(tx)tx.textContent=collapsed?d.expand:d.collapse;}
  if(persist!==false)try{localStorage.setItem("ms-sidebar",
    sidebarPinned?"pinned":"auto");}catch(e){}}
function sidebarAutoCollapse(){
  clearTimeout(sidebarCollapseTimer);
  if(sidebarPinned||window.innerWidth<760)return;
  sidebarCollapseTimer=setTimeout(()=>{
    const nav=document.querySelector("nav.thumb");
    if(nav&&!nav.matches(":hover")&&
       !nav.contains(document.activeElement))
      setSidebar(true,false);},350);}
function sidebarTransientExpand(){
  clearTimeout(sidebarCollapseTimer);
  if(window.innerWidth>=760)setSidebar(false,false);}
try{sidebarPinned=
  localStorage.getItem("ms-sidebar")==="pinned"||
  localStorage.getItem("ms-sidebar")==="expanded";}
catch(e){}
setSidebar(!sidebarPinned,false);
document.addEventListener("click",e=>{
  if(e.target.closest("#sidebar-toggle")){
    sidebarPinned=!sidebarPinned;
    setSidebar(!sidebarPinned);return;}
  if(e.target.closest("nav.thumb button")&&!sidebarPinned)
    /* Navigating collapses at once: the expanded overlay
       must not clip the page the user just opened, even
       while the pointer still rests on the rail. */
    setSidebar(true,false);});
document.addEventListener("pointerover",e=>{
  if(e.target.closest&&e.target.closest("nav.thumb"))
    sidebarTransientExpand();});
document.addEventListener("pointerout",e=>{
  if(e.target.closest&&e.target.closest("nav.thumb")&&
     !(e.relatedTarget&&e.relatedTarget.closest&&
       e.relatedTarget.closest("nav.thumb")))
    sidebarAutoCollapse();});
document.addEventListener("focusin",e=>{
  if(e.target.closest&&e.target.closest("nav.thumb"))
    sidebarTransientExpand();});
document.addEventListener("focusout",e=>{
  if(e.target.closest&&e.target.closest("nav.thumb"))
    sidebarAutoCollapse();});
document.addEventListener("keydown",e=>{
  if(e.key!=="["||e.metaKey||e.ctrlKey||e.altKey)return;
  const tag=(e.target&&e.target.tagName)||"";
  if(tag==="INPUT"||tag==="TEXTAREA"||tag==="SELECT"||
     (e.target&&e.target.isContentEditable))return;
  sidebarPinned=!sidebarPinned;
  setSidebar(!sidebarPinned);});
/* About popover: the honesty copy lives behind the header info
   icon, not as permanent header text (Rangga 19 Dec night).
   Non-modal dialog: Esc / outside click closes, focus returns
   to the info button. #demo-badge/#demo-detail/#status-line
   keep their ids inside it, so connected/demo labelling and
   the theme.js header mirror keep working unchanged. */
function setAbout(open,restoreFocus){
  const pop=$("#about-popover"),btn=$("#about-open");
  if(!pop||!btn)return;
  pop.hidden=!open;
  btn.setAttribute("aria-expanded",open?"true":"false");
  if(open){const c=$("#about-close");
    if(c)c.focus({preventScroll:true});}
  else if(restoreFocus)btn.focus({preventScroll:true});}
document.addEventListener("click",e=>{
  if(e.target.closest("#about-open")){
    setAbout($("#about-popover").hidden,true);return;}
  if(e.target.closest("#about-close")){setAbout(false,true);return;}
  const pop=$("#about-popover");
  if(pop&&!pop.hidden&&!e.target.closest("#about-popover"))
    setAbout(false,false);});
document.addEventListener("keydown",e=>{
  const pop=$("#about-popover");
  if(e.key==="Escape"&&pop&&!pop.hidden)setAbout(false,true);});
/* Checkpoint panel: slides in from the right behind the header
   icon left of Browser; Esc / outside click closes. */
function setCheckpoint(open,restoreFocus){
  const panel=$("#checkpoint-card"),btn=$("#checkpoint-open");
  if(!panel||!btn)return;
  panel.classList.toggle("open",open);
  /* right-open pushes main + hides rail: only for the
     floating host, never when inline in rail/right pane. */
  const floatingHost=panel.parentElement===document.body
    ||panel.parentElement.classList.contains("app-shell");
  document.body.classList.toggle("right-open",
    open&&floatingHost);
  panel.setAttribute("aria-hidden",open?"false":"true");
  if(open)panel.removeAttribute("inert");
  else panel.setAttribute("inert","");
  btn.setAttribute("aria-expanded",open?"true":"false");
  if(open){loadCheckpoints().catch(()=>{});
    const c=$("#checkpoint-close");
    if(c)c.focus({preventScroll:true});}
  else{if(typeof setCheckpointConfirm==="function")
      setCheckpointConfirm(null);
    if(restoreFocus)btn.focus({preventScroll:true});}}
document.addEventListener("click",e=>{
  if(e.target.closest("#checkpoint-open")){
    setCheckpoint(!$("#checkpoint-card").classList.contains("open"),true);return;}
  if(e.target.closest("#checkpoint-close")){setCheckpoint(false,true);return;}
  const panel=$("#checkpoint-card");
  if(panel&&panel.classList.contains("open")&&
     !e.target.closest("#checkpoint-card"))
    setCheckpoint(false,false);});
document.addEventListener("keydown",e=>{
  const panel=$("#checkpoint-card");
  if(e.key!=="Escape"||!panel||!panel.classList.contains("open"))return;
  const confirmBox=$("#checkpoint-confirm");
  if(confirmBox&&!confirmBox.hidden&&
     typeof setCheckpointConfirm==="function"){
    setCheckpointConfirm(null);return;}
  setCheckpoint(false,true);});
/* Escape inside an embedded frame (IDE / Proof surface)
   reaches this parent via postMessage; closing drawer,
   float panel or About stays owned here, never duplicated
   per frame. Same-origin frames we embedded only. */
window.addEventListener("message",e=>{
  if(e.origin!==location.origin)return;
  if(!e.data||e.data.type!=="ms-escape")return;
  const frames=[$("#ide-frame"),$("#proof-frame")];
  if(!frames.some(f=>f&&f.contentWindow===e.source))return;
  if(document.body.classList.contains("drawer-open")){
    const c=$("#drawer-close");if(c)c.click();return;}
  const openFloat=$(".float-panel.open .float-close");
  if(openFloat){openFloat.click();return;}
  const pop=$("#about-popover");
  if(pop&&!pop.hidden)setAbout(false,true);});
/* Proof loading indicator, one owner (21 Dec 2026
   reaudit): surfaces take 1-2.5s in the frame, and the
   old surface under the new title read as the wrong
   page. Show the overlay on a real src change, clear it
   on that surface's load event (pathname-checked, so a
   rapid second click is not cleared by the first load),
   say so honestly if it drags, and never trap the frame
   behind the overlay if load never fires. */
let proofLoadTimer=null,proofExpected=null;
function proofLoadingSay(name,slow){
  const dict=(I18N[state.settings.language]||I18N.English).proof;
  const text=$("#proof-loading-text");
  if(text&&dict)text.textContent=
    (slow?dict.loadingSlow:dict.loading).replace("{name}",name);}
function clearProofLoading(){
  proofExpected=null;
  if(proofLoadTimer){clearTimeout(proofLoadTimer);
    proofLoadTimer=null;}
  const box=$("#proof-loading");
  if(box)box.hidden=true;
  const view=$("#view-proof");
  if(view)view.removeAttribute("aria-busy");}
function setProofLoading(name,target){
  proofExpected=target;
  const box=$("#proof-loading");
  if(box)box.hidden=false;
  const view=$("#view-proof");
  if(view)view.setAttribute("aria-busy","true");
  proofLoadingSay(name,false);
  if(proofLoadTimer)clearTimeout(proofLoadTimer);
  proofLoadTimer=setTimeout(()=>{
    if(proofExpected!==target)return;
    proofLoadingSay(name,true);
    proofLoadTimer=setTimeout(()=>{
      if(proofExpected===target)clearProofLoading();},15000);
  },20000);}
const proofFrameEl=$("#proof-frame");
/* Escape closes the floating Proof panel (same owner as the
   Close button); focus returns to the surface link that opened it. */
document.addEventListener("keydown",e=>{
  if(e.key!=="Escape")return;
  const pv=$("#view-proof");
  if(pv&&pv.classList.contains("open")){
    pv.classList.remove("open");
    pv.setAttribute("aria-hidden","true");
    const cur=$(".surfaces a[data-proof][aria-current]");
    if(cur)cur.focus({preventScroll:true});}});
if(proofFrameEl)proofFrameEl.addEventListener("load",()=>{
  if(!proofExpected)return;
  let path="";
  try{path=proofFrameEl.contentWindow.location.pathname;}
  catch(_){path="";}
  if(!path||path.endsWith("/"+proofExpected))
    clearProofLoading();});
document.addEventListener("click", e=>{
  const proofClose=e.target.closest("#proof-close");
  if(proofClose){const pv=$("#view-proof");
    if(pv){pv.classList.remove("open");
      pv.setAttribute("aria-hidden","true");}
    return;}
  /* Click outside closes the floating Proof panel (smooth slide
     via the CSS transition); the panel is non-modal, so the page
     behind stays usable while it is open. */
  const proofOpen=$("#view-proof");
  if(proofOpen&&proofOpen.classList.contains("open")
     &&!e.target.closest("#view-proof")
     &&!e.target.closest("a[data-proof]")){
    proofOpen.classList.remove("open");
    proofOpen.setAttribute("aria-hidden","true");}
  const more=e.target.closest("#nav-more");
  if(more){const open=$("#thumb").classList.toggle("proof-open");
    more.setAttribute("aria-expanded", open?"true":"false");}
  /* Proof cluster opens inside the shell (Rangga, 20 Dec
     2026): Work already did, Proof used to jump pages like
     switching apps. The href stays as the no-JS fallback;
     with JS the surface loads in the proof frame and chat,
     status and token stay alive. */
  const proof=e.target.closest("a[data-proof]");
  if(proof){e.preventDefault();
    const frame=$("#proof-frame"),title=$("#proof-title"),
      expand=$("#proof-expand");
    if(frame&&frame.getAttribute("src")!==proof.dataset.proof){
      setProofLoading(proof.textContent.trim(),
        proof.dataset.proof);
      frame.src=proof.dataset.proof;}
    if(title)title.textContent=proof.textContent.trim();
    if(expand)expand.href=proof.dataset.proof;
    /* Floating side panel: opening Proof never moves or
       replaces the view underneath (reaudit UI request). */
    const proofView=$("#view-proof");
    if(proofView){proofView.classList.add("open");
      proofView.setAttribute("aria-hidden","false");
      $("#proof-close")?.focus({preventScroll:true});}
    if(typeof loadReview==="function")
      loadReview().catch(()=>{});
    $$(".surfaces a[data-proof]").forEach(a=>{
      if(a===proof)a.setAttribute("aria-current","page");
      else a.removeAttribute("aria-current");});
    const moreBtn=$("#nav-more");
    if(moreBtn)moreBtn.setAttribute("aria-pressed","true");
    $("#thumb").classList.remove("proof-open");
    if(moreBtn)moreBtn.setAttribute("aria-expanded","false");
    return;}
  const link=e.target.closest("[data-view-link]");
  if(link){
    /* Nav toggle for floating panels: second click closes,
       minimized click restores; programmatic show() opens. */
    const fv=link.dataset.viewLink;
    if(FLOAT_VIEWS[fv]&&floatOpenView===fv){
      const box=$("#ms-float-"+fv);
      if(box&&box.classList.contains("minimized"))
        box.classList.remove("minimized");
      else closeFloat(fv,true);
    }else show(fv);
    const moreBtn=$("#nav-more");
    if(moreBtn)moreBtn.removeAttribute("aria-pressed");
    $("#thumb").classList.remove("proof-open");
    $("#nav-more").setAttribute("aria-expanded","false");}
  const wiz=e.target.closest("[data-wizard]");
  if(wiz){const n=Number(wiz.dataset.wizard);
    [1,2,3].forEach(i=>{$("#wizard-"+i).hidden = i!==n;
      $("#stepbar-"+i).classList.toggle("done", i<=n);});
    const dict=I18N[state.settings.language]||I18N.English;
    $("#wizard-progress").textContent=
      dict.wizardStep[0]+n+dict.wizardStep[1]+dict.wizard[n];
    const head=$("#wizard-"+n+" h2");
    if(head){head.setAttribute("tabindex","-1");
      head.focus({preventScroll:true});}}
});
/* Channels + connectors: one-tap cards */
const CHANNELS=["Telegram","WhatsApp","Slack"];
const CONNECTORS=[
 {name:"websearch",label:"Web search (built-in, keyless)",
  needsKey:false,vaultKey:null,scopes:["read"],
  hosts:["api.duckduckgo.com","en.wikipedia.org",
   "api.openalex.org","api.crossref.org","hn.algolia.com"],
  setup:["Built in, keyless","Tap Enable"],
  help:"Built-in keyless research. No key."},
 {name:"browser",label:"Browser",needsKey:false,vaultKey:null,
  scopes:["read"],hosts:[],
  setup:["Tap Enable",
   "MotherShip asks before opening pages for you"],
  help:"Open pages for you. Asks before browsing."},
 {name:"email",label:"Email",needsKey:false,placeholder:true,
  vaultKey:"email_api_key",scopes:["read","send"],
  hosts:["api.mail.example"],
  setup:["Not connected yet: no mail provider is plugged in (placeholder slot)",
   "No key is asked for or stored while it is only a placeholder"],
  help:"Not connected yet: no mail provider is plugged in (placeholder slot)."},
 {name:"calendar",label:"Calendar",needsKey:false,
  placeholder:true,
  vaultKey:"calendar_api_key",scopes:["read","write"],
  hosts:["api.calendar.example"],
  setup:["Not connected yet: no calendar provider is plugged in (placeholder slot)",
   "No key is asked for or stored while it is only a placeholder"],
  help:"Not connected yet: no calendar provider is plugged in (placeholder slot)."},
 {name:"files",label:"Files",needsKey:false,vaultKey:null,
  scopes:["read","write"],hosts:[],
  setup:["There is no folder picker yet: turning this on "+
    "only records your permission (consent)",
   "No folder is picked, read, or written by this connector"],
  help:"No folder chosen yet, enabling records consent "+
   "only; no folder is picked, read, or written."},
 {name:"subq",label:"SubQ Savant + Snap (your key)",
  needsKey:true,vaultKey:"subq_api_key",scopes:["spending"],
  hosts:["api.subq.ai"],
  setup:["Get a SubQ API key from your own SubQ account",
   "Paste it once; it goes into the locked key store (vault) and is never shown again",
   "Tick the spending permission and tap Enable; each Frigate agent "+
   "run still asks your approval and shows token usage"],
  help:"The main brain, using your own key (BYOK). Starts "+
   "off. Frigate agent runs make one capped Savant call per "+
   "approval, on your key."},
 {name:"byok",label:"Another AI provider, your own key (BYOK)",
  needsKey:true,vaultKey:"byok_api_key",scopes:["spending"],
  hosts:["api.openai.com","api.x.ai","api.deepseek.com",
   "generativelanguage.googleapis.com","api.groq.com",
   "openrouter.ai","api.mistral.ai","api.together.xyz"],
  setup:["The default is SubQ Savant; this is only for another provider you choose",
   "Set the provider address (BYOK base URL, approved providers only) and model in Settings below, then paste the key once into the locked key store (vault)",
   "Choose Other API as the brain to drive chat with it; incomplete setup blocks Savant instead of silently using it"],
  help:"Use a different AI provider with your own key (BYOK). "+
   "The default stays SubQ. Your key sits in the locked key "+
   "store (vault) and is never shown; this drives chat only "+
   "when Other API is chosen as the brain, setup is complete, "+
   "and the provider is on the approved list (allowlisted "+
   "hosts only)."},
 {name:"telegram",label:"Telegram bot (your bot token)",
  needsKey:true,vaultKey:"telegram_bot_token",scopes:["send"],
  hosts:["api.telegram.org"],
  setup:["Create a bot with @BotFather and paste its token once; it goes into the locked key store (vault) and is never shown again",
   "Tick the send permission and tap Enable (a bot token can send, so there is no read-only grant)",
   "Then tick Telegram under Chat channels and put your numeric chat id in the Telegram chat allowlist; empty allowlist means nobody can talk to it"],
  help:"Polling chat channel, starts OFF. Long-polling "+
   "runs only while Telegram is ticked, the allowlist names "+
   "your chat id, and this connector is enabled. Replies are "+
   "text only; risky actions still need an approval card."},
 {name:"slack",label:"Slack bot (your bot token)",
  needsKey:true,vaultKey:"slack_bot_token",scopes:["send"],
  hosts:["slack.com"],
  extraKeys:[{vaultKey:"slack_signing_secret",
   label:"Slack signing secret"}],
  setup:["Create a Slack app, install it to your workspace, and paste its bot token once; it goes into the locked key store (vault) and is never shown again",
   "Paste the app signing secret in the extra field on this card; unsigned events are refused",
   "Tick the send permission and tap Enable (a bot token can send, so there is no read-only grant)",
   "Then tick Slack under Chat channels, put your Slack user id in the Slack allowlist, and point the Slack Events API request URL at your HTTPS tunnel or proxy for /api/channels/slack/events (docs/CHANNELS.md)"],
  help:"Webhook chat channel, starts OFF. Signed Slack "+
   "events are accepted only while Slack is ticked, the "+
   "allowlist names your user id, and this connector is "+
   "enabled with both secrets stored. Replies are text "+
   "only; risky actions still need an approval card."},
 {name:"whatsapp",label:"WhatsApp Cloud API (your access token)",
  needsKey:true,vaultKey:"whatsapp_access_token",
  scopes:["send"],hosts:["graph.facebook.com"],
  extraKeys:[{vaultKey:"whatsapp_app_secret",
   label:"WhatsApp app secret"},
   {vaultKey:"whatsapp_verify_token",
    label:"WhatsApp verify token (you invent it)"}],
  setup:["In your Meta WhatsApp app, create a system-user access token and paste it once; it goes into the locked key store (vault) and is never shown again",
   "Paste the app secret and a verify token you invent in the extra fields on this card; unsigned messages are refused",
   "Tick the send permission and tap Enable (an access token can send, so there is no read-only grant)",
   "Then tick WhatsApp under Chat channels, put your number in the WhatsApp allowlist and the phone number id in its setting, and point the Meta webhook callback URL at your HTTPS tunnel or proxy for /api/channels/whatsapp/webhook (docs/CHANNELS.md)"],
  help:"Webhook chat channel, starts OFF. Signed WhatsApp "+
   "messages are accepted only while WhatsApp is ticked, "+
   "the allowlist names your number, the phone number id "+
   "is set, and this connector is enabled with all secrets "+
   "stored. Replies are text only; risky actions still "+
   "need an approval card."},
 {name:"local_model",
  label:"Local model on this machine (optional key)",
  needsKey:false,vaultKey:"local_model_api_key",
  scopes:["read"],hosts:["127.0.0.1","localhost"],
  setup:["No key is required: Ollama and LM Studio usually "+
   "need none, and chat drives keyless without this connector",
   "Only if your local server wants a key: paste it once "+
   "into the locked key store (vault), tick read, tap Enable",
   "The key is only ever sent to 127.0.0.1 or localhost "+
   "on this machine"],
  help:"Optional key for a model server on this machine "+
   "only (loopback). Starts off; the local model itself is "+
   "turned on in Settings below and needs no key by default."},
 {name:"media_generation",
  label:"Media generation (optional, not connected yet)",
  needsKey:false,placeholder:true,
  vaultKey:"media_generation_api_key",scopes:["spending"],
  hosts:["api.media-generation.example"],
  setup:["Not connected yet: no media generation provider is plugged in (placeholder slot)",
   "No key is asked for or stored while it is only a placeholder"],
  help:"Not connected yet: no media generation provider is "+
   "plugged in (placeholder slot). Never required for core "+
   "chat or for understanding what you send. Generation "+
   "would need spending permission; sending or publishing "+
   "generated media would need its own send/public "+
   "approval."}];
/* Consent facts shown before Enable (v0.7.0 lane B P1-2):
   scopes offered, provider hosts, setup steps. Enable grants
   read-only by default; send/write are separate opt-ins. */
function connText(c,field){
  const dict=I18N[state.settings.language]||I18N.English;
  const loc=dict.connectors&&dict.connectors[c.name];
  return (loc&&loc[field])||c[field];}
function consentHtml(c,srv,note){
  const scopes=(srv&&srv.scopes)||c.scopes||[];
  const hosts=(srv&&srv.hosts)||c.hosts||[];
  const setup=(srv&&srv.setup)||connText(c,"setup")||[];
  let h=`<p class="hint">${esc(uiText("scopesOffered",{scopes:scopes.join(", ")||uiText("noneWord")}))}`;
  /* Granted scopes (v0.7.1 lane B P1-2): what consent was
     actually recorded, from the server payload, never
     inferred from the offered list. Absent field = honest
     unknown, not a guess. */
  if(srv&&srv.enabled){
    if(Array.isArray(srv.granted_scopes)){
      const notGranted=scopes.filter(
        x=>!srv.granted_scopes.includes(x));
      h+=`<br>${esc(uiText("grantedScopes",{scopes:srv.granted_scopes.join(", ")||uiText("noneWord")}))}`+
       (notGranted.length?`<br>${esc(uiText("notGrantedScopes",{scopes:notGranted.join(", ")}))}`:"");
    }else h+=`<br>${esc(uiText("grantedUnknown"))}`;
  }
  h+=
   `<br>${esc(uiText("providerHosts",{hosts:hosts.length?hosts.join(", "):uiText("hostsNoneLocal")}))}`;
  if(c.name==="files")h+=`<br>${esc(uiText("folderNoneYet"))}`;
  h+="</p>";
  /* Setup steps + granted-none boilerplate fold away:
     scopes/hosts above stay visible before Enable,
     the card stops being a text wall (wizard step 2). */
  let extra=note?esc(note):"";
  if(srv&&!srv.enabled)
    extra+=(extra?"<br>":"")+esc(uiText("grantedNoneOff"));
  else if(!srv)extra+=(extra?"<br>":"")+esc(uiText("grantedNonePreview"));
  if(setup.length)extra+=(extra?"<br>":"")+
    esc(uiText("howToSetUp",{setup:setup.join("; ")}));
  if(extra)h+=`<details class="conn-details"><summary>`+
    esc(uiText("moreDetails"))+
    `</summary><p class="hint">${extra}</p></details>`;
  return h;}
function scopeOptIns(c,srv){
  const scopes=(srv&&srv.scopes)||c.scopes||[];
  const extra=scopes.filter(x=>x!=="read");
  if(!extra.length)return "";
  return extra.map(x=>`<label class="hint" style="display:block">`+
   `<input type="checkbox" data-scope-for="${esc(c.name)}" `+
   `value="${esc(x)}"> ${esc(uiText("alsoAllowScope",{scope:x}))}</label>`
  ).join("");}
function channelCard(name){
  /* All three channels are wired and born OFF: Telegram
     polls (allowlist + bot token), Slack/WhatsApp accept
     signed webhooks (allowlist + secrets + the operator's
     HTTPS tunnel or proxy). The server label names the
     exact missing piece; preview copy never claims a
     connection. */
  const on=!!state.channels[name];
  const key=name.toLowerCase();
  const st=localConnected&&channelStatus
    ?channelStatus[key]:null;
  const status=st&&typeof st.label==="string"?st.label
    :(on?uiText("channelEnabledPage"):uiText("channelOffStatus"));
  return `<article class="conn-row"><div class="conn-main"><h3>${esc(name)}
   <span class="badge ${on?"on":""}">${esc(uiText(on?"enabledBadge":"offBadge"))}</span>
   ${st&&st.running?`<span class="badge on">${esc(uiText("pollingBadge"))}</span>`:""}
   ${st&&st.ready&&!st.running?`<span class="badge on">${esc(uiText("webhookReadyBadge"))}</span>`:""}</h3>
   <p class="hint">${esc(status)} ${esc(uiText("channelTextOnly"))}</p></div>
   <div class="conn-side"><button type="button" data-channel="${esc(name)}"
   aria-label="${esc(uiText(on?"disableChannelAria":"enableChannelAria",{name:name}))}"
   data-tip="${esc(uiText(on?"disableChannelTip":"enableChannelTip",{name:name}))}">
   ${esc(uiText(on?"disableWord":"enableWord"))}</button></div></article>`;
}
function extraKeyLabel(k){
  if(k.vaultKey==="slack_signing_secret")
    return uiText("extraKeyLabel_slack_signing_secret");
  if(k.vaultKey==="whatsapp_app_secret")
    return uiText("extraKeyLabel_whatsapp_app_secret");
  if(k.vaultKey==="whatsapp_verify_token")
    return uiText("extraKeyLabel_whatsapp_verify_token");
  return k.label;}
function extraKeysHtml(c){
  /* Extra channel secrets (Slack signing secret, WhatsApp
     app secret + verify token): same locked store, never
     shown, saved/removed independently of Enable so they
     can rotate while the channel runs. */
  if(!c.extraKeys||!c.extraKeys.length)return "";
  return c.extraKeys.map(k=>{
    const stored=vaultKeys.includes(k.vaultKey);
    const label=extraKeyLabel(k);
    return `<label class="hint" style="display:block">${esc(label)}
     ${esc(uiText(stored?"extraKeySaved":"extraKeyNotSaved"))}
     <input type="password" autocomplete="new-password"
     data-extra-key-for="${esc(k.vaultKey)}"
     placeholder="${esc(uiText(stored?"extraKeyReplacePlaceholder":"extraKeyPastePlaceholder"))}"
     aria-label="${esc(label)}"></label>
     <button type="button" data-extra-key-save="${esc(k.vaultKey)}"
     aria-label="${esc(uiText("extraKeySaveAria",{label:label}))}">${esc(uiText("extraKeySaveWord",{label:label}))}</button>
     ${stored?`<button type="button" data-extra-key-remove="${esc(k.vaultKey)}"
     aria-label="${esc(uiText("extraKeyRemoveAria",{label:label}))}">${esc(uiText("extraKeyRemoveWord"))}</button>`:""}`;
  }).join("");
}
function connectorCard(c){
  if(localConnected){
    const srv=connectorServer[c.name]||{};
    const on=!!srv.enabled;
    const keyStored=!!srv.key_stored||
      (c.vaultKey&&vaultKeys.includes(c.vaultKey));
    const seam=!!(c.placeholder||srv.placeholder);
    const wiring=seam
      ? uiText("seamWiring")
      : (typeof srv.wiring==="string"&&srv.wiring
        ? srv.wiring+"."
        : uiText("consentWiring"));
    return `<article class="conn-row"><div class="conn-main"><h3>${esc(connText(c,"label"))}
     <span class="badge ${on?"on":""}">${esc(uiText(seam?"notConnectedYetBadge":on?"enabledBadge":"offBadge"))}</span>
     ${srv.custom?`<span class="badge">${esc(uiText("customBadge"))}</span>`:""}
     ${srv.needs_retest?`<span class="badge">${esc(uiText("needsRetestBadge"))}</span>`:""}
     ${c.needsKey?`<span class="badge ${keyStored?"on":""}">${esc(uiText(keyStored?"keySavedBadge":"noKeyBadge"))}</span>`:""}</h3>
     <p class="hint">${esc(connText(c,"help"))}${srv.needs_retest&&srv.reason?" "+esc(srv.reason):""}</p>
     ${consentHtml(c,srv,wiring)}
     ${on||srv.custom||seam?"":scopeOptIns(c,srv)}</div><div class="conn-side">
     ${seam&&!on?`<p class="hint">${esc(uiText("seamNoEnable"))}</p>`
       :c.needsKey&&!on?`<input type="password" autocomplete="new-password"
       data-key-for="${esc(c.name)}"
       placeholder="${esc(uiText(keyStored?"keyReplacePlaceholder":"keyPastePlaceholder"))}"
       aria-label="${esc(uiText("apiKeyAria",{label:connText(c,"label")}))}">`:""}
     ${seam&&!on?""
       :srv.custom&&!on&&!srv.needs_retest
       ?`<p class="hint">${esc(uiText("customActivateNote"))}</p>`
       :`<button data-connector="${esc(c.name)}" aria-label="${esc(uiText(on||srv.needs_retest?"turnOffAria":"enableAria",{label:connText(c,"label")}))}">
     ${esc(uiText(on||srv.needs_retest?"turnOffWord":"enableWord"))}</button>`}
     ${c.vaultKey&&keyStored?`<button data-vault-revoke="${esc(c.name)}">
     ${esc(uiText("removeKey"))}</button>`:""}
     ${extraKeysHtml(c)}</div></article>`;
  }
  const on=state.connectors[c.name];
  if(c.placeholder){
    return `<article class="conn-row"><div class="conn-main"><h3>${esc(connText(c,"label"))}
     <span class="badge">${esc(uiText("notConnectedYetBadge"))}</span></h3>
     <p class="hint">${esc(connText(c,"help"))}</p>
     ${consentHtml(c,null,uiText("previewPlaceholderNote"))}</div><div class="conn-side">
     <p class="hint">${esc(uiText("seamNoEnable"))}</p>
     </div></article>`;}
  return `<article class="conn-row"><div class="conn-main"><h3>${esc(connText(c,"label"))}
   <span class="badge ${on?"on":""}">${esc(uiText(on?"previewOnBadge":"offBadge"))}</span></h3>
   <p class="hint">${esc(connText(c,"help"))}${c.extraKeys?esc(uiText("previewExtraKeysNote",{fields:c.extraKeys.map(k=>extraKeyLabel(k)).join(", ")})):""}</p>
   ${consentHtml(c,null,uiText("previewConsentNote",{command:"neugi-mothership app"}))}</div><div class="conn-side">
   ${c.needsKey&&!on?`<input type="password" autocomplete="new-password"
     data-key-for="${esc(c.name)}"
     placeholder="${esc(uiText("keyPastePreviewPlaceholder"))}"
     aria-label="${esc(uiText("apiKeyAria",{label:connText(c,"label")}))}">`:""}
   <button data-connector="${esc(c.name)}" aria-label="${esc(uiText(on?"turnOffPreview":"enablePreview"))} ${esc(connText(c,"label"))}">
   ${esc(uiText(on?"turnOffPreview":"enablePreview"))}</button></div></article>`;
}
function captureFocus(){
  // Rebuilding cards via innerHTML drops the focused control to
  // <body> (C-22); remember which control it was so the render
  // can restore focus to its replacement.
  const el=document.activeElement;
  if(!el||el===document.body||!el.dataset)return null;
  const kind=el.dataset.channel?"channel"
    :el.dataset.connector?"connector"
    :el.dataset.setting?"setting"
    :el.dataset.settingMulti?"settingMulti":null;
  if(!kind)return null;
  const holder=el.closest("[id]");
  return {kind,value:el.dataset[kind],
    holder:holder?holder.id:null,
    keyValue:el.value};
}
function restoreFocus(saved){
  if(!saved)return;
  const attr={channel:"data-channel",connector:"data-connector",
    setting:"data-setting",
    settingMulti:"data-setting-multi"}[saved.kind];
  const scope=saved.holder?document.getElementById(saved.holder)
    :document;
  if(!scope)return;
  const candidates=$$("["+attr+'="'+CSS.escape(saved.value)+'"]',scope);
  const target=candidates.find(el=>saved.kind!=="settingMulti"
    ||el.value===saved.keyValue)||candidates[0];
  if(target)target.focus({preventScroll:true});
}
function renderCards(clearKeyFor){
  // Demo key inputs are never retained across renders: a typed
  // key must not linger in the DOM (v0.5.9 P2).
  const savedFocus=captureFocus();
  $("#channel-cards").innerHTML=CHANNELS.map(channelCard).join("");
  $("#settings-channels").innerHTML=CHANNELS.map(channelCard).join("");
  /* Custom connectors render from the server payload
     (v0.7.1 lane B P2-5), not only the 5 built-ins: an
     active custom card must be visible and revocable here. */
  const customCards=localConnected?Object.keys(connectorServer)
    .filter(n=>!CONNECTORS.some(c=>c.name===n))
    .map(n=>{const srv=connectorServer[n];
      return connectorCard({name:n,label:srv.label||n,
        needsKey:false,vaultKey:null,
        scopes:srv.scopes||[],hosts:srv.hosts||[],
        setup:srv.setup||[],
        help:uiText("customConnectorHelp")});}).join(""):"";
  $("#connector-cards").innerHTML=
    CONNECTORS.map(connectorCard).join("")+customCards;
  /* Wizard step 2 decision load: ready services first,
     key/not-ready folded under Later. Enabled cards stay
     visible; consent itself is unchanged, step 3 review
     is not duplicated here. */
  const wizardReady=CONNECTORS.filter(c=>{
    const srv=connectorServer[c.name]||{};
    return srv.enabled||(!c.placeholder&&!srv.placeholder&&
      !c.needsKey);});
  const wizardLater=CONNECTORS.filter(
    c=>!wizardReady.includes(c));
  $("#wizard-connectors").innerHTML=
    `<p class="hint">${esc(uiText("wizardReadyHint"))}</p>`+
    wizardReady.map(connectorCard).join("")+
    (wizardLater.length
      ?`<details class="wizard-later"><summary>`+
       esc(uiText("wizardLaterSummary")
         .replace("{count}",wizardLater.length))+
       `</summary>`+wizardLater.map(connectorCard).join("")+
       `</details>`:"");
  renderWizardGranted();
  $("#raw-config").textContent=JSON.stringify(state,null,2);
  restoreFocus(savedFocus);
}
document.addEventListener("click", async e=>{
  const ch=e.target.closest("[data-channel]");
  if(ch){const n=ch.dataset.channel;
    if(settingsSaveInFlight.has("channels_enabled")){
      toast(uiText("stillSaving"));return;}
    settingsSaveInFlight.add("channels_enabled");
    const prevChannels=[...state.settings.channels_enabled];
    state.channels[n]=!state.channels[n];
    state.settings.channels_enabled=CHANNELS.filter(
      c=>state.channels[c]);
    renderCards();renderSettings();
    if(localConnected){
      const r=await persistSetting("channels_enabled");
      settingsSaveInFlight.delete("channels_enabled");
      if(r==="saved"){toast(uiText(state.channels[n]
        ?"channelEnabled":"channelDisabled",{name:n}));
        refreshConnectedState().catch(()=>{});}
      else if(r==="failed"){
        // The card must not keep showing an unsaved value.
        state.settings.channels_enabled=prevChannels;
        CHANNELS.forEach(c=>{state.channels[c]=
          prevChannels.includes(c);});
        renderCards();renderSettings();
        refreshConnectedState().catch(()=>{});}}
    else{settingsSaveInFlight.delete("channels_enabled");
      toast(uiText("previewChannel",{name:n,
        state:uiText(state.channels[n]?"connectedWord"
          :"disconnectedWord")}));}
    return;}
  const eks=e.target.closest("[data-extra-key-save]");
  if(eks&&localConnected){
    const name=eks.dataset.extraKeySave;
    const field=eks.closest(".card")
      .querySelector("input[data-extra-key-for='"+
        CSS.escape(name)+"']");
    const typed=field?field.value.trim():"";
    if(field)field.value="";
    if(!typed){toast(uiText("pasteKeyFirst"));return;}
    eks.disabled=true;
    try{
      const r=await api("/api/vault/put",
        {name:name,secret:typed});
      if(!r||r.stored!==true)
        throw new Error("the app did not confirm the key was stored");
      await refreshConnectedState();
      toast(uiText("extraKeySaved"));
    }catch(err){toast(uiText("notChanged",{error:err.message}));
      renderCards();}
    return;}
  const ekr=e.target.closest("[data-extra-key-remove]");
  if(ekr&&localConnected){
    const name=ekr.dataset.extraKeyRemove;
    ekr.disabled=true;
    try{
      const r=await api("/api/vault/revoke",{name:name});
      if(!r||r.revoked!==true)
        throw new Error("the app did not confirm the key was removed");
      await refreshConnectedState();
      toast(uiText("extraKeyRemoved"));
    }catch(err){toast(uiText("keyNotRemoved",{error:err.message}));
      renderCards();}
    return;}
  const vr=e.target.closest("[data-vault-revoke]");
  if(vr&&localConnected){
    const spec=CONNECTORS.find(c=>c.name===vr.dataset.vaultRevoke);
    if(!spec||!spec.vaultKey)return;
    vr.disabled=true;
    try{
      const r=await api("/api/vault/revoke",{name:spec.vaultKey});
      if(!r||r.revoked!==true)
        throw new Error(uiText("errKeyRemovedUnconfirmed"));
      await refreshConnectedState();
      toast(uiText("keyRemoved",{label:spec.label}));
    }catch(err){toast(uiText("keyNotRemoved",{error:err.message}));
      renderCards();}
    return;}
  const cn=e.target.closest("[data-connector]");
  if(cn){const n=cn.dataset.connector;
    const srv0=connectorServer[n]||{};
    const spec=CONNECTORS.find(c=>c.name===n)||
      (localConnected&&srv0.custom?{name:n,
        label:srv0.label||n,needsKey:false,vaultKey:null,
        scopes:srv0.scopes||[]}:null);
    if(localConnected&&spec){
      const srv=connectorServer[n]||{};
      const field=cn.closest(".card")
        .querySelector("input[data-key-for]");
      const typed=field?field.value.trim():"";
      if(field)field.value="";
      cn.disabled=true;
      try{
        if(srv.enabled||srv.needs_retest){
          const r=await api("/api/connectors",
            {name:n,action:"revoke"});
          if(!r||r.enabled!==false)
            throw new Error(uiText("errTurnOffUnconfirmed"));
          await refreshConnectedState();
          toast(uiText("connectorOff",{label:spec.label}));
        }else{
          if(spec.needsKey&&typed){
            const put=await api("/api/vault/put",
              {name:spec.vaultKey,secret:typed});
            if(!put||put.stored!==true)
              throw new Error(uiText("errKeyStoredUnconfirmed"));
          }else if(spec.needsKey&&!srv.key_stored&&
              !vaultKeys.includes(spec.vaultKey)){
            toast(uiText("pasteKeyFirst"));
            renderCards();
            const f=document.querySelector(
              "input[data-key-for='"+CSS.escape(n)+"']");
            if(f)f.focus();
            return;}
          const offered=(srv.scopes||spec.scopes||[]);
          const opted=[...cn.closest(".card")
            .querySelectorAll("input[data-scope-for]:checked")]
            .map(x=>x.value).filter(x=>offered.includes(x));
          const granted=[...(offered.includes("read")
            ?["read"]:[]),...opted];
          if(!granted.length)
            throw new Error("no read-only scope to grant; "+
              "nothing was enabled");
          const r=await api("/api/connectors",
            {name:n,action:"enable",scopes:granted});
          if(!r||r.enabled!==true)
            throw new Error(uiText("errEnableUnconfirmed"));
          await refreshConnectedState();
          toast(uiText("connectorEnabledToast",{label:spec.label})+
            (spec.needsKey?uiText("keySavedSuffix"):"")+
            uiText("scopesGrantedSuffix",{scopes:
              Array.isArray(r.scopes)?r.scopes.join(", ")
              :granted.join(", ")})+
            (n==="subq"
             ? uiText("frigateRunsSuffix")
             : uiText("liveHeldSuffix")));}
      }catch(err){toast(uiText("notChanged",{error:err.message}));
        renderCards();}
      return;}
    if(!state.connectors[n] && spec && spec.needsKey){
      const field=cn.closest(".card")
        .querySelector("input[data-key-for]");
      if(!field || !field.value.trim()){
        toast(uiText("previewPasteKey"));
        if(field)field.focus();
        return;}
      field.value="";}
    state.connectors[n]=!state.connectors[n];
    renderCards(n);
    toast(uiText(state.connectors[n]
      ?"previewNothingEnabled":"previewTurnedOff"));}
});
/* Settings: visual controls only. The non-English strings in
   I18N below are localization data for the language choice,
   not product copy; English is the default surface. */
const I18N={
 "Bahasa Indonesia":{
  nav:{chat:"Obrolan",files:"Berkas",workspace:"Ruang kerja",editor:"Editor",
   terminal:"Terminal",artifacts:"Artefak",roles:"Peran",
   settings:"Pengaturan",proof:"Bukti",work:"Kerja",
   collapse:"Ciutkan",expand:"Lebarkan",
   proofSurfaces:"Permukaan bukti",
   collapseSidebar:"Ciutkan bilah sisi",
   expandSidebar:"Lebarkan bilah sisi"},
  proof:{title:"Bukti",
   hint:"Permukaan bukti terbuka di dalam MotherShip; "+
    "obrolan, status, dan token tetap hidup.",
   expand:"Perluas",expandTip:"Buka halaman penuh",
   loading:"Memuat {name}…",
   loadingSlow:"Masih memuat {name}… permukaan ini lambat; "+
    "tombol Perluas membuka halaman penuhnya.",
   links:{"index.html":"Ringkasan","feed.html":"Umpan",
    "editor.html":"Editor",
    "workspace.html":"Kerja lalu",
    "inspector.html":"Bukti",
    "memory.html":"Memori","meter.html":"Pemakaian",
    "v050.html":"Kemajuan"}},
  chrome:{skip:"Lewati ke konten utama",
   connected:"Tersambung",preview:"Pratinjau",
   about:"Tentang",aboutTitle:"Tentang MotherShip",
   aboutAria:"Tentang MotherShip",closeAbout:"Tutup tentang",
   close:"Tutup",
   aboutTagline:"Kapal induk pembawa bukti, ditenagai "+
    "SubQ Savant + refleks Snap · ",
   browser:"Browser",browserAria:"Buka panel browser",
   browserTip:"Panel browser",browserClose:"Tutup panel browser",
   surfaces:"Permukaan MotherShip",
   footer:"NeuGI MotherShip.",
   pendingOne:"1 persetujuan menunggu",
   pendingMany:" persetujuan menunggu",
   settingsCards:{memory:"Memori & persona",
    experimental:"Fitur eksperimental: yang benar-benar berjalan",
    connectors:"Konektor",mcp:"Alat tambahan yang kamu pasang (server MCP)",
    egress:"Situs yang boleh dihubungi browser agen (egress browser, M4)",
    skills:"Rutinitas browser tersimpan (skill browser, M5)",
    channels:"Kanal obrolan",
    senses:"Melihat dan mendengar: model cadangan gratis, selalu berlabel"},
   /* Labels theme.js renders (float panels, drawer,
      palette): sent via ms-language event + dataset, so
      theme.js keeps no second dictionary. */
   theme:{activity:"Aktivitas",discuss:"Diskusi",
    approvals:"Persetujuan",fleet:"Armada",
    activityTip:"Aktivitas: keadaan langsung, papan tulis, peristiwa",
    discussTip:"Diskusi: opsi, ketuk atau Gas",
    approvalsTip:"Persetujuan: kartu sekali pakai, kedaluwarsa",
    fleetTip:"Armada: jalur Wingman dan tugas Drone",
    activityKicker:"Keadaan langsung, papan tulis, peristiwa",
    discussKicker:"Opsi, ketuk atau Gas",
    approvalsKicker:"Sekali pakai, kartu kedaluwarsa",
    fleetKicker:"Kapten MotherShip, Drone sekali jalan, jalur Wingman (desain)",
    openPanel:"Buka panel ",closePanel:"Tutup panel ",panel:"",
    waiting:", menunggu",
    drawerKicker:"Permukaan MotherShip",drawerTitle:"Browser",
    palette:"Palet perintah",palettePlaceholder:"Lompat ke tampilan, aksi, obrolan, pengaturan, memori…",
    paletteJump:"Lompat ke",browserPanel:"Browser",
    paletteRecent:"Terakhir",paletteActions:"Aksi",
    paletteChat:"Obrolan",paletteSettings:"Pengaturan",
    paletteMemory:"Memori",
    paletteEmpty:"Tidak ada kecocokan. Coba tampilan, aksi, atau kata dari obrolan.",
    organismAction:"Status organisme",approvalsAction:"Persetujuan menunggu",
    checkpointAction:"Checkpoint",densityAction:"Ganti kepadatan",
    shortcutsAction:"Pintasan keyboard",aboutAction:"Tentang MotherShip",updateAction:"Periksa pembaruan",projectAction:"Tambah proyek",
    cycleTheme:"Ganti tema",
    sidepanel:"Ciutkan / lebarkan panel sisi",
    proofSurfaces:"Permukaan bukti"}},
  wizardFull:{titles:{1:"Sambungkan mesin ini",
    2:"Pilih yang boleh dipakai MotherShip",
    3:"Tinjau pilihanmu"},
   manual:"Cadangan token manual",start:"Mulai penyiapan",
   skipChat:"Lewati, langsung obrolan",back:"Kembali",
   continue:"Lanjut",done:"Selesai, mulai obrolan"},
  wizardStep:["Langkah "," dari 3, "],
  wizard:{1:"Selamat datang, sambungkan",
   2:"Pilih yang boleh dipakai MotherShip",
   3:"Tinjau pilihanmu"},
  settingsTitle:"Pengaturan",
  frame:{"Claims helpers disagreed on":"Klaim yang diperselisihkan pembantu","Disagreements and outcome record":"Perselisihan dan catatan hasil","Dissent, kept in full (never collapsed)":"Perbedaan pendapat, disimpan penuh (tidak pernah diringkas)","Every step, checked one by one":"Setiap langkah, diperiksa satu per satu","Every value written":"Setiap nilai yang ditulis","Helpers":"Pembantu","How sure":"Seberapa yakin","Living documents with versions: every edit is kept, rollback never erases history, sharing is a permission you grant and can revoke. A voice note would arrive as text that can never approve anything by itself. Voice calls need a provider connected first. Each device gets exactly the permissions you grant, nothing by default, and you can unpair it at any time. Each topic keeps its own thread, background jobs report back only with proof, and scheduled checks speak only when something actually changed. Your assistant's name and tone are settings only you can change. Saved files are checked for tampering, and every memory can show where it came from.":"Dokumen hidup berversi: setiap suntingan disimpan, rollback tidak pernah menghapus riwayat, berbagi adalah izin yang kamu beri dan bisa kamu cabut. Catatan suara tiba sebagai teks yang tidak pernah bisa menyetujui apa pun sendiri. Panggilan suara butuh penyedia tersambung dulu. Setiap perangkat hanya mendapat izin yang kamu beri, tidak ada bawaan, dan bisa kamu lepas kapan pun. Setiap topik punya utasnya sendiri, pekerjaan latar hanya melapor dengan bukti, dan pemeriksaan terjadwal hanya bicara bila ada yang benar-benar berubah. Nama dan nada asistenmu hanya kamu yang bisa mengubah. Berkas tersimpan diperiksa dari perubahan diam-diam, dan setiap memori bisa menunjukkan asalnya.","NeuGI MotherShip, Progress":"NeuGI MotherShip, Kemajuan","Outcome record":"Catatan hasil","Paired devices: demo only, nothing reachable.":"Perangkat terhubung: hanya demo, tidak ada yang terjangkau.","Patterns adopted":"Pola yang diadopsi","Persona and memory: yours to change, proof kept.":"Persona dan memori: milikmu untuk diubah, bukti disimpan.","Point":"Poin","Progress checks":"Pemeriksaan kemajuan","Sample memories from 13 Dec 2026, not yours. Versions inside are sample history, not the current version. Read-only.":"Contoh memori dari 13 Des 2026, bukan milikmu. Versi di dalamnya riwayat contoh, bukan versi saat ini. Hanya baca.","Show every recorded outcome":"Tampilkan setiap hasil terekam","Show the disagreements":"Tampilkan perselisihannya","Side chats and reminders: speak only on change.":"Obrolan samping dan pengingat: bicara hanya bila berubah.","Spaces: living documents, every edit kept.":"Spaces: dokumen hidup, setiap suntingan disimpan.","Usage summary":"Ringkasan pemakaian","Voice: demo only, never approves anything.":"Suara: hanya demo, tidak pernah menyetujui apa pun.","Who used what":"Siapa memakai apa","idle":"diam","Safe commands run at once; running code asks first.":"Perintah aman jalan langsung; menjalankan kode minta izin dulu.","Stop dev server":"Hentikan server dev","Manual terminal input":"Masukan terminal manual","Manual input":"Masukan manual","Stop the dev server.":"Hentikan server dev.","Level":"Tingkat","Checked":"Diperiksa","Written":"Ditulis","Planned it":"Merencanakan","Checked it":"Memeriksa","Questioned it":"Mempertanyakan","Did the work":"Mengerjakan","All helpers":"Semua pembantu","Filter by helper":"Saring menurut pembantu","A step counts as done only when its proof checks out and another helper confirms it.":"Sebuah langkah dihitung selesai hanya bila buktinya cocok dan pembantu lain mengonfirmasinya.","tokens used by the three helpers":"token yang dipakai tiga pembantu","steps the helpers agreed on":"langkah yang disepakati para pembantu","shared notes, each with proof":"catatan bersama, masing-masing dengan bukti","notes that point to part of a picture":"catatan yang menunjuk bagian gambar","Done, no problems found":"Selesai, tidak ada masalah ditemukan","shared notes kept":"catatan bersama yang disimpan","shared notes turned away":"catatan bersama yang ditolak","Confirmed":"Terkonfirmasi","Not agreed":"Tidak sepakat","Written to files":"Ditulis ke berkas","Held back":"Ditahan","The exact quote it rests on:":"Kutipan persis sandarannya:","Where it sits in the source (highlighted):":"Letaknya di sumber (disorot):","No notes match. Clear the search or pick another helper.":"Tidak ada catatan yang cocok. Hapus pencarian atau pilih pembantu lain.","About this recorded run":"Tentang run terekam ini","Show the file changes":"Tampilkan perubahan berkas","(nothing yet)":"(belum ada)","Open a file from the explorer to start editing. Esc or Shift+Tab leaves the editor.":"Buka berkas dari penjelajah untuk mulai menyunting. Esc atau Shift+Tab meninggalkan editor.","Code editor. Tab indents; Escape or Shift+Tab leaves the editor.":"Editor kode. Tab memberi indentasi; Escape atau Shift+Tab meninggalkan editor.","Describe the change. Frigate keeps the preview beside this prompt.":"Jelaskan perubahannya. Frigate menjaga pratinjau di samping prompt ini.","Iterate: local preview. Agent run: approval card":"Ulangi: pratinjau lokal. Run agen: kartu persetujuan","Ask MotherShip to plan, review, or change code. Claims need evidence.":"Minta MotherShip merencanakan, meninjau, atau mengubah kode. Klaim butuh bukti.","Prompt":"Prompt","Skip to main content":"Lewati ke konten utama","Skip to editor":"Lewati ke editor","Workspace IDE":"IDE Workspace","Loopback only; token is the human-act evidence":"Loopback saja; token adalah bukti tindakan manusia","Not connected":"Tidak tersambung","Workspace mode":"Mode workspace","Cruiser mode, code":"Mode Cruiser, kode","Cruiser · Daily driver. Code, files, and terminal, nothing in the way.":"Cruiser · Kendaraan harian. Kode, berkas, dan terminal, tanpa penghalang.","Code":"Kode","Frigate mode, vibe":"Mode Frigate, vibe","Frigate · Prompt to preview. Describe it, see it, iterate.":"Frigate · Prompt ke pratinjau. Jelaskan, lihat, ulangi.","Vibe":"Vibe","MotherShip mode, orchestrate":"Mode MotherShip, orkestrasi","MotherShip · Full organism. Giant-context audit, evidence, and approvals.":"MotherShip · Organisme penuh. Audit konteks raksasa, bukti, dan persetujuan.","Orchestrate":"Orkestrasi","Files confined to this root; secrets refused":"Berkas terbatas di root ini; rahasia ditolak","no workspace open":"tidak ada workspace terbuka","Go to another MotherShip section":"Ke bagian MotherShip lain","Sections":"Bagian","MotherShip surfaces":"Permukaan MotherShip","Overview":"Ringkasan","App":"Aplikasi","Feed":"Umpan","Recorded workspace":"Workspace terekam","Evidence inspector":"Inspektur bukti","Memory":"Memori","Active memories":"Memori aktif","All memories":"Semua memori","Archived memories":"Memori terarsip","Superseded memories":"Memori tergantikan","Filter by role":"Saring menurut peran","Filter by status":"Saring menurut status","Planner":"Perencana","Reviewer":"Peninjau","Critic":"Kritik","Meter":"Meteran","Measured leaps":"Lompatan terukur","Palette":"Palet","Command palette: open files and run editor commands. Ctrl+P":"Palet perintah: buka berkas dan jalankan perintah editor. Ctrl+P","Paste the local token printed when the app started.":"Tempel token lokal yang dicetak saat aplikasi mulai.","Connect":"Sambungkan","Panels":"Panel","Toggle explorer":"Alihkan penjelajah","Explorer: confined workspace files. Ctrl+B":"Penjelajah: berkas workspace terbatas. Ctrl+B","Toggle inspector":"Alihkan inspektur","Inspector: outline, problems, debugger. Ctrl+Shift+B":"Inspektur: kerangka, masalah, debugger. Ctrl+Shift+B","Toggle terminal":"Alihkan terminal","Terminal: allowlisted commands, approval for code runs. Ctrl+J":"Terminal: perintah allowlist, persetujuan untuk run kode. Ctrl+J","Keyboard shortcuts":"Pintasan keyboard","Keyboard shortcuts. Press ?":"Pintasan keyboard. Tekan ?","Agents help: research, evidence, approvals.":"Agen membantu: riset, bukti, persetujuan.","Code: edit files yourself, with terminal.":"Kode: sunting berkas sendiri, dengan terminal.","Code: edit files yourself. Arrow keys switch mode.":"Kode: sunting berkas sendiri. Tombol panah mengganti mode.","Collapse files panel":"Ciutkan panel berkas","Collapse files panel. Shortcut: Ctrl B":"Ciutkan panel berkas. Pintasan: Ctrl B","Describe a change, see it live, panels retracted.":"Jelaskan perubahan, lihat langsung, panel ditarik.","Drag to resize the files panel. Arrow keys resize when focused.":"Seret untuk mengubah ukuran panel berkas. Tombol panah mengubah ukuran saat fokus.","Edit files yourself: files, terminal, prompt.":"Sunting berkas sendiri: berkas, terminal, prompt.","Files and claims in this example. Shortcut: Alt 1":"Berkas dan klaim dalam contoh ini. Pintasan: Alt 1","Files and past run":"Berkas dan run lalu","Files panel":"Panel berkas","Files, claims and past run. Shortcut: Ctrl B":"Berkas, klaim, dan run lalu. Pintasan: Ctrl B","Preview: describe a change, see it live.":"Pratinjau: jelaskan perubahan, lihat langsung.","Preview: describe a change, see it live. Arrow keys switch mode.":"Pratinjau: jelaskan perubahan, lihat langsung. Tombol panah mengganti mode.","Saved example, not live, not a full editor. Your real files are in the Code editor.":"Contoh tersimpan, tidak live, bukan editor penuh. Berkas aslimu ada di editor Kode.","Show or retract the files panel in this mode. Shortcut: Ctrl B":"Tampilkan atau tarik panel berkas dalam mode ini. Pintasan: Ctrl B","Team: agents research and propose, you approve.":"Tim: agen meriset dan mengusulkan, kamu menyetujui.","Team: agents research and propose, you approve. Arrow keys switch mode.":"Tim: agen meriset dan mengusulkan, kamu menyetujui. Tombol panah mengganti mode.","Toggle between the recorded source pane and the live sandboxed preview (Preview).":"Alihkan antara panel sumber terekam dan pratinjau sandbox live (Pratinjau).","files":"berkas","Reload file tree":"Muat ulang pohon berkas","Reload the file tree from disk.":"Muat ulang pohon berkas dari disk.","Search files (Ctrl+Shift+F)":"Cari berkas (Ctrl+Shift+F)","Search files":"Cari berkas","Filter the confined tree. Enter opens the first match.":"Saring pohon terbatas. Enter membuka kecocokan pertama.","Workspace files":"Berkas workspace","Tasks":"Tugas","today, saved on this device":"hari ini, tersimpan di perangkat ini","Add a task, then Enter (Ctrl+T)":"Tambah tugas, lalu Enter (Ctrl+T)","Add a task":"Tambah tugas","Connect with the local token to open the confined workspace. Add or switch projects in the header project switcher, or start with":"Sambungkan dengan token lokal untuk membuka workspace terbatas. Tambah atau ganti proyek di pengalih proyek header, atau mulai dengan","Resize explorer":"Ubah ukuran penjelajah","Drag to resize. Arrow keys work too.":"Seret untuk mengubah ukuran. Tombol panah juga bisa.","Focus task":"Tugas fokus","One task, clean editor.":"Satu tugas, editor bersih.","Mark the current task done and move to the next.":"Tandai tugas saat ini selesai dan lanjut ke berikutnya.","Done":"Selesai","Open files":"Berkas terbuka","MotherShip panel summary":"Ringkasan panel MotherShip","MotherShip panel is closed.":"Panel MotherShip tertutup.","Organism, approvals, evidence and ledger live in the right panel.":"Organisme, persetujuan, bukti dan ledger ada di panel kanan.","Open panel":"Buka panel","Dismiss":"Abaikan","Resize terminal":"Ubah ukuran terminal","Drag to resize the terminal. Arrow keys work too.":"Seret untuk mengubah ukuran terminal. Tombol panah juga bisa.","Terminal":"Terminal","Read-only commands direct; python3 needs approval":"Perintah hanya-baca langsung; python3 butuh persetujuan","allowlist + approval, no shell":"allowlist + persetujuan, tanpa shell","Clear terminal":"Bersihkan terminal","Clear terminal output.":"Bersihkan keluaran terminal.","Terminal command. Use Arrow Up and Arrow Down for command history.":"Perintah terminal. Pakai Panah Atas dan Bawah untuk riwayat perintah.","Resize inspector":"Ubah ukuran inspektur","Inspector":"Inspektur","Outline":"Kerangka","Open a Python file.":"Buka berkas Python.","Problems":"Masalah","diagnostics":"diagnostik","No diagnostics yet.":"Belum ada diagnostik.","stage, commit, push":"stage, commit, push","Files to stage, e.g. src/app.py README.md":"Berkas untuk di-stage, mis. src/app.py README.md","Files to stage":"Berkas untuk di-stage","Explicit paths only; git add . is refused so secrets are never staged by accident":"Hanya jalur eksplisit; git add . ditolak agar rahasia tidak pernah ter-stage tanpa sengaja","Commit message":"Pesan commit","Commits exactly what is staged; identity from your git config":"Meng-commit persis yang ter-stage; identitas dari konfigurasi git-mu","git status, read-only, runs at once":"git status, hanya-baca, berjalan seketika","Status":"Status","Stage the named files. Needs approval.":"Stage berkas yang disebut. Butuh persetujuan.","Stage files":"Stage berkas","Commit staged files with this message. Needs approval.":"Commit berkas ter-stage dengan pesan ini. Butuh persetujuan.","Commit":"Commit","git push to origin over the network with your credentials. Needs approval.":"git push ke origin lewat jaringan dengan kredensialmu. Butuh persetujuan.","Push":"Push","Every write asks first with a single-use approval card showing the exact command. No force push, no branch delete here.":"Setiap penulisan bertanya dulu dengan kartu persetujuan sekali pakai yang menunjukkan perintah persisnya. Tidak ada force push, tidak ada hapus branch di sini.","Build a project":"Bangun proyek","full-stack, from zero":"full-stack, dari nol","1. Ask in chat for the files; each file arrives as an approval card with a diff. Approve to write it.":"1. Minta berkasnya di obrolan; tiap berkas tiba sebagai kartu persetujuan dengan diff. Setujui untuk menulisnya.","2. Test in the terminal:":"2. Tes di terminal:","or":"atau","(approval).":"(persetujuan).","3. Need a package?":"3. Butuh paket?","lands in":"masuk ke","fills":"mengisi","(approval, network).":"(persetujuan, jaringan).","4. Run it:":"4. Jalankan:",", then open the loopback address it prints.":", lalu buka alamat loopback yang dicetaknya.","lists servers,":"mendaftar server,","ends them.":"mengakhirinya.","5. Ship it: stage, commit, push from the Git panel above. Each step asks first; nothing runs behind your back.":"5. Kirim: stage, commit, push dari panel Git di atas. Tiap langkah bertanya dulu; tidak ada yang berjalan di belakangmu.","Debugger":"Debugger","DAP stepping":"Langkah DAP","Interactive":"Interaktif","minimal DAP stepping controls in this panel: launch, continue, next, step in, step out, pause, disconnect. Approval-gated":"kontrol langkah DAP minimal di panel ini: luncurkan, lanjutkan, berikutnya, masuk, keluar, jeda, putuskan. Berpagar persetujuan","Available":"Tersedia","stack and locals at each stop, plus breakpoint snapshot below":"stack dan lokal di tiap pemberhentian, plus cuplikan breakpoint di bawah","Click a line number (or Ctrl+Alt+B at the cursor line) to set a breakpoint, then launch. With no breakpoint, launch stops on entry so stepping works right away.":"Klik nomor baris (atau Ctrl+Alt+B di baris kursor) untuk memasang breakpoint, lalu luncurkan. Tanpa breakpoint, peluncuran berhenti saat masuk agar langkah langsung bekerja.","Debugger controls":"Kontrol debugger","Launch the open Python file under the DAP debugger. Needs approval.":"Luncurkan berkas Python terbuka di bawah debugger DAP. Butuh persetujuan.","Launch":"Luncurkan","Continue: run until the next breakpoint or exit (DAP continue)":"Lanjutkan: berjalan sampai breakpoint berikutnya atau keluar (DAP continue)","Continue":"Lanjutkan","Next: step over the current line (DAP next)":"Berikutnya: lewati baris saat ini (DAP next)","Next":"Berikutnya","Step in: enter the call on the current line (DAP stepIn)":"Masuk: masuki panggilan di baris saat ini (DAP stepIn)","Step in":"Masuk","Step out: run until the current function returns (DAP stepOut)":"Keluar: berjalan sampai fungsi saat ini kembali (DAP stepOut)","Step out":"Keluar","Pause the running debuggee (DAP pause)":"Jeda debuggee yang berjalan (DAP pause)","Pause":"Jeda","Disconnect and end the debug session (DAP disconnect)":"Putuskan dan akhiri sesi debug (DAP disconnect)","Stop":"Berhenti","Debugger backend status not loaded yet; connect to ask the server.":"Status backend debugger belum termuat; sambungkan untuk bertanya ke server.","Ask the server for debugger backend status (GET /api/ws/debug/status).":"Tanya server status backend debugger (GET /api/ws/debug/status).","Refresh debugger status":"Segarkan status debugger","Debugger idle. Launch needs approval.":"Debugger diam. Peluncuran butuh persetujuan.","Call stack":"Stack panggilan","Local variables":"Variabel lokal","Run the open Python file once, capturing locals at your breakpoints. Needs approval.":"Jalankan berkas Python terbuka sekali, menangkap lokal di breakpoint-mu. Butuh persetujuan.","Run breakpoint snapshot":"Jalankan cuplikan breakpoint","Sources":"Sumber","keyless, cited, untrusted":"tanpa kunci, berkutipan, tidak tepercaya","Ask a research question, then Enter":"Tanyakan pertanyaan riset, lalu Enter","Research question":"Pertanyaan riset","Explicit query only; results are untrusted, cited":"Hanya kueri eksplisit; hasil tidak tepercaya, berkutipan","Search public keyless APIs. Provider failures are shown, never hidden.":"Cari API publik tanpa kunci. Kegagalan penyedia ditampilkan, tidak pernah disembunyikan.","Search sources":"Cari sumber","No search yet. Sources land here with citations you can copy.":"Belum ada pencarian. Sumber mendarat di sini dengan kutipan yang bisa kamu salin.","Frigate prompt":"Prompt Frigate","iterate with preview":"ulangi dengan pratinjau","Record this prompt as an iteration and refresh the live preview from the editor buffer.":"Catat prompt ini sebagai iterasi dan segarkan pratinjau live dari buffer editor.","Iterate":"Ulangi","Copy prompt plus open-file context for an agent run elsewhere.":"Salin prompt plus konteks berkas terbuka untuk run agen di tempat lain.","Copy with context":"Salin dengan konteks","Request agent run via approval card":"Minta run agen lewat kartu persetujuan","Request agent run":"Minta run agen","Quick preview iteration: Iterate refreshes the sandboxed preview from your buffer and writes nothing. Verified changes use Request agent run and its approval card; review the result before saving.":"Iterasi pratinjau cepat: Ulangi menyegarkan pratinjau tersandbox dari buffer-mu dan tidak menulis apa pun. Perubahan terverifikasi memakai Minta run agen dan kartu persetujuannya; tinjau hasilnya sebelum menyimpan.","Agent runs: approving the single-use card runs one capped Savant call on your own SubQ key from the vault (BYOK, Settings: SubQ Savant + Snap, spending scope). Without a connected key no model is called and the setup steps are shown. If the answer proposes a file, it becomes a second approval card with a diff; approving that card writes it, rejecting writes nothing. The preview below is live from your buffer, sandboxed: scripts, forms and network are blocked.":"Run agen: menyetujui kartu sekali pakai menjalankan satu panggilan Savant berbatas dengan kunci SubQ-mu sendiri dari vault (BYOK, Pengaturan: SubQ Savant + Snap, scope belanja). Tanpa kunci tersambung tidak ada model yang dipanggil dan langkah penyiapan ditampilkan. Bila jawaban mengusulkan berkas, itu menjadi kartu persetujuan kedua dengan diff; menyetujui kartu itu menulisnya, menolak tidak menulis apa pun. Pratinjau di bawah live dari buffer-mu, tersandbox: skrip, formulir dan jaringan terblokir.","Preview":"Pratinjau","open file buffer":"buffer berkas terbuka","Live sandboxed preview of the open file buffer":"Pratinjau tersandbox live dari buffer berkas terbuka","Preview idle.":"Pratinjau diam.","Iterations":"Iterasi","saved on this device":"tersimpan di perangkat ini","No iterations yet.":"Belum ada iterasi.","Organism":"Organisme","agents, live state":"agen, keadaan live","Reload organism state":"Muat ulang keadaan organisme","Connect to load agent state.":"Sambungkan untuk memuat keadaan agen.","Approvals":"Persetujuan","single-use cards":"kartu sekali pakai","No pending approvals.":"Tidak ada persetujuan menunggu.","Evidence":"Bukti","blackboard":"papan tulis","Nothing recorded yet.":"Belum ada yang tercatat.","Ledger":"Ledger","recent real events":"peristiwa asli terkini","No events yet.":"Belum ada peristiwa.","Proof boundary":"Batas bukti","Every save, terminal run, and snapshot is recorded as a real event on the blackboard. Approved code runs fenced by bubblewrap isolation when the host proves it (uid nobody, workspace-only); otherwise the result is labelled policy-only, the same-uid residual.":"Setiap simpan, run terminal, dan cuplikan dicatat sebagai peristiwa asli di papan tulis. Kode yang disetujui berjalan berpagar isolasi bubblewrap saat host membuktikannya (uid nobody, hanya workspace); jika tidak, hasil berlabel hanya-kebijakan, residual uid-sama.","Editor ready. Press ? for shortcuts.":"Editor siap. Tekan ? untuk pintasan.","Save the open file. Refused if it changed on disk since opening.":"Simpan berkas terbuka. Ditolak bila berubah di disk sejak dibuka.","Save":"Simpan","Completion from the Python LSP: keywords, builtins, file symbols.":"Pelengkapan dari LSP Python: kata kunci, builtin, simbol berkas.","Complete":"Lengkapi","Jump to definition (Alt+click too)":"Lompat ke definisi (Alt+klik juga)","Define":"Definisi","NeuGI MotherShip, Your Feed":"NeuGI MotherShip, Umpanmu","Your Feed":"Umpanmu","Demo surface":"Permukaan demo","Demo surface.":"Permukaan demo.","Sample content until this page is served by the local app with a connected token (connect in":"Konten contoh sampai halaman ini dilayani aplikasi lokal dengan token tersambung (sambungkan di","first): then Feed and Ideas below are your real FeedStore/IdeaStore data from this machine. Decide/spaces/voice/ wallet tabs stay labelled demo; no payment can happen here.":"dulu): lalu Umpan dan Ide di bawah adalah data FeedStore/IdeaStore aslimu dari mesin ini. Tab Putuskan/ruang/suara/dompet tetap berlabel demo; tidak ada pembayaran yang bisa terjadi di sini.","Feed surfaces":"Permukaan umpan","Ideas":"Ide","Decide":"Putuskan","Spaces, voice, devices, wallet":"Ruang, suara, perangkat, dompet","Today's edition":"Edisi hari ini","Your feed prompt:":"Prompt umpanmu:","Every story carries its proof, tap":"Setiap cerita membawa buktinya, ketuk","Show proof":"Tampilkan bukti","to see the exact quote it rests on.":"untuk melihat kutipan persis sandarannya.","Useful":"Berguna","Save idea":"Simpan ide","Saved ideas wait for your tap. Acting on one never runs anything by itself.":"Ide tersimpan menunggu ketukanmu. Menindak satu ide tidak pernah menjalankan apa pun sendiri.","Do this":"Lakukan ini","Not for me":"Bukan untukku","Decide with one tap":"Putuskan dengan satu ketukan","Spending always asks.":"Belanja selalu bertanya.","There is no \"always approve\" for money, and this demo has no payment provider, approving here pays nobody.":"Tidak ada \"selalu setujui\" untuk uang, dan demo ini tidak punya penyedia pembayaran, menyetujui di sini tidak membayar siapa pun.","Approve once":"Setujui sekali","Decline":"Tolak","More surfaces":"Permukaan lain","Spaces":"Ruang","Living documents with versions: every edit is kept, rollback never erases history, sharing is a permission you grant and can revoke.":"Dokumen hidup dengan versi: setiap suntingan disimpan, rollback tidak pernah menghapus riwayat, berbagi adalah izin yang kamu berikan dan bisa kamu cabut.","Voice":"Suara","Demo seam, no real provider.":"Seam demo, tidak ada penyedia asli.","A voice note would arrive as a transcript treated as untrusted data (it can never approve anything), and a voice call is a session state machine until a provider is connected.":"Catatan suara akan tiba sebagai transkrip yang diperlakukan sebagai data tidak tepercaya (tidak pernah bisa menyetujui apa pun), dan panggilan suara adalah mesin keadaan sesi sampai penyedia tersambung.","Paired devices":"Perangkat terpasang","Each device gets exactly the permissions you grant, nothing by default, and you can unpair it at any time.":"Setiap perangkat mendapat persis izin yang kamu berikan, tidak ada secara bawaan, dan kamu bisa melepasnya kapan saja.","Registry demo; no device is reachable from here.":"Demo registri; tidak ada perangkat yang terjangkau dari sini.","Side chats, background work, reminders":"Obrolan samping, kerja latar, pengingat","Each topic keeps its own thread, background jobs report back only with proof, and scheduled checks speak only when something actually changed.":"Setiap topik menjaga utasnya sendiri, pekerjaan latar melapor balik hanya dengan bukti, dan pemeriksaan terjadwal bicara hanya saat sesuatu benar-benar berubah.","Persona, library, memory":"Persona, perpustakaan, memori","Your assistant's name and tone are settings only you can change. Saved files are hash-checked, and every memory can show where it came from.":"Nama dan nada asistenmu adalah pengaturan yang hanya bisa kamu ubah. Berkas tersimpan diperiksa hash-nya, dan setiap memori bisa menunjukkan asalnya.","NeuGI MotherShip v0.10.24, the model proposes, deterministic code disposes. Demo page: sample content only.":"NeuGI MotherShip v0.10.24, model mengusulkan, kode deterministik memutuskan. Halaman demo: hanya konten contoh.","Recorded run":"Run terekam","Three model roles read the exact same giant context. Shared memory accepts only evidence that deterministic code verifies verbatim. Click any blackboard entry to see its proof.":"Tiga peran model membaca konteks raksasa yang persis sama. Memori bersama hanya menerima bukti yang diverifikasi verbatim oleh kode deterministik. Klik entri papan tulis mana pun untuk melihat buktinya.","Demo sections":"Bagian demo","At a glance":"Sekilas","Blackboard":"Papan tulis","Consensus":"Konsensus","Executor diff":"Diff Executor","The mothership at a glance":"Kapal induk sekilas","Roles":"Peran","Select a role to filter the blackboard to its entries.":"Pilih peran untuk menyaring papan tulis ke entrinya.","Proof-carrying blackboard":"Papan tulis pembawa bukti","Every entry below passed the deterministic verification gate. Select an entry to inspect its exact source citation.":"Setiap entri di bawah lolos gerbang verifikasi deterministik. Pilih entri untuk memeriksa kutipan sumber persisnya.","Blackboard filters":"Penyaring papan tulis","All roles":"Semua peran","Search":"Cari","key, value, region…":"kunci, nilai, wilayah…","Search blackboard entries":"Cari entri papan tulis","Blackboard entries":"Entri papan tulis","Selected entry proof":"Bukti entri terpilih","Select an entry to see its proof.":"Pilih entri untuk melihat buktinya.","Consensus state":"Keadaan konsensus","A step is final only when planner evidence verifies and the reviewer confirms with verified evidence.":"Langkah final hanya saat bukti Planner terverifikasi dan Reviewer mengonfirmasi dengan bukti terverifikasi.","Workflow steps and consensus state":"Langkah alur kerja dan keadaan konsensus","Key":"Kunci","Action":"Tindakan","Tier":"Tingkat","Applied":"Diterapkan","Executor sandbox diff":"Diff sandbox Executor","Consensus-approved steps materialised as real files in a bounded sandbox with a hash-chained audit log. Before: empty state. After: applied values below.":"Langkah yang disetujui konsensus terwujud sebagai berkas asli di sandbox terbatas dengan log audit berantai hash. Sebelum: keadaan kosong. Sesudah: nilai yang diterapkan di bawah.","Sandbox state before and after execution":"Keadaan sandbox sebelum dan sesudah eksekusi","Before":"Sebelum","After":"Sesudah","NeuGI MotherShip v0.10.24, the model proposes, deterministic code disposes. Demo data is a recorded live run with honest labels; numbers are read from run artifacts, never typed into this page.":"NeuGI MotherShip v0.10.24, model mengusulkan, kode deterministik memutuskan. Data demo adalah run live terekam dengan label jujur; angka dibaca dari artefak run, tidak pernah diketik ke halaman ini.","Live evidence from this machine":"Bukti live dari mesin ini","Refresh from this machine":"Segarkan dari mesin ini","Recorded run shown until live refresh.":"Run terekam ditampilkan sampai penyegaran live.","Connect in the App, then refresh: real approval and task evidence from this machine appears here. The recorded run below stays labelled recorded.":"Sambungkan di Aplikasi, lalu segarkan: bukti persetujuan dan tugas asli dari mesin ini muncul di sini. Run terekam di bawah tetap berlabel terekam.","Run: loading…":"Run: memuat…","Data: loading…":"Data: memuat…","Consensus: loading…":"Konsensus: memuat…","Payload label: recorded run data":"Label payload: data run terekam","loading…":"memuat…","Blackboard, click a claim for proof":"Papan tulis, klik klaim untuk bukti","Filter claims by badge":"Saring klaim menurut lencana","Select a claim to highlight its exact source span or image region.":"Pilih klaim untuk menyorot rentang sumber atau wilayah gambar persisnya.","Counterfactual replay decision audit":"Audit keputusan putar ulang kontrafaktual","Counterfactual replay, time-travel audit":"Putar ulang kontrafaktual, audit perjalanan waktu","Loading decision audit…":"Memuat audit keputusan…","Pivotal facts, click for the exact quote":"Fakta penting, klik untuk kutipan persis","Late-learned leakage facts":"Fakta kebocoran yang diketahui terlambat","Select a pivotal or leakage fact to see its exact quote and source.":"Pilih fakta penting atau kebocoran untuk melihat kutipan dan sumber persisnya.","Executor diff, before / after":"Diff Executor, sebelum / sesudah","NeuGI MotherShip v0.10.24, recorded data, honest labels. Accepting a diff here applies nothing.":"NeuGI MotherShip v0.10.24, data terekam, label jujur. Menerima diff di sini tidak menerapkan apa pun.","Seed export":"Ekspor benih","Memory Inspector":"Inspektur Memori","Seed export shown until live refresh.":"Ekspor benih ditampilkan sampai penyegaran live.","Exported data, Seed export (sample data, exported 2026-12-13), not your memories; read-only. Your live memories are recalled in the App chat and saved via the connected local app, not on this recorded page.":"Data terekspor, Ekspor benih (data contoh, diekspor 2026-12-13), bukan memorimu; hanya-baca. Memori live-mu diingat di obrolan Aplikasi dan disimpan lewat aplikasi lokal tersambung, bukan di halaman terekam ini.","Every memory carries verbatim proof. Tap a memory to inspect its citation, origin session and lifecycle state. Superseded and archived memories stay visible and labelled, nothing is silently overwritten or deleted.":"Setiap memori membawa bukti verbatim. Ketuk memori untuk memeriksa kutipan, sesi asal dan keadaan siklus hidupnya. Memori yang tergantikan dan terarsip tetap terlihat dan berlabel, tidak ada yang ditimpa atau dihapus diam-diam.","Audit summary":"Ringkasan audit","Memory filters":"Penyaring memori","All":"Semua","Active":"Aktif","Superseded":"Tergantikan","Archived":"Terarsip","claim text…":"teks klaim…","Search memories":"Cari memori","Memories":"Memori","Proof":"Bukti","Select a memory to see its verbatim citation.":"Pilih memori untuk melihat kutipan verbatimnya.","Advanced: refresh this export":"Lanjutan: segarkan ekspor ini","Generate fresh data with":"Hasilkan data segar dengan",". You never need this to read the page.":". Kamu tidak pernah butuh ini untuk membaca halaman.","NeuGI MotherShip v0.10.24, the model proposes, deterministic code disposes.":"NeuGI MotherShip v0.10.24, model mengusulkan, kode deterministik memutuskan.","Recorded benchmark":"Benchmark terekam","How metering works":"Cara meteran bekerja","Every model call is metered per role and per provider: tokens, cost (only when known, never invented), latency, prompt-cache tokens when the provider reports them, and local cache hits. Small read-only helper tasks may route to a free small model; the four core roles and giant tasks always stay on Savant in one giant context, never split or truncated. Data below is the recorded Stage 5 routing benchmark (":"Setiap panggilan model dimeter per peran dan per penyedia: token, biaya (hanya saat diketahui, tidak pernah dikarang), latensi, token cache prompt saat penyedia melaporkannya, dan hit cache lokal. Tugas pembantu kecil hanya-baca boleh diarahkan ke model kecil gratis; empat peran inti dan tugas raksasa selalu tetap di Savant dalam satu konteks raksasa, tidak pernah dipecah atau dipotong. Data di bawah adalah benchmark perutean Tahap 5 terekam (","); your own runs export the same shape to":"); run-mu sendiri mengekspor bentuk yang sama ke","Routing & Meter":"Perutean & Meteran","Recorded benchmark data, not a live bill":"Data benchmark terekam, bukan tagihan live","Meter summary":"Ringkasan meteran","Per role and provider":"Per peran dan penyedia","Calls":"Panggilan","Cache":"Cache","Recorded run data, labels travel with every number":"Data run terekam, label ikut setiap angka","Measured gates":"Gerbang terukur","Contested, minority and ledger surfaces":"Permukaan dipersengketakan, minoritas dan ledger","Contested claims":"Klaim dipersengketakan","Loading contested status…":"Memuat status dipersengketakan…","Minority reports (never collapsed)":"Laporan minoritas (tidak pernah digabung)","Loading minority reports…":"Memuat laporan minoritas…","Outcome ledger":"Ledger hasil","Loading outcome ledger…":"Memuat ledger hasil…","Surfaces from the UI handoff, filled from the recorded core run by":"Permukaan dari serah-terima UI, diisi dari run inti terekam oleh",". Missing fields render as unknown, nothing is inferred, demo rows never leak into recorded data. The ledger check verifies sequence ordering only; it does not prove who wrote an entry.":". Field yang hilang tampil sebagai tidak diketahui, tidak ada yang disimpulkan, baris demo tidak pernah bocor ke data terekam. Pemeriksaan ledger hanya memverifikasi urutan sekuens; tidak membuktikan siapa menulis entri.","personal-agent product patterns":"pola produk agen personal","Patterns adopted, implementations original, permission gate + proof-carrying core. Implemented: scoped connector grants (default-deny), curated persistent memory, scheduled delta-only heartbeat, per-topic threads, artifact registry, goals/tracking, tap-to-decide options, background handoff queue, personal feed, ideas, spaces registry, voice-note transcripts, paired-device registry, and the always-ask wallet gate. Still seams, honestly: live space runtime, voice provider/call transport, device transport, and payment execution, registries and gates are implemented, no live provider is connected. Detail: docs/INNOVATIONS.md; CLI:":"Pola diadopsi, implementasi orisinal, gerbang izin + inti pembawa bukti. Terimplementasi: izin konektor ber-scope (tolak secara bawaan), memori persisten terkurasi, detak jantung terjadwal hanya-delta, utas per topik, registri artefak, tujuan/pelacakan, opsi ketuk-untuk-memutuskan, antrean serah-terima latar, umpan personal, ide, registri ruang, transkrip catatan suara, registri perangkat terpasang, dan gerbang dompet selalu-bertanya. Masih seam, jujur: runtime ruang live, penyedia suara/transport panggilan, transport perangkat, dan eksekusi pembayaran, registri dan gerbang terimplementasi, tidak ada penyedia live tersambung. Detail: docs/INNOVATIONS.md; CLI:","Skip to blackboard claims":"Lewati ke klaim papan tulis","Files, claims, runs":"Berkas, klaim, run","Search files and claims":"Cari berkas dan klaim","Commands":"Perintah","Command palette. Run workspace actions by name. Shortcut: Ctrl P":"Palet perintah. Jalankan tindakan workspace menurut nama. Pintasan: Ctrl P","Shortcuts":"Pintasan","Keyboard shortcuts for this workspace. Shortcut: ?":"Pintasan keyboard untuk workspace ini. Pintasan: ?","Files and claims":"Berkas dan klaim","Files and claims panel. Shortcut: Ctrl B":"Panel berkas dan klaim. Pintasan: Ctrl B","Files & claims":"Berkas & klaim","Interface mode":"Mode antarmuka","Cruiser mode, Code":"Mode Cruiser, Kode","Cruiser · Daily driver: code, files, terminal. Arrow keys switch mode.":"Cruiser · Kendaraan harian: kode, berkas, terminal. Tombol panah mengganti mode.","Frigate mode, Vibe":"Mode Frigate, Vibe","Frigate · Prompt to preview: describe, see, iterate. Arrow keys switch.":"Frigate · Prompt ke pratinjau: jelaskan, lihat, ulangi. Tombol panah mengganti.","MotherShip mode, Orchestrate":"Mode MotherShip, Orkestrasi","MotherShip · Full organism: audit, evidence, approvals. Arrow keys switch.":"MotherShip · Organisme penuh: audit, bukti, persetujuan. Tombol panah mengganti.","Settings":"Pengaturan","Settings. Overlay panel over the workspace: the layout does not move. Shortcut: Ctrl comma":"Pengaturan. Panel overlay di atas workspace: tata letak tidak bergerak. Pintasan: Ctrl koma","Run labels. Overlay panel over the workspace: the header stays one slim row.":"Label run. Panel overlay di atas workspace: header tetap satu baris ramping.","Run labels":"Label run","Activity":"Aktivitas","Explorer. Files and claims in this run. Shortcut: Alt 1":"Penjelajah. Berkas dan klaim dalam run ini. Pintasan: Alt 1","Search files and claims. Shortcut: Alt 2, or Ctrl K for the search box":"Cari berkas dan klaim. Pintasan: Alt 2, atau Ctrl K untuk kotak cari","Source control (executor diffs)":"Kontrol sumber (diff executor)","Source control. Executor diffs in this run. Shortcut: Alt 3":"Kontrol sumber. Diff executor dalam run ini. Pintasan: Alt 3","Runs":"Run","Runs. Recorded run history. Shortcut: Alt 4":"Run. Riwayat run terekam. Pintasan: Alt 4","Agents":"Agen","Agents. Roles and blackboard proof. Shortcut: Alt 5":"Agen. Peran dan bukti papan tulis. Pintasan: Alt 5","Explorer and run history":"Penjelajah dan riwayat run","Collapse explorer panel":"Ciutkan panel penjelajah","Collapse explorer panel. Shortcut: Ctrl B":"Ciutkan panel penjelajah. Pintasan: Ctrl B","Run history":"Riwayat run","Resize explorer panel":"Ubah ukuran panel penjelajah","Drag to resize the explorer panel. Arrow keys resize when focused.":"Seret untuk mengubah ukuran panel penjelajah. Tombol panah mengubah ukuran saat fokus.","Drop a text file to preview it here. Local only, nothing is saved or sent.":"Jatuhkan berkas teks untuk mempratinjaunya di sini. Lokal saja, tidak ada yang disimpan atau terkirim.","Editor views":"Tampilan editor","Recorded claim workspace.":"Workspace klaim terekam.","This surface shows recorded claims and a recorded terminal, not your files. Cruiser with real files:":"Permukaan ini menunjukkan klaim terekam dan terminal terekam, bukan berkasmu. Cruiser dengan berkas asli:","open Cruiser editor":"buka editor Cruiser","Frigate live preview, local only.":"Pratinjau live Frigate, lokal saja.","Paste HTML in the prompt and press Run, or drop an .html file: it renders below in a sandboxed frame (scripts, forms, network blocked). Nothing is sent. Real files:":"Tempel HTML di prompt dan tekan Jalankan, atau jatuhkan berkas .html: tampil di bawah dalam bingkai tersandbox (skrip, formulir, jaringan terblokir). Tidak ada yang terkirim. Berkas asli:","open Frigate editor":"buka editor Frigate","Live sandboxed preview":"Pratinjau tersandbox live","Prompt composer":"Kotak prompt","Insert a context marker into the prompt":"Sisipkan penanda konteks ke prompt","+ Context":"+ Konteks","Insert a file reference (or drag a file here)":"Sisipkan referensi berkas (atau seret berkas ke sini)","@ file":"@ berkas","Hide reasoning and steps":"Sembunyikan penalaran dan langkah","Steps":"Langkah","recorded data":"data terekam","Toggle between the recorded source pane and the live sandboxed preview (Frigate).":"Alihkan antara panel sumber terekam dan pratinjau tersandbox live (Frigate).","Run: nothing is sent; preview or terminal log only":"Jalankan: tidak ada yang terkirim; hanya pratinjau atau log terminal","Run":"Jalankan","Resize terminal panel":"Ubah ukuran panel terminal","Drag to resize the terminal panel. Arrow keys resize when focused.":"Seret untuk mengubah ukuran panel terminal. Tombol panah mengubah ukuran saat fokus.","Problems 0":"Masalah 0","Output":"Keluaran","Evidence log":"Log bukti","Collapse terminal panel":"Ciutkan panel terminal","Collapse terminal panel. Shortcut: Ctrl J":"Ciutkan panel terminal. Pintasan: Ctrl J","Resize proof panel":"Ubah ukuran panel bukti","Drag to resize the proof panel. Arrow keys resize when focused.":"Seret untuk mengubah ukuran panel bukti. Tombol panah mengubah ukuran saat fokus.","Agents, blackboard and evidence":"Agen, papan tulis dan bukti","4 roles":"4 peran","Collapse proof panel":"Ciutkan panel bukti","Collapse proof panel. Shortcut: Ctrl Shift B":"Ciutkan panel bukti. Pintasan: Ctrl Shift B","Shared context & gates":"Konteks bersama & gerbang","click proof":"klik bukti","Select a claim.":"Pilih klaim.","Recorded workspace plus local sandboxed Frigate preview; not a native IDE: no LSP, debugger, extensions, clean-install, or live terminal proven here. Real files in the Cruiser editor.":"Workspace terekam plus pratinjau Frigate tersandbox lokal; bukan IDE native: tidak ada LSP, debugger, ekstensi, instalasi bersih, atau terminal live yang terbukti di sini. Berkas asli di editor Cruiser.","Open the keyboard shortcut list":"Buka daftar pintasan keyboard","? shortcuts":"? pintasan","search":"cari","commands":"perintah","explorer":"penjelajah","terminal":"terminal","close":"tutup","toggle":"alih","Close settings":"Tutup pengaturan","Resize settings panel":"Ubah ukuran panel pengaturan","Drag to resize the settings panel. Arrow keys resize when focused, double click resets.":"Seret untuk mengubah ukuran panel pengaturan. Tombol panah mengubah ukuran saat fokus, klik ganda mengatur ulang.","Appearance":"Tampilan","Density":"Kepadatan","Compact tightens claims and agents.":"Padat merapatkan klaim dan agen.","Comfortable density: roomier claims and agents":"Kepadatan nyaman: klaim dan agen lebih lega","Comfortable":"Nyaman","Compact density: tighter claims and agents, more on screen":"Kepadatan padat: klaim dan agen lebih rapat, lebih banyak di layar","Compact":"Padat","Tooltips":"Tooltip","Hover and focus hints on controls, panels and grips.":"Petunjuk hover dan fokus pada kontrol, panel dan pegangan.","Toggle hover and focus hints across the workspace":"Alihkan petunjuk hover dan fokus di seluruh workspace","Reduce motion":"Kurangi gerak","Off follows your system setting. On forces instant mode switches and panel slides.":"Mati mengikuti pengaturan sistemmu. Nyala memaksa pergantian mode dan geseran panel seketika.","Force instant transitions, or follow your system setting":"Paksa transisi seketika, atau ikuti pengaturan sistemmu","Theme":"Tema","Hull Signal follows the logo palette.":"Hull Signal mengikuti palet logo.","Choose a theme":"Pilih tema","Hull Signal: default theme in the logo palette, silver on warm hull with signal orange":"Hull Signal: tema bawaan dalam palet logo, perak di lambung hangat dengan oranye sinyal","Logo palette, default":"Palet logo, bawaan","Selected":"Terpilih","Graphite Deck: neutral dark deck, silver accent, no warm tint":"Graphite Deck: dek gelap netral, aksen perak, tanpa semburat hangat","Neutral dark":"Gelap netral","Daylight Manifest: light editorial paper with deep signal orange":"Daylight Manifest: kertas editorial terang dengan oranye sinyal dalam","Light editorial":"Editorial terang","Beacon Contrast: maximum contrast black, white and beacon yellow":"Beacon Contrast: kontras maksimum hitam, putih dan kuning beacon","High contrast":"Kontras tinggi","Black Monogram: deep black monochrome, white and grey only, no colour":"Black Monogram: monokrom hitam dalam, hanya putih dan abu, tanpa warna","Black, white, grey":"Hitam, putih, abu","Daily driver: focus task, files, terminal, prompt.":"Kendaraan harian: tugas fokus, berkas, terminal, prompt.","Vibe coding: prompt and preview iteration, panels retracted.":"Vibe coding: iterasi prompt dan pratinjau, panel ditarik.","Complete organism: research, evidence, approvals.":"Organisme lengkap: riset, bukti, persetujuan.","Panels in this mode":"Panel dalam mode ini","Files, claims and run history. Shortcut: Ctrl B":"Berkas, klaim dan riwayat run. Pintasan: Ctrl B","Explorer panel":"Panel penjelajah","Show or retract the explorer in this mode. Shortcut: Ctrl B":"Tampilkan atau tarik penjelajah dalam mode ini. Pintasan: Ctrl B","Proof panel":"Panel bukti","Agents, blackboard and evidence. Shortcut: Ctrl Shift B":"Agen, papan tulis dan bukti. Pintasan: Ctrl Shift B","Show or retract agents, blackboard and evidence in this mode. Shortcut: Ctrl Shift B":"Tampilkan atau tarik agen, papan tulis dan bukti dalam mode ini. Pintasan: Ctrl Shift B","Recorded run log under the editor. Shortcut: Ctrl J":"Log run terekam di bawah editor. Pintasan: Ctrl J","Terminal panel":"Panel terminal","Show or retract the terminal in this mode. Shortcut: Ctrl J":"Tampilkan atau tarik terminal dalam mode ini. Pintasan: Ctrl J","Saved in this browser only. Recorded preview: nothing is sent anywhere.":"Tersimpan di browser ini saja. Pratinjau terekam: tidak ada yang terkirim ke mana pun.","Forget saved panel sizes, per-mode layout and dock swap, back to Code defaults":"Lupakan ukuran panel tersimpan, tata letak per mode dan tukar dock, kembali ke bawaan Kode","Reset layout":"Atur ulang tata letak","Close":"Tutup","Type to filter":"Ketik untuk menyaring","Type a command":"Ketik perintah","Recorded run, nothing applied":"Run terekam, tidak ada yang diterapkan","No evidence attached. Quarantined claims are rejected, not guessed.":"Tidak ada bukti terlampir. Klaim karantina ditolak, tidak ditebak.","Saved from your feed (demo).":"Tersimpan dari umpan Anda (demo).","Debugger backend status unavailable:":"Status backend debugger tidak tersedia:","Preview refused:":"Pratinjau ditolak:","Live preview:":"Pratinjau langsung:","Sample content; connect in":"Konten contoh; sambungkan di","for your real Feed and Ideas. Other tabs stay demo; no payment here.":"untuk Umpan dan Ide aslimu. Tab lain tetap demo; tidak ada pembayaran di sini.","Tap":"Ketuk","for the exact quote.":"untuk kutipan persisnya.","NeuGI MotherShip v0.10.24. Demo: sample content only.":"NeuGI MotherShip v0.10.24. Demo: hanya konten contoh.",
   /* Human-language face (22 Dec 2026): editor
      Code/Preview/Team, workspace checked claims,
      memory/inspector proof face, nav Editor/Past
      work/Proof/Usage/Progress. ID_FACE pairs from
      test_human_language_memory_inspector verbatim. */
   ", then open the local address it prints.":", lalu buka alamat lokal yang dicetaknya.",". If asked, paste the local token from the app; it never leaves this computer.":". Jika diminta, tempel token lokal dari aplikasi; token itu tidak pernah meninggalkan komputer ini.",
   /* Front-door lane A (22 Dec 2026): index CTA/tabs and
      feed tabs/actions, plain words with ID pairs. */
   "A step counts as done only when the planner's proof checks out and the reviewer confirms it.":"Langkah dianggap beres hanya bila bukti perencana lolos periksa dan peninjau mengonfirmasinya.",
   "A voice note would arrive as text that can never approve anything by itself. Voice calls need a provider connected first.":"Catatan suara akan tiba sebagai teks yang tidak pernah bisa menyetujui apa pun sendiri. Panggilan suara butuh penyedia tersambung dulu.",
   "Agreed":"Sepakat",
   "Agreed steps were written as real files in a safe test folder. Before: nothing. After: the values below.":"Langkah yang disepakati ditulis sebagai berkas asli di folder uji yang aman. Sebelum: tidak ada. Sesudah: nilai di bawah ini.",
   "Agreement":"Kesepakatan",
   "Demo only.":"Hanya demo.",
   "Demo only; no device is reachable from here.":"Hanya demo; tidak ada perangkat yang terjangkau dari sini.",
   "Every note below was checked against its source before it was accepted. Pick one to see the exact quote.":"Setiap catatan di bawah diperiksa terhadap sumbernya sebelum diterima. Pilih satu untuk melihat kutipan persisnya.",
   "File changes":"Perubahan berkas",
   "Files that changed":"Berkas yang berubah",
   "More":"Lainnya",
   "More: spaces, voice, devices, wallet":"Lainnya: ruang, suara, perangkat, dompet",
   "MotherShip is your AI helper on this computer:":"MotherShip adalah pembantu AI kamu di komputer ini:",
   "NeuGI MotherShip v0.10.24. The AI suggests; plain code checks before anything counts. This page replays a recorded run, and its numbers come from that run, never typed in by hand.":"NeuGI MotherShip v0.10.24. AI mengusulkan; kode biasa memeriksa sebelum apa pun dihitung. Halaman ini memutar ulang run terekam, dan angkanya berasal dari run itu, tidak pernah diketik tangan.",
   "Nothing saved yet. Tap":"Belum ada yang tersimpan. Ketuk",
   "Open the app":"Buka aplikasi",
   "Pick a helper to see only its shared notes.":"Pilih pembantu untuk melihat catatan bersamanya saja.",
   "Pick a note on the left to see its proof here.":"Pilih catatan di kiri untuk melihat buktinya di sini.",
   "Recorded run sections":"Bagian run terekam",
   "Search notes…":"Cari catatan…",
   "Search shared notes":"Cari catatan bersama",
   "Selected note proof":"Bukti catatan terpilih",
   "Shared note filters":"Saringan catatan bersama",
   "Shared notes":"Catatan bersama",
   "Shared notes are the research \"blackboard\"; Agreement is \"consensus\"; File changes are the \"executor diff\". Same data, plainer words on the surface.":"Catatan bersama adalah \"blackboard\" riset; Kesepakatan adalah \"consensus\"; Perubahan berkas adalah \"executor diff\". Data sama, kata lebih sederhana di permukaan.",
   "Shared notes, each with proof":"Catatan bersama, masing-masing dengan bukti",
   "Steps and whether the helpers agreed":"Langkah dan apakah para pembantu sepakat",
   "Technical names":"Nama teknis",
   "Values before and after":"Nilai sebelum dan sesudah",
   "What the helpers agreed on":"Yang disepakati para pembantu",
   "Your assistant's name and tone are settings only you can change. Saved files are checked for tampering, and every memory can show where it came from.":"Nama dan nada asistenmu adalah pengaturan yang hanya bisa kamu ubah. Berkas tersimpan diperiksa dari perubahan diam-diam, dan setiap memori bisa menunjukkan asalnya.",
   "chat, build things, and check the proof behind every answer. This page is a recorded run you can explore first.":"obrol, bangun sesuatu, dan periksa bukti di balik setiap jawaban. Halaman ini run terekam yang bisa kamu jelajahi dulu.",
   "on a feed story and it waits here.":"pada cerita umpan dan ia menunggu di sini.",
   "or look around the recorded run below":"atau lihat-lihat run terekam di bawah",
   "under a story for the exact quote.":"di bawah cerita untuk kutipan persisnya.",
   "4 helpers":"4 pembantu","A short note about this save.":"Catatan singkat tentang simpanan ini.",
   "About this example":"Tentang contoh ini","About this example. Saved results, not live.":"Tentang contoh ini. Hasil tersimpan, bukan live.",
   "Agents, approvals and proof are in the right panel.":"Agen, persetujuan, dan bukti ada di panel kanan.","Agreement: loading…":"Kesepakatan: memuat…",
   "All clear":"Semua beres","Approving the one-time card runs one capped call on your own key (Settings: SubQ Savant + Snap). Without a connected key, nothing is called and setup steps show instead. A proposed file arrives as a second card with the diff: approve to write it, reject to write nothing. The preview is sandboxed, so scripts, forms and network are blocked.":"Menyetujui kartu sekali pakai menjalankan satu panggilan terbatas memakai kuncimu sendiri (Pengaturan: SubQ Savant + Snap). Tanpa kunci tersambung, tidak ada yang dipanggil dan langkah penyiapan yang tampil. Berkas usulan datang sebagai kartu kedua beserta diff-nya: setujui untuk menulisnya, tolak untuk tidak menulis apa pun. Pratinjau terkurung, jadi skrip, formulir, dan jaringan diblokir.",
   "Ask AI to do it":"Minta AI mengerjakannya","Ask AI to make this change. You approve first.":"Minta AI membuat perubahan ini. Kamu menyetujui dulu.",
   "Ask a question, then Enter":"Ajukan pertanyaan, lalu Enter","Ask in chat, approve each file, then test and ship from here.":"Minta di obrolan, setujui tiap berkas, lalu uji dan kirim dari sini.",
   "Changes":"Perubahan","Chat and settings":"Obrolan dan pengaturan",
   "Check debugger":"Periksa debugger","Check marked lines":"Periksa baris bertanda",
   "Check the proof behind a result":"Periksa bukti di balik hasil","Check whether the debugger is ready.":"Periksa apakah debugger siap.",
   "Checked claims":"Klaim yang diperiksa","Checked points":"Poin yang diperiksa",
   "Checked points, tap one for proof":"Poin yang diperiksa, ketuk satu untuk buktinya","Click a line number (or Ctrl+Alt+B) to mark where to pause, then press play. With no mark, it pauses at the start. Step over, into or out of each line; values at each pause show below. Starting asks for approval first (DAP under the hood).":"Klik nomor baris (atau Ctrl+Alt+B) untuk menandai tempat berhenti, lalu tekan putar. Tanpa tanda, berhenti di awal. Lewati, masuki, atau keluar dari tiap baris; nilai di tiap perhentian tampil di bawah. Memulai meminta persetujuan dulu (DAP di balik layar).",
   "Code mode, edit files yourself":"Mode Code, sunting berkas sendiri","Code: edit files yourself. Ctrl+Alt+1":"Code: sunting berkas sendiri. Ctrl+Alt+1",
   "Connect in the App, then refresh. Your real approvals and tasks appear here. Below stays a recorded past run.":"Sambungkan di Aplikasi, lalu segarkan. Persetujuan dan tugas aslimu muncul di sini. Di bawah tetap run lalu terekam.","Connect to open your files.":"Sambungkan untuk membuka berkasmu.",
   "Connect to see your files.":"Sambungkan untuk melihat berkasmu.","Connect to see your team.":"Sambungkan untuk melihat timmu.",
   "Copy this request plus the open file.":"Salin permintaan ini beserta berkas yang terbuka.","Describe a change":"Jelaskan perubahan","Ask agent, you approve":"Tanya agen, kamu setujui","Advanced: register manually":"Lanjutan: daftar manual","Advanced: recorded prompt (saved example)":"Lanjutan: prompt terekam (contoh tersimpan)","Custom app":"Aplikasi kustom",
   "Describe it, then update the preview or ask AI.":"Jelaskan, lalu perbarui pratinjau atau minta AI.","Describe what you want checked or changed.":"Jelaskan apa yang ingin diperiksa atau diubah.",
   "Details":"Detail","Details: outline, problems and tools. Ctrl+Shift+B":"Detail: kerangka, masalah, dan alat. Ctrl+Shift+B",
   "Earlier decision, checked again":"Keputusan lama, diperiksa lagi","Earlier tries":"Percobaan sebelumnya",
   "Edit your project files":"Sunting berkas proyekmu","Editor":"Editor",
   "Every change asks first.":"Setiap perubahan meminta izin dulu.","Every save, terminal run and snapshot is recorded as a real event on the blackboard. Approved code runs fenced by bubblewrap isolation when the host proves it (uid nobody, workspace-only); otherwise the result is labelled policy-only, the same-uid residual.":"Setiap simpanan, run terminal, dan cuplikan dicatat sebagai peristiwa nyata di papan bersama. Kode yang disetujui berjalan terkurung isolasi bubblewrap bila host membuktikannya (uid nobody, hanya workspace); kalau tidak, hasilnya berlabel hanya-kebijakan, sisa same-uid.",
   "Evidence and approvals":"Bukti dan persetujuan","Facts learned later":"Fakta yang diketahui belakangan",
   "Facts that mattered most, tap for the exact quote":"Fakta paling menentukan, ketuk untuk kutipan persisnya","Files":"Berkas",
   "Files to save":"Berkas untuk disimpan","Files to save, e.g. src/app.py README.md":"Berkas untuk disimpan, mis. src/app.py README.md",
   "Files: show or hide your project files. Ctrl+B":"Berkas: tampilkan atau sembunyikan berkas proyekmu. Ctrl+B","Filter checked points":"Saring poin yang diperiksa",
   "Find a file or action":"Cari berkas atau aksi","Find a file or action. Ctrl+P":"Cari berkas atau aksi. Ctrl+P",
   "Go to another part of MotherShip":"Ke bagian MotherShip lain","Go to definition":"Ke definisi",
   "History":"Riwayat","How asking AI works":"Cara meminta AI bekerja",
   "How checking works":"Cara pemeriksaan bekerja","How connecting works":"Cara penyambungan bekerja",
   "How do you want to work?":"Mau bekerja dengan cara apa?","How it works":"Cara kerjanya",
   "How much better it has got, measured":"Seberapa jauh membaiknya, terukur","How proof works":"Cara bukti bekerja",
   "Jump to where this is defined. Alt+click works too.":"Lompat ke tempat ini didefinisikan. Alt+klik juga bisa.","Keep running until the next mark or the end.":"Terus berjalan sampai tanda berikutnya atau selesai.",
   "Keyboard shortcuts (?)":"Pintasan keyboard (?)","Live preview of your draft":"Pratinjau langsung drafmu",
   "Live, from this machine":"Live, dari mesin ini","Loading…":"Memuat…",
   "Log":"Catatan","Log of this example, under the editor. Shortcut: Ctrl J":"Catatan contoh ini, di bawah editor. Pintasan: Ctrl J",
   "Look back at past work":"Lihat lagi kerja lalu","Mark a line, run, and walk through your code slowly.":"Tandai baris, jalankan, dan telusuri kodemu perlahan.",
   "Memories in use":"Memori yang dipakai","MotherShip sections":"Bagian MotherShip",
   "Name each file, so secrets are never saved by accident.":"Sebutkan tiap berkas, supaya rahasia tidak pernah tersimpan tanpa sengaja.","NeuGI MotherShip Editor":"Editor NeuGI MotherShip",
   "NeuGI MotherShip v0.10.24. Recorded past run. Accepting a change here applies nothing.":"NeuGI MotherShip v0.10.24. Run lalu terekam. Menerima perubahan di sini tidak menerapkan apa pun.","NeuGI MotherShip v0.10.24. Sample data, honestly labelled.":"NeuGI MotherShip v0.10.24. Data contoh, berlabel jujur.",
   "News and updates for you":"Berita dan kabar terbaru untukmu","No search yet.":"Belum ada pencarian.",
   "Not checked yet. Connect first.":"Belum diperiksa. Sambungkan dulu.","Nothing to fix yet.":"Belum ada yang perlu diperbaiki.",
   "Nothing tried yet.":"Belum ada yang dicoba.","Nothing waiting for you.":"Tidak ada yang menunggumu.",
   "Now":"Sekarang","One task at a time.":"Satu tugas sekali jalan.",
   "Only listed commands run here, with no shell, pipes or paths outside your project folder. Looking around (ls, git status) runs at once. Running code, installing or pushing asks for your approval first, showing the exact command.":"Hanya perintah terdaftar yang berjalan di sini, tanpa shell, pipe, atau jalur di luar folder proyekmu. Melihat-lihat (ls, git status) langsung berjalan. Menjalankan kode, memasang, atau push meminta persetujuanmu dulu, dengan perintah persisnya ditampilkan.","Open a file to see its parts.":"Buka berkas untuk melihat bagian-bagiannya.",
   "Open your files":"Buka berkasmu","Opening MotherShip from its shortcut connects you automatically and opens one project folder. Files outside that folder, and secret files, stay closed. Switch projects from the header, or start with":"Membuka MotherShip dari pintasannya menyambungkanmu otomatis dan membuka satu folder proyek. Berkas di luar folder itu, dan berkas rahasia, tetap tertutup. Ganti proyek dari header, atau mulai dengan",
   "Past results only, not your files.":"Hanya hasil lalu, bukan berkasmu.","Past run":"Run lalu",
   "Past run: loading…":"Run lalu: memuat…","Past work":"Kerja lalu",
   "Paste HTML and press Run, or drop an .html file. Nothing is sent.":"Tempel HTML dan tekan Jalankan, atau jatuhkan berkas .html. Tidak ada yang dikirim.","Pause here.":"Jeda di sini.",
   "Pick a claim above to see its proof.":"Pilih klaim di atas untuk melihat buktinya.","Pick a fact to see its exact quote and source.":"Pilih fakta untuk melihat kutipan dan sumber persisnya.",
   "Pick a file to start editing.":"Pilih berkas untuk mulai menyunting.","Pick a memory to see the exact words behind it.":"Pilih memori untuk melihat kata persis di baliknya.",
   "Pick a point to see the exact words behind it.":"Pilih poin untuk melihat kata persis di baliknya.","Pick files to save":"Pilih berkas untuk disimpan",
   "Pick the named files for the next save. Asks first.":"Pilih berkas yang disebutkan untuk simpanan berikutnya. Meminta izin dulu.","Plan → Check → Fix":"Rencana → Periksa → Perbaiki",
   "Preview mode, describe a change and see it":"Mode Preview, jelaskan perubahan dan lihat hasilnya","Preview stays on this device.":"Pratinjau tetap di perangkat ini.",
   "Preview writes nothing. Ask AI when you want the real change, and review it before saving.":"Pratinjau tidak menulis apa pun. Minta AI saat kamu mau perubahan aslinya, dan tinjau dulu sebelum menyimpan.","Preview: describe a change, see it live. Ctrl+Alt+2":"Preview: jelaskan perubahan, lihat langsung. Ctrl+Alt+2",
   "Progress":"Kemajuan","Project files":"Berkas proyek",
   "Ready. Starting asks first.":"Siap. Memulai meminta izin dulu.","Recorded past run below until you refresh.":"Run lalu terekam di bawah sampai kamu segarkan.",
   "Refresh file list":"Segarkan daftar berkas","Refresh team":"Segarkan tim",
   "Refresh the file list.":"Segarkan daftar berkasnya.","Refresh the team list.":"Segarkan daftar timnya.",
   "Replaced memories":"Memori yang digantikan","Resize details panel":"Ubah lebar panel detail",
   "Resize files panel":"Ubah lebar panel berkas","Result: loading…":"Hasil: memuat…",
   "Run once and show the values at your marked lines. Asks first.":"Jalankan sekali dan tampilkan nilai di baris bertandamu. Meminta izin dulu.","Run the open file slowly, pausing at your marks. Asks first.":"Jalankan berkas terbuka perlahan, berhenti di tandamu. Meminta izin dulu.",
   "Runs on this computer only. Connect to open your files.":"Berjalan hanya di komputer ini. Sambungkan untuk membuka berkasmu.","Safe commands run at once. Running code asks first.":"Perintah aman langsung berjalan. Menjalankan kode meminta izin dulu.",
   "Sample data":"Data contoh","Sample data (seed export, 2026-12-13), not your memories. Replaced means superseded; decay is how fresh a memory still is; proof quotes are verbatim. Refresh the sample with":"Data contoh (seed export, 2026-12-13), bukan memorimu. Digantikan berarti superseded; decay adalah seberapa segar memori itu; kutipan bukti bersifat verbatim. Segarkan contohnya dengan",
   "Sample data until you refresh from this machine.":"Data contoh sampai kamu segarkan dari mesin ini.","Sample memories from 13 Dec 2026, not yours. Read-only.":"Memori contoh dari 13 Des 2026, bukan milikmu. Hanya-baca.",
   "Save the picked files with this note. Asks first.":"Simpan berkas terpilih dengan catatan ini. Meminta izin dulu.","Save this file. Ctrl+S":"Simpan berkas ini. Ctrl+S",
   "Saved example, not live":"Contoh tersimpan, bukan live","Saved example, not live, not a full editor. Your real files are in the Cruiser editor.":"Contoh tersimpan, bukan live, bukan editor penuh. Berkas aslimu ada di editor Cruiser.",
   "Saved example, not live.":"Contoh tersimpan, bukan live.","Saved in this browser only. Nothing is sent anywhere.":"Tersimpan hanya di peramban ini. Tidak ada yang dikirim ke mana pun.",
   "Saves and runs are recorded, so results can be checked later.":"Simpanan dan run dicatat, jadi hasilnya bisa diperiksa nanti.","Search the web. Failures are shown, never hidden.":"Cari di web. Kegagalan ditampilkan, tidak pernah disembunyikan.",
   "Searches only what you type. Results come with sources.":"Hanya mencari yang kamu ketik. Hasil datang beserta sumbernya.","See what changed. Runs at once.":"Lihat apa yang berubah. Langsung berjalan.",
   "Send your saves to the shared repo. Asks first.":"Kirim simpananmu ke repo bersama. Meminta izin dulu.","Show or hide details":"Tampilkan atau sembunyikan detail",
   "Show or hide files":"Tampilkan atau sembunyikan berkas","Show or hide terminal":"Tampilkan atau sembunyikan terminal",
   "Show this change in the preview. Writes nothing.":"Tampilkan perubahan ini di pratinjau. Tidak menulis apa pun.","Skip to checked claims":"Lewati ke klaim yang diperiksa",
   "Start debugging":"Mulai debugging","Start page and status":"Halaman awal dan status",
   "Step by step":"Langkah demi langkah","Step into the call on this line.":"Masuk ke panggilan di baris ini.",
   "Step out, back to the caller.":"Keluar, kembali ke pemanggil.","Step over this line.":"Lewati baris ini.",
   "Stop debugging.":"Hentikan debugging.","Suggest code":"Sarankan kode",
   "Suggest code as you type. Ctrl+Space":"Sarankan kode saat kamu mengetik. Ctrl+Space","Tap a memory to see the exact words it came from. Replaced and archived memories stay visible. Nothing is quietly overwritten or deleted.":"Ketuk memori untuk melihat kata persis asalnya. Memori yang digantikan dan terarsip tetap terlihat. Tidak ada yang ditimpa atau dihapus diam-diam.",
   "Team":"Tim","Team mode, agents help and you approve":"Mode Team, agen membantu dan kamu menyetujui",
   "Team panel is closed.":"Panel Team tertutup.","Team panel summary":"Ringkasan panel Team",
   "Team: agents research and propose, you approve. Ctrl+Alt+3":"Team: agen meneliti dan mengusulkan, kamu menyetujui. Ctrl+Alt+3","Technical details":"Detail teknis",
   "Terminal: run safe commands, asks before code runs. Ctrl+J":"Terminal: jalankan perintah aman, meminta izin sebelum kode berjalan. Ctrl+J","The approval card shows the exact command and works once. No force push and no branch delete here.":"Kartu persetujuan menampilkan perintah persisnya dan hanya bekerja sekali. Tidak ada force push dan tidak ada hapus branch di sini.",
   "The past run shown here. Shortcut: Alt 4":"Run lalu yang ditampilkan di sini. Pintasan: Alt 4","Try: ls · git status · help":"Coba: ls · git status · help",
   "Type to filter. Enter opens the first match.":"Ketik untuk menyaring. Enter membuka kecocokan pertama.","Update preview":"Perbarui pratinjau",
   "Usage":"Pemakaian","Usage and cost so far":"Pemakaian dan biaya sejauh ini",
   "Values here":"Nilai di sini","What MotherShip remembers":"Yang diingat MotherShip",
   "What changed":"Yang berubah","What changed in this example. Shortcut: Alt 3":"Apa yang berubah di contoh ini. Pintasan: Alt 3",
   "What changed, before and after":"Yang berubah, sebelum dan sesudah","What should change?":"Apa yang perlu diubah?",
   "Where the code is":"Di mana kodenya","Where this example came from":"Dari mana contoh ini berasal",
   "Who did the work":"Siapa yang mengerjakan","Who did the work, and the proof. Shortcut: Alt 5":"Siapa yang mengerjakan, dan buktinya. Pintasan: Alt 5",
   "Who did the work, checked claims and proof":"Siapa yang mengerjakan, klaim yang diperiksa, dan bukti","Who did the work, checked claims, proof. Shortcut: Ctrl Shift B":"Siapa yang mengerjakan, klaim yang diperiksa, bukti. Pintasan: Ctrl Shift B",
   "Who did what":"Siapa mengerjakan apa","Why?":"Kenapa?",
   "Your files stay inside the folder you open.":"Berkasmu tetap di dalam folder yang kamu buka.","agents help":"agen membantu",
   "check before trusting":"periksa sebelum percaya","describe it":"jelaskan saja",
   "edit files":"sunting berkas","from zero":"dari nol",
   "in this file":"di berkas ini","no folder open":"belum ada folder terbuka",
   "on this device":"di perangkat ini","recent activity":"aktivitas terakhir",
   "safe commands, asks first":"perintah aman, meminta izin dulu","save your work":"simpan hasil kerjamu",
   "saved example, not live":"contoh tersimpan, bukan live","search memories…":"cari memori…",
   "see it live":"lihat langsung","step by step":"langkah demi langkah",
   "tap for proof":"ketuk untuk buktinya","to fix":"untuk diperbaiki",
   "today":"hari ini","what happened":"apa yang terjadi",
   "who is doing what":"siapa mengerjakan apa","you decide":"kamu yang memutuskan",
   "your draft":"drafmu"},

connectors:{"websearch": {"label": "Pencarian web (bawaan, tanpa kunci)", "help": "Riset bawaan tanpa kunci. Tanpa kunci.", "setup": ["Bawaan, tanpa kunci", "Ketuk Aktifkan"]}, "browser": {"label": "Browser", "help": "Membuka halaman untukmu. Bertanya sebelum menjelajah.", "setup": ["Ketuk Aktifkan", "MotherShip bertanya sebelum membuka halaman untukmu"]}, "email": {"label": "Email", "help": "Belum tersambung: belum ada penyedia email terpasang (slot placeholder).", "setup": ["Belum tersambung: belum ada penyedia email terpasang (slot placeholder)", "Tidak ada kunci yang diminta atau disimpan selama ini hanya placeholder"]}, "calendar": {"label": "Kalender", "help": "Belum tersambung: belum ada penyedia kalender terpasang (slot placeholder).", "setup": ["Belum tersambung: belum ada penyedia kalender terpasang (slot placeholder)", "Tidak ada kunci yang diminta atau disimpan selama ini hanya placeholder"]}, "files": {"label": "Berkas", "help": "Belum ada folder dipilih, mengaktifkan hanya mencatat izin; tidak ada folder yang dipilih, dibaca, atau ditulis.", "setup": ["Belum ada pemilih folder: menyalakan ini hanya mencatat izinmu (consent)", "Tidak ada folder yang dipilih, dibaca, atau ditulis oleh konektor ini"]}, "subq": {"label": "SubQ Savant + Snap (kuncimu)", "help": "Otak utama, memakai kuncimu sendiri (BYOK). Mulai mati. Run agen Frigate membuat satu panggilan Savant berbatas per persetujuan, dengan kuncimu.", "setup": ["Ambil kunci API SubQ dari akun SubQ-mu sendiri", "Tempel sekali; masuk ke penyimpanan terkunci (vault) dan tidak pernah ditampilkan lagi", "Centang izin belanja dan ketuk Aktifkan; tiap run agen Frigate tetap meminta persetujuanmu dan menunjukkan pemakaian token"]}, "byok": {"label": "Penyedia AI lain, kuncimu sendiri (BYOK)", "help": "Pakai penyedia AI berbeda dengan kuncimu sendiri (BYOK). Bawaan tetap SubQ. Kuncimu ada di penyimpanan terkunci (vault) dan tidak pernah ditampilkan; ini menggerakkan obrolan hanya saat Other API dipilih sebagai otak, penyiapan lengkap, dan penyedia ada di daftar yang disetujui (hanya host allowlist).", "setup": ["Bawaan adalah SubQ Savant; ini hanya untuk penyedia lain yang kamu pilih", "Atur alamat penyedia (URL dasar BYOK, hanya penyedia yang disetujui) dan model di Pengaturan di bawah, lalu tempel kunci sekali ke penyimpanan terkunci (vault)", "Pilih Other API sebagai otak untuk menggerakkan obrolan dengannya; penyiapan tidak lengkap memblokir Savant alih-alih memakainya diam-diam"]}, "telegram": {"label": "Bot Telegram (token botmu)", "help": "Kanal obrolan polling, mulai MATI. Long-polling berjalan hanya saat Telegram dicentang, allowlist menyebut id obrolanmu, dan konektor ini aktif. Balasan hanya teks; tindakan berisiko tetap butuh kartu persetujuan.", "setup": ["Buat bot dengan @BotFather dan tempel tokennya sekali; masuk ke penyimpanan terkunci (vault) dan tidak pernah ditampilkan lagi", "Centang izin kirim dan ketuk Aktifkan (token bot bisa mengirim, jadi tidak ada izin hanya-baca)", "Lalu centang Telegram di Kanal obrolan dan masukkan id obrolan numerikmu ke allowlist obrolan Telegram; allowlist kosong berarti tidak ada yang bisa mengobrol dengannya"]}, "slack": {"label": "Bot Slack (token botmu)", "help": "Kanal obrolan webhook, mulai MATI. Event Slack bertanda tangan hanya diterima saat Slack dicentang, allowlist menyebut id penggunamu, dan konektor ini aktif dengan kedua rahasia tersimpan. Balasan hanya teks; tindakan berisiko tetap butuh kartu persetujuan.", "setup": ["Buat aplikasi Slack, pasang ke workspace-mu, dan tempel token botnya sekali; masuk ke penyimpanan terkunci (vault) dan tidak pernah ditampilkan lagi", "Tempel rahasia penanda tangan aplikasi di field ekstra pada kartu ini; event tanpa tanda tangan ditolak", "Centang izin kirim dan ketuk Aktifkan (token bot bisa mengirim, jadi tidak ada izin hanya-baca)", "Lalu centang Slack di Kanal obrolan, masukkan id pengguna Slackmu ke allowlist Slack, dan arahkan URL permintaan Events API Slack ke tunnel atau proxy HTTPS-mu untuk /api/channels/slack/events (docs/CHANNELS.md)"]}, "whatsapp": {"label": "WhatsApp Cloud API (token aksesmu)", "help": "Kanal obrolan webhook, mulai MATI. Pesan WhatsApp bertanda tangan hanya diterima saat WhatsApp dicentang, allowlist menyebut nomormu, id nomor telepon diatur, dan konektor ini aktif dengan semua rahasia tersimpan. Balasan hanya teks; tindakan berisiko tetap butuh kartu persetujuan.", "setup": ["Di aplikasi Meta WhatsApp-mu, buat token akses system-user dan tempel sekali; masuk ke penyimpanan terkunci (vault) dan tidak pernah ditampilkan lagi", "Tempel rahasia aplikasi dan token verifikasi karanganmu di field ekstra pada kartu ini; pesan tanpa tanda tangan ditolak", "Centang izin kirim dan ketuk Aktifkan (token akses bisa mengirim, jadi tidak ada izin hanya-baca)", "Lalu centang WhatsApp di Kanal obrolan, masukkan nomormu ke allowlist WhatsApp dan id nomor telepon ke pengaturannya, dan arahkan URL callback webhook Meta ke tunnel atau proxy HTTPS-mu untuk /api/channels/whatsapp/webhook (docs/CHANNELS.md)"]}, "local_model": {"label": "Model lokal di mesin ini (kunci opsional)", "help": "Kunci opsional untuk server model di mesin ini saja (loopback). Mulai mati; model lokalnya sendiri dinyalakan di Pengaturan di bawah dan tidak butuh kunci secara bawaan.", "setup": ["Tidak ada kunci yang wajib: Ollama dan LM Studio biasanya tidak butuh, dan obrolan berjalan tanpa kunci tanpa konektor ini", "Hanya bila server lokalmu meminta kunci: tempel sekali ke penyimpanan terkunci (vault), centang baca, ketuk Aktifkan", "Kunci hanya pernah dikirim ke 127.0.0.1 atau localhost di mesin ini"]}, "media_generation": {"label": "Pembuatan media (opsional, belum tersambung)", "help": "Belum tersambung: belum ada penyedia pembuatan media terpasang (slot placeholder). Tidak pernah wajib untuk obrolan inti atau memahami yang kamu kirim. Pembuatan akan butuh izin belanja; mengirim atau menerbitkan media buatan akan butuh persetujuan kirim/publiknya sendiri.", "setup": ["Belum tersambung: belum ada penyedia pembuatan media terpasang (slot placeholder)", "Tidak ada kunci yang diminta atau disimpan selama ini hanya placeholder"]}},
  headings:{updateCheckNow:"Periksa pembaruan",organism:"Pembantu latar",organismStatus:"Status pembantu latar",organismTip:"Pembantu latar, tugas, persetujuan",organismKillTip:"Hentikan pembantu latar sekarang (saklar pemutus)",organismKillWord:"Hentikan pembantu latar sekarang (saklar pemutus)",organismKillShort:"Hentikan sekarang",organismRearmTip:"Izinkan pembantu latar lagi sesudah dihentikan",organismRearmWord:"Izinkan pembantu latar lagi",organismRearmShort:"Izinkan lagi",chatSessionUntitled:"Obrolan tanpa judul",paletteTitle:"Palet perintah",paletteTip:"Palet perintah (Ctrl+K)",paletteRecent:"Terakhir",paletteActions:"Aksi",paletteChat:"Obrolan",paletteSettings:"Pengaturan",paletteMemory:"Memori",paletteEmpty:"Tidak ada kecocokan. Coba tampilan, aksi, atau kata dari obrolan.",checklistTitle:"Mulai",checklistSkip:"Sembunyikan selamanya",checklistConnect:"Sambungkan mesin ini",checklistProject:"Tambah proyek",checklistOrganism:"Pilih pembantu latar",checklistChat:"Kirim pesan pertama",checklistPalette:"Buka palet perintah",density:"Kepadatan",densityComfortable:"Nyaman",densityCompact:"Ringkas",fontScale:"Ukuran teks",contrast:"Kontras",contrastNormal:"Biasa",contrastHigh:"Tinggi",rightPanelTitle:"Panel kanan",rightClose:"Tutup panel",rightTabs:"Bagian panel",resizePanel:"Ubah lebar panel",tabActivity:"Aktivitas",tabApproval:"Persetujuan",tabCheckpoint:"Titik pulih",tabBrowser:"Peramban",edgeTipActivity:"Aktivitas: yang sedang dikerjakan pembantu",edgeTipApproval:"Persetujuan: kartu yang menunggumu",edgeTipCheckpoint:"Checkpoint: titik pemulihan",edgeTipBrowser:"Peramban: lihat agen menjelajah",activityHelper:"Pembantu latar",activityApprovals:"Persetujuan menunggu",activityHint:"Pembantu hanya memeriksa di latar bila kamu menyalakannya. Aksi berisiko tetap menunggu persetujuanmu.",activityOpenSettings:"Pengaturan pembantu",activityOn:"Pembantu berjaga",activityOff:"Pembantu beristirahat",activityAttention:"Persetujuan menunggu",approvalPaneHint:"Kartu persetujuan tinggal bersama obrolan agar permintaan dan konteksnya tetap menyatu.",approvalJump:"Tinjau kartu persetujuan",approvalNone:"Tidak ada persetujuan menunggu.",approvalSome:"{count} kartu persetujuan menunggumu.",browserPaneHint:"Belum ada halaman tampil di sini. Buka peramban untuk melihat halaman yang dikunjungi MotherShip; menutupnya kembali ke sini.",browserJump:"Buka peramban",checkpointConnectAction:"Sambungkan mesin ini",shortcutsTitle:"Pintasan keyboard",shortcutsClose:"Tutup pintasan",shortcutPalette:"Palet perintah dan pencarian global",shortcutHelp:"Daftar pintasan ini",shortcutSidebar:"Sematkan atau ciutkan sidebar otomatis",shortcutViews:"Obrolan, Workspace, Artefak, Peran, Pengaturan",shortcutEsc:"Tutup palet, panel, atau dialog",shortcutEnter:"Kirim obrolan; Ctrl/⌘ Enter membangun dengan persetujuan",undo:"Urungkan",projectManage:"Kelola proyek",approvalHow:"Cara persetujuan bekerja",advancedRequestCard:"Lanjutan: minta kartu manual",emptyApprovals:"Belum ada kartu persetujuan.",emptyApprovalsAction:"Minta satu",emptyMemory:"Belum ada memori tersimpan.",emptyMemoryAction:"Simpan memori",emptySessions:"Belum ada sesi tersimpan.",emptySessionsAction:"Mulai obrolan",uxApplied:"Tampilan diperbarui.",layoutReset:"Tata letak panel diatur ulang.",checklistShortConnect:"Sambungkan",checklistShortProject:"Proyek",checklistShortOrganism:"Pembantu",checklistShortChat:"Pesan pertama",checklistShortPalette:"Palet",checklistCollapse:"Ciutkan langkah awal",checklistExpand:"Bentangkan langkah awal",railSummaryAria:"Sesi, memori, pembantu, dan persetujuan",railSession:"Sesi",railMemory:"Memori",railNextTitle:"Langkah berikut",railNextConnect:"Belum ada yang tersambung, obrolan tetap pratinjau berlabel di halaman ini.",railNextApproval:"Kartu persetujuan menunggumu memutuskan.",railNextChat:"Tersambung dan bersih. Minta sesuatu, atau rencanakan tugas bersama.",railNextChatAction:"Tulis pesan",railSavedSessions:"{count} sesi tersimpan",railMessages:"{count} pesan di sini",railMemorySaved:"{count} tersimpan",railMemoryNone:"Belum ada yang tersimpan",railMemoryPreview:"Sambungkan untuk memuat memori tersimpan",railHelperOnSub:"Berjaga di latar",railHelperOffSub:"Tidak ada yang jalan di latar",railApprovalNoneSub:"Tidak ada yang menunggu",railApprovalSomeSub:"Butuh keputusanmu",railConnection:"Sambungan",railConnected:"Tersambung lokal",railNotConnected:"Pratinjau, belum tersambung",railDrawer:"Panel browser",railDrawerOpen:"Terbuka",railDrawerClosed:"Tertutup",railCheckpointSummary:"{project} · {count} titik pulih",railCheckpointNone:"{project} · belum ada titik pulih",checklistDone:"Beres. MotherShip siap.",updateAvailableTitle:"Pembaruan tersedia",updateOpenRelease:"Buka rilis",updateLater:"Nanti",updateCloseAria:"Tutup pembaruan",settingsMemory:"Memori & persona",activityLast:"Aktivitas terakhir",
   browse:"Telusuri…",
   folderUp:"Naik satu folder",
   closePicker:"Tutup pemilih folder",
   folders:"Folder",
   folderEmpty:"Tidak ada subfolder.",
   useFolder:"Pakai folder ini",
   hiddenFolders:"Tampilkan folder tersembunyi",
   settingsGroupMemory:"Memori & persona",
   settingsGroupExperimental:"Eksperimental",
   settingsGroupConnectors:"Aplikasi terhubung",
   settingsGroupMcp:"Alat tambahan",
   settingsGroupChannels:"Aplikasi chat",
   settingsGroupSenses:"Suara & indra",
   settingsSearch:"Cari pengaturan",
   settingsSections:"Bagian pengaturan",
   settingsGroupGeneral:"Umum",
   settingsNoMatch:"Tidak ada pengaturan yang cocok dengan pencarian itu.",
   closeProofPanel:"Tutup panel bukti",
   closeWord:"Tutup",
   settingsExperimental:"Fitur eksperimental: yang benar-benar berjalan",
   settingsConnectors:"Aplikasi terhubung",settingsMcp:"Alat tambahan yang kamu pasang",
   settingsEgress:"Situs yang boleh dihubungi browser agen",
   settingsSkills:"Rutinitas browser tersimpan",
   settingsChannels:"Kanal obrolan",
   settingsSenses:"Melihat dan mendengar: model cadangan gratis, selalu berlabel",
   theme:"Tema",logoMotion:"Animasi logo",
   manualToken:"Fallback token manual",connect:"Sambungkan",
   customConnector:"Lanjutan: tambah konektor sendiri (konektor kustom)",
   egressDecisions:"Keputusan terakhir soal kontak situs (keputusan egress)",
   
   preview:"Pratinjau",
   localToken:"Token lokal",
   manualFallbackOnly:"Hanya cadangan manual",
   wizardChannelsTitle:"Kanal obrolan",
   wizardChannelsHint:"Kanal obrolan mulai MATI; masing-masing butuh daftar izin plus rahasia dulu.",
   wizardOrganismTitle:"Berjaga di antara obrolan?",
   wizardOrganismHint:"MotherShip bisa diam-diam memeriksa hal yang layak kamu tahu di antara obrolan, hanya di komputer ini, tanpa mengirim apa pun sendiri. Tindakan berisiko tetap butuh persetujuanmu. Ini mulai MATI; ubah kapan saja di Pengaturan, Pembantu latar.",
   wizardOrganismOn:"Nyalakan pembantu latar",
   wizardOrganismOff:"Biarkan mati",
   chatTitle:"Obrolan",
   exampleApprovalCard:"Contoh kartu persetujuan",
   exampleApprovalHint:"Kamu tidak meminta ini, ini hanya contoh. Di aplikasi " +
    "asli, kartu persetujuan hanya muncul untuk tindakan " +
    "yang kamu minta, menunjukkan detail persisnya, " +
    "bekerja sekali, lalu kedaluwarsa.",
   exampleAction:"Tindakan: kirim email",
   exampleTo:"Ke: team@example.com (detail contoh)",
   exampleSubject:"Subjek: Ringkasan",
   approveSample:"Setujui (contoh)",
   denySample:"Tolak (contoh)",
   approvalCards:"Kartu persetujuan",
   checkpointTitle:"Checkpoint",
   checkpointOpen:"Buka checkpoint",
   checkpointOpenTip:"Checkpoint",
   checkpointClose:"Tutup checkpoint",
   checkpointConfirmTitle:"Putar balik proyek ini?",
   checkpointConfirmCancel:"Batal",
   checkpointConfirmGo:"Putar balik",
   checkpointHint:"Putar balik proyek aktif. Restore selalu meminta persetujuan dulu.",
   checkpointLabelPh:"Label cuplikan (opsional)",
   checkpointLabelAria:"Label cuplikan",
   checkpointSnapshot:"Cuplikan",
   checkpointRefresh:"Segarkan",
   checkpointConnect:"Sambungkan aplikasi lokal dan buka proyek " +
    "untuk melihat garis waktu checkpoint-nya.",
   decisionLiveHint:"Minta kartu persetujuan untuk sebuah tindakan. Kartu " +
    "menunjukkan cakupan persisnya, bekerja sekali, dan " +
    "kedaluwarsa dalam lima menit. Saat tersambung, " +
    "menyetujui menjalankan tindakan yang ditahan itu " +
    "sekali di mesin ini dan mencatat hasilnya; menolak " +
    "tidak menjalankan apa pun. Di mode pratinjau kartu " +
    "ini simulasi lokal dan tidak ada yang keluar dari " +
    "halaman ini.",
   actionLabel:"Tindakan",
   detailLabel:"Detail",
   scopeLabel:"Cakupan",
   decisionActionPh:"mis. Kirim email",
   decisionDetailPh:"mis. Ke team@example.com, Ringkasan",
   decisionScopePh:"mis. email:send",
   requestApprovalCard:"Minta kartu persetujuan",
   requestApprovalCardTip:"Minta kartu persetujuan (sekali pakai, kedaluwarsa)",
   discussTitle:"Diskusi dulu, lalu pilih yang dijalankan",
   discussHint:"Diskusikan ide di sini; tidak ada yang berjalan " +
    "selama kamu berdiskusi. Saat opsi muncul, Pilih ini " +
    "hanya mencatat pilihanmu. Jalankan di latar (Gas) " +
    "memulai opsi itu sebagai tugas latar, dengan aturan " +
    "persetujuan yang sama seperti obrolan. Kemajuan dan " +
    "laporan akhir kembali ke kartu ini dan ke obrolan.",
   discussPlaceholder:"Topik brainstorm, mis. rencanakan minggu peluncuran " +
    "saya",
   discussionTopic:"Topik diskusi",
   discuss:"Diskusi",
   discussTip:"Diskusi (tidak menjalankan apa pun)",
   conversation:"Percakapan",
   suggestedMessages:"Pesan yang disarankan",
   chatGreeting:"Halo. Tanya apa saja, saat saya menyebut fakta, saya " +
    "tunjukkan baris persis sumbernya.",
   chatSessionsTitle:"Sesi obrolan",
   chatSessionsHint:"Tersimpan di mesin ini. Muat ulang tidak " +
    "menghapus percakapan; pilih sesi untuk melanjutkannya.",
   chatSessionNew:"Obrolan baru",
   chatSessionNewAria:"Mulai sesi obrolan baru",
   chatSessionNewTip:"Mulai percakapan baru; yang ini tetap tersimpan",
   chatSessionListAria:"Sesi obrolan tersimpan",
   sampleProofLine:"Baris contoh, memori ber-bukti belum hidup di " +
    "pratinjau ini",
   attachTextFiles:"Lampirkan berkas teks",
   attachTip:"Lampirkan berkas teks (maks 5)",
   attach:"Lampirkan",
   attachHint:"Maks 5 berkas teks, dikirim sebagai data berpagar. " +
    "Lampiran PDF/gambar belum terhubung: piksel mentah " +
    "melewati penyamar teks, jadi tangkapan layar rahasia " +
    "butuh transkrip plus penyamaran atau persetujuan " +
    "eksplisit.",
   composerPlaceholder:"Ketik pesan…",
   messageLabel:"Pesan",
   composerKeysHint:"Enter mengirim, Ctrl+Enter membangun dengan " +
    "persetujuan, Shift+Enter menambah baris baru.",
   voiceNote:"Catatan suara",
   voiceNoteTip:"Catatan suara (ketuk untuk bicara)",
   send:"Kirim",
   typeMessageFirst:"Ketik pesan dulu",
   stop:"Berhenti",
   modelLabel:"Model",
   modelTip:"Model dari kunci yang tersambung",
   effortLabel:"Usaha",
   effortTip:"Seberapa dalam MotherShip berpikir sebelum menjawab",
   modeLabel:"Mode",
   modeTip:"Ngobrol saja, rencana saja, atau bangun dengan persetujuanmu",
   fleetTitle:"Armada: MotherShip, Drone, Wingman",fleetShort:"Armada",
   fleetMotherShipSeg:"kapten, otak Savant, satu pintu.",
   fleetDroneSeg:"tugas latar, otomatis, sekali jalan, menyerahkan " +
    "hasil lalu selesai.",
   fleetWingmanSeg:"jalur tetap yang kamu buat, hanya bila kamu ingin " +
    "tim.",
   wingmanName:"Nama Wingman",
   wingmanRolePh:"Peran (opsional)",
   wingmanRole:"Peran Wingman",
   wingmanPin:"Pin kunci Wingman",
   captainKey:"Kunci kapten",
   byokPin:"Pin BYOK",
   createWingman:"Buat Wingman",
   createWingmanTip:"Buat Wingman (jalur tetap)",
   fleetPromptPh:"Tugas untuk Drone, atau pilih Wingman di bawah",
   fleetPromptAria:"Tugas Drone atau Wingman",
   runDrone:"Jalankan Drone",
   runDroneTip:"Jalankan Drone (tugas latar sekali jalan)",
   globalStop:"Berhenti global",
   globalStopTip:"Berhenti global: hentikan jalur Drone dan Wingman",
   resume:"Lanjutkan",
   resumeTip:"Lanjutkan jalur armada",
   alwaysAllowTitle:"Aturan selalu-izinkan",
   alwaysAllowHint:"Aturan yang kamu berikan lewat \"Selalu izinkan\" di " +
    "kartu persetujuan. Aturan itu menetap di mesin ini " +
    "sampai kamu cabut di sini; tindakan yang tidak bisa " +
    "dibatalkan, belanja, dan publik tidak pernah bisa " +
    "selalu-diizinkan.",
   alwaysAllowConnect:"Sambungkan aplikasi lokal untuk melihat dan mencabut " +
    "aturan selalu-izinkan.",
   refreshRules:"Muat ulang aturan",
   approvalHistoryTitle:"Riwayat persetujuan",
   approvalHistoryHint:"Semua kartu persetujuan di mesin ini, menunggu dan " +
    "selesai, terbaru dulu. Sekali pakai: kartu yang " +
    "selesai tidak pernah bisa menyetujui tindakan lain.",
   approvalHistoryConnect:"Sambungkan aplikasi lokal untuk melihat riwayat " +
    "persetujuan.",
   refreshHistory:"Muat ulang riwayat",
   ideFrameHint:"IDE Workspace berjalan di dalam MotherShip; obrolan, " +
    "status, dan token tetap hidup.",
   expand:"Perluas",
   openFullPage:"Buka halaman penuh",
   recorded:"Terekam",
   ideFrameTitle:"IDE Workspace",
   filesTitle:"Berkas",
   previewNotConnected:"Pratinjau, tidak tersambung",
   filesSampleHint:"Berkas contoh, hanya pratinjau: kartu ini sembunyi " +
    "saat tersambung, saat berkas asli ada di IDE " +
    "Workspace di atas. Ketuk berkas untuk membukanya di " +
    "editor contoh.",
   editorStateUnmodified:"berkas contoh, belum diubah",
   demoPreview:"Pratinjau demo",
   editorSampleHint:"Editor contoh, hanya pratinjau: kartu ini sembunyi " +
    "saat tersambung. Usulkan perubahan menampilkan diff " +
    "lokal. Tidak ada yang ditulis atau disimpan di mana " +
    "pun.",
   editorAria:"Editor",
   proposeChange:"Usulkan perubahan",
   proposeChangeTip:"Usulkan perubahan (persetujuan dulu)",
   revert:"Kembalikan",
   revertTip:"Kembalikan isi editor",
   terminalTitle:"Terminal (lanjutan)",
   terminalSampleHint:"Terminal contoh, hanya pratinjau: kartu ini sembunyi " +
    "saat tersambung, dan perintah di sini tidak " +
    "menjalankan apa pun. Untuk pengguna mahir; semua yang " +
    "asli juga tersedia sebagai tombol di tempat lain.",
   terminalOutput:"Keluaran terminal",
   terminalCommand:"Perintah terminal",
   runCommand:"Jalankan perintah",
   run:"Jalankan",
   artifactsTitle:"Artefak",
   titleLabel:"Judul",
   artifactPathLabel:"Jalur berkas di mesin ini",
   registerArtifact:"Daftarkan artefak (pin hash)",
   registerArtifactTip:"Daftarkan artefak (pin hash, terverifikasi byte demi " +
    "byte)",
   rolesTitle:"Tim dan catatan bersama",
   liveStateTitle:"Keadaan langsung",
   demoRun:"Jalankan simulasi lokal",
   demoRunTip:"Jalankan simulasi lokal (hanya contoh)",
   recordedNotSteps:"Terekam, bukan langkah.",
   proactiveTitle:"Pembantu latar",
   modulesTitle:"Aplikasi khusus",modulesExampleTitle:"Contoh aplikasi kantor",modulesExampleHint:"Hanya contoh: invoice, stok, pelanggan di belakang gerbang. Sambungkan aplikasi lokal untuk melihat aplikasi khusus terpasangmu.",moduleFloatPanel:"Panel aplikasi kustom",moduleFloatMin:"Perkecil aplikasi kustom",moduleFloatDock:"Perkecil ke dock",moduleFloatClose:"Tutup aplikasi kustom",closeTip:"Tutup",floatMin:"Perkecil panel",floatDock:"Perkecil ke dock",floatRestore:"Pulihkan panel",floatClose:"Tutup panel",floatResize:"Ubah ukuran panel",advancedRegister:"Lanjutan: daftar manual",
   modulesHint:"Aplikasi bersih di belakang gerbang MotherShip. Aksi destruktif selalu bertanya dulu; pelajaran tetap kandidat sampai kamu promosikan.",
   modulesConnect:"Sambungkan aplikasi lokal untuk melihat aplikasi khusus terpasang.",
   modulesEmpty:"Belum ada aplikasi khusus terpasang.",
   moduleOutcomes:"{success} berhasil · {failure} gagal · {correction} koreksi",
   moduleOpenPanel:"Buka panel",
   modulePanelTitle:"Panel {label}",
   moduleInstallTitle:"Pasang aplikasi khusus",
   moduleInstallHint:"Tempel manifest aplikasi (mothership-module.json). Tidak ada yang terpasang sampai kamu meninjau izin persisnya dan menekan Pasang.",
   moduleManifestLabel:"Manifest aplikasi (JSON)",
   moduleYourNameLabel:"Namamu (yang memberi persetujuan)",
   modulePreviewBtn:"Tinjau izin",
   moduleInstallBtn:"Pasang dengan izin ini",
   moduleConsentRead:"Agen boleh membaca: {list}",
   moduleConsentWrite:"Agen boleh menulis: {list}",
   moduleConsentHuman:"Hanya manusia: {list}",
   moduleConsentOrigin:"Asal panel: {origin}",
   moduleConsentHash:"Hash persetujuan: {hash}",
   moduleProbeWarning:"Periksa: {warning}",
   modulePreviewFailed:"Manifest itu tidak bisa ditinjau: {error}",
   moduleInstalled:"{label} terpasang. Muat ulang halaman ini untuk menampilkan panelnya di sini.",
   moduleReloadBtn:"Muat ulang halaman",
   moduleInstallFailed:"Pemasangan gagal: {error}",
   moduleNameFirst:"Tulis namamu dulu, persetujuan butuh manusia bernama.",
   lessonCandidate:"Pelajaran kandidat",
   lessonPromoted:"Pelajaran aktif",
   tickNow:"Periksa sekarang",
   tickNowTip:"Periksa sekarang, sekali",
   wizardUseTitle:"Pilih yang boleh dipakai MotherShip",
   wizardUseHint:"Setiap layanan menunjukkan persis apa yang boleh ia lihat dan ke mana ia tersambung, sebelum kamu menyalakan apa pun. Mengirim, membelanjakan, atau mengubah sesuatu selalu pilihan terpisah yang kamu buat sendiri. Belum ada yang menyala.",
   wizardUseTech:"Ini persetujuan konektor: scopes (yang boleh dilakukan) dan hosts (ke mana tersambung) tiap konektor.",
   wizardReviewTitle:"Tinjau, kanal obrolan, pembantu latar",
   wizardReviewHint:"Yang sudah kamu izinkan sejauh ini, lalu dua pilihan terakhir: kanal obrolan dan pembantu latar. Keduanya mulai MATI.",
   technicalDetail:"Detail teknis",
   helperTech:"Di dalam, ini daemon proaktif: tiap pemeriksaan adalah tick, dan Hentikan sekarang adalah saklar pemutusnya. Menghentikan bersifat seketika dan tetap berhenti sampai kamu mengizinkannya lagi.",
   refreshSurfaces:"Muat ulang",
   goalsTitle:"Tujuan dan pelacakan",
   goalsConnect:"Sambungkan aplikasi lokal untuk memakai tujuan " +
    "asli. Kemajuan dan penyelesaian butuh bukti yang bisa " +
    "kamu periksa.",
   goalTitleLabel:"Judul tujuan",
   evidenceSourceLabel:"Teks sumber bukti (kamu pin sendiri)",
   verbatimQuoteLabel:"Kutipan persis dari sumber itu",
   createGoal:"Buat tujuan dengan bukti",
   createGoalTip:"Buat tujuan dengan bukti (bukti persis kata)",
   ideasTitle:"Ide",
   ideasConnect:"Sambungkan aplikasi lokal untuk memakai ide asli. " +
    "Menyimpan tidak menjalankan apa pun; bertindak atau " +
    "menolak selalu ketukanmu.",
   ideaTitleLabel:"Judul ide",
   summaryLabel:"Ringkasan",
   saveIdea:"Simpan ide",
   saveIdeaTip:"Simpan ide (tidak menjalankan apa pun)",
   feedTitle:"Umpan",
   feedPromptLabel:"Prompt umpan",
   topicsLabel:"Topik (pisah koma)",
   saveFeedPrompt:"Simpan prompt umpan (harian)",
   unitTitleLabel:"Judul unit",
   unitBodyLabel:"Isi unit",
   verbatimQuoteUnitLabel:"Kutipan persis yang mendukung judul dan isi",
   publishUnit:"Terbitkan unit dengan kutipan",
   publishUnitTip:"Terbitkan unit dengan kutipan (sumber persis kata)",
   blackboardTitle:"Catatan bersama",
   blackboardHint:"Catatan yang dibagikan tim. Ketuk satu untuk " +
    "melihat bukti persisnya.",
   verbatimEvidenceTitle:"Bukti persis kata",
   eventStreamTitle:"Aliran peristiwa",
   eventHint:"Hanya peristiwa server asli (pengaturan, izin, " +
    "nama kunci, kartu persetujuan), berurutan. Tidak ada " +
    "kemajuan simulasi di sini.",
   recordedEvents:"Peristiwa server terekam",
   newEvents:"↓ peristiwa baru",
   previewSettings:"Pengaturan pratinjau",
   manualTokenHint:"Biasanya kamu tidak pernah butuh ini. Ini cara " +
    "cadangan menyambungkan halaman ini ke aplikasi di " +
    "komputer ini dengan menempel kode (token lokal) " +
    "manual.",
   logoAuto:"Otomatis (ikuti sistem)",
   logoOn:"Hidup (selalu beranimasi)",
   logoOff:"Mati (logo statis)",
   logoMotionHint:"Otomatis mengikuti pengaturan kurangi-gerakan " +
    "sistemmu. Hidup selalu menganimasikan logo header, " +
    "bahkan saat efek animasi sistem mati.",
   memoryHintStatic:"Memori yang kamu simpan di sini dimunculkan lagi " +
    "otomatis saat kamu mengobrol. Memori itu tinggal di " +
    "sini, di luar kotak obrolan.",
   memoryPlaceholder:"Simpan memori untuk diingat…",
   memoryAria:"Memori untuk disimpan",
   remember:"Ingat",
   rememberTip:"Simpan memori untuk diingat",
   memoryRecallTail:". Memori tersimpan dimunculkan lagi otomatis saat " +
    "kamu mengobrol.",
   editPersona:"Ubah persona",
   nameLabel:"Nama",
   vibeLabel:"Suasana",
   toneLabel:"Nada",
   languageLabel:"Bahasa",
   personaLangPlaceholder:"en atau id",
   savePersona:"Simpan persona",
   savePersonaTip:"Simpan persona di mesin ini",
   experimentalHint:"Semua ini mulai MATI. Menyalakan satu di atas " +
    "mencatat pilihanmu, tetapi ia hanya benar-benar " +
    "berjalan bila ada penyedia asli di belakangnya " +
    "(keadaan efektifnya). Mematikan saklar " +
    "menghentikannya seketika. Peringatan lengkap ada di " +
    "docs/EXPERIMENTAL-FEATURES.md.",
   experimentalPreview:"Buka MotherShip di komputer ini untuk melihat mana " +
    "yang benar-benar bisa berjalan. Di pratinjau semua " +
    "fitur eksperimental MATI dan tidak ada yang berjalan.",
   demoConnectors:"Aplikasi demo",
   customConnectorHint:"Tidak ada tombol bangun di sini dan tidak ada " +
    "pembangun konektor baris perintah (tidak ada CLI " +
    "connector builder) hari ini: konektormu sendiri " +
    "dibangun hanya lewat API library. Buat drafnya, lolos " +
    "cek keamanan (karantina), lolos tes latihan (mock " +
    "test), lalu persetujuanmu. Setelah aktif di komputer " +
    "ini, konektormu muncul di daftar di atas dan bisa " +
    "dimatikan di sini.",
   mcpRefresh:"Muat ulang daftar alat tambahan (server MCP)",
   mcpHint:"Alat tambahan yang bisa dipakai MotherShip. "+
    "Yang bawaan tidak bisa diubah. Punyamu bisa dites, "+
    "dinyalakan, dimatikan, atau dihapus di sini. Alat "+
    "hanya berjalan saat kamu minta di chat dan "+
    "menyetujui permintaan persisnya dulu.",
   mcpPreview:"Pratinjau: buka MotherShip di komputer ini "+
    "untuk melihat alat tambahan bawaan dan punyamu. "+
    "Tidak ada yang didaftar, dites, atau disimpan di sini.",
   mcpNameAria:"Nama alat tambahanmu",
   mcpTransportAria:"Cara alat tambahan tersambung",
   mcpTargetPlaceholder:"Program untuk dijalankan, atau alamat web (perintah " +
    "untuk stdio, URL untuk http)",
   mcpTargetAria:"Program untuk dijalankan atau alamat web alat tambahanmu",
   mcpBearerPlaceholder:"Opsional, http saja: nama variabel environment yang memegang tokennya (tidak pernah tokennya sendiri)",
   mcpBearerAria:"Opsional untuk http: nama variabel environment yang memegang token, tidak pernah tokennya sendiri (bearer_env)",
   projectActive:"Proyek aktif",
   projectSwitchTip:"Ganti proyek: berkas, editor, terminal, dan kartu persetujuan mengikuti proyek aktif",
   projectNone:"Tidak ada proyek",
   projectAdd:"Tambah proyek",
   projectAddTip:"Tambah folder proyek",
   projectRemoveAria:"Hapus proyek aktif dari pengalih",
   projectRemoveTip:"Hapus proyek aktif (berkas tetap di disk)",
   projectCloseAria:"Tutup tambah proyek",
   closeTip:"Tutup",
   projectHint:"Proyek adalah satu folder di mesin ini. Berkas, editor, dan terminal tetap terbatas di dalam folder proyek aktif; berganti proyek tidak pernah memulai ulang MotherShip dan proyek aktif diingat lintas muat ulang dan mulai ulang.",
   projectFolderPath:"Jalur folder",
   projectPathPlaceholder:"jalur/ke/aplikasiku",
   projectPathAria:"Jalur folder proyek",
   projectNameLabel:"Nama (opsional)",
   projectNamePlaceholder:"Bawaannya nama folder",
   projectNameAria:"Nama proyek",
   projectAddAria:"Tambah folder proyek ini",
   mcpAdd:"Tambah alat tambahanmu sendiri (server MCP kustom)",
   egressRefresh:"Muat ulang aturan situs (kebijakan egress browser)",
   egressRefreshTip:"Muat ulang aturan situs (aturan egress)",
   egressHint:"Saat agen memakai browser, aturan ini memutuskan per " +
    "situs (host) dan jenis tindakan (method): izinkan " +
    "berarti boleh jalan tanpa bertanya padamu untuk situs " +
    "dan tindakan itu, tolak berarti ditolak bahkan bila " +
    "kamu akan menyetujui, dan bawaannya adalah bertanya " +
    "padamu dulu. Saat kamu mengambil alih browser " +
    "sendiri, itu dicatat, tidak pernah diblokir.",
   egressDefaultLabel:"Bawaan saat agen ingin menghubungi situs",
   egressDefaultAria:"Bawaan kontak situs (bawaan egress)",
   egressAskOption:"tanya saya dulu (persetujuan)",
   egressDenyOption:"tolak (deny)",
   pageEgressTitle:"Periksa juga permintaan yang dibuat halaman itu " +
    "sendiri (intersep egress halaman)",
   pageEgressHint:"Eksperimental, mulai MATI. Saat hidup, aturan tolakmu " +
    "dan penjaga alamat privat juga memblokir permintaan " +
    "yang dibuat halaman web sendiri (berkas tambahan yang " +
    "dimuatnya, panggilan data, kiriman formulir, " +
    "pengalihan, panggilan worker latar: subresources, " +
    "fetch, form posts, redirects, worker fetches) sebelum " +
    "sampai ke jaringan. Bawaan di atas tidak diterapkan " +
    "ke permintaan halaman itu (subresources). Batas " +
    "jujurnya: di mode daftar tolak, lalu lintas " +
    "WebSocket, service-worker, dan WebRTC tidak " +
    "diintersep (egress), dan jawaban DNS tidak dipin " +
    "ke alamat yang pertama dicek, jadi hostname yang " +
    "belakangan menunjuk alamat privat (rebinding) " +
    "dinilai dari namanya saja. Mode pinned juga " +
    "meluncurkan browser di belakang proxy lokal yang " +
    "memeriksa alamat sekali dan hanya terhubung ke " +
    "alamat terperiksa itu (pinning DNS), jadi " +
    "rebinding tidak bisa memindah koneksi; perlu " +
    "browser yang diluncurkan MotherShip (bukan yang " +
    "ditempel), halaman lokal tidak akan termuat, dan " +
    "menghidupkannya saat browser jalan perlu restart " +
    "browser.",
   pageEgressOffOption:"mati (off)",
   pageEgressDenyOption:"periksa permintaan halaman (deny list)",
   pageEgressPinnedOption:"periksa dan pin alamat (pinned, restart browser)",
   egressEffectAria:"Apa yang dilakukan aturan (efek aturan)",
   egressDenyRule:"tolak (deny)",
   egressAllowRule:"izinkan (lewatkan)",
   egressHostPlaceholder:"situs, mis. example.com atau *.example.com (pola " +
    "host)",
   egressHostAria:"Situs tempat aturan berlaku (pola host)",
   egressGetLabel:"GET (hanya lihat)",
   egressInteractLabel:"INTERACT (klik, ketik, kirim)",
   egressAdd:"Tambah aturan situs (aturan egress)",
   skillsRefresh:"Muat ulang rutinitas browser tersimpan (skill " +
    "browser)",
   skillsRefreshTip:"Muat ulang daftar rutinitas (daftar skill)",
   skillsHint:"Skill adalah daftar langkah browser tersimpan, " +
    "seperti resep yang bisa diulang MotherShip. Skill " +
    "baru mulai mati (born disabled): menyalakannya " +
    "mengunci sidik jari persis yang kamu setujui (hash " +
    "descriptor), dan mengubah skill mematikannya lagi " +
    "sampai kamu menyetujuinya ulang. Setiap langkah tetap " +
    "lewat pemeriksaan yang sama seperti tindakan agen " +
    "langsung (ambil-alihmu, kartu persetujuan, dan aturan " +
    "situs di atas), jadi skill tidak bisa melewatinya. " +
    "Menjalankannya juga butuh kendali browser " +
    "eksperimental HIDUP.",
   skillsPreview:"Pratinjau: buka MotherShip di komputer ini untuk " +
    "melihat rutinitas browser tersimpan (skill browser). " +
    "Tidak ada yang didaftar, dijalankan, atau disimpan di " +
    "sini.",
   skillNamePlaceholder:"nama, mis. cek-pesanan",
   skillNameAria:"Nama skill",
   skillDescPlaceholder:"Apa yang dilakukan rutinitas ini",
   skillDescAria:"Deskripsi skill",
   skillHostsPlaceholder:"Situs yang boleh dipakai, pisah koma, kosong = tidak " +
    "ada (host cakupan)",
   skillHostsAria:"Situs yang boleh dipakai rutinitas ini (host cakupan " +
    "skill)",
   skillStepsAria:"Langkah skill sebagai JSON",
   skillAdd:"Tambah rutinitas browser tersimpan (skill browser)",
   skillAddTip:"Tambah skill browser (mulai mati)",
   notBuiltYet:"Kanal obrolan mulai MATI; daftar izin + rahasia wajib",
   sensesHint:"Saat kamu mengirim gambar, model utama (Savant) " +
    "membaca teks dan gambar sendiri, terukur 18 Des 2026. " +
    "Bila tidak bisa, model cadangan gratis (Kilo, tanpa " +
    "kunci) boleh masuk. Pergantian itu tidak pernah " +
    "diam-diam dan tidak pernah ke model berbayar: " +
    "hasilnya menyebut model yang benar-benar menjawab. " +
    "Audio juga memakai model cadangan gratis, tanpa " +
    "kunci. Model gratis mungkin melatih diri dari yang " +
    "kamu kirim, jadi anggap gambar dan audio tanpa kunci " +
    "tidak privat.",
   secretsTitle:"Rahasia di gambar:",
   secretsHint:"gambar dikirim sebagai gambar, jadi penyamar rahasia " +
    "teks (redactor) tidak bisa membersihkannya. Bila " +
    "tangkapan layar mungkin berisi rahasia, kirim " +
    "transkrip tertulis dengan rahasia dibuang, atau " +
    "setujui pengiriman gambarnya secara eksplisit, " +
    "sebelum piksel apa pun keluar.",
   costTitle:"Biaya dan berhenti:",
   costHint:"cadangan gratis ini harus berbiaya 0; bila harga " +
    "muncul, rantainya berhenti. Bila penyedia bilang " +
    "pelan-pelan (HTTP 429), MotherShip berhenti dan tidak " +
    "mencoba lagi atau beralih ke yang lain. Bila semua " +
    "model gagal, ia bilang inderanya tidak tersedia, " +
    "bukan memalsukan jawaban (fail closed).",
   scopeTitle:"Cakupan:",
   scopeHint:"ini soal memahami yang kamu kirim (teks, gambar, " +
    "audio, bingkai video, berkas). Membuat media baru " +
    "(gambar, suara, video) bukan bagian inti; itu hanya " +
    "slot placeholder opsional (seam: hanya saklar " +
    "pengaturan, tidak ada Enable, dan tidak ada kunci " +
    "diminta atau disimpan), mulai MATI, belum hidup " +
    "sampai penyedia asli tersambung, tidak pernah wajib, " +
    "dan setiap langkah pembuatan, kirim, atau terbit " +
    "bertanya persetujuanmu dulu, karena pembuatan " +
    "menghabiskan uang. Masukan berkas dan PDF belum " +
    "terverifikasi sampai diprobe; hanya satu model gratis " +
    "(nano-omni) yang mengklaimnya.",
   videoTitle:"Video:",
   videoHint:"bingkai diambil di komputer ini (ffmpeg) dan tiap " +
    "bingkai dilihat sebagai gambar dengan cap waktunya " +
    "berlabel; model tidak menonton videonya secara " +
    "native. Satu penyedia tambahan (NIM) adalah opt-in " +
    "terpisah dengan kuncimu sendiri dan tidak pernah " +
    "dimasuki setelah berhenti karena pelan-pelan (429).",
   techDetails:"Detail teknis: rantai model persisnya",
   visionChainTitle:"Rantai penglihatan:",
   audioChainTitle:"Rantai audio:",
   rawSettings:"Lanjutan: teks pengaturan mentah (tersembunyi secara " +
    "bawaan)",
   reviewHint:"Tinjauan: persetujuan menunggu, riwayat, dan " +
    "serah-terima latar di satu tempat. Sambungkan " +
    "aplikasi lokal untuk memuatnya.",
   proofFrameTitle:"Permukaan bukti",
   drawerHumanStatus:"Kamu yang mengemudikan halaman ini. Klik tangkapan " +
    "layar untuk mengklik halaman, ketik di bawah untuk " +
    "mengetik ke kolom fokus. Masukanmu tidak dicatat; " +
    "agen dijeda sampai kamu melanjutkan.",
   typeIntoPage:"Ketik ke halaman",
   drawerHumanPlaceholder:"Tersembunyi saat mengetik; Enter mengirim",
   sendToPage:"Kirim ke halaman",
   enterKey:"Tombol Enter",
   tabKey:"Tab",
   backspaceKey:"Tombol Backspace",
   backspace:"Backspace",
   showLabel:"tampilkan",
   dismissMessage:"Tutup pesan",
   dismiss:"Tutup",
   modelDefault:"Model bawaan",
   rollupEvents:"peristiwa terekam",
   rollupPending:"kartu persetujuan menunggu",
   rollupLastStatic:"aktivitas terakhir,",
   rollupCostStatic:"biaya: tidak dilaporkan",
   rollupTimeStatic:"waktu span: tidak dilaporkan",
   proactiveStatusStatic:"Sambungkan aplikasi lokal untuk melihat pembantu. Ia hanya memeriksa di komputer ini, hanya bicara bila ada yang berubah, dan tidak mengirim apa pun ke mana pun. Ia tetap mati sampai kamu menyalakannya.",
   feedStatusStatic:"Sambungkan aplikasi lokal untuk memakai umpan aslimu. Cerita hanya muncul dengan kutipan persis dari sumber pilihanmu; tidak ada yang dikarang.",
   evidencePlaceholder:"Ketuk catatan bersama dan bukti persisnya muncul di sini.",
   techChainA:"Savant menerima masukan teks+gambar secara native; Kilo tanpa kunci hanya indra cadangan, tidak pernah pergantian diam-diam, tidak pernah model berbayar. Model yang benar-benar menjawab ditampilkan persis seperti dilaporkan respons (",
   techChainB:"); saat cadangan yang melayani, hasil membawa",
   techChainC:"plus setiap percobaan. Biaya pemakaian harus 0 atau rantai berhenti. HTTP 429 menghentikan penyedia sepenuhnya, tanpa coba lagi, tanpa cascade. Akurasi audio asli/manusia belum terverifikasi (hanya probe TTS sintetik). Bendera opt-in NIM:",
   techVisionA:"(cadangan tahan lama; tidak ada model oportunistik berbatas waktu yang terdaftar) →",
   techVisionB:"(router; model yang melayani berlabel dari respons). Rantai tahan lama super-vl → nano-omni → openrouter/free adalah seluruh rantai, fail-closed. Jajaran gratis Kilo bergilir, jadi model gratis mana pun bisa tidak tersedia, pergantian itu juga dicatat, tidak pernah ganti nama diam-diam.",
   techAudioA:"sendiri, fail-closed."},
  /* Settings wired detail + choice display labels:
     Indonesian here, English falls back to SETTINGS
     (one English owner, stored values never change). */
  wired:{
   language:"Mengubah label di halaman ini (menu, judul dan " +
    "label Pengaturan, langkah wizard, chip, permukaan " +
    "utama obrolan dan pengaturan), daftar, kartu dan toast " +
    "hasil render servernya, serta chrome statis di dalam " +
    "bingkai Bukti/Editor, seketika, tanpa muat ulang. " +
    "Balasan obrolan, konten terekam/contoh dan teks kiriman " +
    "server tetap apa adanya. Ini " +
    "tidak mengubah bahasa balasan, atau ke mana run " +
    "langsung mengirim workspace-mu.",
   model_provider:"Bawaannya SubQ Savant (membaca teks dan gambar " +
    "sendiri). Pilihan ini bekerja sebagai saklar keamanan " +
    "di CLI fix/assist: Kilo dan Lokal belum terhubung " +
    "sebagai otak langsung. Other API menggerakkan obrolan " +
    "dengan kuncimu sendiri (BYOK) bila penyiapan penyedia " +
    "yang disetujui (konfigurasi allowlist) lengkap; kalau " +
    "tidak, ia memblokir run langsung bawaan, bukan " +
    "diam-diam mengirim workspace-mu ke Savant. Ini TIDAK " +
    "menjaga kode tetap di mesin ini. --live menimpa.",
   byok_base_url:"Bawaannya SubQ Savant. Dengan Other API sebagai otak, " +
    "penyedia yang disetujui (host allowlist: OpenAI, xAI, " +
    "DeepSeek, Gemini, Groq, OpenRouter, Mistral, atau " +
    "Together) plus model, kuncimu di penyimpanan terkunci " +
    "(kunci vault), dan izin belanja (scope) menggerakkan " +
    "obrolan. Alamat ketikan di luar daftar yang disetujui " +
    "(allowlist) tidak pernah menerima kunci, dan " +
    "penyiapan yang tidak lengkap memblokir Savant, bukan " +
    "diam-diam memakainya.",
   byok_model:"Nama model yang dikirim ke penyediamu sendiri saat " +
    "Other API menggerakkan obrolan; lihat alamat penyedia " +
    "di atas (URL dasar BYOK).",
   approval_mode:"Bekerja di CLI fix: tanya setiap kali berarti per " +
    "ubahan; tanya untuk hal berisiko bertanya sekali " +
    "untuk perubahan persisnya plus tes; hanya-baca " +
    "berhenti sebelum menerapkan apa pun. --approve " +
    "menimpa satu run. Mengirim, menghapus, belanja, dan " +
    "menerbitkan selalu bertanya.",
   channels_enabled:"Ketiga kanal terhubung dan lahir MATI: " +
    "Telegram polling hanya dengan token bot (vault, " +
    "konektor telegram, izin kirim, atau environment) dan " +
    "daftar izin chat terisi. Slack dan WhatsApp hanya " +
    "menerima webhook bertanda tangan bila dicentang di " +
    "sini, daftar izinya menyebut seseorang, dan rahasia " +
    "penanda tangan plus token tersimpan (konektor " +
    "slack/whatsapp, izin kirim, atau environment); " +
    "tunnel/proxy HTTPS-mu sendiri harus menunjuk ke " +
    "jalur webhook di docs/CHANNELS.md. Yang tidak ada di " +
    "daftar izin ditolak tanpa balasan; balasan teks saja; " +
    "tindakan berisiko tetap butuh kartu persetujuan.",
   web_search:"Bekerja: mengendalikan riset web bawaan; mati berarti " +
    "tidak ada permintaan web keluar (tidak ada egress).",
   voice_replies:"Bekerja tanpa kunci (SWARAI Duplex Nano System): " +
    "balasan dibacakan suara browser atau sistemmu " +
    "(speechSynthesis), yang merupakan jalur publik hari " +
    "ini. Paket suara SWARAI Nano lokal belum " +
    "didistribusikan dan tidak punya perintah unduh; suara " +
    "lokal (TTS) hanya bekerja di tempat paket itu " +
    "dipasang manual. Hanya saat kendali suara " +
    "eksperimental HIDUP; kartu status menyebut suara yang " +
    "akan bicara.",
   voice_speaker:"Bekerja tanpa kunci, hanya paket suara lokal: pilihan " +
    "ini dikirim sebagai pembicara ke suara SWARAI Nano " +
    "lokal (TTS) hanya di tempat paket itu dipasang manual " +
    "(belum didistribusikan dan tidak punya perintah " +
    "unduh). Suara cadangan browser atau sistem, jalur " +
    "publik hari ini, mengabaikan pilihan ini.",
   experimental_computer_use:"Bekerja di balik persetujuan exact-call: backend " +
    "desktop asli dideteksi di komputer ini (xdotool " +
    "Linux/X11, ydotool sebagian Linux/Wayland, cliclick " +
    "macOS; belum ada backend desktop Windows) atau ia " +
    "tetap benar-benar MATI dengan alasannya; tiap aksi " +
    "bertanya sendiri, kill switch di kartu status. " +
    "PARTIAL, belum terbukti di desktop fisik.",
   experimental_voice_control:"Bekerja tanpa kunci (SWARAI Duplex Nano System): " +
    "mendengarkan adalah SWARAI ASR Nano lokal (berbasis " +
    "Whisper tiny, MIT; satu-satunya unduhan suara, " +
    "dipasang eksplisit: python -m " +
    "mothership_app.voice_keyless " +
    "download-swarai-asr-nano; model tidak ada di repo dan " +
    "tidak pernah diunduh diam-diam). Balasan memakai " +
    "suara browser atau sistemmu hari ini: paket suara " +
    "SWARAI Nano lokal (TTS) belum didistribusikan dan " +
    "tidak punya perintah unduh, jadi suara lokal hanya " +
    "bekerja di tempat ia dipasang manual. " +
    "Ketuk-untuk-bicara, satu sisi bergantian " +
    "(half-duplex); akurasi Bahasa Indonesia terbatas. " +
    "Transkrip dicek konteksnya oleh Savant sebelum " +
    "perintah apa pun, dan tidak ada yang terkirim " +
    "otomatis.",
   experimental_screen_watch:"Opt-in-mu dicatat. Tidak ada penyedia tangkap layar " +
    "yang disertakan, jadi ia tetap benar-benar MATI, " +
    "dengan alasannya ditampilkan.",
   experimental_browser_control:"Bekerja: laci Browser menggerakkan browser Chromium " +
    "asli di komputer ini, di jendela yang tidak kamu " +
    "lihat (headless, lewat CDP loopback; atau tempel " +
    "dengan NEUGI_BROWSER_CDP_URL): navigasi, klik, ketik, " +
    "tangkapan layar, ambil alih. Tindakan di situs luar " +
    "bertanya persetujuanmu.",
   experimental_memory_provenance:"Bekerja: memori baru mencatat sumber, versi, masa " +
    "berlaku, dan relasinya saat disimpan, jadi kartu " +
    "Memori bisa menjelaskan asal sebuah fakta " +
    "(provenance). Mati tidak menyimpan apa-apa lagi.",
   experimental_plan_annotation:"Bekerja: kartu persetujuan yang membawa rencana " +
    "membekukan baris dan sidik jarinya (hash) jadi kamu " +
    "bisa berkomentar baris demi baris sebelum menyetujui. " +
    "Mati tidak menyimpan rencana di kartu.",
   experimental_code_graph:"Bekerja: graph simbol/panggilan/dependensi lokal " +
    "dari folder root di bawah menjawab explore dengan " +
    "sitasi file:baris sebelum membaca file utuh. Mati " +
    "berarti tool explore tidak ditawarkan.",
   code_graph_root:"Folder yang diindeks graph kode lokal; kosong berarti " +
    "tidak ada graph.",
   experimental_searxng_local:"Bekerja: pencarian lewat SearXNG milikmu sendiri " +
    "di mesin ini (loopback saja). MotherShip tidak " +
    "membundel server pencarian. Mati berarti tidak ada " +
    "yang ditanyakan.",
   searxng_local_url:"Alamat SearXNG lokalmu, loopback saja, misalnya " +
    "http://127.0.0.1:8080; aktifkan format json di " +
    "settings.yml-nya.",
   update_check:"Bekerja: backend menanyakan metadata rilis stabil terbaru ke GitHub saat aplikasi dibuka dan tiap jam; tanpa pengenal pengguna/mesin, dan tidak ada yang diunduh atau dipasang dari pemeriksaan.",
   proactive_daemon:"Bekerja: aplikasi di komputer ini berkala memeriksa " +
    "hal yang layak dimunculkan (perubahan heartbeat, " +
    "jadwal, sinyal tujuan, digest), hanya saat ada yang " +
    "berubah dan dalam batas anti-spam. Ia tidak mengirim " +
    "apa pun ke mana pun sendiri. Statusnya ada di " +
    "tampilan Peran.",
   media_generation:"Bekerja hanya sebagai saklar keamanan opt-in; " +
    "pembuatan belum dibangun. Saklarnya saja tidak " +
    "mengaktifkan apa pun dan tidak melakukan panggilan; " +
    "konektornya slot placeholder kosong (seam: tidak ada " +
    "Enable, tidak ada kunci disimpan) sampai penyedia " +
    "asli tersambung, dan tiap pembuatan tetap butuh " +
    "persetujuanmu (izin belanja).",
   local_model_enabled:"Mati secara bawaan. Menyala berarti obrolan aplikasi bisa digerakkan model di mesin ini sendiri saat Otak dipilih Model lokal; mati berarti tidak ada yang dihubungi, loopback pun tidak, dan Model lokal tetap dummy berlabel.",
   local_model_base_url:"Alamat server model lokal di mesin ini saja (loopback: 127.0.0.1, localhost, atau ::1). Alamat publik, LAN, dan bentuk terkode ditolak saat simpan dan saat panggil; pengalihan ditolak dan proxy environment diabaikan.",
   local_model_model:"Nama model persis seperti daftar model server lokalmu. Kosong berarti Model lokal belum siap dan obrolan tetap dummy berlabel, tidak pernah jatuh diam-diam ke Savant.",
   telegram_chat_allowlist:"Terhubung: pesan Telegram dari ID chat yang tidak ada di daftar ini ditolak tanpa balasan dan teksnya tidak disimpan. Kosong berarti tidak ada yang boleh, jadi polling tidak pernah mulai; maks 20 ID numerik.",
   slack_allowlist:"Terhubung: event Slack bertanda tangan dari ID pengguna yang tidak ada di daftar ini ditolak tanpa balasan; ID kanal (C..., D...) di daftar yang sama hanya mempersempit tempat pengguna itu boleh ngobrol, dan ID kanal saja tidak mengizinkan siapa pun. Token bot dan rahasia penanda tangan tidak pernah di sini (vault atau environment saja).",
   whatsapp_allowlist:"Terhubung: pesan WhatsApp bertanda tangan dari nomor yang tidak ada di daftar ini ditolak tanpa balasan. Token akses, rahasia aplikasi, dan token verifikasi tidak pernah di sini (vault atau environment saja).",
   whatsapp_phone_number_id:"Terhubung: balasan WhatsApp dikirim ke graph.facebook.com dengan ID ini. Ini pengenal dari aplikasi Meta WhatsApp-mu, bukan rahasia; token akses tetap di vault atau environment.",
   fake_ip_hosts:"Terhubung: hanya hostname persis yang kamu namai di sini boleh resolve ke rentang fake-IP TUN 198.18.0.0/15, https saja, untuk obrolan, discuss, fix, Frigate, BYOK, Telegram, balasan Slack/WhatsApp, MCP dan cek update. Host lain tetap ditolak, dan jawaban privat, loopback atau metadata tetap ditolak walau hostnya dinamai. CLI fix/assist membaca ini juga dan menerima flag --allow-fake-ip-host HOST untuk satu run."},
  choices:{
   "Kilo keyless (no key)":"Kilo tanpa kunci (no key)",
   "Local model":"Model lokal",
   "Other API":"API lain (Other API)",
   "Ask me every time":"Tanya saya setiap kali",
   "Ask for risky things":"Tanya untuk hal berisiko",
   "Read-only without asking":"Hanya-baca tanpa bertanya",
   "Synthetic voice 1 (female)":"Suara sintetik 1 (perempuan)",
   "Synthetic voice 2 (female)":"Suara sintetik 2 (perempuan)",
   "Synthetic voice 3 (female)":"Suara sintetik 3 (perempuan)",
   "Synthetic voice 4 (male)":"Suara sintetik 4 (laki-laki)",
   "Synthetic voice 5 (male)":"Suara sintetik 5 (laki-laki)",
   "Synthetic voice 6 (male)":"Suara sintetik 6 (laki-laki)"},
  /* Dynamic common messages / IDE shell / connected-
     demo status text, same one I18N owner. */
  msg:{thisComputer:"Komputer ini",recentProjects:"Proyek terakhir",projectCurrentShort:"(aktif)",projectLoading:"Memuat proyek…",settingsGroupBrain:"Asisten AI",settingsGroupSafety:"Persetujuan & keamanan",settingsGroupTools:"Alat & indra",settingsGroupDaemon:"Latar belakang",moreDetails:"Detail",advancedShort:"Lanjutan",moduleNoPanel:"Aplikasi ini tidak punya panel yang bisa ditampilkan di sini. Ia tetap jalan di belakang gerbang; aksi destruktif tetap bertanya dulu.",wizardLaterSummary:"Nanti saja ({count}): butuh kunci atau belum siap",wizardReadyHint:"Yang siap sekarang. Sisanya bisa nanti, dari Pengaturan.",activityLast:"Aktivitas terakhir",addShort:"Tambah",errKeyRemovedUnconfirmed:"Aplikasi tidak mengonfirmasi kunci terhapus",errTurnOffUnconfirmed:"Aplikasi tidak mengonfirmasi penonaktifan",errKeyStoredUnconfirmed:"Aplikasi tidak mengonfirmasi kunci tersimpan",errEnableUnconfirmed:"Server tidak mengonfirmasi pengaktifan",errSaveUnconfirmed:"Server tidak mengonfirmasi penyimpanan",errHealthNotOk:"Pemeriksaan kesehatan aplikasi lokal tidak ok",errMalformedSettings:"Respons pengaturan rusak; tidak ada yang diterapkan",errBadChoice:"Nilai pengaturan untuk {key} bukan pilihan valid; tidak ada yang diterapkan",errMissingSetting:"Respons pengaturan kehilangan {key}; tidak ada yang diterapkan",errMalformedConnector:"Respons konektor rusak; tidak ada yang diterapkan",errMalformedConsent:"Field consent konektor rusak; tidak ada yang diterapkan",errMissingConnector:"Respons konektor kehilangan {name}; tidak ada yang diterapkan",errMalformedChannel:"Respons kanal rusak; tidak ada yang diterapkan",errMalformedLive:"Keadaan live rusak; tidak ada yang diterapkan",errMalformedRole:"Keadaan peran rusak; tidak ada yang diterapkan",errMalformedBoard:"Papan tulis rusak; tidak ada yang diterapkan",errMalformedCard:"Kartu persetujuan rusak; tidak ada yang diterapkan",errMalformedEvents:"Aliran peristiwa rusak",errProjectsUnavailable:"Proyek tidak tersedia: {error}",localProbeChecking:"Memeriksa server model lokal...",localProbeModels:" Model terdaftar: {models}",localProbeConnectFirst:"Sambungkan ke aplikasi lokal dulu, lalu periksa lagi. ({error})",notBuiltYetSuffix:" (belum dibangun)",telegramIdPlaceholder:"123456789 (id obrolan numerikmu)",connectorEnabledToast:"{label} aktif di mesin ini",keySavedSuffix:"; kunci tersimpan di penyimpanan terkunci",scopesGrantedSuffix:". Izin diberikan (scope): {scopes}",liveHeldSuffix:". Belum ada penyedia live yang dipanggil; ini hanya mencatat izinmu di komputer ini (live ditahan).",frigateRunsSuffix:". Run agen Frigate sekarang menjalankan satu panggilan Savant berbatas per persetujuan dengan kuncimu.",
   savedMachine:"Tersimpan di mesin ini.",
   wizardOrganismOnState:"Pembantu latar MENYALA. MotherShip memeriksa perubahan lokal di antara prompt; matikan kapan saja di Pengaturan, Pembantu latar.",
   wizardOrganismOffState:"Pembantu latar MATI. Tidak ada pemeriksaan latar sampai kamu menyalakannya.",
   wizardOrganismPreviewState:"Pratinjau: pilihan ini belum tersimpan dan pembantu latar tetap MATI. Sambungkan aplikasi lokal untuk memilih dengan menetap.",
   chatSessionMeta:"{count} pesan · {when}",
   chatSessionActive:"Sesi aktif",
   chatSessionResumeAria:"Lanjutkan sesi obrolan: {title}",
   chatSessionDeleteAria:"Hapus sesi obrolan: {title}",
   chatSessionDeleteConfirm:"Hapus sesi obrolan tersimpan ini? " +
    "Tindakan ini tidak bisa dibatalkan.",
   chatSessionDeleted:"Sesi obrolan dihapus.",
   chatSessionDeleteFailed:"Sesi obrolan tidak terhapus: {error}",
   chatSessionsEmpty:"Belum ada sesi tersimpan. Kirim pesan dan " +
    "sesi tersimpan di sini.",
   chatSessionsPreview:"Sambungkan aplikasi lokal untuk menyimpan " +
    "dan melanjutkan sesi obrolan.",
   chatSessionsLoadFailed:"Sesi obrolan tidak tersedia: {error}",
   chatSessionCreateFailed:"Sesi obrolan baru tidak dibuat: {error}",
   chatSessionResumeFailed:"Sesi obrolan tidak dilanjutkan: {error}",
   chatSessionNotSaved:"Jawaban tampil tetapi tidak tersimpan ke " +
    "sesi: {error}",
   checkpointNoProject:"Tidak ada proyek terbuka. Tambah proyek " +
    "di pengalih proyek header untuk memakai checkpoint.",
   checkpointEmpty:"Belum ada checkpoint. Ambil cuplikan sebelum " +
    "perubahan besar, lalu putar balik ke sini bila perlu.",
   checkpointRestore:"Pulihkan",
   checkpointRestoreTip:"Minta kartu persetujuan untuk memutar " +
    "balik proyek ke checkpoint ini; tidak ada yang " +
    "diputar balik sampai kamu menyetujui kartu itu",
   checkpointPreview:"Pratinjau: sambungkan aplikasi lokal dan " +
    "buka proyek untuk memakai checkpoint; tidak ada yang " +
    "dicuplik atau diputar balik di sini.",
   checkpointSnapshotDone:"Checkpoint tersimpan: {label}",
   checkpointSnapshotFailed:"Cuplikan gagal: {error}",
   checkpointLoadFailed:"Garis waktu checkpoint tidak termuat: {error}",
   checkpointRestoreProposed:"Kartu persetujuan restore dibuat " +
    "di bawah; tidak ada yang diputar balik sampai kamu " +
    "menyetujuinya.",
   checkpointRestoreFailed:"Restore tidak diminta: {error}",
   checkpointConfirmText:"Rollback ke \"{label}\" menimpa perubahan sesudah checkpoint itu. Checkpoint pengaman diambil dulu, dan kartu persetujuan tetap wajib sebelum apa pun diputar balik.",
   notSaved:"Tidak tersimpan: {error}",
   stillSaving:"Masih menyimpan perubahan sebelumnya; yang ini tidak " +
    "diterapkan.",
   previewNotSaved:"Pratinjau: tidak tersimpan, pengaturan reset saat " +
    "muat ulang. Sambungkan aplikasi lokal agar menetap.",
   safetyGateSaved:"Gerbang keamanan tersimpan: run langsung bawaan " +
    "diblokir, bukan diam-diam mengirim workspace ke " +
    "Savant; kode tidak tinggal di mesin ini; --live " +
    "menimpa.",
   notConnectedYet:"Belum tersambung. Jalankan MotherShip dari " +
    "shortcut-nya, atau pakai fallback token manual di " +
    "Pengaturan.",
   connectedToast:"Tersambung. Fitur eksperimental mulai MATI.",
   updateAvailableTip:"Pembaruan tersedia: v{version}",
   updateDetail:"v{current} ke v{latest}. Buka rilis untuk mengunduh; tidak ada yang terpasang otomatis.",
   updateUpToDate:"Sudah versi terbaru (v{version}).",
   updateCheckFailed:"Tidak bisa memeriksa pembaruan sekarang.",
   localProbeTitle:"Periksa model lokal",
   localProbeHint:"Menanyakan daftar model ke server lokal di mesin ini (loopback saja). Butuh opt-in di atas menyala; saat mati, tidak ada yang dihubungi.",
   projectFolderMissing:" (folder hilang)",
   projectActiveName:"Proyek aktif: {name}",
   projectActiveNone:"Proyek aktif: tidak ada",
   projectSwitchTipName:"Ganti proyek: berkas, editor, terminal, dan kartu persetujuan mengikuti {name} ({path})",
   projectAddTipEmpty:"Tambah folder proyek untuk membuka berkas, editor, dan terminal",
   projectError:"Proyek: {error}",
   projectSwitched:"Proyek: {name}. Berkas, editor, dan terminal sekarang mengikutinya.",
   projectSwitchFailed:"Ganti proyek gagal: {error}",
   projectDirtyConfirm:"Ada perubahan belum tersimpan di proyek ini. Buffer disimpan untuk proyek ini. Tetap ganti proyek?",
   projectBufferRestore:"Ada buffer belum tersimpan dari kunjungan terakhir ke proyek ini. Pulihkan?",
   projectTabsLabel:"Proyek",
   projectTabClose:"Hapus {name} dari pengalih",
   projectTabDirty:"{name}, ada perubahan belum tersimpan",
   projectAdded:"Proyek ditambah. Ganti ke proyek itu di pengalih proyek header kapan pun; proyek aktif diingat lintas mulai ulang.",
   projectAddFailed:"Tambah proyek gagal: {error}",
   projectRemoved:"Proyek dihapus dari pengalih; berkas di disk tidak disentuh.",
   projectRemoveFailed:"Hapus gagal: {error}",
   projectRemoveConfirm:"Hapus proyek \"{name}\" dari pengalih? Berkas di disk tetap tidak disentuh.",
   connectFailed:"Sambungan gagal: {error}",
   connectCodeRefused:"Kode sambungan ditolak: {error}",
   notChanged:"Tidak berubah: {error}",
   keyNotRemoved:"Kunci tidak terhapus: {error}",
   extraKeySaved:"Tersimpan di penyimpanan terkunci (vault); tidak pernah ditampilkan.",
   extraKeyRemoved:"Dihapus dari penyimpanan terkunci.",
   channelEnabled:"{name} dinyalakan. Kanal hanya aktif dengan rahasia tersimpan (vault atau environment) dan daftar izin tidak kosong; cek status di kartu.",
   channelDisabled:"{name} dimatikan. Kanal berhenti menerima dan membalas; tidak ada yang tersambung.",
   previewChannel:"Pratinjau: {name} tidak {state}. Tidak ada yang " +
    "berubah di luar halaman ini.",
   connectedWord:"tersambung",
   disconnectedWord:"terputus",
   keyRemoved:"Kunci {label} dihapus dari penyimpanan kunci terkunci " +
    "(vault).",
   connectorOff:"{label} dimatikan di mesin ini. Kunci tersimpan apa " +
    "pun tetap di penyimpanan terkunci sampai kamu " +
    "menghapusnya.",
   pasteKeyFirst:"Tempel kunci dulu. Enable menyimpannya terkunci di " +
    "komputer ini (vault terenkripsi) dan tidak pernah " +
    "menampilkannya.",
   previewPasteKey:"Pratinjau: tempel kunci dulu, Enable tidak melakukan " +
    "apa pun tanpanya, dan tidak ada kunci disimpan di " +
    "pratinjau ini.",
   previewNothingEnabled:"Pratinjau: tidak ada yang diaktifkan dan tidak ada " +
    "kunci disimpan. Kolom kunci dibersihkan.",
   previewTurnedOff:"Pratinjau: dimatikan hanya di halaman ini. Tidak ada " +
    "kunci dihapus dari vault mana pun.",
   cardNotResolved:"Kartu tidak terselesaikan: {error}",
   cardNotCreated:"Kartu tidak dibuat: {error}",
   fillApprovalFirst:"Isi tindakan, detail, dan cakupan dulu, kartu " +
    "menunjukkan persis yang akan disetujui.",
   approvalCardCreated:"Kartu persetujuan dibuat di mesin ini: {action} " +
    "(cakupan {scope}). Ia bekerja sekali.",
   sampleCardCreated:"Kartu simulasi contoh dibuat lokal. Sambungkan " +
    "aplikasi lokal untuk kartu sekali pakai asli.",
   rulesRefreshed:"Aturan dimuat ulang.",
   rulesNotLoaded:"Aturan tidak termuat: {error}",
   historyRefreshed:"Riwayat dimuat ulang.",
   historyNotLoaded:"Riwayat tidak termuat: {error}",
   previewLoadRules:"Pratinjau: sambungkan aplikasi lokal untuk memuat " +
    "aturan selalu-izinkan.",
   previewLoadHistory:"Pratinjau: sambungkan aplikasi lokal untuk memuat " +
    "riwayat persetujuan.",
   noAlwaysAllow:"Tidak ada aturan selalu-izinkan. Setiap kartu " +
    "persetujuan bertanya padamu, setiap kali.",
   noApprovalCards:"Belum ada kartu persetujuan. Tindakan berisiko akan " +
    "bertanya di sini dulu.",
   ruleRevoked:"Aturan selalu-izinkan dicabut. Tindakan itu bertanya " +
    "lagi.",
   ruleNotRevoked:"Aturan tidak tercabut: {error}",
   notReconciled:"Tidak terekonsiliasi: {error}",
   personaPreview:"Pratinjau: buka MotherShip di komputer ini untuk " +
    "menyimpan persona.",
   personaFillFirst:"Isi setidaknya satu kolom persona dulu.",
   personaSaved:"Persona tersimpan.",
   personaSavedState:"Persona tersimpan di mesin ini; obrolan memakainya di " +
    "pesan berikutnya.",
   personaNotSaved:"Persona tidak tersimpan: {error}",
   personaLoaded:"Persona dimuat dari mesin ini. Simpan menulisnya " +
    "kembali; obrolan memakainya di pesan berikutnya.",
   personaStateInitial:"Buka MotherShip di komputer ini untuk memuat dan " +
    "menyimpan persona ini di sini.",
   memoryPreview:"Pratinjau: buka MotherShip di komputer ini untuk " +
    "menyimpan memori.",
   memorySaved:"Memori tersimpan untuk diingat.",
   memorySavedHint:"Memori tersimpan ({id}), {count} tersimpan. Persona:",
   discussPreview:"Pratinjau: sambungkan aplikasi lokal untuk diskusi " +
    "asli; tidak ada yang dijalankan.",
   discussFailed:"Diskusi gagal: {error}",
   fleetPreview:"Pratinjau: sambungkan aplikasi lokal untuk memakai " +
    "armada; tidak ada yang berjalan.",
   fleetRefused:"Armada menolak: {error}",
   fleetTypeFirst:"Ketik tugasnya di prompt armada dulu.",
   fleetLabelPreview:"Nol Wingman secara bawaan. Buat jalur tetap hanya " +
    "bila kamu ingin tim; Drone adalah tugas sekali jalan. " +
    "Jalur menjalankan satu giliran laporan terbatas " +
    "dengan kunci kapten atau pin BYOK, menyerahkan hasil " +
    "ke sini, dan tidak bisa menyetujui tindakan " +
    "berisikonya sendiri atau mengubah berkas/menjalankan " +
    "shell. Sambungkan aplikasi lokal untuk memakai " +
    "armada.",
   attachMax:"Lampiran ditolak: maks 5 berkas per pesan.",
   surfacesRefreshed:"Permukaan dimuat ulang.",
   surfacesNotLoaded:"Permukaan tidak termuat: {error}",
   previewLoadSurfaces:"Pratinjau: sambungkan aplikasi lokal untuk memuat " +
    "permukaan asli.",
   previewSaveSurface:"Pratinjau: sambungkan aplikasi lokal; tidak ada yang " +
    "tersimpan.",
   tickFailed:"Tick gagal: {error}",
   computerKillOn:"Kill switch kendali komputer aktif; kartu menunggu dibakar.",
   computerKillOff:"Kill switch kendali komputer diaktifkan lagi.",
   computerKillFailed:"Kill switch gagal: {error}",
   previewTick:"Pratinjau: sambungkan aplikasi lokal untuk men-tick " +
    "daemon.",
   editorUnsaved:"perubahan contoh belum tersimpan",
   editorNoChanges:"Tidak ada perubahan untuk diusulkan.",
   editorDiffPreview:"Pratinjau: diff lokal ditampilkan di atas. Tidak ada " +
    "yang ditulis, disimpan, atau dikirim untuk " +
    "persetujuan.",
   artifactsBadgePreview:"Pratinjau",
   artifactsBadgeReal:"Registry asli",
   artifactsHintPreview:"Artefak contoh sampai tersambung. Tersambung: " +
    "registry pin-hash asli di mesin ini, terverifikasi " +
    "byte demi byte.",
   artifactsHintReal:"Ter-pin hash di mesin ini; terverifikasi berarti " +
    "berkasnya masih cocok dengan pin-nya.",
   mcpModePreview:"Pratinjau",
   connectedThisMachine:"Tersambung · mesin ini",
   egressPreviewStatus:"Pratinjau: buka MotherShip di komputer ini untuk " +
    "melihat aturan situs ini (aturan egress). Tidak ada " +
    "yang didaftar atau disimpan di sini.",
   egressNoDecisionsPreview:"Tidak ada keputusan untuk ditampilkan di pratinjau.",
   voiceOff:"Mati",
   voiceListening:"Mendengarkan",
   voiceSpeaking:"Bicara",
   voiceThinking:"Berpikir",
   voiceStateAria:"Keadaan suara: {state}",
   decisionExpired:"Kedaluwarsa",
   decisionExpiredAria:"Kartu contoh ini sudah kedaluwarsa",
   decisionExpiresIn:"Kedaluwarsa dalam {time}",
   decisionExpiresAria:"Kartu contoh ini kedaluwarsa dalam {minutes} menit " +
    "{seconds} detik",
   decisionApprovedPreview:"Pratinjau: disetujui sekali hanya di halaman ini. " +
    "Tidak ada yang terkirim.",
   decisionDeniedPreview:"Pratinjau: ditolak. Tidak ada yang terkirim.",
   decisionExpiredPreview:"Pratinjau: kartu contoh ini kedaluwarsa. Tidak ada " +
    "yang terkirim.",
   reviewNotLoaded:"Tinjauan tidak termuat: {error}",
   notConnectedPlain:"Tidak tersambung.",
   notConnectedError:"Tidak tersambung: {error}",
   notConnectedPreviewError:"Tidak tersambung, mode pratinjau. {error}",
   tokenStaleState:"Tidak tersambung: server lokal restart dan token tab " +
    "ini basi. Jalankan ulang MotherShip dari shortcut-nya " +
    "untuk menyambung lagi.",
   tokenStaleToast:"Token lokal basi setelah server restart; jalankan " +
    "ulang MotherShip untuk menyambung lagi.",
   reconnectingState:"Menyambung lagi dengan token lokal tersimpan tab ini…",
   reconnectingBadge:"Menyambung lagi ke MotherShip lokal dengan token " +
    "tersimpan tab ini…",
   livePollingStopped:"Pemeriksaan langsung berhenti: token lokal ditolak " +
    "(401). Sambungkan lagi di Pengaturan.",
   livePollingInterrupted:"Pemeriksaan langsung terganggu ({error}); mencoba " +
    "lagi dalam {seconds} detik. Keadaan terakhir yang " +
    "diketahui tetap di layar, itu tidak langsung saat " +
    "ini.",
   liveStateFailed:"Tersambung untuk pengaturan, tetapi keadaan langsung " +
    "gagal: {error}",
   runStateConnected:"Run: {status}. {detail} Status peran hanya berubah " +
    "dari peristiwa server asli di bawah.",
   wizardConnectedState:"Tersambung, pengaturan, persetujuan, keadaan " +
    "langsung, dan kartu persetujuan asli di mesin ini " +
    "(terbukti loopback; live ditahan).",
   wizardCheckToken:"Tidak tersambung, mode pratinjau. Periksa token dan " +
    "coba lagi.",
   approvalCardOutcome:"Kartu persetujuan {status}{scope}. Hasil: {outcome}{tail}",
   scopeRemembered:" dan diingat",
   scopeOnce:" sekali",
   sampleCardOnce:"Simulasi contoh: kartu {status} sekali di halaman ini saja. Tidak ada yang dikirim atau dieksekusi.",
   attachNotText:"Lampiran ditolak: {name} bukan berkas teks. Lampiran PDF/gambar belum terhubung.",
   attachEmpty:"Lampiran ditolak: {name} kosong atau tidak terbaca sebagai teks.",
   attachTooLong:"Lampiran ditolak: {name} berisi {count} karakter, melewati batas 16000 karakter per berkas.",
   attachTotalTooLong:"Lampiran ditolak: total lampiran akan menjadi {count} karakter, melewati batas 32000 karakter.",
   reconciledAs:"Hasil yang tidak pasti direkonsiliasi sebagai {value}.",
   cardNotResolved:"Kartu tidak terselesaikan: {error}",
   memoryNotExplained:"Memori tidak dijelaskan: {error}",
   planCommentsSaved:"Komentar rencana tersimpan (rencana v{version}); kartu masih menunggu keputusanmu.",
   planCommentsNotSaved:"Komentar rencana tidak tersimpan: {error}",
   approvalCardOnce:"Kartu persetujuan {status} sekali. Hasil: {outcome}{tail}",
   pageContextReady:"Konteks halaman ada di kotak tulis. Tinjau dulu, lalu Kirim; belum ada yang terkirim.",
   mcpTestFailed:"Tes alat tambahan gagal (MCP): {status}. Tidak ada alat yang dipanggil.",
   mcpTestOk:"Tes alat tambahan ok (MCP){listed}. Tinjau, lalu aktifkan. Tidak ada alat yang dipanggil.",
   mcpToolsListed:": {count} alat terdaftar",
   mcpActionFailed:"Alat tambahan {action} gagal (MCP): {error}",
   toolPermissionUpdated:"Izin alat diperbarui untuk {tool} (scope).",
   toolPermissionNotChanged:"Izin alat tidak diubah (scope): {error}",
   mcpAddedOff:"Alat tambahanmu ditambahkan dan mulai dalam keadaan mati (server MCP kustom, lahir nonaktif). Tes untuk melihat kemampuannya, tinjau, lalu aktifkan; tidak ada yang dipanggil.",
   mcpNotAdded:"Alat tambahan tidak ditambahkan (server MCP): {error}",
   mcpListRefreshed:"Daftar alat tambahan disegarkan (server MCP).",
   egressRuleRemoved:"Aturan situs web dihapus (aturan egress).",
   egressRuleNotRemoved:"Aturan situs web tidak dihapus (aturan egress): {error}",
   egressRuleAdded:"Aturan situs web ditambahkan (aturan egress).",
   egressRuleNotAdded:"Aturan situs web tidak ditambahkan (aturan egress): {error}",
   egressDefaultSet:"Bawaan egress diatur ke {value}.",
   egressDefaultNotChanged:"Bawaan egress tidak diubah: {error}",
   egressModeNotChanged:"Pemeriksaan permintaan halaman tidak diubah (mode egress halaman): {error}",
   egressListRefreshed:"Aturan situs web disegarkan (kebijakan egress).",
   browserDrawerFirst:"Jalankan browser di laci dulu; tidak ada yang berjalan.",
   skillHeldApproval:"Skill ditahan untuk persetujuan. Setujui kartu di Bukti, lalu lanjutkan dari sini.",
   skillRunStatus:"Run skill {status}.",
   skillRunFailed:"Run skill gagal: {error}",
   skillActionFailed:"Skill {action} gagal: {error}",
   stepsJsonList:"Langkah harus berupa daftar JSON: {error}",
   stepsNonEmpty:"Langkah harus berupa daftar JSON yang tidak kosong.",
   routineAddedOff:"Rutinitas browser ditambahkan, mulai dalam keadaan mati (lahir nonaktif). Tinjau apa yang boleh dipakainya (scope) dan sidik jarinya (hash), lalu aktifkan.",
   routineNotAdded:"Rutinitas browser tidak ditambahkan (skill browser): {error}",
   routineListRefreshed:"Daftar rutinitas browser disegarkan (skill browser).",
   voiceExperimentalOff:"Kontrol suara bersifat eksperimental dan MATI (bawaan). Baca peringatannya dan nyalakan sakelar ini, lalu ketuk mic lagi; tidak ada yang direkam.",
   micOpening:"Membuka mikrofon… izinkan akses bila browser bertanya; tidak ada yang direkam sampai terbuka.",
   voiceInputFailed:"Masukan suara gagal: {error}. Tidak ada yang terkirim.",
   transcribingLocal:"Mentranskrip lokal (tanpa kunci)…",
   noSpeechGated:"Tidak ada suara terdengar (keheningan disaring lokal); draf tidak berubah, tidak ada yang terkirim.",
   heardLocal:"Terdengar lokal dalam {seconds} dtk ({provider}): {text}{tail}",
   heardCommandLike:" (mirip perintah: tinjau hati-hati; tidak ada yang berjalan tanpa konfirmasimu)",
   heardReviewSend:" (tinjau, lalu Kirim)",
   localTranscriptionFailed:"Transkripsi lokal gagal: {error}. Tidak ada yang terkirim.",
   noSpeech15s:"Tidak ada suara terdengar dalam 15 dtk (VAD lokal); mikrofon dilepas, tidak ada yang terkirim.",
   voiceOffDiscarded:"Suara mati; rekaman dibuang, tidak ada yang terkirim.",
   recordingTooShort:"Rekaman terlalu pendek; tidak ada yang terkirim.",
   recordingVad:"Merekam untuk transkripsi lokal tanpa kunci; jeda untuk selesai (VAD lokal) atau ketuk mic untuk berhenti. Audio tetap di mesin ini. Mic: {mic}.",
   voiceOffMachine:"Kontrol suara MATI di mesin ini; tidak ada yang direkam. Nyalakan sakelar suara eksperimental di Pengaturan dulu.",
   recordingFailed:"Rekaman gagal; mikrofon dilepas. Tidak ada yang terkirim.",
   voiceTurnedOff:"Suara dimatikan; rekaman dibuang, tidak ada yang ditranskrip atau terkirim.",
   recordingTapStop:"Merekam untuk transkripsi lokal tanpa kunci; ketuk mic lagi untuk berhenti. Audio tetap di mesin ini. Mic: {mic}.",
   micDenied:"Izin mikrofon ditolak; tidak ada yang direkam. Izinkan mikrofon di pengaturan browser situs ini, lalu ketuk mic lagi.",
   micNotFound:"Mikrofon tidak ditemukan; tidak ada yang direkam. Colokkan atau aktifkan mikrofon, lalu ketuk mic lagi.",
   micUnavailableFallback:"Mikrofon tidak tersedia ({error}); mencoba cadangan suara browser.",
   noSttProvider:"Tidak ada penyedia transkripsi lokal dan browser ini tidak menawarkan SpeechRecognition; masukan suara nonaktif di sini.{tail}",
   installVoicePack:" Pasang paket suara lokal: {command}",
   seeVoiceStatus:" Lihat status suara di Pengaturan.",
   heardBrowserFallback:"Terdengar lewat cadangan suara browser: {text} (tinjau, lalu Kirim; tidak ada yang terkirim otomatis)",
   listeningBrowserFallback:"Mendengarkan lewat cadangan suara browser; audio mungkin terkirim ke vendor browser.",
   voiceCouldNotStart:"Masukan suara tidak bisa dimulai: {error}. Tidak ada yang terkirim.",
   discussWaiting:"Diskusi memakan waktu lama; masih menunggu permintaan yang sama...",
   choiceRefused:"Pilihan ditolak: {error}",
   tickDone:"Tick selesai: {signals} sinyal tujuan, {deltas} delta.",
   bargeInStopped:"Barge-in: balasan berhenti{tail}, mendengarkan.",
   bargeInTail:" setelah sekitar {heard} dari {total} karakter",
   speakingProvider:"Berbicara dengan {provider} (tanpa kunci, per potongan; ketuk mic untuk menyela).",
   speakingBrowser:"Berbicara dengan cadangan speechSynthesis browser (suara browser/OS tanpa kunci).",
   browserError:"Browser: {error}",
   approvalFailed:"Persetujuan gagal: {error}",
   rejectedNothing:"Ditolak; tidak ada yang dinavigasi, diklik, atau diketik.",
   takeOverFirst:"Ambil alih dulu: agen sedang mengemudi.",
   connectFirstBrowser:"Sambungkan dulu: jalankan MotherShip dari pintasannya, lalu buka laci Browser dan aktifkan kontrol.",
   browserControlEnabled:"Kontrol browser aktif (eksperimental). Tombol mulai browser terbuka; tindakan eksternal tetap meminta persetujuan.",
   previewBrowserNotEnabled:"Pratinjau: kontrol browser tidak diaktifkan. Sambungkan aplikasi lokal dulu.",
   startingChromium:"Memulai Chromium lokal (CDP loopback)…",
   typeAddressFirst:"Ketik alamat dulu.",
   typeSelectorFirst:"Ketik selektor atau teks yang terlihat.",
   typeTextFirst:"Ketik teks dulu.",
   typeSomethingFirst:"Ketik sesuatu dulu, atau pakai tombol Enter.",
   previewArtifactNotOpen:"Pratinjau: {name} tidak terbuka di sini; tidak ada yang dimuat.",
   rollupLast:"aktivitas terakhir {when}",
   rollupCost:"biaya ${amount} · {reported} dari {seen} dilaporkan",
   rollupCostNone:"biaya: tidak dilaporkan",
   rollupSpan:"waktu span {seconds} dtk · {reported} dari {seen} dilaporkan",
   rollupSpanNone:"waktu span: tidak dilaporkan",
   relJustNow:"baru saja",
   relSecondsAgo:"{count} dtk lalu",
   relMinutesAgo:"{count} mnt lalu",
   roleSample:"contoh",
   roleNoActivity:"belum ada aktivitas terekam",
   roleEvents:"{count} peristiwa terekam · terakhir {when}",
   roleLastActivity:"Aktivitas terekam terakhir: {summary}",
   roleSampleData:"Data contoh, sambungkan untuk aktivitas peran asli.",
   evidenceSource:"{evidence}\n, sumber: {source}{tail}",
   evidenceLiveTail:" (terbukti loopback; live ditahan)",
   evidenceSampleTail:" (contoh, bukan live)",
   unknownSource:"tidak diketahui",
   proactiveStatusLive:"Daemon {running}, pengaturan {enabled}, tick {ticks}, sinyal terakhir {signals}{lastTick}. {label}{error}",
   daemonRunning:"berjalan",
   daemonNotRunning:"tidak berjalan",
   settingOn:"nyala",
   settingOff:"mati",
   proactiveLastTick:", tick terakhir {time}",
   lastErrorTail:" Kesalahan terakhir: {error}",
   feedPromptLive:"Prompt: {prompt} · topik {topics}",
   feedPromptNone:"Prompt umpan belum diatur.",
   feedStatusLive:"{prompt} Edisi jatuh tempo: {due} ({reason}). Unit butuh kutipan verbatim; tidak ada yang dikarang.",
   yesWord:"ya",
   noWord:"tidak",
   noneWord:"tidak ada",
   scopesOffered:"Yang boleh dilakukan: {scopes}",
   grantedScopes:"Izin yang kamu berikan (scope terberi): {scopes}",
   notGrantedScopes:"Tidak diberikan: {scopes}",
   grantedUnknown:"Izin yang kamu berikan: aplikasi tidak melaporkannya (tidak ada field payload server); periksa daftar pengaturan di mesin ini",
   grantedNoneOff:"Izin yang kamu berikan: tidak ada (tidak dinyalakan)",
   grantedNonePreview:"Izin yang kamu berikan: tidak ada (pratinjau, tidak ada yang dinyalakan)",
   providerHosts:"Situs web yang akan dihubunginya (host penyedia): {hosts}",
   hostsNoneLocal:"tidak ada (tetap di komputer ini saja)",
   howToSetUp:"Cara menyiapkan: {setup}",
   folderNoneYet:"Folder: belum ada folder dipilih; mengaktifkan hanya mencatat izinmu (consent), dan tidak ada folder yang dipilih, dibaca, atau ditulis.",
   alsoAllowScope:"Izinkan juga \"{scope}\" (izin ekstra, mati secara bawaan; Aktifkan saja hanya mengizinkan membaca)",
   channelEnabledPage:"Aktif di halaman ini; sambungkan aplikasi lokal untuk status kanal asli.",
   channelOffStatus:"MATI (mulai nonaktif): aktifkan, tambahkan dirimu ke allowlist, dan simpan rahasia kanal dulu.",
   enabledBadge:"aktif",
   offBadge:"mati",
   pollingBadge:"polling",
   channelTextOnly:"Balasan teks saja; tindakan berisiko tetap butuh kartu persetujuan di aplikasi ini.",
   webhookReadyBadge:"webhook siap",
   disableChannelAria:"Nonaktifkan kanal {name}",
   enableChannelAria:"Aktifkan kanal {name}",
   disableChannelTip:"Nonaktifkan kanal {name}",
   enableChannelTip:"Aktifkan {name} (allowlist + rahasia tetap wajib)",
   extraKeySaved:"(tersimpan di penyimpanan terkunci)",
   extraKeyNotSaved:"(belum tersimpan)",
   extraKeyReplacePlaceholder:"Tempel untuk menggantinya",
   extraKeyPastePlaceholder:"Tempel; disimpan terkunci (vault terenkripsi)",
   extraKeySaveWord:"Simpan {label}",
   extraKeySaveAria:"Simpan {label} di penyimpanan terkunci",
   extraKeyRemoveWord:"Hapus",
   extraKeyRemoveAria:"Hapus {label} dari penyimpanan terkunci",
   extraKeyLabel_slack_signing_secret:"Rahasia penanda tangan Slack",
   extraKeyLabel_whatsapp_app_secret:"Rahasia aplikasi WhatsApp",
   extraKeyLabel_whatsapp_verify_token:"Token verifikasi WhatsApp (kamu yang mengarangnya)",
   previewExtraKeysNote:" Field rahasia ekstranya ({fields}) juga muncul di sana; tidak ada yang diminta atau disimpan dalam pratinjau.",
   slackIdPlaceholder:"U0123ABC456 (id pengguna Slackmu)",
   whatsappNumberPlaceholder:"+6281234567890 (nomormu)",
   whatsappPhoneIdPlaceholder:"123456789012345 (dari aplikasi Meta)",
   disableWord:"Nonaktifkan",
   enableWord:"Aktifkan",
   seamWiring:"Belum tersambung: ini slot placeholder kosong (seam), jadi tidak ada yang bisa dinyalakan di sini dan tidak ada kunci yang diminta atau disimpan.",
   consentWiring:"Menyalakannya mencatat izinmu (consent) di komputer ini.",
   notConnectedYetBadge:"belum tersambung",
   customBadge:"kustom",
   needsRetestBadge:"perlu tes ulang",
   keySavedBadge:"kunci tersimpan di penyimpanan terkunci",
   noKeyBadge:"tidak ada kunci",
   seamNoEnable:"Belum tersedia: tidak ada penyedia tersambung, jadi tidak ada tombol Aktifkan dan tidak ada kunci untuk ditempel.",
   keyReplacePlaceholder:"Kunci sudah tersimpan, tempel untuk menggantinya",
   keyPastePlaceholder:"Tempel kunci API; disimpan terkunci (vault terenkripsi)",
   apiKeyAria:"Kunci API {label}",
   customActivateNote:"Konektor kustom hanya aktif lewat tes karantina library-API + persetujuanmu (tanpa builder CLI); tidak ada aktivasi sekali ketuk di sini.",
   turnOffWord:"Matikan",
   turnOffAria:"Matikan {label}",
   enableAria:"Aktifkan {label}",
   removeKey:"Hapus kunci",
   previewPlaceholderNote:"Pratinjau: tidak ada yang dinyalakan atau disimpan, dan tidak ada kunci yang diminta selama ini hanya placeholder.",
   previewOnBadge:"pratinjau nyala",
   previewConsentNote:"Pratinjau: tidak ada yang dinyalakan atau disimpan. Buka MotherShip di komputer ini ({command}) untuk menyimpan kunci di penyimpanan terkunci (vault) dan mencatat izinmu (consent).",
   keyPastePreviewPlaceholder:"Tempel kunci API (pratinjau: tidak disimpan)",
   turnOffPreview:"Matikan (pratinjau)",
   enablePreview:"Aktifkan (pratinjau)",
   customConnectorHelp:"Konektor kustom dari payload server mesin ini (scope teruji karantina; cabut di sini, aktifkan lewat CLI).",
   rolePlannerDesc:"Memecah tujuan jadi langkah",
   roleReviewerDesc:"Memeriksa setiap klaim terhadap bukti",
   roleCriticDesc:"Membantah dari sisi lain",
   roleExecutorDesc:"Menerapkan diff yang disetujui saja",
   wizardGrantedPreview:"Pratinjau: scope terberi, tidak ada. Tidak ada yang diaktifkan, disimpan, atau diberikan dalam mode pratinjau.",
   notReportedPayload:"tidak dilaporkan payload server",
   enabledWord:"Aktif",
   offWord:"Mati",
   grantedRow:"Kamu izinkan: {granted} · Situs web: {hosts}",
   hostsNoneLocalOnly:"tidak ada (lokal saja)",
   grantedBadge:"terberi",
   notGrantedBadge:"tidak terberi",
   noConnectorsReported:"Tidak ada konektor yang dilaporkan server.",
   seeProof:"Lihat bukti",
   blackboardEmpty:"Belum ada entri papan tulis. Aktifkan konektor atau simpan pengaturan dan entri muncul di sini dengan bukti verbatimnya.",
   recordedAction:"Tindakan terekam",
   evKind:"jenis: {kind}",
   evAttribution:"atribusi: {role}",
   evSeq:"seq #{seq}",
   evTool:"alat: {name}",
   evScope:" · scope {scope}",
   evCost:"biaya: ${amount}",
   evSpan:"waktu span: {seconds} dtk",
   evProof:"bukti: {key} (Lihat bukti)",
   eventsEmpty:"Belum ada peristiwa server. Simpan pengaturan, aktifkan konektor, atau minta kartu persetujuan dan peristiwa aslinya muncul di sini berurutan.",
   recordedAttribution:" · atribusi terekam",
   gapLabel:"jeda {gap}",
   gapAria:"{seconds} dtk setelah peristiwa sebelumnya (jeda, bukan waktu kerja)",
   gapTip:"jeda {seconds} dtk, bukan waktu kerja",
   activeJustRecorded:"aktif, baru terekam",
   newRecordedEvents:"{count} peristiwa terekam baru",
   diffSummary:"Diff: {kind} +{additions} -{deletions} baris{unchanged}{truncated}{bom}",
   newFile:"berkas baru",
   existingFile:"berkas yang ada",
   diffUnchanged:" (tidak berubah)",
   diffTruncated:", diff dipotong untuk tampilan",
   diffBom:", berkas yang ada punya BOM yang tidak dimiliki usulan",
   noLineChanges:"(tidak ada perubahan baris)",
   mcpCallSummary:"Alat MCP {tool} di {server} (risiko {risk}), argumen sha256 {args}..., deskriptor sha256 {desc}...",
   proofSummary:"Panggilan persis {hash} · hasil {outcome}{proof}{ledger}{error}",
   proofRequirements:" · Bukti {done}/{total} syarat terbukti",
   proofLedger:" · ledger {count} entri · kepala {head}",
   pendingWord:"menunggu",
   singleUseBadge:"sekali pakai",
   sampleSimulationBadge:"simulasi contoh",
   detailLabel2:"Detail: {detail}",
   scopeBadge:"scope: {scope}",
   statusLabel:"Status: {status}",
   expiresIn:"kedaluwarsa dalam {time}",
   frozenPlan:"Rencana beku v{version} · hash {hash}{annotations}",
   planAnnotations:" · anotasi {hash}",
   commentPlanLine:"Komentar baris rencana {line}",
   commentThisLine:"Komentari baris ini",
   savePlanComments:"Simpan komentar rencana",
   savePlanCommentsTip:"Simpan komentar rencana per baris (kartu tetap menunggu)",
   approveOnce:"Setujui sekali",
   alwaysAllow:"Selalu izinkan",
   rejectWord:"Tolak",
   cardsOnceExpire:" (kartu bekerja sekali dan kedaluwarsa)",
   sampleEffect:"Simulasi contoh: menyetujui tidak mencatat apa pun di luar halaman ini; tidak ada tindakan live di sini.",
   simRunning:"Simulasi lokal berjalan (contoh saja, bukan run asli, tanpa server atau model).",
   simulatingSample:"mensimulasi (contoh)",
   laneHybrid:"Ngobrol + bangun",
   lanePlan:"Rencana saja",
   laneBuild:"Bangun (tanya dulu)",
   laneDiscuss:"Ngobrol saja",
   composerModeHybrid:"Ngobrol + bangun (tanya dulu)",
   composerModePlan:"Rencana saja",
   composerModeBuild:"Bangun (tanya dulu)",
   composerModeDiscuss:"Ngobrol saja",
   composerEffortDefault:"Berpikir biasa",
   composerEffortLow:"Jawaban cepat",
   composerEffortHigh:"Berpikir dalam",
   composerEffortMax:"Berpikir paling dalam",
   checkpointEmptyAction:"Ambil cuplikan pertama",
   checkpointNoProjectAction:"Tambah proyek",
   attachmentBadge:"{name} ({count} karakter)",
   removeAttachmentAria:"Hapus {name}",
   removeAttachmentTip:"Hapus lampiran",
   removeWord:"Hapus",
   attachmentsReady:"{count} lampiran teks siap; dikirim sebagai data berpagar bersama pesan berikutnya.",
   previewReply:"Dicatat. Sambungkan aplikasi lokal untuk mengobrol sungguhan.",
   previewReplyProof:"Balasan pratinjau, lokal saja, tidak ada yang terkirim.",
   ruleRow:"aturan {id}{expiry}",
   ruleExpires:" · kedaluwarsa {when}",
   ruleNoExpiry:" · tanpa kedaluwarsa",
   revokeWord:"Cabut",
   historyCard:"{detail} · kartu {id} · {when}",
   outcomeUncertain:"Hasil tidak pasti: kartu ini sudah terpakai dan tidak bisa diputar ulang. Rekonsiliasi dengan bukti apa yang benar-benar terjadi.",
   reconcileSucceeded:"Rekonsiliasi: berhasil",
   reconcileFailed:"Rekonsiliasi: gagal",
   evidencePrompt:"Bukti apa yang benar-benar terjadi (wajib):",
   copiedWord:"Tersalin",
   copyFailed:"Salin gagal",
   fileProposalLabel:"Usulan berkas: {path} (belum tersimpan)",
   copyWord:"Salin",
   copyProposalTip:"Salin isi berkas usulan",
   copyCodeTip:"Salin kode",
   approvalCardTitle:"Kartu persetujuan",
   chatCardStatus:"Kartu persetujuan {id} · {status} · sekali pakai{project}",
   chatCardProject:" · proyek {name}",
   approveBrowserAction:"Setujui tindakan browser",
   approveOnceWrite:"Setujui sekali dan tulis",
   approveOnceRun:"Setujui sekali dan jalankan",
   browserRan:"Tindakan browser berjalan: {name}{url}{title}. Minta di obrolan untuk melanjutkan dari sini.",
   browserRanUrl:" di {url}",
   approvedOutcome:"Disetujui, hasil {outcome}: {error}",
   seeProofShort:"lihat Bukti",
   stillHeldApproval:"Masih ditahan untuk persetujuan; tidak ada yang berjalan.",
   approvedBrowserFailed:"Disetujui, tetapi tindakan browser gagal: {error}",
   writtenProof:"Tertulis: {path} ({size} byte, sha256 {hash}...) · tercatat di Bukti",
   notWritten:"Tidak tertulis: {error}",
   cardNothingWritten:"Kartu persetujuan {status}; tidak ada yang tertulis",
   diffSummaryChat:"Diff: {kind} +{additions} -{deletions} baris{unchanged}{truncated}{bom}",
   diffTruncatedChat:" (diff dipotong untuk tampilan; persetujuan tetap menulis persis isi usulan)",
   diffBomChat:" (berkas yang ada punya BOM yang tidak dimiliki usulan)",
   writeFileTitle:"Tulis berkas {path}",
   proposedPath:"jalur usulan",
   noCardCreated:"Kartu persetujuan tidak bisa dibuat.",
   nothingWrittenTail:" Tidak ada yang tertulis.",
   unavailableWord:"Tidak tersedia",
   noCardUnavailable:"Tidak ada kartu persetujuan · tindakan tidak tersedia · tidak ada yang tertulis",
   thoughtsLabel:"Pikiran",
   thinkingEllipsis:"Berpikir…",
   copyWholeAnswer:"Salin seluruh jawaban",
   thoughtFor:"Berpikir selama {elapsed}",
   streamingElapsed:"Mengalir… {elapsed}",
   thinkingElapsed:"Berpikir… {elapsed}",
   chatFailedHttp:"Obrolan gagal (HTTP {status}). Coba lagi.",
   emptyReplyRetry:"Balasan kosong dari model; mencoba lagi sekali otomatis dengan anggaran keluaran lebih besar (maks {max} token)…",
   doneProofFull:"{label} · mengingat {count} memori · token pertama {ms} ms · {persona} · model {model} · usaha {effort} (maks {max} token) · mode {mode}{attached}",
   doneAttached:" · terlampir {names}",
   doneProof:"{label} · mengingat {count} · token pertama {ms} ms{retry}{truncated}{reasoning}",
   emptyRetried:" · balasan kosong dicoba lagi sekali otomatis",
   replyTruncated:" · balasan dipotong di batas keluaran",
   reasoningInstead:" · tidak ada jawaban akhir; penalaran ditampilkan sebagai gantinya",
   browserToolStatus:"Alat browser {tool}: {status}{error}",
   stoppedParen:"(berhenti)",
   stoppedByYou:"Dihentikan olehmu.",
   stoppedAria:"Dihentikan olehmu. Balasan sebagian di atas adalah semua yang tiba. Panggilan live yang sudah mulai mungkin tetap selesai dengan kuncimu.",
   chatFailedRetry:"Obrolan gagal. Periksa aplikasi lokal berjalan, lalu coba lagi.",
   nothingCharged:"Tidak ada yang ditagih.",
   provenanceLine:"Asal-usul: sumber {source} · v{version}{relation}",
   whyRemembered:"Mengapa ini diingat",
   whyRememberedTip:"Mengapa ini diingat (sumber, versi, keberlakuan)",
   whyWord:"Mengapa",
   provenanceRecorded:"Tercatat dari {source}, versi {version}, berlaku dari {from}{until}{relation}. Rantai: {chain}",
   provenanceUntil:" sampai {when}",
   provenanceNone:"Tidak ada asal-usul tercatat untuk memori ini (disimpan saat fitur eksperimental mati).",
   writePlanCommentFirst:"Tulis komentar di setidaknya satu baris rencana dulu.",
   reviewTitle:"Tinjauan",
   reviewHead:"{pending} menunggu · {items} item{diff}",
   reviewDiff:" · diff: {reason}",
   refreshReview:"Segarkan tinjauan",
   reviewCmd:" · cmd: {commands}",
   reviewEvidence:" · bukti: {evidence}",
   reviewSnapshot:" · cuplikan {hash}",
   approveRunsBrowser:"Menyetujui di sini menjalankan tindakan browser persisnya sekali.",
   approveAuthorisesOnly:"Menyetujui di sini hanya memberi izin; kartu ini tidak membawa tindakan tersimpan, jadi setujui di tempat kartu dibuat (obrolan atau laci) untuk menjalankannya.",
   approveOnceTip:"Setujui sekali (kartu sekali pakai)",
   revisePlan:"Revisi rencana",
   revisePlanTip:"Revisi: simpan komentar per baris, kartu tetap menunggu",
   sendBack:"Kirim balik",
   sendBackTip:"Kirim balik (tolak kartu ini)",
   reviewEmpty:"Belum ada yang ditinjau. Kartu persetujuan dan serah-terima latar akan muncul di sini.",
   simFinished:"Simulasi lokal selesai (contoh saja). Run: diam, tidak ada run asli yang terjadi.",
   askPagePreview:"Pratinjau: sambungkan aplikasi lokal dan buka halaman di laci browser dulu; tidak ada yang terkirim.",
   askPageNoPage:"Belum ada halaman terbuka di laci browser. Jalankan browser, buka halaman, lalu tanyakan tentangnya.",
   browserPageContext:"[Halaman browser]\nJudul: {title}\nURL: {url}\nTangkapan layar: {shot}\n[/Halaman browser]",
   untitledWord:"(tanpa judul)",
   shotCaptured:"tertangkap di laci (tidak terlampir)",
   shotNotCaptured:"belum tertangkap",
   mcpEmpty:"Belum ada alat tambahan yang dilaporkan aplikasi di komputer ini (tidak ada server MCP). Tambahkan milikmu di bawah.",
   unnamedWord:"tanpa nama",
   builtinBadge:"Bawaan · hanya-baca",
   customWord:"Kustom",
   toolsNotListed:"alat belum terdaftar",
   toolCount:"{count} alat",
   noHash:"tanpa-hash",
   scopeOnMeta:"scope nyala",
   scopeOffMeta:"scope mati",
   descriptorChangedTip:"Deskriptor berubah sejak pin-nya. Tinjau hash-nya, lalu setujui ulang; panggilan dan pengaktifan tetap terblokir sampai saat itu.",
   scopeOn:"Scope nyala",
   scopeOff:"Scope mati",
   disableScopeAria:"Nonaktifkan scope untuk {tool}",
   enableScopeAria:"Aktifkan scope untuk {tool}",
   toolWord:"alat",
   pinFirstTip:"Pin deskriptornya dulu (aktifkan atau setujui ulang)",
   leastPrivilegeTip:"Scope hak-terkecil untuk satu alat ini",
   testServerAria:"Tes {name}",
   testServerTip:"Tes: daftar alat saja, tidak pernah tools/call",
   disableServerAria:"Nonaktifkan {name}",
   enableServerAria:"Aktifkan {name}",
   disableServerTip:"Nonaktifkan server ini",
   enableServerTip:"Aktifkan server ini",
   reapproveDescriptorsAria:"Setujui ulang deskriptor yang berubah untuk {name}",
   reapproveDescriptorsTip:"Setujui ulang: pin hash deskriptor yang ditinjau; server tetap nonaktif sampai kamu mengaktifkannya",
   removeServerAria:"Hapus {name}",
   removeServerTip:"Hapus server kustom ini",
   previewOpenFirst:"Pratinjau: buka MotherShip di komputer ini dulu; tidak ada yang berjalan.",
   previewAddMcp:"Pratinjau: buka MotherShip di komputer ini untuk menambah alat tambahanmu sendiri (server MCP kustom); tidak ada yang disimpan.",
   nameTargetRequired:"Nama dan {target} keduanya wajib.",
   urlWord:"URL",
   commandWord:"perintah",
   bearerHttpOnly:"Nama variabel token (bearer_env) hanya untuk server http; kosongkan atau pilih http. Tidak ada yang disimpan.",
   previewListMcp:"Pratinjau: buka MotherShip di komputer ini untuk mendaftar alat tambahan (server MCP).",
   mcpListNotLoaded:"Daftar alat tambahan tidak termuat (server MCP): {error}",
   egressOnStatus:"Pemeriksaan permintaan halaman NYALA (intersepsi egress halaman): {intercepted}/{total} tab diperiksa (terintersepsi), {paused} dijeda, {continued} dilanjutkan, {blocked} terblokir sesi ini.",
   egressOffStatus:"Pemeriksaan permintaan halaman MATI (intersepsi egress halaman): permintaan yang dibuat halaman sendiri diawasi di daftar jaringan (buffer), tidak diblokir.",
   egressEmpty:"Belum ada aturan situs web (aturan egress). Tindakan agen mengikuti bawaan di atas; tambah aturan tolak untuk menolak situs web langsung, atau aturan izinkan untuk melewati kartu persetujuannya.",
   removeEgressAria:"Hapus aturan situs web untuk {host} (aturan egress)",
   removeEgressTip:"Hapus aturan situs web ini (aturan egress)",
   egressNoDecisions:"Belum ada keputusan egress tercatat.",
   previewAddEgress:"Pratinjau: buka MotherShip di komputer ini untuk menambah aturan situs web (aturan egress); tidak ada yang disimpan.",
   hostMethodRequired:"Situs web (host) dan setidaknya satu jenis tindakan (metode) wajib.",
   egressCheckingOn:"Pemeriksaan permintaan halaman NYALA (intersepsi egress halaman: aturan tolak plus penjaga alamat privat). Beberapa jenis lalu lintas tidak diperiksa (egress WebSocket dan service-worker tidak diintersepsi).{failed}",
   egressTabsRefused:" {count} tab menolak pemeriksaan; lihat status.",
   egressCheckingOff:"Pemeriksaan permintaan halaman MATI (intersepsi egress halaman).",
   egressPinnedStatus:"Pemeriksaan permintaan halaman dan penambatan alamat NYALA (egress halaman terpin): {intercepted}/{total} tab diperiksa (terintersepsi), {blocked} terblokir sesi ini; proxy pin lokal {proxy}.",
   egressProxyLive:"hidup ({tunnels} terowongan, {refused} tujuan ditolak)",
   egressProxyStarts:"mulai pada peluncuran browser berikutnya (browser terpasang ditolak)",
   egressProxyKeepsPinning:" Proxy pin dari peluncuran tetap menambat sampai browser ditutup.",
   egressPinnedOn:"Pemeriksaan permintaan halaman dan penambatan alamat NYALA (egress halaman terpin: aturan tolak, penjaga alamat privat, DNS terpin lewat proxy lokal saat browser diluncurkan; halaman lokal tidak akan termuat).{failed}",
   computerKillTip:"Hentikan tindakan desktop sekarang dan bakar kartu tertunda",
   computerKillWord:"Saklar pemutus: hentikan kendali komputer",
   computerRearmTip:"Aktifkan lagi sesudah pemutusan; kartu terbakar tetap terbakar",
   computerRearmWord:"Aktifkan lagi",
   organismKillOn:"Pembantu latar dihentikan",
   organismKillOff:"Pembantu latar diizinkan lagi",
   organismKillFailed:"Gagal menghentikan pembantu: {error}",
   organismKillStatus:" Pembantu latar: {state}{by}.",
   organismKillEngaged:"dihentikan",
   organismKillClear:"diizinkan",
   organismKillBy:" oleh {by}",
   morePendingCards:"+{count} kartu tertunda lagi",
   cardAlreadyDecided:"Kartu sudah diputuskan",
   previewListEgress:"Pratinjau: buka MotherShip di komputer ini untuk mendaftar aturan situs web (aturan egress).",
   egressNotLoaded:"Aturan situs web tidak termuat (kebijakan egress): {error}",
   skillsEmpty:"Belum ada rutinitas browser tersimpan (skill browser). Tambah satu di bawah; mulai dalam keadaan mati (lahir nonaktif) sampai kamu meninjau dan mengaktifkannya.",
   disabledBadge:"Nonaktif",
   skillMeta:"{steps} langkah · alat: {tools} · host: {hosts} · sha256:{hash}",
   runSkillAria:"Jalankan skill {name}",
   runSkillTip:"Jalankan skill ini langkah demi langkah lewat gerbang persetujuan dan egress yang sama",
   enableSkillFirstTip:"Aktifkan skill sebelum menjalankannya",
   disableSkillTip:"Nonaktifkan skill ini",
   enableSkillTip:"Aktifkan: pin hash deskriptor yang ditinjau",
   reapproveSkillAria:"Setujui ulang deskriptor yang berubah untuk {name}",
   reapproveSkillTip:"Setujui ulang: pin deskriptor yang ditinjau; skill tetap nonaktif sampai kamu mengaktifkannya",
   removeSkillAria:"Hapus skill {name}",
   removeSkillTip:"Hapus skill browser ini",
   skillBrowserNotStarted:"Browser belum dijalankan: buka laci browser, jalankan browser, lalu jalankan skill. Tidak ada yang berjalan.",
   runningSkill:"Menjalankan skill…",
   skillStepResult:"langkah {step}: {status}{error}",
   skillHeldStatus:"Ditahan untuk persetujuan di langkah {step}. Setujui kartu di Bukti, lalu tekan Jalankan lagi untuk melanjutkan; langkah sebelumnya tidak akan diulang. {summary}",
   skillRunSummary:"Run {status}{summary}",
   skillRunFailedStatus:"Run gagal: {error}",
   skillRemoved:"Skill browser dihapus.",
   skillReapproved:"Deskriptor disetujui ulang dan ter-pin; skill tetap nonaktif sampai kamu mengaktifkannya.",
   skillToggled:"Skill browser {state}.",
   previewAddSkill:"Pratinjau: buka MotherShip di komputer ini untuk menambah rutinitas browser (skill browser); tidak ada yang disimpan.",
   previewListSkills:"Pratinjau: buka MotherShip di komputer ini untuk mendaftar rutinitas browser (skill browser).",
   skillsNotLoaded:"Rutinitas browser tidak termuat (skill browser): {error}",
   aecUnknown:"pemrosesan gema mic tidak diketahui",
   aecStatus:"pembatalan gema {echo}, penekanan bising {noise}, gain otomatis {gain}{fallback}",
   aecFallback:" (browser menolak batasan AEC, cadangan audio polos)",
   onWord:"nyala",
   stopVoiceNote:"Hentikan catatan suara",
   voiceNote:"Catatan suara",
   voiceNoteTip:"Catatan suara (ketuk untuk bicara)",
   discussOptionMeta:"opsi {kind} · sumber {source}{preference}{consumed}",
   preferenceRecorded:" · preferensi tercatat",
   gassedTail:" · digas",
   preferThis:"Pilih ini",
   runBackgroundGas:"Jalankan di latar (Gas)",
   discussHint:"Pilih ini hanya mencatat pilihanmu. Jalankan di latar (Gas) memulai opsi itu; aturan persetujuan tetap sama.",
   backgroundTask:"Latar: {label}",
   taskMeta:"status {status} · tahap {stage} · kemajuan {progress}%{handoff}",
   handoffTail:" · serah-terima {id}",
   handoffReport:"Laporan serah-terima ({mode}{model})",
   failedLabel:"Gagal: {error}",
   handoffChat:"Serah-terima: {label}\n{answer}",
   handoffProof:"Laporan serah-terima latar ({mode}) · opsi tindak lanjut ada di kartu Diskusi",
   discussChatPrefix:"Diskusi: {text}",
   discussAnswerProof:"{label} Mode {mode}, sumber opsi {source}.",
   fleetByok:" BYOK: {label}",
   fleetLocal:" Lokal: {label}",
   fleetGlobalStop:" BERHENTI GLOBAL NYALA.",
   wingmanMeta:"status {status} · pin {pin} · memori {memory} · serah-terima {count}",
   handoffMode:"Serah-terima ({mode}{model})",
   dispatchTaskAbove:"Kirim tugas di atas",
   killSwitch:"Sakelar bunuh",
   noWingmen:"Tidak ada Wingman. Kapten terbang sendiri sampai kamu membuat satu.",
   fleetTaskMeta:"status {status} · tahap {stage} · kemajuan {progress}% · pin {pin}",
   droneHandoff:"Serah-terima Drone: {prompt}\n{answer}",
   wingmanHandoff:"Serah-terima Wingman: {prompt}\n{answer}",
   fleetHandoffProof:"Laporan serah-terima armada ({mode})",
   diffTooLarge:"(terlalu besar untuk diff di pratinjau ini: {before} x {after} baris)",
   discardEdits:"Buang suntingan contoh yang belum tersimpan di {name}?",
   terminalSampleStatus:"Terminal contoh · NeuGI MotherShip · tidak ada yang berjalan di sini",
   terminalConnected:"Tersambung (terbukti loopback; live ditahan) · run {status} · seq peristiwa {seq} · kartu persetujuan menunggu {cards} · entri papan tulis {entries}",
   terminalStatusFailed:"Status gagal: {error}",
   terminalHelp:"Perintah: help · status · roles · clear",
   terminalUnknown:"Perintah tidak dikenal. Coba: help",
   sampleTripReport:"Laporan perjalanan",
   sampleTripDesc:"HTML · artefak contoh",
   sampleBudget:"Lembar anggaran",
   sampleBudgetDesc:"Spreadsheet · artefak contoh",
   sampleProofBundle:"Bundel bukti",
   sampleProofDesc:"Pratinjau saja · tidak ada sertifikat di halaman ini",
   openWord:"Buka",
   artifactMeta:"{path} sha256 {hash}… · {size} byte · {verified}",
   verifiedWord:"terverifikasi",
   notVerified:"TIDAK terverifikasi: {reason}",
   changedWord:"berubah",
   verifyWord:"Verifikasi",
   artifactsEmpty:"Belum ada artefak terdaftar. Daftarkan berkas di bawah; hash-nya ter-pin, isi tidak pernah diunggah.",
   goalDue:" · jatuh tempo {when}",
   goalProgress:"{count} catatan kemajuan dengan bukti",
   cancelWord:"Batal",
   goalsEmpty:"Belum ada tujuan. Buat satu dengan bukti di bawah; penyelesaian juga akan butuh bukti.",
   signalsLabel:"Sinyal: {signals}",
   ideaSource:"{summary} · sumber {source}",
   actWord:"Tindak",
   dismissWord:"Abaikan",
   ideasEmpty:"Belum ada ide tersimpan.",
   feedUnitMeta:"topik {topics} · kutipan: “{quote}” ({source})",
   archiveWord:"Arsipkan",
   feedEmpty:"Belum ada unit umpan diterbitkan.",
   effectiveOn:"efektif NYALA",
   effectiveOff:"efektif MATI",
   experimentalMeta:"opt-in {optin} (bawaan MATI) · penyedia {provider}{reason}",
   voiceSettingStatus:"Pengaturan balasan suara: {voice}; speechSynthesis browser: {synth}; SpeechRecognition: {recog}.",
   availableWord:"tersedia",
   notOfferedBrowser:"tidak ditawarkan browser ini",
   voicePackStatus:"Paket suara SWARAI ASR Nano: {ready} · model {model} · whisper-cli {cli}{next} · pembicara {speaker}.",
   readyWord:"siap",
   notReadyWord:"belum siap",
   modelVerified:"ada, SHA256 terverifikasi",
   modelNotVerified:"ada, TIDAK terverifikasi terhadap pin",
   missingWord:"hilang",
   cliExecutable:"ada, bisa dieksekusi",
   cliNotExecutable:"ada, tidak bisa dieksekusi",
   nextSteps:" · berikutnya: {steps}",
   artifactPinned:"Artefak ter-pin hash di registri.",
   goalCreated:"Tujuan dibuat dengan bukti ter-pin.",
   ideaSaved:"Ide tersimpan. Tidak ada yang dieksekusi.",
   feedPromptSaved:"Prompt umpan tersimpan.",
   feedPublished:"Unit umpan diterbitkan dengan kutipan.",
   artifactReverified:"Artefak terverifikasi ulang.",
   ideaActed:"Ide ditandai ditindak; langkah berikutnya tercatat, tidak ada yang berjalan.",
   ideaDismissed:"Ide diabaikan.",
   goalCancelled:"Tujuan dibatalkan.",
   goalCancelReason:"dibatalkan dari UI aplikasi",
   feedArchived:"Unit umpan diarsipkan.",
   connectAppFirst:"Sambungkan aplikasi lokal dulu",connectShort:"Sambungkan dulu",
   enableBrowserControl:"Aktifkan",
   browserControlOnSettings:"Pengaturan",
   connectThenEnable:"Sambungkan dulu, lalu aktifkan di sini",
   experimentalAskApproval:"Eksperimental; tindakan eksternal meminta persetujuan",
   alreadyEnabledSettings:"Sudah aktif; sakelar di Pengaturan",
   badgePreviewConnect:"Pratinjau: sambungkan aplikasi lokal",
   badgeBornOff:"Eksperimental \u00b7 MATI",
   badgeOnNotStarted:"Eksperimental \u00b7 NYALA",
   badgeTakenOver:"Kamu mengambil alih, agen dijeda",
   badgeAgentDriving:"Agen mengemudi, tindakan eksternal meminta persetujuan",
   drawerNotePreview:"Sambungkan aplikasi lokal dulu.",
   drawerNoteOff:"Tindakan eksternal minta persetujuan.",
   drawerNoteNotRunning:"Minta agen membuka halaman dari chat.",
   drawerNoteAgent:"Agen mengemudi dari chat.",
   drawerNoteDriving:"Kamu mengemudi; masukan tidak dicatat.",
   enableAboveFirst:"Aktifkan kontrol browser di atas dulu",
   startBrowserFirst:"Jalankan browser dulu",
   takeOverFirstShort:"Ambil alih dulu",
   unlockTip:"{why} untuk membuka kontrol ini",
   lockedAria:"{label}: {why}",
   addressDrivingAria:"Alamat browser: kamu mengemudi, ketik URL dan tekan Enter atau Go",
   addressDrivingTip:"Kamu mengemudi: ketik URL, Enter atau Go menavigasi; agen tetap dijeda (tindakannya ditolak) sampai kamu melanjutkan",
   resumeAgent:"Lanjutkan agen",
   takeOverWord:"Ambil alih",
   screenshotAria:"Tangkapan layar browser: klik untuk mengklik halaman",
   screenshotTip:"Klik untuk mengklik halaman",
   loadingTail:" · memuat",
   blankPage:"Halaman kosong",
   untitledTab:"Tab tanpa judul",
   currentTab:"Tab saat ini: {title}",
   tabLabel:"Tab: {title}",
   switchToTab:"Beralih ke {title}",
   deleteClosesTab:". Delete menutup tab ini.",
   closeTab:"Tutup tab: {title}",
   closeTabShort:"Tutup tab",
   previewNoBrowser:"Pratinjau: sambungkan aplikasi lokal; tidak ada browser yang dikemudikan.",
   tabClosed:"Tab ditutup.",
   newTabOpen:"Tab baru terbuka. Ketik alamat dan Go.",
   approvalNeeded:"Persetujuan dibutuhkan.",
   approvedActionDone:"Tindakan eksternal yang disetujui selesai.",
   controlLocked:"Kontrol ini terkunci saat ini."},
  ide:{
   files:{title:"Berkas: workspace asli",
    hint:"Berkas asli ada di IDE Workspace di bawah, di dalam " +
     "aplikasi ini: folder terbatas, simpan, terminal, LSP. " +
     "Token lokalmu terbawa hanya di sesi tab ini. " +
     "Workspace terekam adalah permukaan berlabel terpisah, " +
     "bukan editor asli."},
   editor:{title:"Editor: workspace asli",
    hint:"Editor asli adalah IDE Workspace di bawah, di dalam " +
     "aplikasi ini: buka, ubah, dan simpan berkas teks asli " +
     "di satu folder terbatas, dengan terminal dan LSP " +
     "Python. Token lokalmu terbawa hanya di sesi tab ini."},
   terminal:{title:"Terminal: workspace asli",
    hint:"Terminal allowlist asli ada di IDE Workspace di " +
     "bawah, di dalam aplikasi ini, di samping berkas dan " +
     "editor asli. Menjalankan kode workspace di sana " +
     "meminta persetujuan sekali pakai. Token lokalmu " +
     "terbawa hanya di sesi tab ini."}},
  state:{
   wizConnected:"Tersambung ke MotherShip lokal v{version} di mesin " +
    "ini. Memuat ulang tab ini menyambung lagi otomatis " +
    "selama tokennya berlaku.",
   wizReconnect:"Sambungkan lagi",
   wizConnect:"Sambungkan",
   demoBadgeConnected:"Tersambung lokal, hanya loopback. Pengaturan, vault, " +
    "dan persetujuan asli di mesin ini.",
   demoDetailConnected:"Tersambung lokal, hanya loopback. Obrolan berlabel dummy sampai kunci SubQ-mu tersambung; kanal obrolan mulai MATI.",
   settingsModeConnected:"Tersambung: pengaturan tersimpan di komputer ini. Kanal obrolan mulai MATI dan masing-masing butuh daftar izin + rahasia. Kunci masuk penyimpanan kunci terkunci (vault terenkripsi) dan tidak pernah ditampilkan. Persetujuan bekerja di CLI fix; Otak adalah saklar keamanan; pembuatan media hanya saklar keamanan.",
   connectorsHintConnected:"Tersambung: Enable menyimpan kunci di penyimpanan " +
    "kunci terkunci di komputer ini (vault terenkripsi, " +
    "tidak pernah ditampilkan, bisa dihapus kapan pun) dan " +
    "mencatat izinmu (persetujuan konektor) di sini. " +
    "Konektor yang penyedianya belum tersambung adalah " +
    "slot placeholder (seam): tidak ada Enable, dan tidak " +
    "ada kunci diminta atau disimpan.",
   channelsHintConnected:"Ketiga kanal terhubung dan mulai MATI. Telegram polling dengan token bot + daftar izin chat; Slack dan WhatsApp hanya menerima webhook bertanda tangan bila daftar izin + rahasianya tersimpan dan tunnel/proxy HTTPS-mu menunjuk ke jalur webhook (docs/CHANNELS.md).",
   rawHintConnected:"Ini hanya mencerminkan keadaan halaman; pengaturan " +
    "tersimpanmu ada di komputer ini, bukan di teks ini. " +
    "Kamu tidak pernah perlu mengubah ini.",
   wiz1Connected:"Tersambung lokal. Obrolan berlabel dummy " +
    "sampai kunci SubQ-mu tersambung; berkas, editor, dan " +
    "terminal asli ada di IDE Workspace.",
   wiz2Connected:"Tersambung: tiap baris menunjukkan cakupan yang " +
    "ditawarkan dan host penyedia sebelum Enable. Enable " +
    "memberi hanya-baca secara bawaan, menyimpan kunci di " +
    "vault terenkripsi, dan mencatat persetujuan; konektor " +
    "host-placeholder hanya seam, tanpa Enable dan tanpa " +
    "kunci disimpan.",
   wiz3Connected:"Tersambung: cakupan yang diberikan di bawah berasal dari payload server. Kanal obrolan mulai MATI dan masing-masing butuh daftar izin + rahasia.",
   chatHintConnected:"Transport obrolan terhubung: refleks Snap, persona, " +
    "dan ingatan memori berjalan di mesin ini; Savant " +
    "menjawab dengan kunci SubQ-mu sendiri saat " +
    "tersambung, kalau tidak balasan berlabel dummy dan " +
    "tidak ada model berjalan.",
   chatBadgeDummy:"Obrolan terhubung: dummy sampai kunci SubQ tersambung",
   chatBadgeLive:"Obrolan langsung: Savant dengan kuncimu",
   chatBadgeDrone:"Drone berjalan di latar",
   connectStateConnected:"Tersambung ke NeuGI MotherShip v{version} di komputer ini. Pengaturan tersimpan di sini; kunci di penyimpanan terkunci (vault): {keys}. Keadaan langsung, peristiwa, papan tulis, dan kartu persetujuan diperbarui dari aplikasi di komputer ini; obrolan bekerja (berlabel dummy sampai kunci SubQ-mu tersambung); berkas, editor, dan terminal asli ada di IDE Workspace (editor.html); kanal obrolan mulai MATI (daftar izin + rahasia masing-masing); browser dan suara tanpa kunci eksperimental dan mulai MATI.",
   keysNone:"tidak ada",
   wizDemo:"Tidak tersambung, mode pratinjau.",
   demoBadgeDemo:"Pratinjau: tidak tersambung, tidak ada di sini yang " +
    "disimpan, disambungkan, atau dikirim.",
   demoDetailFile:"Dibuka sebagai berkas, halaman ini pratinjau " +
    "berlabel.",
   demoDetailServer:"Belum tersambung ke server lokal.",
   demoDetailDemo:"Jalankan MotherShip (atau neugi-mothership desktop) dan halaman ini menyambung otomatis, hanya loopback. Obrolan berlabel dummy sampai kunci SubQ-mu tersambung; kanal obrolan mulai MATI.",
   settingsModeDemo:"Pengaturan pratinjau: perubahan tidak tersimpan dan kunci tidak disimpan. Jalankan MotherShip dari shortcut-nya, atau jalankan neugi-mothership desktop, untuk menyambung otomatis. Kanal obrolan mulai MATI setelah tersambung (daftar izin + rahasia masing-masing).",
   connectorsHintDemo:"Konektor pratinjau: tidak ada yang dinyalakan dan " +
    "tidak ada kunci disimpan.",
   channelsHintDemo:"Pratinjau: kanal obrolan terhubung di aplikasi tersambung dan mulai MATI (daftar izin + rahasia wajib untuk masing-masing).",
   rawHintDemo:"Hanya pratinjau; ini bukan konfigurasi tersimpanmu. " +
    "Kamu tidak pernah perlu mengubah ini.",
   wiz1Demo:"Belum ada yang tersambung di sini. " +
    "Jalankan MotherShip (atau neugi-mothership desktop) " +
    "dan halaman ini menyambung otomatis.",
   wiz2Demo:"Cakupan dan host untuk ditinjau; " +
    "tidak ada yang diaktifkan atau disimpan.",
   wiz3Demo:"Tidak ada cakupan yang diberikan di sini.",
   chatHintDemo:"Balasan di sini pratinjau lokal dan tidak " +
    "ada yang terkirim. Sambungkan aplikasi lokal dan " +
    "obrolan ini mengalir asli: berlabel dummy sampai " +
    "kunci SubQ-mu tersambung.",
   chatBadgeDemo:"Pratinjau",
   decisionModeConnected:"Tersambung, sekali pakai, terbukti loopback; live " +
    "ditahan",
   decisionModeDemo:"Simulasi contoh, tidak tersambung",
   rolesBadgeConnected:"Tersambung, peran dan papan tulis di bawah berasal " +
    "dari server lokal (terbukti loopback; live ditahan)",
   rolesBadgeDemo:"Pratinjau, peran dan papan tulis adalah data contoh; " +
    "sambungkan aplikasi lokal untuk keadaan asli",
   liveStateConnected:"Tersambung, memeriksa server lokal tiap 2 detik. " +
    "Terbukti loopback; live ditahan: pengaturan, " +
    "persetujuan, nama vault, peristiwa, dan kartu " +
    "persetujuan asli di mesin ini; tidak ada penyedia, " +
    "model, atau kanal langsung yang dipanggil.",
   liveStateDemo:"Mode pratinjau, tidak ada keadaan server. Sambungkan " +
    "di Pengaturan (atau wizard penyiapan) dan panel ini " +
    "memeriksa server lokal untuk peristiwa asli: terbukti " +
    "loopback, live ditahan.",
   runStateDemo:"Run: diam (contoh). Tidak ada run berjalan; tombol " +
    "simulasi di bawah lokal dan berlabel, tidak pernah " +
    "run asli.",
   eventStreamDemo:"Mode pratinjau, tidak ada peristiwa server. " +
    "Sambungkan untuk mengalirkan peristiwa asli di sini."},
  notWired:"Belum terhubung, tidak bisa disimpan",
  labels:{update_check:"Periksa pembaruan",language:"Bahasa",model_provider:"Asisten (AI yang menjawabmu)",
   byok_base_url:"Alamat penyedia lain (URL dasar BYOK)",
   byok_model:"Nama model penyedia lain (model BYOK)",
   local_model_enabled:"Model lokal di mesin ini (opt-in)",
   local_model_base_url:"Alamat model lokal (loopback saja)",
   local_model_model:"Nama model lokal",
   approval_mode:"Persetujuan",channels_enabled:"Kanal obrolan",
   telegram_chat_allowlist:"Daftar izin chat Telegram",
   slack_allowlist:"Daftar izin Slack",
   whatsapp_allowlist:"Daftar izin WhatsApp",
   whatsapp_phone_number_id:"ID nomor telepon WhatsApp",
   fake_ip_hosts:"Host fake-IP (persetujuan proxy TUN)",
   web_search:"Pencarian web",voice_replies:"Balasan suara",
   voice_speaker:"Suara pembicara",
   experimental_computer_use:"Eksperimental: kendali komputer",
   experimental_voice_control:"Eksperimental: kendali suara",
   experimental_screen_watch:"Eksperimental: pantau layar",
   experimental_browser_control:"Eksperimental: kendali browser",
   experimental_memory_provenance:"Eksperimental: asal-usul memori",
   experimental_plan_annotation:"Eksperimental: anotasi rencana",
   experimental_code_graph:"Eksperimental: graph kode lokal",
   code_graph_root:"Folder root graph kode",
   experimental_searxng_local:"Eksperimental: pencarian lokal privat (SearXNG)",
   searxng_local_url:"Alamat SearXNG lokal (loopback saja)",
   proactive_daemon:"Pembantu latar",
   media_generation:"Pembuatan media (opsional, belum terhubung)"},
  badges:{update_check:"Hidup secara bawaan",language:"Label, daftar, bingkai",
   model_provider:"Terhubung sebagai gerbang keamanan",
   byok_base_url:"Menggerakkan obrolan via Other API",
   byok_model:"Menggerakkan obrolan via Other API",
   local_model_enabled:"Default MATI, opt-in",
   local_model_base_url:"Menggerakkan obrolan via Local model",
   local_model_model:"Menggerakkan obrolan via Local model",
   approval_mode:"Terhubung di CLI fix",
   channels_enabled:"Semua terhubung, mulai MATI; daftar izin + rahasia masing-masing",
   telegram_chat_allowlist:"Wajib: kosong berarti tidak ada yang boleh",
   slack_allowlist:"Wajib: kosong berarti tidak ada yang boleh",
   whatsapp_allowlist:"Wajib: kosong berarti tidak ada yang boleh",
   whatsapp_phone_number_id:"Wajib untuk balasan WhatsApp",
   fake_ip_hosts:"Mulai kosong: tanpa persetujuan, ditolak secara bawaan",
   web_search:"Terhubung, tanpa kunci",
   voice_replies:"Suara lokal tanpa kunci, gerbang eksperimental",
   voice_speaker:"Suara sintetik SWARAI Nano 1-6",
   experimental_computer_use:"Eksperimental, default MATI, peringatan",
   experimental_voice_control:"Eksperimental, default MATI, peringatan",
   experimental_screen_watch:"Eksperimental, default MATI, peringatan",
   experimental_browser_control:"Eksperimental, default MATI, peringatan",
   experimental_memory_provenance:"Eksperimental, default MATI, peringatan",
   experimental_plan_annotation:"Eksperimental, default MATI, peringatan",
   experimental_code_graph:"Eksperimental, default MATI, peringatan",
   code_graph_root:"Dipakai saat graph kode menyala",
   experimental_searxng_local:"Eksperimental, default MATI, peringatan",
   searxng_local_url:"Dipakai saat pencarian lokal menyala",
   proactive_daemon:"Terhubung, loop tick lokal",
   media_generation:"Gerbang saja, pembuatan belum terhubung"},
  help:{update_check:"Panah bawah muncul di samping versi hanya bila ada rilis stabil lebih baru. Klik versi untuk memeriksa manual kapan pun, bahkan saat ini mati.",language:"Bahasa label, daftar, kartu, toast dan "+
    "chrome bingkai aplikasi; langsung berubah tanpa muat "+
    "ulang. Balasan obrolan dan konten terekam tetap apa "+
    "adanya.",
   model_provider:"AI yang menjawabmu di chat.",
   byok_base_url:"URL dasar https penyedia Anda sendiri. "+
    "Kunci masuk vault konektor BYOK, tidak pernah di sini.",
   byok_model:"Nama model di penyedia BYOK Anda.",
   local_model_enabled:"Default mati. Menyala berarti "+
    "obrolan boleh memakai server model di komputer ini "+
    "saja (Ollama, LM Studio) bila otak di atas Local model.",
   local_model_base_url:"Alamat server model lokal di mesin "+
    "ini saja: 127.0.0.1, localhost, atau ::1. Default "+
    "Ollama; LM Studio biasanya http://127.0.0.1:1234/v1.",
   local_model_model:"Nama model persis seperti daftar "+
    "server lokal Anda. Tanpa kunci; kunci opsional masuk "+
    "vault sebagai local_model_api_key.",
   approval_mode:"Mengirim, menghapus, belanja, menerbitkan "+
    "selalu bertanya.",
   channels_enabled:"Ngobrol dengan MotherShip lewat Telegram, "+
    "WhatsApp, atau Slack. Semua mulai MATI.",
   telegram_chat_allowlist:"ID chat Telegram numerik yang boleh "+
    "ngobrol dengan MotherShip, pisah koma. Kosong berarti "+
    "tidak ada yang boleh.",
   slack_allowlist:"ID pengguna Slack yang boleh ngobrol "+
    "dengan MotherShip, pisah koma (misalnya U0123ABC456). "+
    "Kosong berarti tidak ada yang boleh.",
   whatsapp_allowlist:"Nomor WhatsApp dengan kode negara yang "+
    "boleh ngobrol dengan MotherShip, pisah koma. Kosong "+
    "berarti tidak ada yang boleh.",
   whatsapp_phone_number_id:"ID nomor telepon numerik dari "+
    "aplikasi Meta WhatsApp-mu (bukan nomor teleponnya).",
   fake_ip_hosts:"Hanya bila jaringanmu memakai proxy TUN "+
    "fake-IP (nama publik resolve ke 198.18.x.x) dan run "+
    "live ditolak karena itu: namai hostname penyedia "+
    "persis yang kamu setujui, pisah koma (misalnya "+
    "api.subq.ai). Peringatan: operator TUN melihat "+
    "metadata koneksi host yang disetujui, dan tanpa TUN "+
    "asli jawaban DNS jahat di rentang itu akan dihubungi "+
    "apa adanya; verifikasi sertifikat TLS untuk host "+
    "yang dinamai tetap harus lolos, jadi kuncimu hanya "+
    "bisa sampai ke server yang membuktikan dirinya host "+
    "itu. Kosong berarti tanpa persetujuan.",
   web_search:"Riset bawaan tanpa kunci. Tanpa kunci, tanpa biaya.",
   voice_replies:"Bacakan balasan obrolan dengan suara.",
   voice_speaker:"Suara sintetik mana yang membacakan balasan suara.",
   experimental_computer_use:"Peringatan: agen bisa bertindak pada elemen yang "+
    "salah di desktop di luar browser. Tiap aksi butuh "+
    "persetujuan exact-call sendiri; kill switch " +
    "menghentikannya seketika.",
   experimental_voice_control:"Peringatan: eksperimental, "+
    "default MATI; fallback pengenalan suara browser bisa "+
    "mengirim audio ke vendor browser di sebagian browser.",
   experimental_screen_watch:"Peringatan: isi layar sensitif; "+
    "rahasia disamarkan sebelum akses model.",
   experimental_browser_control:"Peringatan: isi halaman adalah "+
    "data tak tepercaya; takeover menjeda agen sampai Anda "+
    "melanjutkan.",
   experimental_memory_provenance:"Peringatan: eksperimental, "+
    "default MATI.",
   experimental_plan_annotation:"Peringatan: eksperimental, "+
    "default MATI.",
   experimental_code_graph:"Peringatan: eksperimental, default MATI. Graph "+
    "adalah indeks, bukan bukti; verifikasi baris yang "+
    "disitasi.",
   code_graph_root:"Path folder absolut di mesin ini.",
   experimental_searxng_local:"Peringatan: eksperimental, default MATI. "+
    "Instance SearXNG-mu melakukan fetching hulunya "+
    "sendiri.",
   searxng_local_url:"Loopback saja: 127.0.0.1, localhost, atau ::1.",
   proactive_daemon:"Pemeriksaan latar hanya di mesin ini.",
   media_generation:"Slot placeholder (seam) untuk pembuatan "+
    "gambar / suara (TTS) / video: belum ada penyedia yang "+
    "terhubung, jadi tidak ada Enable dan tidak ada kunci "+
    "yang diminta atau disimpan. Tidak wajib untuk obrolan "+
    "inti atau memahami kirimanmu."},
  chips:{fillLabel:"Isi composer: ",
   fillTip:"Isi composer, belum terkirim",
   droneTip:"Jalankan sekarang sebagai tugas Drone background; laporan balik ke chat ini",
   browserAsk:"Jelaskan halaman browser ini.",
   browserTail:"Apa isi pentingnya, risikonya, dan langkah berikutnya?",
   starter:[
    {label:"Audit workspace saya",
     fill:"Audit workspace saya: temukan risiko terbesar, "+
      "tunjukkan bukti barisnya, lalu beri langkah perbaikan "+
      "paling aman."},
    {label:"Jelaskan halaman browser",
     fill:"Jelaskan halaman yang sedang terbuka di browser "+
      "drawer: isi pentingnya, risikonya, dan langkah "+
      "berikutnya."},
    {label:"Review bukti terakhir",
     fill:"Review bukti terakhir di Proof: apa yang pending, "+
      "apa yang sudah terbukti, dan apa yang masih kurang."},
    {label:"Rencanakan tugas",
     fill:"Bantu rencanakan tugas berikutnya: pecah jadi "+
      "langkah kecil, urutkan prioritasnya, dan tandai yang "+
      "butuh approval saya."}],
   followup:[
    {label:"Beri bukti barisnya",
     fill:"Beri bukti barisnya untuk klaim utama di jawaban "+
      "terakhir."},
    {label:"Buat rencana langkahnya",
     fill:"Buat rencana langkahnya dari jawaban terakhir, "+
      "urut dan bisa dieksekusi."},
    {label:"Jalankan sebagai Drone",action:"drone",
     fill:"Jalankan sebagai Drone: kerjakan jawaban terakhir "+
      "di background dan laporkan hasilnya ke chat ini."}]}},
 English:{
  nav:{chat:"Chat",files:"Files",workspace:"Workspace",editor:"Editor",
   terminal:"Terminal",artifacts:"Artifacts",roles:"Roles",
   settings:"Settings",proof:"Proof",work:"Work",
   collapse:"Collapse",expand:"Expand",
   proofSurfaces:"Proof surfaces",
   collapseSidebar:"Collapse sidebar",
   expandSidebar:"Expand sidebar"},
  proof:{title:"Proof",
   hint:"Proof surfaces open inside MotherShip; chat, "+
    "status and token stay alive.",
   expand:"Expand",expandTip:"Open full page",
   loading:"Loading {name}…",
   loadingSlow:"Still loading {name}… this surface is slow; "+
    "Expand opens it as a full page.",
   links:{"index.html":"Overview","feed.html":"Feed",
    "editor.html":"Editor",
    "workspace.html":"Past work",
    "inspector.html":"Proof",
    "memory.html":"Memory","meter.html":"Usage",
    "v050.html":"Progress"}},
  chrome:{skip:"Skip to main content",
   connected:"Connected",preview:"Preview",
   about:"About",aboutTitle:"About MotherShip",
   aboutAria:"About MotherShip",closeAbout:"Close about",
   close:"Close",
   aboutTagline:"A proof-carrying mothership powered by "+
    "SubQ Savant + Snap reflex · ",
   browser:"Browser",browserAria:"Open browser drawer",
   browserTip:"Browser drawer",browserClose:"Close browser drawer",
   surfaces:"MotherShip surfaces",
   footer:"NeuGI MotherShip.",
   pendingOne:"1 pending approval",
   pendingMany:" pending approvals",
   settingsCards:{memory:"Memory & persona",
    experimental:"Experimental features: what is actually running",
    connectors:"Connected apps",mcp:"Extra tools you plug in",
    egress:"Websites the agent browser may contact (browser egress, M4)",
    skills:"Saved browser routines (browser skills, M5)",
    channels:"Chat channels",
    senses:"Seeing and hearing: free backup models, always labelled"},
   theme:{activity:"Activity",discuss:"Discuss",
    approvals:"Approvals",fleet:"Fleet",
    activityTip:"Activity: live state, blackboard, events",
    discussTip:"Discuss: options, tap or Gas",
    approvalsTip:"Approvals: single-use, expiring cards",
    fleetTip:"Fleet: Wingman lanes and Drone tasks",
    activityKicker:"Live state, blackboard, events",
    discussKicker:"Options, tap or Gas",
    approvalsKicker:"Single-use, expiring cards",
    fleetKicker:"MotherShip captain, Drone one-shot, Wingman lane (design)",
    openPanel:"Open ",closePanel:"Close ",panel:" panel",
    waiting:" waiting",
    drawerKicker:"MotherShip surface",drawerTitle:"Browser",
    palette:"Command palette",
    palettePlaceholder:"Jump to a view, action, chat, setting, or memory…",
    paletteJump:"Jump to",browserPanel:"Browser",
    paletteRecent:"Recent",paletteActions:"Actions",
    paletteChat:"Chat",paletteSettings:"Settings",
    paletteMemory:"Memory",
    paletteEmpty:"No match. Try a view, action, or word from chat.",
    organismAction:"Background helper status",approvalsAction:"Approvals waiting",
    checkpointAction:"Checkpoints",densityAction:"Toggle density",
    shortcutsAction:"Keyboard shortcuts",aboutAction:"About MotherShip",updateAction:"Check for updates",projectAction:"Add project",
    cycleTheme:"Cycle theme",
    sidepanel:"Collapse / expand sidepanel",
    proofSurfaces:"Proof surfaces"}},
  wizardFull:{titles:{1:"Connect this machine",
    2:"Choose what MotherShip may use",
    3:"Review your choices"},
   manual:"Manual token fallback",start:"Start setup",
   skipChat:"Skip, just chat",back:"Back",
   continue:"Continue",done:"Done, start chatting"},
  wizardStep:["Step "," of 3, "],
  wizard:{1:"Welcome, connect",
   2:"Choose what MotherShip may use",
   3:"Review your choices"},
  settingsTitle:"Settings",
  frame:{},connectors:{},
  headings:{updateCheckNow:"Check for updates",organism:"Background helper",organismStatus:"Background helper status",organismTip:"Background helper, jobs, approvals",organismKillTip:"Stop background helper now (kill switch)",organismKillWord:"Stop background helper now (kill switch)",organismKillShort:"Stop now",organismRearmTip:"Allow background helper again after stopping it",organismRearmWord:"Allow background helper again",organismRearmShort:"Allow again",chatSessionUntitled:"Untitled chat",paletteTitle:"Command palette",paletteTip:"Command palette (Ctrl+K)",paletteRecent:"Recent",paletteActions:"Actions",paletteChat:"Chat",paletteSettings:"Settings",paletteMemory:"Memory",paletteEmpty:"No match. Try a view, action, or word from chat.",checklistTitle:"Getting started",checklistSkip:"Hide for good",checklistConnect:"Connect this machine",checklistProject:"Add a project",checklistOrganism:"Choose the background helper",checklistChat:"Send a first message",checklistPalette:"Open the command palette",density:"Density",densityComfortable:"Comfortable",densityCompact:"Compact",fontScale:"Text size",contrast:"Contrast",contrastNormal:"Normal",contrastHigh:"High",rightPanelTitle:"Panel",rightClose:"Close panel",rightTabs:"Panel sections",resizePanel:"Resize panel",tabActivity:"Activity",tabApproval:"Approval",tabCheckpoint:"Checkpoint",tabBrowser:"Browser",edgeTipActivity:"Activity: what the helper is doing",edgeTipApproval:"Approval: cards waiting for you",edgeTipCheckpoint:"Checkpoint: restore points",edgeTipBrowser:"Browser: watch the agent browse",activityHelper:"Background helper",activityApprovals:"Approvals waiting",activityHint:"The helper only checks in the background when you turn it on. Risky actions still wait for your approval.",activityOpenSettings:"Helper settings",activityOn:"Helper watching",activityOff:"Helper resting",activityAttention:"Approval waiting",approvalPaneHint:"Approval cards live with the chat so the request and its context stay together.",approvalJump:"Review approval cards",approvalNone:"No approval is waiting.",approvalSome:"{count} approval card(s) waiting for you.",browserPaneHint:"No page is shown here yet. Open the browser to watch pages MotherShip visits; closing it returns here.",browserJump:"Open browser",checkpointConnectAction:"Connect this machine",shortcutsTitle:"Keyboard shortcuts",shortcutsClose:"Close shortcuts",shortcutPalette:"Command palette and global search",shortcutHelp:"This shortcut list",shortcutSidebar:"Pin or auto-collapse the sidebar",shortcutViews:"Chat, Workspace, Artifacts, Roles, Settings",shortcutEsc:"Close palette, panel, or dialog",shortcutEnter:"Send chat; Ctrl/⌘ Enter builds with approval",undo:"Undo",projectManage:"Manage projects",approvalHow:"How approval works",advancedRequestCard:"Advanced: request a card manually",emptyApprovals:"No approval cards yet.",emptyApprovalsAction:"Request one",emptyMemory:"No saved memory yet.",emptyMemoryAction:"Save a memory",emptySessions:"No saved sessions yet.",emptySessionsAction:"Start a chat",uxApplied:"Appearance updated.",layoutReset:"Panel layout reset.",checklistShortConnect:"Connect",checklistShortProject:"Project",checklistShortOrganism:"Helper",checklistShortChat:"First message",checklistShortPalette:"Palette",checklistCollapse:"Collapse getting started",checklistExpand:"Expand getting started",railSummaryAria:"Session, memory, helper and approvals",railSession:"Session",railMemory:"Memory",railNextTitle:"Next step",railNextConnect:"Nothing is connected yet, so chat stays a labelled preview on this page.",railNextApproval:"An approval card is waiting for your decision.",railNextChat:"Connected and clear. Ask for something, or plan a task together.",railNextChatAction:"Write a message",railSavedSessions:"{count} saved session(s)",railMessages:"{count} message(s) here",railMemorySaved:"{count} saved",railMemoryNone:"None saved yet",railMemoryPreview:"Connect to load saved memory",railHelperOnSub:"Watching in the background",railHelperOffSub:"Nothing runs in the background",railApprovalNoneSub:"Nothing waiting",railApprovalSomeSub:"Needs your decision",railConnection:"Connection",railConnected:"Connected locally",railNotConnected:"Preview, not connected",railDrawer:"Drawer",railDrawerOpen:"Open",railDrawerClosed:"Closed",railCheckpointSummary:"{project} · {count} checkpoint(s)",railCheckpointNone:"{project} · no checkpoints yet",checklistDone:"All set. MotherShip is ready.",updateAvailableTitle:"Update available",updateOpenRelease:"Open release",updateLater:"Later",updateCloseAria:"Close update",settingsMemory:"Memory & persona",activityLast:"Last activity",
   browse:"Browse…",
   folderUp:"Up one folder",
   closePicker:"Close folder picker",
   folders:"Folders",
   folderEmpty:"No subfolders here.",
   useFolder:"Use this folder",
   hiddenFolders:"Show hidden folders",
   settingsGroupMemory:"Memory & persona",
   settingsGroupExperimental:"Experimental",
   settingsGroupConnectors:"Connected apps",
   settingsGroupMcp:"Extra tools",
   settingsGroupChannels:"Chat apps",
   settingsGroupSenses:"Voice & senses",
   settingsSearch:"Search settings",
   settingsSections:"Settings sections",
   settingsGroupGeneral:"General",
   settingsNoMatch:"No setting matches that search.",
   closeProofPanel:"Close proof panel",
   closeWord:"Close",
   settingsExperimental:"Experimental features: what is actually running",
   settingsConnectors:"Connected apps",settingsMcp:"Extra tools you plug in",
   settingsEgress:"Websites the agent browser may contact",
   settingsSkills:"Saved browser routines",
   settingsChannels:"Chat channels",
   settingsSenses:"Seeing and hearing: free backup models, always labelled",
   theme:"Theme",logoMotion:"Logo animation",
   manualToken:"Manual token fallback",connect:"Connect",
   customConnector:"Advanced: add your own connector (custom connector)",
   egressDecisions:"Recent decisions about website contact (egress decisions)",
   
   preview:"Preview",
   localToken:"Local token",
   manualFallbackOnly:"Manual fallback only",
   wizardChannelsTitle:"Chat channels",
   wizardChannelsHint:"Chat channels start OFF; each needs its allowlist plus secrets first.",
   wizardOrganismTitle:"Keep watch between chats?",
   wizardOrganismHint:"MotherShip can quietly check for things worth your attention between chats, on this computer only, sending nothing by itself. Risky actions still need your approval. This starts OFF; change it any time in Settings, Background helper.",
   wizardOrganismOn:"Turn on background helper",
   wizardOrganismOff:"Keep it off",
   chatTitle:"Chat",
   exampleApprovalCard:"Example approval card",
   exampleApprovalHint:"You did not ask for this, it is only an example. In " +
    "the live app, approval cards appear only for actions " +
    "you requested, show the exact detail, work once, and " +
    "expire.",
   exampleAction:"Action: send email",
   exampleTo:"To: team@example.com (sample detail)",
   exampleSubject:"Subject: Summary",
   approveSample:"Approve (sample)",
   denySample:"Deny (sample)",
   approvalCards:"Approval cards",
   checkpointTitle:"Checkpoints",
   checkpointOpen:"Open checkpoints",
   checkpointOpenTip:"Checkpoints",
   checkpointClose:"Close checkpoints",
   checkpointConfirmTitle:"Roll back this project?",
   checkpointConfirmCancel:"Cancel",
   checkpointConfirmGo:"Roll back",
   checkpointHint:"Rewind the active project. Restore always asks first.",
   checkpointLabelPh:"Snapshot label (optional)",
   checkpointLabelAria:"Snapshot label",
   checkpointSnapshot:"Snapshot",
   checkpointRefresh:"Refresh",
   checkpointConnect:"Connect the local app and open a project " +
    "to see its checkpoint timeline.",
   decisionLiveHint:"Request an approval card for an action. Cards show " +
    "the exact scope, work once, and expire in five " +
    "minutes. Connected, approving runs the exact held " +
    "action once on this machine and records the outcome; " +
    "rejecting runs nothing. In preview mode the card is a " +
    "local simulation and nothing leaves this page.",
   actionLabel:"Action",
   detailLabel:"Detail",
   scopeLabel:"Scope",
   decisionActionPh:"e.g. Send email",
   decisionDetailPh:"e.g. To team@example.com, Summary",
   decisionScopePh:"e.g. email:send",
   requestApprovalCard:"Request approval card",
   requestApprovalCardTip:"Request approval card (single-use, expiring)",
   discussTitle:"Discuss first, then choose what runs",
   discussHint:"Chat through an idea here; nothing runs while you " +
    "discuss. When options appear, Prefer this only " +
    "records your choice. Run in background (Gas) starts " +
    "that option as a background task, with the same " +
    "approval rules as chat. Progress and the final report " +
    "come back to this card and to chat.",
   discussPlaceholder:"Brainstorm topic, e.g. plan my launch week",
   discussionTopic:"Discussion topic",
   discuss:"Discuss",
   discussTip:"Discuss (executes nothing)",
   conversation:"Conversation",
   suggestedMessages:"Suggested messages",
   chatGreeting:"Hello. Ask me anything, when I state a fact, I show " +
    "the exact line it came from.",
   chatSessionsTitle:"Chat sessions",
   chatSessionsHint:"Saved on this machine. Reloading keeps the " +
    "conversation; pick a session to resume it.",
   chatSessionNew:"New chat",
   chatSessionNewAria:"Start a new chat session",
   chatSessionNewTip:"Start a fresh conversation; this one stays saved",
   chatSessionListAria:"Saved chat sessions",
   sampleProofLine:"Sample line, proof-carrying memory is not live in " +
    "this preview",
   attachTextFiles:"Attach text files",
   attachTip:"Attach text files (max 5)",
   attach:"Attach",
   attachHint:"Max 5 text files, sent as fenced data. PDF/image " +
    "attach is not wired: raw pixels bypass the text " +
    "redactor, so secret screenshots need transcript plus " +
    "redaction or explicit approval.",
   composerPlaceholder:"Type a message…",
   messageLabel:"Message",
   composerKeysHint:"Enter sends, Ctrl+Enter builds with approval, " +
    "Shift+Enter adds a new line.",
   voiceNote:"Voice note",
   voiceNoteTip:"Voice note (tap to talk)",
   send:"Send",
   typeMessageFirst:"Type a message first",
   stop:"Stop",
   modelLabel:"Model",
   modelTip:"Model from connected key",
   effortLabel:"Effort",
   effortTip:"How hard MotherShip thinks before answering",
   modeLabel:"Mode",
   modeTip:"Chat only, plan only, or build with your approval",
   fleetTitle:"Fleet: MotherShip, Drone, Wingman",fleetShort:"Fleet",
   fleetMotherShipSeg:"captain, Savant brain, one door.",
   fleetDroneSeg:"background task, automatic, one-shot, hands back and " +
    "is gone.",
   fleetWingmanSeg:"persistent lane you create, only if you want a team.",
   wingmanName:"Wingman name",
   wingmanRolePh:"Role (optional)",
   wingmanRole:"Wingman role",
   wingmanPin:"Wingman key pin",
   captainKey:"Captain key",
   byokPin:"BYOK pin",
   createWingman:"Create Wingman",
   createWingmanTip:"Create Wingman (persistent lane)",
   fleetPromptPh:"Task for a Drone, or pick a Wingman below",
   fleetPromptAria:"Drone or Wingman task",
   runDrone:"Run Drone",
   runDroneTip:"Run Drone (one-shot background task)",
   globalStop:"Global stop",
   globalStopTip:"Global stop: halt Drone and Wingman lanes",
   resume:"Resume",
   resumeTip:"Resume fleet lanes",
   alwaysAllowTitle:"Always-allow rules",
   alwaysAllowHint:"Rules you granted with \"Always allow\" on an approval " +
    "card. They persist on this machine until you revoke " +
    "them here; irreversible, spending, and public actions " +
    "can never be always-allowed.",
   alwaysAllowConnect:"Connect the local app to see and revoke always-allow " +
    "rules.",
   refreshRules:"Refresh rules",
   approvalHistoryTitle:"Approval history",
   approvalHistoryHint:"Every approval card on this machine, pending and " +
    "resolved, newest first. Single-use: a resolved card " +
    "can never approve a different action.",
   approvalHistoryConnect:"Connect the local app to see approval history.",
   refreshHistory:"Refresh history",
   ideFrameHint:"Workspace IDE runs inside MotherShip; chat, status " +
    "and token stay alive.",
   expand:"Expand",
   openFullPage:"Open full page",
   recorded:"Recorded",
   ideFrameTitle:"Workspace IDE",
   filesTitle:"Files",
   previewNotConnected:"Preview, not connected",
   filesSampleHint:"Sample files, preview only: this card hides once " +
    "connected, when real files live in the Workspace IDE " +
    "above. Tap a file to open it in the sample editor.",
   editorStateUnmodified:"sample file, unmodified",
   demoPreview:"Demo preview",
   editorSampleHint:"Sample editor, preview only: this card hides once " +
    "connected. Propose change shows a local diff. Nothing " +
    "is written or saved anywhere.",
   editorAria:"Editor",
   proposeChange:"Propose change",
   proposeChangeTip:"Propose change (approval first)",
   revert:"Revert",
   revertTip:"Revert editor buffer",
   terminalTitle:"Terminal (advanced)",
   terminalSampleHint:"Sample terminal, preview only: this card hides once " +
    "connected, and commands here run nothing. For power " +
    "users; everything real is also available as buttons " +
    "elsewhere.",
   terminalOutput:"Terminal output",
   terminalCommand:"Terminal command",
   runCommand:"Run command",
   run:"Run",
   artifactsTitle:"Artifacts",
   titleLabel:"Title",
   artifactPathLabel:"File path on this machine",
   registerArtifact:"Register artifact (hash-pin)",
   registerArtifactTip:"Register artifact (hash-pin, verified byte-for-byte)",
   rolesTitle:"Team and shared notes",
   liveStateTitle:"Live state",
   demoRun:"Run local simulation",
   demoRunTip:"Run local simulation (sample only)",
   recordedNotSteps:"Recorded, not steps.",
   proactiveTitle:"Background helper",
   modulesTitle:"Custom apps",modulesExampleTitle:"Example office app",modulesExampleHint:"Sample only: invoices, stock, customers behind the gate. Connect the local app to see your installed custom apps.",moduleFloatPanel:"Custom app panel",moduleFloatMin:"Minimize custom app",moduleFloatDock:"Minimize to dock",moduleFloatClose:"Close custom app",closeTip:"Close",floatMin:"Minimize panel",floatDock:"Minimize to dock",floatRestore:"Restore panel",floatClose:"Close panel",floatResize:"Resize panel",advancedRegister:"Advanced: register manually",
   modulesHint:"Clean apps behind the MotherShip gate. Destructive actions always ask you first; lessons stay candidates until you promote them.",
   modulesConnect:"Connect the local app to see installed custom apps.",
   modulesEmpty:"No custom apps installed yet.",
   moduleOutcomes:"{success} success · {failure} failure · {correction} corrections",
   moduleOpenPanel:"Open panel",
   modulePanelTitle:"{label} panel",
   moduleInstallTitle:"Install a custom app",
   moduleInstallHint:"Paste the app manifest (mothership-module.json). Nothing is installed until you review the exact permissions and press Install.",
   moduleManifestLabel:"App manifest (JSON)",
   moduleYourNameLabel:"Your name (who consents)",
   modulePreviewBtn:"Review permissions",
   moduleInstallBtn:"Install with these permissions",
   moduleConsentRead:"Agent may read: {list}",
   moduleConsentWrite:"Agent may write: {list}",
   moduleConsentHuman:"Human only: {list}",
   moduleConsentOrigin:"Panel origin: {origin}",
   moduleConsentHash:"Consent hash: {hash}",
   moduleProbeWarning:"Check: {warning}",
   modulePreviewFailed:"Could not review that manifest: {error}",
   moduleInstalled:"{label} installed. Reload this page to show its panel here.",
   moduleReloadBtn:"Reload page",
   moduleInstallFailed:"Install failed: {error}",
   moduleNameFirst:"Write your name first, consent needs a named human.",
   lessonCandidate:"Lesson candidate",
   lessonPromoted:"Active lesson",
   tickNow:"Check now",
   tickNowTip:"Check now, once",
   wizardUseTitle:"Choose what MotherShip may use",
   wizardUseHint:"Each service shows exactly what it may see and where it connects, before you turn anything on. Sending, spending, or changing things is always a separate choice you make yourself. Nothing is on yet.",
   wizardUseTech:"This is connector consent: the scopes (what it may do) and hosts (where it connects) for each connector.",
   wizardReviewTitle:"Review, chat channels, background helper",
   wizardReviewHint:"What you allowed so far, then two last choices: chat channels and the background helper. Both start OFF.",
   technicalDetail:"Technical detail",
   helperTech:"Internally this is the proactive daemon: each check is a tick, and Stop now is its kill switch. Stopping is instant and stays stopped until you allow it again.",
   refreshSurfaces:"Refresh",
   goalsTitle:"Goals and tracking",
   goalsConnect:"Connect the local app to use real goals. Progress " +
    "and finishing a goal need proof you can check.",
   goalTitleLabel:"Goal title",
   evidenceSourceLabel:"Evidence source text (pinned by you)",
   verbatimQuoteLabel:"Verbatim quote from that source",
   createGoal:"Create goal with proof",
   createGoalTip:"Create goal with proof (verbatim evidence)",
   ideasTitle:"Ideas",
   ideasConnect:"Connect the local app to use real ideas. Saving " +
    "runs nothing; acting or dismissing is always your tap.",
   ideaTitleLabel:"Idea title",
   summaryLabel:"Summary",
   saveIdea:"Save idea",
   saveIdeaTip:"Save idea (executes nothing)",
   feedTitle:"Feed",
   feedPromptLabel:"Feed prompt",
   topicsLabel:"Topics (comma separated)",
   saveFeedPrompt:"Save feed prompt (daily)",
   unitTitleLabel:"Unit title",
   unitBodyLabel:"Unit body",
   verbatimQuoteUnitLabel:"Verbatim quote supporting title and body",
   publishUnit:"Publish unit with citation",
   publishUnitTip:"Publish unit with citation (verbatim source)",
   blackboardTitle:"Shared notes",
   blackboardHint:"Notes the team shares. Tap one to see its " +
    "exact proof.",
   verbatimEvidenceTitle:"Verbatim evidence",
   eventStreamTitle:"Event stream",
   eventHint:"Real server events only (settings, permissions, " +
    "key names, approval cards), in order. Nothing here is " +
    "simulated progress.",
   recordedEvents:"Recorded server events",
   newEvents:"↓ new events",
   previewSettings:"Preview settings",
   manualTokenHint:"You normally never need this. It is a backup way to " +
    "connect this page to the app on this computer by " +
    "pasting a code (a local token) by hand.",
   logoAuto:"Auto (follow system)",
   logoOn:"On (always animate)",
   logoOff:"Off (static logo)",
   logoMotionHint:"Auto follows your system reduced-motion setting. On " +
    "always animates the header logo, even when system " +
    "animation effects are off.",
   memoryHintStatic:"Memories you save here are brought back automatically " +
    "when you chat. They live here, out of the chatbox.",
   memoryPlaceholder:"Save a memory for recall…",
   memoryAria:"Memory to save",
   remember:"Remember",
   rememberTip:"Save memory for recall",
   memoryRecallTail:". Saved memories are brought back automatically when " +
    "you chat.",
   editPersona:"Edit persona",
   nameLabel:"Name",
   vibeLabel:"Vibe",
   toneLabel:"Tone",
   languageLabel:"Language",
   personaLangPlaceholder:"en or id",
   savePersona:"Save persona",
   savePersonaTip:"Save persona on this machine",
   experimentalHint:"These start switched OFF. Turning one on above " +
    "records your choice, but it only actually runs when a " +
    "real provider behind it exists (its effective state). " +
    "Turning a switch off stops it immediately. Full " +
    "warnings are in docs/EXPERIMENTAL-FEATURES.md.",
   experimentalPreview:"Open MotherShip on this computer to see which of " +
    "these can really run. In preview every experimental " +
    "feature is OFF and nothing runs.",
   demoConnectors:"Demo apps",
   customConnectorHint:"There is no build button here and no command-line " +
    "builder for connectors (no CLI connector builder) " +
    "today: your own connectors are built through the " +
    "library API only. Draft it, pass a safety check " +
    "(quarantine), pass a practice test (mock test), then " +
    "your approval. Once active on this computer, your " +
    "connector appears in the list above and can be turned " +
    "off here.",
   mcpRefresh:"Refresh extra tools list",
   mcpHint:"Extra tools MotherShip can use. Built-in "+
    "ones cannot be changed. Your own can be tested, "+
    "switched on or off, or removed here. A tool runs "+
    "only when you ask in chat and approve the exact "+
    "request first on an approval card.",
   mcpPreview:"Preview: open MotherShip on this computer "+
    "to see the built-in extra tools and your own. "+
    "Nothing is listed, tested, or stored here.",
   mcpNameAria:"Name for your extra tool",
   mcpTransportAria:"How the extra tool connects",
   mcpTargetPlaceholder:"Program to run, or web address (command for stdio, " +
    "URL for http)",
   mcpTargetAria:"Program to run or web address for your extra tool",
   mcpBearerPlaceholder:"Optional, http only: name of the environment variable holding its token (never the token itself)",
   mcpBearerAria:"Optional for http: name of the environment variable holding the token, never the token itself (bearer_env)",
   projectActive:"Active project",
   projectSwitchTip:"Switch project: files, editor, terminal and approval cards follow the active project",
   projectNone:"No project",
   projectAdd:"Add project",
   projectAddTip:"Add project folder",
   projectRemoveAria:"Remove active project from switcher",
   projectRemoveTip:"Remove active project (files stay on disk)",
   projectCloseAria:"Close add project",
   closeTip:"Close",
   projectHint:"A project is one folder on this machine. Files, editor and terminal stay confined inside the active project folder; switching never restarts MotherShip and the active project is remembered across reloads and restarts.",
   projectFolderPath:"Folder path",
   projectPathPlaceholder:"path/to/my-app",
   projectPathAria:"Project folder path",
   projectNameLabel:"Name (optional)",
   projectNamePlaceholder:"Defaults to the folder name",
   projectNameAria:"Project name",
   projectAddAria:"Add this project folder",
   mcpAdd:"Add your own extra tool",
   egressRefresh:"Refresh website rules (browser egress policy)",
   egressRefreshTip:"Refresh website rules (egress rules)",
   egressHint:"When the agent uses the browser, these rules decide " +
    "per website (host) and action type (method): allow " +
    "means it may go ahead without asking you for that " +
    "website and action, deny means it is refused even if " +
    "you would approve, and the default is to ask you " +
    "first. When you take over the browser yourself, that " +
    "is recorded, never blocked.",
   egressDefaultLabel:"Default when the agent wants to contact a website",
   egressDefaultAria:"Default for website contact (egress default)",
   egressAskOption:"ask me first (approval)",
   egressDenyOption:"refuse (deny)",
   pageEgressTitle:"Also check requests the page itself makes (page " +
    "egress interception)",
   pageEgressHint:"Experimental, starts switched OFF. When on, your deny " +
    "rules and the private-address guard also block " +
    "requests a web page makes on its own (extra files it " +
    "loads, data calls, form posts, redirects, background " +
    "worker calls: subresources, fetch, form posts, " +
    "redirects, worker fetches) before they reach the " +
    "network. The default above is not applied to those " +
    "page requests (subresources). Honest limits: in " +
    "deny-list mode WebSocket, service-worker and WebRTC " +
    "traffic is not intercepted (egress), and DNS " +
    "answers are not pinned to the address first " +
    "checked, so a hostname that later points to a " +
    "private address (rebinding) is judged by its name " +
    "only. Pinned mode additionally launches the " +
    "browser behind a local proxy that checks the " +
    "address once and connects only to that checked " +
    "address (DNS pinning), so rebinding cannot move " +
    "the connection; it needs a browser MotherShip " +
    "launches (not an attached one), local pages will " +
    "not load, and switching it on while the browser " +
    "runs needs a browser restart.",
   pageEgressOffOption:"off",
   pageEgressDenyOption:"check page requests (deny list)",
   pageEgressPinnedOption:"check and pin addresses (pinned, restart browser)",
   egressEffectAria:"What the rule does (rule effect)",
   egressDenyRule:"deny (refuse)",
   egressAllowRule:"allow (let through)",
   egressHostPlaceholder:"website, e.g. example.com or *.example.com (host " +
    "pattern)",
   egressHostAria:"Website the rule applies to (host pattern)",
   egressGetLabel:"GET (just look)",
   egressInteractLabel:"INTERACT (click, type, send)",
   egressAdd:"Add website rule (egress rule)",
   skillsRefresh:"Refresh saved browser routines (browser skills)",
   skillsRefreshTip:"Refresh routine list (skill list)",
   skillsHint:"A skill is a saved list of browser steps, like a " +
    "recipe MotherShip can repeat. New skills start " +
    "switched off (born disabled): switching one on locks " +
    "in a fingerprint of exactly what you approved (the " +
    "descriptor hash), and editing a skill switches it off " +
    "again until you re-approve it. Every step still goes " +
    "through the same checks as a direct agent action " +
    "(your takeover, approval cards, and the website rules " +
    "above), so a skill cannot bypass them. Running one " +
    "also needs experimental browser control switched ON.",
   skillsPreview:"Preview: open MotherShip on this computer to see " +
    "saved browser routines (browser skills). Nothing is " +
    "listed, run, or stored here.",
   skillNamePlaceholder:"name, e.g. check-orders",
   skillNameAria:"Skill name",
   skillDescPlaceholder:"What this routine does",
   skillDescAria:"Skill description",
   skillHostsPlaceholder:"Websites it may use, comma separated, empty = none " +
    "(scope hosts)",
   skillHostsAria:"Websites this routine may use (skill scope hosts)",
   skillStepsAria:"Skill steps as JSON",
   skillAdd:"Add saved browser routine (browser skill)",
   skillAddTip:"Add browser skill (starts switched off)",
   notBuiltYet:"Chat channels start OFF; allowlist + secrets required",
   sensesHint:"When you send an image, the main model (Savant) reads " +
    "text and images itself, measured 18 Dec 2026. If it " +
    "cannot, a free backup model (Kilo, no key needed) may " +
    "step in. That switch is never silent and never to a " +
    "paid model: the result names the model that actually " +
    "answered. Audio uses a free backup model too, with no " +
    "key. Free models may train on what you send, so treat " +
    "keyless image and audio as not private.",
   secretsTitle:"Secrets in pictures:",
   secretsHint:"images are sent as pictures, so the text secret-hider " +
    "(redactor) cannot clean them. If a screenshot might " +
    "contain a secret, send a written transcript with " +
    "secrets removed, or approve sending the picture " +
    "explicitly, before any pixels go out.",
   costTitle:"Cost and stopping:",
   costHint:"these free backups must cost 0; if a price appears, " +
    "the chain stops. If a provider says slow down (HTTP " +
    "429), MotherShip stops and does not retry or cascade " +
    "to others. If every model fails, it says the sense is " +
    "unavailable instead of faking an answer (fail " +
    "closed).",
   scopeTitle:"Scope:",
   scopeHint:"this is about understanding what you send (text, " +
    "image, audio, video frames, files). Making new media " +
    "(images, speech, video) is not part of the core; it " +
    "is only an optional placeholder slot (seam: a " +
    "settings switch only, no Enable, and no key asked for " +
    "or stored), starts OFF, is not live until a real " +
    "provider is connected, is never required, and every " +
    "generation, send, or publish step asks your approval " +
    "first, because generation spends money. File and PDF " +
    "input is unverified until probed; only one free model " +
    "(nano-omni) claims it.",
   videoTitle:"Video:",
   videoHint:"frames are pulled out on this computer (ffmpeg) and " +
    "each frame is looked at as an image with its " +
    "timestamp labelled; the model does not watch the " +
    "video natively. One extra provider (NIM) is a " +
    "separate opt-in with your own key and is never " +
    "entered after a slow-down (429) stop.",
   techDetails:"Technical details: exact model chain",
   visionChainTitle:"Vision chain:",
   audioChainTitle:"Audio chain:",
   rawSettings:"Advanced: raw settings text (hidden by default)",
   reviewHint:"Review: pending approvals, history and background " +
    "handoffs in one place. Connect the local app to load " +
    "it.",
   proofFrameTitle:"Proof surface",
   drawerHumanStatus:"You are driving this page. Click the screenshot to " +
    "click the page, type below to type into the focused " +
    "field. Your input is not logged; the agent is paused " +
    "until you resume.",
   typeIntoPage:"Type into the page",
   drawerHumanPlaceholder:"Hidden while typing; Enter sends",
   sendToPage:"Send to page",
   enterKey:"Enter key",
   tabKey:"Tab",
   backspaceKey:"Backspace key",
   backspace:"Backspace",
   showLabel:"show",
   dismissMessage:"Dismiss message",
   dismiss:"Dismiss",
   modelDefault:"Default model",
   rollupEvents:"recorded events",
   rollupPending:"approval cards pending",
   rollupLastStatic:"last activity,",
   rollupCostStatic:"cost: not reported",
   rollupTimeStatic:"span time: not reported",
   proactiveStatusStatic:"Connect the local app to see the helper. It only checks on this computer, only speaks up when something changed, and sends nothing anywhere. It stays off until you turn it on.",
   feedStatusStatic:"Connect the local app to use your real feed. Stories appear only with an exact quote from a source you chose; nothing is made up.",
   evidencePlaceholder:"Tap a shared note and its exact proof appears here.",
   techChainA:"Savant takes text+image input natively; Kilo keyless is a fallback sense in this chain and an explicit opt-in brain elsewhere, never a silent switch, never a paid model. The model that actually answered is shown exactly as the response reported it (",
   techChainB:"); when a fallback served, the result carries",
   techChainC:"plus every attempt. Usage cost must be 0 or the chain aborts. HTTP 429 hard-stops the provider, no retry, no cascade. Real/human audio accuracy is unverified (synthetic TTS probe only). NIM opt-in flag:",
   techVisionA:"(durable fallback; no time-limited opportunistic model is registered) →",
   techVisionB:"(router; served model labelled from the response). The durable chain super-vl → nano-omni → openrouter/free is the whole chain, fail-closed. Kilo free lineups rotate, so any free model may become unavailable, that switch is recorded too, never a silent rename.",
   techAudioA:"alone, fail-closed."},
  /* Settings wired detail + choice display labels:
     Indonesian here, English falls back to SETTINGS
     (one English owner, stored values never change). */
  wired:{},
  choices:{},
  /* Dynamic common messages / IDE shell / connected-
     demo status text, same one I18N owner. */
  msg:{thisComputer:"This computer",recentProjects:"Recent projects",projectCurrentShort:"(current)",projectLoading:"Loading projects…",settingsGroupBrain:"AI assistant",settingsGroupSafety:"Approval & safety",settingsGroupTools:"Tools & senses",settingsGroupDaemon:"Background",moreDetails:"Details",advancedShort:"Advanced",moduleNoPanel:"This app has no panel that can show here. It still runs behind the gate; destructive actions still ask you first.",wizardLaterSummary:"Later ({count}): needs a key or not ready yet",wizardReadyHint:"Ready now. The rest can wait, in Settings.",activityLast:"Last activity",addShort:"Add",errKeyRemovedUnconfirmed:"the app did not confirm the key was removed",errTurnOffUnconfirmed:"the app did not confirm turn-off",errKeyStoredUnconfirmed:"the app did not confirm the key was stored",errEnableUnconfirmed:"server did not confirm enable",errSaveUnconfirmed:"server did not confirm the save",errHealthNotOk:"local app health check is not ok",errMalformedSettings:"malformed settings response; nothing applied",errBadChoice:"settings value for {key} is not a valid choice; nothing applied",errMissingSetting:"settings response is missing {key}; nothing applied",errMalformedConnector:"malformed connector response; nothing applied",errMalformedConsent:"malformed connector consent fields; nothing applied",errMissingConnector:"connector response is missing {name}; nothing applied",errMalformedChannel:"malformed channel response; nothing applied",errMalformedLive:"malformed live state; nothing applied",errMalformedRole:"malformed role state; nothing applied",errMalformedBoard:"malformed blackboard; nothing applied",errMalformedCard:"malformed approval card; nothing applied",errMalformedEvents:"malformed event stream",errProjectsUnavailable:"Projects unavailable: {error}",localProbeChecking:"Checking the local model server...",localProbeModels:" Models listed: {models}",localProbeConnectFirst:"Connect to the local app first, then check again. ({error})",notBuiltYetSuffix:" (not built yet)",telegramIdPlaceholder:"123456789 (your numeric chat id)",connectorEnabledToast:"{label} enabled on this machine",keySavedSuffix:"; key is saved in the locked store",scopesGrantedSuffix:". Permissions granted (scopes): {scopes}",liveHeldSuffix:". No live provider is called yet; this only records your permission on this computer (live held).",frigateRunsSuffix:". Frigate agent runs now execute one capped Savant call per approval on your key.",
   savedMachine:"Saved on this machine.",
   wizardOrganismOnState:"Background helper is ON. MotherShip checks for local changes between prompts; turn it off any time in Settings, Background helper.",
   wizardOrganismOffState:"Background helper is OFF. Nothing checks in the background until you turn it on.",
   wizardOrganismPreviewState:"Preview: this choice is not saved and the background helper stays OFF. Connect the local app to choose for real.",
   chatSessionMeta:"{count} messages · {when}",
   chatSessionActive:"Current session",
   chatSessionResumeAria:"Resume chat session: {title}",
   chatSessionDeleteAria:"Delete chat session: {title}",
   chatSessionDeleteConfirm:"Delete this saved chat session? " +
    "This cannot be undone.",
   chatSessionDeleted:"Chat session deleted.",
   chatSessionDeleteFailed:"Chat session not deleted: {error}",
   chatSessionsEmpty:"No saved sessions yet. Send a message and " +
    "it is saved here.",
   chatSessionsPreview:"Connect the local app to save and resume " +
    "chat sessions.",
   chatSessionsLoadFailed:"Chat sessions unavailable: {error}",
   chatSessionCreateFailed:"New chat session not created: {error}",
   chatSessionResumeFailed:"Chat session not resumed: {error}",
   chatSessionNotSaved:"Reply shown but not saved to the " +
    "session: {error}",
   checkpointNoProject:"No project open. Add a project in the " +
    "header project switcher to use checkpoints.",
   checkpointEmpty:"No checkpoints yet. Snapshot before a big " +
    "change, then rewind here if you need to.",
   checkpointRestore:"Restore",
   checkpointRestoreTip:"Request an approval card to rewind " +
    "the project to this checkpoint; nothing is rewound " +
    "until you approve that card",
   checkpointPreview:"Preview: connect the local app and open " +
    "a project to use checkpoints; nothing is snapshotted " +
    "or rewound here.",
   checkpointSnapshotDone:"Checkpoint saved: {label}",
   checkpointSnapshotFailed:"Snapshot failed: {error}",
   checkpointLoadFailed:"Checkpoint timeline not loaded: {error}",
   checkpointRestoreProposed:"Restore approval card created " +
    "below; nothing is rewound until you approve it.",
   checkpointRestoreFailed:"Restore not requested: {error}",
   checkpointConfirmText:"Rolling back to \"{label}\" overwrites changes made after that checkpoint. A safety checkpoint is taken first, and an approval card is still required before anything is rewound.",
   notSaved:"Not saved: {error}",
   stillSaving:"Still saving the previous change; this one was not " +
    "applied.",
   previewNotSaved:"Preview: not saved, settings reset on reload. Connect " +
    "the local app to persist.",
   safetyGateSaved:"Safety gate saved: default live runs blocked instead " +
    "of silently sending workspace to Savant; code does " +
    "not stay on this machine; --live overrides.",
   notConnectedYet:"Not connected yet. Launch MotherShip from its " +
    "shortcut, or use the manual token fallback in " +
    "Settings.",
   connectedToast:"Connected. Experimental features start OFF.",
   updateAvailableTip:"Update available: v{version}",
   updateDetail:"v{current} to v{latest}. Open the release to download; nothing installs automatically.",
   updateUpToDate:"Already on the latest version (v{version}).",
   updateCheckFailed:"Could not check for updates right now.",
   localProbeTitle:"Check local model",
   localProbeHint:"Asks the local server on this machine for its model list (loopback only). Needs the opt-in above on; while it is off, nothing is contacted.",
   projectFolderMissing:" (folder missing)",
   projectActiveName:"Active project: {name}",
   projectActiveNone:"Active project: none",
   projectSwitchTipName:"Switch project: files, editor, terminal and approval cards follow {name} ({path})",
   projectAddTipEmpty:"Add a project folder to open files, editor and terminal",
   projectError:"Projects: {error}",
   projectSwitched:"Project: {name}. Files, editor and terminal now follow it.",
   projectSwitchFailed:"Switch failed: {error}",
   projectDirtyConfirm:"Unsaved changes in this project. The buffer is kept for this project. Switch anyway?",
   projectBufferRestore:"Unsaved buffer from your last visit to this project. Restore it?",
   projectTabsLabel:"Projects",
   projectTabClose:"Remove {name} from the switcher",
   projectTabDirty:"{name}, unsaved changes",
   projectAdded:"Project added. Switch to it in the header project switcher any time; the active project is remembered across restarts.",
   projectAddFailed:"Add project failed: {error}",
   projectRemoved:"Project removed from the switcher; files on disk were not touched.",
   projectRemoveFailed:"Remove failed: {error}",
   projectRemoveConfirm:"Remove project \"{name}\" from the switcher? Files on disk stay untouched.",
   connectFailed:"Connect failed: {error}",
   connectCodeRefused:"Connect code refused: {error}",
   notChanged:"Not changed: {error}",
   keyNotRemoved:"Key not removed: {error}",
   extraKeySaved:"Saved in the locked store (vault); never shown.",
   extraKeyRemoved:"Removed from the locked store.",
   channelEnabled:"{name} enabled. The channel only goes live with its secrets stored (vault or environment) and a non-empty allowlist; check the status on the card.",
   channelDisabled:"{name} disabled. The channel stops accepting and replying; nothing is connected.",
   previewChannel:"Preview: {name} was not {state}. Nothing changed " +
    "outside this page.",
   connectedWord:"connected",
   disconnectedWord:"disconnected",
   keyRemoved:"{label} key removed from the locked key store " +
    "(vault).",
   connectorOff:"{label} turned off on this machine. Any saved key " +
    "stays in the locked store until you remove it.",
   pasteKeyFirst:"Paste a key first. Enable stores it locked away on " +
    "this computer (encrypted vault) and never shows it.",
   previewPasteKey:"Preview: paste a key first, Enable does nothing " +
    "without one, and no key is stored in this preview.",
   previewNothingEnabled:"Preview: nothing was enabled and no key was stored. " +
    "The key field was cleared.",
   previewTurnedOff:"Preview: turned off on this page only. No key was " +
    "removed from any vault.",
   cardNotResolved:"Card not resolved: {error}",
   cardNotCreated:"Card not created: {error}",
   fillApprovalFirst:"Fill action, detail, and scope first, the card shows " +
    "exactly what would be approved.",
   approvalCardCreated:"Approval card created on this machine: {action} " +
    "(scope {scope}). It works once.",
   sampleCardCreated:"Sample simulation card created locally. Connect the " +
    "local app for a real single-use card.",
   rulesRefreshed:"Rules refreshed.",
   rulesNotLoaded:"Rules not loaded: {error}",
   historyRefreshed:"History refreshed.",
   historyNotLoaded:"History not loaded: {error}",
   previewLoadRules:"Preview: connect the local app to load always-allow " +
    "rules.",
   previewLoadHistory:"Preview: connect the local app to load approval " +
    "history.",
   noAlwaysAllow:"No always-allow rules. Every approval card asks you, " +
    "every time.",
   noApprovalCards:"No approval cards yet. Risky actions will ask here " +
    "first.",
   ruleRevoked:"Always-allow rule revoked. That action asks again.",
   ruleNotRevoked:"Rule not revoked: {error}",
   notReconciled:"Not reconciled: {error}",
   personaPreview:"Preview: open MotherShip on this computer to save the " +
    "persona.",
   personaFillFirst:"Fill at least one persona field first.",
   personaSaved:"Persona saved.",
   personaSavedState:"Persona saved on this machine; chat uses it next " +
    "message.",
   personaNotSaved:"Persona not saved: {error}",
   personaLoaded:"Persona loaded from this machine. Save writes it " +
    "back; chat uses it on the next message.",
   personaStateInitial:"Open MotherShip on this computer to load and save " +
    "this persona here.",
   memoryPreview:"Preview: open MotherShip on this computer to save " +
    "memories.",
   memorySaved:"Memory saved for recall.",
   memorySavedHint:"Memory saved ({id}), {count} stored. Persona:",
   discussPreview:"Preview: connect the local app to discuss for real; " +
    "nothing was executed.",
   discussFailed:"Discuss failed: {error}",
   fleetPreview:"Preview: connect the local app to use the fleet; " +
    "nothing ran.",
   fleetRefused:"Fleet refused: {error}",
   fleetTypeFirst:"Type the task in the fleet prompt first.",
   fleetLabelPreview:"Zero Wingmen by default. Create a persistent lane " +
    "only if you want a team; a Drone is a one-shot task. " +
    "Lanes run one capped report turn on the captain key " +
    "or a BYOK pin, hand back here, and cannot approve " +
    "their own risky actions or edit files/run shell. " +
    "Connect the local app to use the fleet.",
   attachMax:"Attach refused: max 5 files per message.",
   surfacesRefreshed:"Surfaces refreshed.",
   surfacesNotLoaded:"Surfaces not loaded: {error}",
   previewLoadSurfaces:"Preview: connect the local app to load real surfaces.",
   previewSaveSurface:"Preview: connect the local app; nothing was saved.",
   tickFailed:"Tick failed: {error}",
   computerKillOn:"Computer-use kill switch engaged; pending cards burned.",
   computerKillOff:"Computer-use kill switch re-armed.",
   computerKillFailed:"Kill switch failed: {error}",
   previewTick:"Preview: connect the local app to tick the daemon.",
   editorUnsaved:"unsaved sample changes",
   editorNoChanges:"No changes to propose.",
   editorDiffPreview:"Preview: local diff shown above. Nothing was written, " +
    "saved, or sent for approval.",
   artifactsBadgePreview:"Preview",
   artifactsBadgeReal:"Real registry",
   artifactsHintPreview:"Sample artifacts until connected. Connected: the real " +
    "hash-pinned registry on this machine, verified " +
    "byte-for-byte.",
   artifactsHintReal:"Hash-pinned on this machine; verified means the file " +
    "still matches its pin.",
   mcpModePreview:"Preview",
   connectedThisMachine:"Connected · this machine",
   egressPreviewStatus:"Preview: open MotherShip on this computer to see " +
    "these website rules (egress rules). Nothing is listed " +
    "or stored here.",
   egressNoDecisionsPreview:"No decisions to show in preview.",
   voiceOff:"Off",
   voiceListening:"Listening",
   voiceSpeaking:"Speaking",
   voiceThinking:"Thinking",
   voiceStateAria:"Voice state: {state}",
   decisionExpired:"Expired",
   decisionExpiredAria:"This example card has expired",
   decisionExpiresIn:"Expires in {time}",
   decisionExpiresAria:"This example card expires in {minutes} minutes " +
    "{seconds} seconds",
   decisionApprovedPreview:"Preview: approved once on this page only. Nothing was " +
    "sent.",
   decisionDeniedPreview:"Preview: denied. Nothing was sent.",
   decisionExpiredPreview:"Preview: this example card expired. Nothing was sent.",
   reviewNotLoaded:"Review not loaded: {error}",
   notConnectedPlain:"Not connected.",
   notConnectedError:"Not connected: {error}",
   notConnectedPreviewError:"Not connected, preview mode. {error}",
   tokenStaleState:"Not connected: the local server restarted and this " +
    "tab's token is stale. Relaunch MotherShip from its " +
    "shortcut to reconnect.",
   tokenStaleToast:"Local token stale after server restart; relaunch " +
    "MotherShip to reconnect.",
   reconnectingState:"Reconnecting with this tab's saved local token…",
   reconnectingBadge:"Reconnecting to the local MotherShip with this tab's " +
    "saved token…",
   livePollingStopped:"Live polling stopped: the local token was refused " +
    "(401). Reconnect in Settings.",
   livePollingInterrupted:"Live polling interrupted ({error}); retrying in " +
    "{seconds} seconds. Last known state stays on screen, " +
    "it is not live right now.",
   liveStateFailed:"Connected for settings, but live state failed: " +
    "{error}",
   runStateConnected:"Run: {status}. {detail} Role status changes only from " +
    "real server events below.",
   wizardConnectedState:"Connected, settings, consent, live state, and " +
    "approval cards are real on this machine " +
    "(loopback-proven; live held).",
   wizardCheckToken:"Not connected, preview mode. Check the token and " +
    "retry.",
   approvalCardOutcome:"Approval card {status}{scope}. Outcome: {outcome}{tail}",
   scopeRemembered:" and remembered",
   scopeOnce:" once",
   sampleCardOnce:"Sample simulation: card {status} once on this page only. Nothing was sent or executed.",
   attachNotText:"Attach refused: {name} is not a text file. PDF/image attach is not wired yet.",
   attachEmpty:"Attach refused: {name} is empty or unreadable as text.",
   attachTooLong:"Attach refused: {name} is {count} chars, over the 16000 char per-file cap.",
   attachTotalTooLong:"Attach refused: attachments would total {count} chars, over the 32000 char cap.",
   reconciledAs:"Uncertain outcome reconciled as {value}.",
   cardNotResolved:"Card not resolved: {error}",
   memoryNotExplained:"Memory not explained: {error}",
   planCommentsSaved:"Plan comments saved (plan v{version}); the card is still pending your verdict.",
   planCommentsNotSaved:"Plan comments not saved: {error}",
   approvalCardOnce:"Approval card {status} once. Outcome: {outcome}{tail}",
   pageContextReady:"Page context is in the composer. Review it, then Send; nothing was sent yet.",
   mcpTestFailed:"Extra tool test failed (MCP): {status}. No tool was called.",
   mcpTestOk:"Extra tool test ok (MCP){listed}. Review, then enable. No tool was called.",
   mcpToolsListed:": {count} tool(s) listed",
   mcpActionFailed:"Extra tool {action} failed (MCP): {error}",
   toolPermissionUpdated:"Tool permission updated for {tool} (scope).",
   toolPermissionNotChanged:"Tool permission not changed (scope): {error}",
   mcpAddedOff:"Your extra tool was added and starts switched off (custom MCP server, born disabled). Test it to list what it can do, review, then enable; nothing was called.",
   mcpNotAdded:"Extra tool not added (MCP server): {error}",
   mcpListRefreshed:"Extra tools list refreshed (MCP servers).",
   egressRuleRemoved:"Website rule removed (egress rule).",
   egressRuleNotRemoved:"Website rule not removed (egress rule): {error}",
   egressRuleAdded:"Website rule added (egress rule).",
   egressRuleNotAdded:"Website rule not added (egress rule): {error}",
   egressDefaultSet:"Egress default set to {value}.",
   egressDefaultNotChanged:"Egress default not changed: {error}",
   egressModeNotChanged:"Page-request checking not changed (page egress mode): {error}",
   egressListRefreshed:"Website rules refreshed (egress policy).",
   browserDrawerFirst:"Start the browser in the drawer first; nothing ran.",
   skillHeldApproval:"Skill held for approval. Approve the card in Proof, then resume from here.",
   skillRunStatus:"Skill run {status}.",
   skillRunFailed:"Skill run failed: {error}",
   skillActionFailed:"Skill {action} failed: {error}",
   stepsJsonList:"Steps must be a JSON list: {error}",
   stepsNonEmpty:"Steps must be a non-empty JSON list.",
   routineAddedOff:"Browser routine added, starts switched off (born disabled). Review what it may use (scope) and its fingerprint (hash), then enable it.",
   routineNotAdded:"Browser routine not added (browser skill): {error}",
   routineListRefreshed:"Browser routine list refreshed (browser skills).",
   voiceExperimentalOff:"Voice control is experimental and OFF (default). Read the warning and flip this toggle, then tap the mic again; nothing was recorded.",
   micOpening:"Opening microphone… allow access if the browser asks; nothing is recorded until it opens.",
   voiceInputFailed:"Voice input failed: {error}. Nothing was sent.",
   transcribingLocal:"Transcribing locally (keyless)…",
   noSpeechGated:"No speech heard (silence gated locally); draft unchanged, nothing sent.",
   heardLocal:"Heard locally in {seconds}s ({provider}): {text}{tail}",
   heardCommandLike:" (command-like: review carefully; nothing runs without your confirmation)",
   heardReviewSend:" (review, then Send)",
   localTranscriptionFailed:"Local transcription failed: {error}. Nothing was sent.",
   noSpeech15s:"No speech heard in 15s (local VAD); microphone released, nothing sent.",
   voiceOffDiscarded:"Voice off; recording discarded, nothing sent.",
   recordingTooShort:"Recording too short; nothing sent.",
   recordingVad:"Recording for local keyless transcription; pause to finish (local VAD) or tap the mic to stop. Audio stays on this machine. Mic: {mic}.",
   voiceOffMachine:"Voice control is OFF on this machine; nothing was recorded. Flip the experimental voice toggle in Settings first.",
   recordingFailed:"Recording failed; microphone released. Nothing was sent.",
   voiceTurnedOff:"Voice turned off; recording discarded, nothing was transcribed or sent.",
   recordingTapStop:"Recording for local keyless transcription; tap the mic again to stop. Audio stays on this machine. Mic: {mic}.",
   micDenied:"Microphone permission denied; nothing was recorded. Allow the microphone in this site's browser settings, then tap the mic again.",
   micNotFound:"No microphone found; nothing was recorded. Plug in or enable a microphone, then tap the mic again.",
   micUnavailableFallback:"Microphone unavailable ({error}); trying browser speech fallback.",
   noSttProvider:"No local transcription provider and this browser offers no SpeechRecognition; voice input disabled here.{tail}",
   installVoicePack:" Install the local voice pack: {command}",
   seeVoiceStatus:" See Settings voice status.",
   heardBrowserFallback:"Heard via browser speech fallback: {text} (review, then Send; nothing auto-sent)",
   listeningBrowserFallback:"Listening via browser speech fallback; it may send audio to the browser vendor.",
   voiceCouldNotStart:"Voice input could not start: {error}. Nothing was sent.",
   discussWaiting:"Discuss is taking long; still waiting on the same request...",
   choiceRefused:"Choice refused: {error}",
   tickDone:"Tick done: {signals} goal signal(s), {deltas} delta(s).",
   bargeInStopped:"Barge-in: reply stopped{tail}, listening.",
   bargeInTail:" after about {heard} of {total} chars",
   speakingProvider:"Speaking with {provider} (keyless, chunked; tap mic to barge in).",
   speakingBrowser:"Speaking with browser speechSynthesis fallback (keyless browser/OS voice).",
   browserError:"Browser: {error}",
   approvalFailed:"Approval failed: {error}",
   rejectedNothing:"Rejected; nothing was navigated, clicked or typed.",
   takeOverFirst:"Take over first: the agent is driving.",
   connectFirstBrowser:"Connect first: launch MotherShip from its shortcut, then open the Browser drawer and enable control.",
   browserControlEnabled:"Browser control enabled (experimental). Start browser is unlocked; external actions still ask approval.",
   previewBrowserNotEnabled:"Preview: browser control was not enabled. Connect the local app first.",
   startingChromium:"Starting local Chromium (loopback CDP)…",
   typeAddressFirst:"Type an address first.",
   typeSelectorFirst:"Type a selector or visible text.",
   typeTextFirst:"Type some text first.",
   typeSomethingFirst:"Type something first, or use Enter key.",
   previewArtifactNotOpen:"Preview: {name} does not open here; nothing was loaded.",
   rollupLast:"last activity {when}",
   rollupCost:"cost ${amount} · {reported} of {seen} reported",
   rollupCostNone:"cost: not reported",
   rollupSpan:"span time {seconds}s · {reported} of {seen} reported",
   rollupSpanNone:"span time: not reported",
   relJustNow:"just now",
   relSecondsAgo:"{count}s ago",
   relMinutesAgo:"{count}m ago",
   roleSample:"sample",
   roleNoActivity:"no recorded activity yet",
   roleEvents:"{count} recorded event(s) · last {when}",
   roleLastActivity:"Last recorded activity: {summary}",
   roleSampleData:"Sample data, connect for real role activity.",
   evidenceSource:"{evidence}\n, source: {source}{tail}",
   evidenceLiveTail:" (loopback-proven; live held)",
   evidenceSampleTail:" (sample, not live)",
   unknownSource:"unknown",
   proactiveStatusLive:"Daemon {running}, setting {enabled}, ticks {ticks}, last signals {signals}{lastTick}. {label}{error}",
   daemonRunning:"running",
   daemonNotRunning:"not running",
   settingOn:"on",
   settingOff:"off",
   proactiveLastTick:", last tick {time}",
   lastErrorTail:" Last error: {error}",
   feedPromptLive:"Prompt: {prompt} · topics {topics}",
   feedPromptNone:"No feed prompt set yet.",
   feedStatusLive:"{prompt} Edition due: {due} ({reason}). Units need verbatim citations; nothing fabricated.",
   yesWord:"yes",
   noWord:"no",
   noneWord:"none",
   scopesOffered:"What it may do: {scopes}",
   grantedScopes:"Permissions you granted (granted scopes): {scopes}",
   notGrantedScopes:"Not granted: {scopes}",
   grantedUnknown:"Permissions you granted: the app did not report them (no server payload field); check with the settings list on this machine",
   grantedNoneOff:"Permissions you granted: none (not turned on)",
   grantedNonePreview:"Permissions you granted: none (preview, nothing turned on)",
   providerHosts:"Websites it would contact (provider hosts): {hosts}",
   hostsNoneLocal:"none (stays on this computer only)",
   howToSetUp:"How to set up: {setup}",
   folderNoneYet:"Folder: no folder chosen yet; enabling only records your permission (consent), and no folder is picked, read, or written.",
   alsoAllowScope:"Also allow \"{scope}\" (extra permission, off by default; Enable alone allows reading only)",
   channelEnabledPage:"Enabled in this page; connect the local app for the real channel status.",
   channelOffStatus:"OFF (starts disabled): enable, add yourself to the allowlist, and store the channel secrets first.",
   enabledBadge:"enabled",
   offBadge:"off",
   pollingBadge:"polling",
   channelTextOnly:"Text replies only; risky actions still need an approval card in this app.",
   webhookReadyBadge:"webhook ready",
   disableChannelAria:"Disable {name} channel",
   enableChannelAria:"Enable {name} channel",
   disableChannelTip:"Disable {name} channel",
   enableChannelTip:"Enable {name} (allowlist + secrets still required)",
   extraKeySaved:"(saved in locked store)",
   extraKeyNotSaved:"(not saved yet)",
   extraKeyReplacePlaceholder:"Paste to replace it",
   extraKeyPastePlaceholder:"Paste it; stored locked away (encrypted vault)",
   extraKeySaveWord:"Save {label}",
   extraKeySaveAria:"Save {label} in the locked store",
   extraKeyRemoveWord:"Remove",
   extraKeyRemoveAria:"Remove {label} from the locked store",
   extraKeyLabel_slack_signing_secret:"Slack signing secret",
   extraKeyLabel_whatsapp_app_secret:"WhatsApp app secret",
   extraKeyLabel_whatsapp_verify_token:"WhatsApp verify token (you invent it)",
   previewExtraKeysNote:" Its extra secret fields ({fields}) appear there too; nothing is asked for or stored in preview.",
   slackIdPlaceholder:"U0123ABC456 (your Slack user id)",
   whatsappNumberPlaceholder:"+6281234567890 (your number)",
   whatsappPhoneIdPlaceholder:"123456789012345 (from Meta app)",
   disableWord:"Disable",
   enableWord:"Enable",
   seamWiring:"Not connected yet: this is an empty placeholder slot (seam), so there is nothing to turn on here and no key is asked for or stored.",
   consentWiring:"Turning it on records your permission (consent) on this computer.",
   notConnectedYetBadge:"not connected yet",
   customBadge:"custom",
   needsRetestBadge:"needs retest",
   keySavedBadge:"key saved in locked store",
   noKeyBadge:"no key",
   seamNoEnable:"Not available yet: no provider is connected, so there is no Enable and no key to paste.",
   keyReplacePlaceholder:"Key already saved, paste to replace it",
   keyPastePlaceholder:"Paste API key; it is stored locked away (encrypted vault)",
   apiKeyAria:"{label} API key",
   customActivateNote:"Custom connectors activate only through the library-API quarantine test + your approval (no CLI builder); there is no one-tap enable here.",
   turnOffWord:"Turn off",
   turnOffAria:"Turn off {label}",
   enableAria:"Enable {label}",
   removeKey:"Remove key",
   previewPlaceholderNote:"Preview: nothing is turned on or stored, and no key is asked for while this is only a placeholder.",
   previewOnBadge:"preview on",
   previewConsentNote:"Preview: nothing is turned on or stored. Open MotherShip on this computer ({command}) to save keys in the locked key store (vault) and record your permission (consent).",
   keyPastePreviewPlaceholder:"Paste API key (preview: not stored)",
   turnOffPreview:"Turn off (preview)",
   enablePreview:"Enable (preview)",
   customConnectorHelp:"Custom connector from this machine's server payload (quarantine-tested scopes; revoke here, activate via the CLI).",
   rolePlannerDesc:"Breaks goals into steps",
   roleReviewerDesc:"Checks every claim against proof",
   roleCriticDesc:"Argues the other side",
   roleExecutorDesc:"Applies approved diffs only",
   wizardGrantedPreview:"Preview: granted scopes, none. Nothing is enabled, stored, or granted in preview mode.",
   notReportedPayload:"not reported by the server payload",
   enabledWord:"Enabled",
   offWord:"Off",
   grantedRow:"You allowed: {granted} · Websites: {hosts}",
   hostsNoneLocalOnly:"none (local only)",
   grantedBadge:"granted",
   notGrantedBadge:"not granted",
   noConnectorsReported:"No connectors reported by the server.",
   seeProof:"See proof",
   blackboardEmpty:"No blackboard entries yet. Enable a connector or save a setting and it appears here with its verbatim evidence.",
   recordedAction:"Recorded action",
   evKind:"kind: {kind}",
   evAttribution:"attribution: {role}",
   evSeq:"seq #{seq}",
   evTool:"tool: {name}",
   evScope:" · scope {scope}",
   evCost:"cost: ${amount}",
   evSpan:"span time: {seconds}s",
   evProof:"proof: {key} (See proof)",
   eventsEmpty:"No server events yet. Save a setting, enable a connector, or request an approval card and the real event appears here in order.",
   recordedAttribution:" · recorded attribution",
   gapLabel:"{gap} gap",
   gapAria:"{seconds}s after previous event (gap, not work time)",
   gapTip:"{seconds}s gap, not work time",
   activeJustRecorded:"active, just recorded",
   newRecordedEvents:"{count} new recorded events",
   diffSummary:"Diff: {kind} +{additions} -{deletions} lines{unchanged}{truncated}{bom}",
   newFile:"new file",
   existingFile:"existing file",
   diffUnchanged:" (unchanged)",
   diffTruncated:", diff truncated for display",
   diffBom:", existing file has a BOM the proposal does not",
   noLineChanges:"(no line changes)",
   mcpCallSummary:"MCP tool {tool} on {server} (risk {risk}), arguments sha256 {args}..., descriptor sha256 {desc}...",
   proofSummary:"Exact call {hash} · outcome {outcome}{proof}{ledger}{error}",
   proofRequirements:" · Proof {done}/{total} requirements evidenced",
   proofLedger:" · ledger {count} entr{plural} · head {head}",
   pendingWord:"pending",
   singleUseBadge:"single-use",
   sampleSimulationBadge:"sample simulation",
   detailLabel2:"Detail: {detail}",
   scopeBadge:"scope: {scope}",
   statusLabel:"Status: {status}",
   expiresIn:"expires in {time}",
   frozenPlan:"Frozen plan v{version} · hash {hash}{annotations}",
   planAnnotations:" · annotations {hash}",
   commentPlanLine:"Comment on plan line {line}",
   commentThisLine:"Comment on this line",
   savePlanComments:"Save plan comments",
   savePlanCommentsTip:"Save per-line plan comments (card stays pending)",
   approveOnce:"Approve once",
   alwaysAllow:"Always allow",
   rejectWord:"Reject",
   cardsOnceExpire:" (cards work once and expire)",
   sampleEffect:"Sample simulation: approving records nothing outside this page; no live action exists here.",
   simRunning:"Local simulation running (sample only, not a real run, no server or model involved).",
   simulatingSample:"simulating (sample)",
   laneHybrid:"Chat + build",
   lanePlan:"Plan only",
   laneBuild:"Build (asks first)",
   laneDiscuss:"Chat only",
   composerModeHybrid:"Chat + build (asks first)",
   composerModePlan:"Plan only",
   composerModeBuild:"Build (asks first)",
   composerModeDiscuss:"Chat only",
   composerEffortDefault:"Normal thinking",
   composerEffortLow:"Quick answer",
   composerEffortHigh:"Deep thinking",
   composerEffortMax:"Deepest thinking",
   checkpointEmptyAction:"Take the first snapshot",
   checkpointNoProjectAction:"Add a project",
   attachmentBadge:"{name} ({count} chars)",
   removeAttachmentAria:"Remove {name}",
   removeAttachmentTip:"Remove attachment",
   removeWord:"Remove",
   attachmentsReady:"{count} text attachment(s) ready; they are sent as fenced data with the next message.",
   previewReply:"Noted. Connect the local app to chat for real.",
   previewReplyProof:"Preview reply, local only, nothing sent.",
   ruleRow:"rule {id}{expiry}",
   ruleExpires:" · expires {when}",
   ruleNoExpiry:" · no expiry",
   revokeWord:"Revoke",
   historyCard:"{detail} · card {id} · {when}",
   outcomeUncertain:"Outcome uncertain: this card is spent and cannot replay. Reconcile it with evidence of what actually happened.",
   reconcileSucceeded:"Reconcile: it succeeded",
   reconcileFailed:"Reconcile: it failed",
   evidencePrompt:"Evidence of what actually happened (required):",
   copiedWord:"Copied",
   copyFailed:"Copy failed",
   fileProposalLabel:"File proposal: {path} (not saved yet)",
   copyWord:"Copy",
   copyProposalTip:"Copy proposed file content",
   copyCodeTip:"Copy code",
   approvalCardTitle:"Approval card",
   chatCardStatus:"Approval card {id} · {status} · single-use{project}",
   chatCardProject:" · project {name}",
   approveBrowserAction:"Approve browser action",
   approveOnceWrite:"Approve once and write",
   approveOnceRun:"Approve once and run",
   browserRan:"Browser action ran: {name}{url}{title}. Ask in chat to continue from here.",
   browserRanUrl:" on {url}",
   approvedOutcome:"Approved, outcome {outcome}: {error}",
   seeProofShort:"see Proof",
   stillHeldApproval:"Still held for approval; nothing ran.",
   approvedBrowserFailed:"Approved, but the browser action failed: {error}",
   writtenProof:"Written: {path} ({size} bytes, sha256 {hash}...) · recorded in Proof",
   notWritten:"Not written: {error}",
   cardNothingWritten:"Approval card {status}; nothing written",
   diffSummaryChat:"Diff: {kind} +{additions} -{deletions} lines{unchanged}{truncated}{bom}",
   diffTruncatedChat:" (diff truncated for display; approval still writes exactly the proposed content)",
   diffBomChat:" (existing file has a BOM the proposal does not)",
   writeFileTitle:"Write file {path}",
   proposedPath:"proposed path",
   noCardCreated:"No approval card could be created.",
   nothingWrittenTail:" Nothing was written.",
   unavailableWord:"Unavailable",
   noCardUnavailable:"No approval card · action unavailable · nothing written",
   thoughtsLabel:"Thoughts",
   thinkingEllipsis:"Thinking…",
   copyWholeAnswer:"Copy whole answer",
   thoughtFor:"Thought for {elapsed}",
   streamingElapsed:"Streaming… {elapsed}",
   thinkingElapsed:"Thinking… {elapsed}",
   chatFailedHttp:"Chat failed (HTTP {status}). Try again.",
   emptyReplyRetry:"Empty reply from the model; retrying once automatically with a bigger output budget (max {max} tokens)…",
   doneProofFull:"{label} · recalled {count} memories · first token {ms} ms · {persona} · model {model} · effort {effort} (max {max} tokens) · mode {mode}{attached}",
   doneAttached:" · attached {names}",
   doneProof:"{label} · recalled {count} · first token {ms} ms{retry}{truncated}{reasoning}",
   emptyRetried:" · empty reply retried once automatically",
   replyTruncated:" · reply truncated at the output limit",
   reasoningInstead:" · no final answer; reasoning shown instead",
   browserToolStatus:"Browser tool {tool}: {status}{error}",
   stoppedParen:"(stopped)",
   stoppedByYou:"Stopped by you.",
   stoppedAria:"Stopped by you. The partial reply above is all that arrived. A live call that already started may still finish on your key.",
   chatFailedRetry:"Chat failed. Check the local app is running, then retry.",
   nothingCharged:"Nothing was charged.",
   provenanceLine:"Provenance: source {source} · v{version}{relation}",
   whyRemembered:"Why is this remembered",
   whyRememberedTip:"Why is this remembered (source, version, validity)",
   whyWord:"Why",
   provenanceRecorded:"Recorded from {source}, version {version}, valid from {from}{until}{relation}. Chain: {chain}",
   provenanceUntil:" until {when}",
   provenanceNone:"No provenance recorded for this memory (saved while the experimental feature was off).",
   writePlanCommentFirst:"Write a comment on at least one plan line first.",
   reviewTitle:"Review",
   reviewHead:"{pending} pending · {items} item(s){diff}",
   reviewDiff:" · diff: {reason}",
   refreshReview:"Refresh review",
   reviewCmd:" · cmd: {commands}",
   reviewEvidence:" · evidence: {evidence}",
   reviewSnapshot:" · snapshot {hash}",
   approveRunsBrowser:"Approving here runs the exact browser action once.",
   approveAuthorisesOnly:"Approving here only authorises; this card carries no stored action, so approve it where it was raised (chat or drawer) to run it.",
   approveOnceTip:"Approve once (single-use card)",
   revisePlan:"Revise plan",
   revisePlanTip:"Revise: save per-line comments, card stays pending",
   sendBack:"Send back",
   sendBackTip:"Send back (reject this card)",
   reviewEmpty:"Nothing to review yet. Approval cards and background handoffs will appear here.",
   simFinished:"Local simulation finished (sample only). Run: idle, no real run happened.",
   askPagePreview:"Preview: connect the local app and open a page in the browser drawer first; nothing was sent.",
   askPageNoPage:"No page open in the browser drawer yet. Start the browser, open a page, then ask about it.",
   browserPageContext:"[Browser page]\nTitle: {title}\nURL: {url}\nScreenshot: {shot}\n[/Browser page]",
   untitledWord:"(untitled)",
   shotCaptured:"captured in the drawer (not attached)",
   shotNotCaptured:"not captured yet",
   mcpEmpty:"No extra tools reported by the app on this computer yet (no MCP servers). Add your own below.",
   unnamedWord:"unnamed",
   builtinBadge:"Built-in · read-only",
   customWord:"Custom",
   toolsNotListed:"tools not listed yet",
   toolCount:"{count} tool(s)",
   noHash:"no-hash",
   scopeOnMeta:"scope on",
   scopeOffMeta:"scope off",
   descriptorChangedTip:"Descriptor changed since its pin. Review the hash, then re-approve; calls and enabling stay blocked until then.",
   scopeOn:"Scope on",
   scopeOff:"Scope off",
   disableScopeAria:"Disable scope for {tool}",
   enableScopeAria:"Enable scope for {tool}",
   toolWord:"tool",
   pinFirstTip:"Pin the descriptor first (enable or re-approve)",
   leastPrivilegeTip:"Least-privilege scope for this one tool",
   testServerAria:"Test {name}",
   testServerTip:"Test: list tools only, never tools/call",
   disableServerAria:"Disable {name}",
   enableServerAria:"Enable {name}",
   disableServerTip:"Disable this server",
   enableServerTip:"Enable this server",
   reapproveDescriptorsAria:"Re-approve changed descriptors for {name}",
   reapproveDescriptorsTip:"Re-approve: pin the reviewed descriptor hashes; server stays disabled until you enable it",
   removeServerAria:"Remove {name}",
   removeServerTip:"Remove this custom server",
   previewOpenFirst:"Preview: open MotherShip on this computer first; nothing ran.",
   previewAddMcp:"Preview: open MotherShip on this computer to add your own extra tool (custom MCP server); nothing was stored.",
   nameTargetRequired:"Name and {target} are both required.",
   urlWord:"URL",
   commandWord:"command",
   bearerHttpOnly:"Token variable name (bearer_env) is for http servers only; clear it or pick http. Nothing was stored.",
   previewListMcp:"Preview: open MotherShip on this computer to list extra tools (MCP servers).",
   mcpListNotLoaded:"Extra tools list not loaded (MCP servers): {error}",
   egressOnStatus:"Page-request checking is ON (page egress interception): {intercepted}/{total} tabs checked (intercepted), {paused} paused, {continued} continued, {blocked} blocked this session.",
   egressOffStatus:"Page-request checking is OFF (page egress interception): requests pages make on their own are watched in the network list (buffer), not blocked.",
   egressEmpty:"No website rules yet (egress rules). Agent actions follow the default above; add a deny rule to refuse a website outright, or an allow rule to skip its approval card.",
   removeEgressAria:"Remove website rule for {host} (egress rule)",
   removeEgressTip:"Remove this website rule (egress rule)",
   egressNoDecisions:"No egress decisions recorded yet.",
   previewAddEgress:"Preview: open MotherShip on this computer to add a website rule (egress rule); nothing was stored.",
   hostMethodRequired:"Website (host) and at least one action type (method) are required.",
   egressCheckingOn:"Page-request checking ON (page egress interception: deny rules plus private-address guard). Some traffic types are not checked (WebSocket and service-worker egress are not intercepted).{failed}",
   egressTabsRefused:" {count} tab(s) refused checking; see status.",
   egressCheckingOff:"Page-request checking OFF (page egress interception).",
   egressPinnedStatus:"Page-request checking and address pinning are ON (page egress pinned): {intercepted}/{total} tabs checked (intercepted), {blocked} blocked this session; local pin proxy {proxy}.",
   egressProxyLive:"live ({tunnels} tunnels, {refused} destinations refused)",
   egressProxyStarts:"starts at next browser launch (attached browsers are refused)",
   egressProxyKeepsPinning:" The pin proxy from launch keeps pinning until the browser closes.",
   egressPinnedOn:"Page-request checking and address pinning ON (page egress pinned: deny rules, private-address guard, DNS pinned through a local proxy at browser launch; local pages will not load).{failed}",
   computerKillTip:"Stop desktop actions now and burn pending cards",
   computerKillWord:"Kill switch: stop computer use",
   computerRearmTip:"Re-arm after a kill; burned cards stay burned",
   computerRearmWord:"Re-arm",
   organismKillOn:"Background helper stopped",
   organismKillOff:"Background helper allowed again",
   organismKillFailed:"Could not stop the helper: {error}",
   organismKillStatus:" Background helper: {state}{by}.",
   organismKillEngaged:"stopped",
   organismKillClear:"allowed",
   organismKillBy:" by {by}",
   morePendingCards:"+{count} more pending card(s)",
   cardAlreadyDecided:"Card already decided",
   previewListEgress:"Preview: open MotherShip on this computer to list website rules (egress rules).",
   egressNotLoaded:"Website rules not loaded (egress policy): {error}",
   skillsEmpty:"No saved browser routines yet (browser skills). Add one below; it starts switched off (born disabled) until you review and enable it.",
   disabledBadge:"Disabled",
   skillMeta:"{steps} step(s) · tools: {tools} · hosts: {hosts} · sha256:{hash}",
   runSkillAria:"Run skill {name}",
   runSkillTip:"Run this skill step by step through the same approval and egress gates",
   enableSkillFirstTip:"Enable the skill before running it",
   disableSkillTip:"Disable this skill",
   enableSkillTip:"Enable: pin the reviewed descriptor hash",
   reapproveSkillAria:"Re-approve changed descriptor for {name}",
   reapproveSkillTip:"Re-approve: pin the reviewed descriptor; the skill stays disabled until you enable it",
   removeSkillAria:"Remove skill {name}",
   removeSkillTip:"Remove this browser skill",
   skillBrowserNotStarted:"Browser not started: open the browser drawer, start the browser, then run the skill. Nothing ran.",
   runningSkill:"Running skill…",
   skillStepResult:"step {step}: {status}{error}",
   skillHeldStatus:"Held for approval at step {step}. Approve the card in Proof, then press Run again to resume; earlier steps will not re-run. {summary}",
   skillRunSummary:"Run {status}{summary}",
   skillRunFailedStatus:"Run failed: {error}",
   skillRemoved:"Browser skill removed.",
   skillReapproved:"Descriptor re-approved and pinned; the skill stays disabled until you enable it.",
   skillToggled:"Browser skill {state}.",
   previewAddSkill:"Preview: open MotherShip on this computer to add a browser routine (browser skill); nothing was stored.",
   previewListSkills:"Preview: open MotherShip on this computer to list browser routines (browser skills).",
   skillsNotLoaded:"Browser routines not loaded (browser skills): {error}",
   aecUnknown:"mic echo processing unknown",
   aecStatus:"echo cancellation {echo}, noise suppression {noise}, auto gain {gain}{fallback}",
   aecFallback:" (browser rejected AEC constraints, plain audio fallback)",
   onWord:"on",
   stopVoiceNote:"Stop voice note",
   voiceNote:"Voice note",
   voiceNoteTip:"Voice note (tap to talk)",
   discussOptionMeta:"option {kind} · source {source}{preference}{consumed}",
   preferenceRecorded:" · preference recorded",
   gassedTail:" · gassed",
   preferThis:"Prefer this",
   runBackgroundGas:"Run in background (Gas)",
   discussHint:"Prefer this only records your choice. Run in background (Gas) starts that option; approval rules stay the same.",
   backgroundTask:"Background: {label}",
   taskMeta:"status {status} · stage {stage} · progress {progress}%{handoff}",
   handoffTail:" · handoff {id}",
   handoffReport:"Handoff report ({mode}{model})",
   failedLabel:"Failed: {error}",
   handoffChat:"Handoff: {label}\n{answer}",
   handoffProof:"Background handoff report ({mode}) · follow-through options are in the Discuss card",
   discussChatPrefix:"Discuss: {text}",
   discussAnswerProof:"{label} Mode {mode}, options source {source}.",
   fleetByok:" BYOK: {label}",
   fleetLocal:" Local: {label}",
   fleetGlobalStop:" GLOBAL STOP ON.",
   wingmanMeta:"status {status} · pin {pin} · memory {memory} · handoffs {count}",
   handoffMode:"Handoff ({mode}{model})",
   dispatchTaskAbove:"Dispatch task above",
   killSwitch:"Kill switch",
   noWingmen:"No Wingmen. The captain flies solo until you create one.",
   fleetTaskMeta:"status {status} · stage {stage} · progress {progress}% · pin {pin}",
   droneHandoff:"Drone handoff: {prompt}\n{answer}",
   wingmanHandoff:"Wingman handoff: {prompt}\n{answer}",
   fleetHandoffProof:"Fleet handoff report ({mode})",
   diffTooLarge:"(too large to diff in this preview: {before} x {after} lines)",
   discardEdits:"Discard unsaved sample edits to {name}?",
   terminalSampleStatus:"Sample terminal · NeuGI MotherShip · nothing here runs",
   terminalConnected:"Connected (loopback-proven; live held) · run {status} · event seq {seq} · pending approval cards {cards} · blackboard entries {entries}",
   terminalStatusFailed:"Status failed: {error}",
   terminalHelp:"Commands: help · status · roles · clear",
   terminalUnknown:"Unknown command. Try: help",
   sampleTripReport:"Trip report",
   sampleTripDesc:"HTML · sample artifact",
   sampleBudget:"Budget sheet",
   sampleBudgetDesc:"Spreadsheet · sample artifact",
   sampleProofBundle:"Proof bundle",
   sampleProofDesc:"Preview only · no certificates in this page",
   openWord:"Open",
   artifactMeta:"{path} sha256 {hash}… · {size} bytes · {verified}",
   verifiedWord:"verified",
   notVerified:"NOT verified: {reason}",
   changedWord:"changed",
   verifyWord:"Verify",
   artifactsEmpty:"No artifacts registered yet. Register a file below; its hash is pinned, content never uploaded.",
   goalDue:" · due {when}",
   goalProgress:"{count} progress note(s) with proof",
   cancelWord:"Cancel",
   goalsEmpty:"No goals yet. Create one with evidence below; completion will need evidence too.",
   signalsLabel:"Signals: {signals}",
   ideaSource:"{summary} · source {source}",
   actWord:"Act",
   dismissWord:"Dismiss",
   ideasEmpty:"No ideas saved yet.",
   feedUnitMeta:"topics {topics} · citation: “{quote}” ({source})",
   archiveWord:"Archive",
   feedEmpty:"No feed units published yet.",
   effectiveOn:"effective ON",
   effectiveOff:"effective OFF",
   experimentalMeta:"opt-in {optin} (default OFF) · provider {provider}{reason}",
   voiceSettingStatus:"Voice replies setting: {voice}; browser speechSynthesis: {synth}; SpeechRecognition: {recog}.",
   availableWord:"available",
   notOfferedBrowser:"not offered by this browser",
   voicePackStatus:"SWARAI ASR Nano voice pack: {ready} · model {model} · whisper-cli {cli}{next} · speaker {speaker}.",
   readyWord:"ready",
   notReadyWord:"not ready",
   modelVerified:"present, SHA256 verified",
   modelNotVerified:"present, NOT verified against the pin",
   missingWord:"missing",
   cliExecutable:"present, executable",
   cliNotExecutable:"present, not executable",
   nextSteps:" · next: {steps}",
   artifactPinned:"Artifact hash-pinned in the registry.",
   goalCreated:"Goal created with pinned evidence.",
   ideaSaved:"Idea saved. Nothing executed.",
   feedPromptSaved:"Feed prompt saved.",
   feedPublished:"Feed unit published with citation.",
   artifactReverified:"Artifact re-verified.",
   ideaActed:"Idea marked acted; next step recorded, nothing run.",
   ideaDismissed:"Idea dismissed.",
   goalCancelled:"Goal cancelled.",
   goalCancelReason:"cancelled from app UI",
   feedArchived:"Feed unit archived.",
   connectAppFirst:"Connect the local app first",connectShort:"Connect first",
   enableBrowserControl:"Enable",
   browserControlOnSettings:"Settings",
   connectThenEnable:"Connect first, then enable here",
   experimentalAskApproval:"Experimental; external actions ask approval",
   alreadyEnabledSettings:"Already enabled; toggle in Settings",
   badgePreviewConnect:"Preview: connect the local app",
   badgeBornOff:"Experimental \u00b7 OFF",
   badgeOnNotStarted:"Experimental \u00b7 ON",
   badgeTakenOver:"You have taken over, agent paused",
   badgeAgentDriving:"Agent driving, external actions ask approval",
   drawerNotePreview:"Connect the local app first.",
   drawerNoteOff:"External actions ask approval.",
   drawerNoteNotRunning:"Ask the agent to open a page from chat.",
   drawerNoteAgent:"Agent drives from chat.",
   drawerNoteDriving:"You are driving; input is not logged.",
   enableAboveFirst:"Enable browser control above first",
   startBrowserFirst:"Start the browser first",
   takeOverFirstShort:"Take over first",
   unlockTip:"{why} to unlock this control",
   lockedAria:"{label}: {why}",
   addressDrivingAria:"Browser address: you are driving, type a URL and press Enter or Go",
   addressDrivingTip:"You are driving: type a URL, Enter or Go navigates; the agent stays paused (its actions are refused) until you resume",
   resumeAgent:"Resume agent",
   takeOverWord:"Take over",
   screenshotAria:"Browser screenshot: click to click the page",
   screenshotTip:"Click to click the page",
   loadingTail:" · loading",
   blankPage:"Blank page",
   untitledTab:"Untitled tab",
   currentTab:"Current tab: {title}",
   tabLabel:"Tab: {title}",
   switchToTab:"Switch to {title}",
   deleteClosesTab:". Delete closes this tab.",
   closeTab:"Close tab: {title}",
   closeTabShort:"Close tab",
   previewNoBrowser:"Preview: connect the local app; no browser was driven.",
   tabClosed:"Tab closed.",
   newTabOpen:"New tab open. Type an address and Go.",
   approvalNeeded:"Approval needed.",
   approvedActionDone:"Approved external action done.",
   controlLocked:"This control is locked right now."},
  ide:{
   files:{title:"Files: real workspace",
    hint:"Real files live in the Workspace IDE below, inside " +
     "this app: confined folder, save, terminal, LSP. Your " +
     "local token carries over in this tab session only. " +
     "The recorded workspace is a separate labelled " +
     "surface, not the real editor."},
   editor:{title:"Editor: real workspace",
    hint:"The real editor is the Workspace IDE below, inside " +
     "this app: open, edit and save real text files in one " +
     "confined folder, with terminal and Python LSP. Your " +
     "local token carries over in this tab session only."},
   terminal:{title:"Terminal: real workspace",
    hint:"The real allowlisted terminal lives in the Workspace " +
     "IDE below, inside this app, beside the real files and " +
     "editor. Running workspace code there asks a " +
     "single-use approval. Your local token carries over in " +
     "this tab session only."}},
  state:{
   wizConnected:"Connected to the local MotherShip v{version} on this " +
    "machine. Reloading this tab reconnects automatically " +
    "while the token is valid.",
   wizReconnect:"Reconnect",
   wizConnect:"Connect",
   demoBadgeConnected:"Connected locally, loopback only. Settings, vault, " +
    "and consent are real on this machine.",
   demoDetailConnected:"Connected locally, loopback only. Chat stays dummy-labelled until your SubQ key connects; chat channels start OFF.",
   settingsModeConnected:"Connected: settings save on this computer. Chat channels start OFF and each needs its allowlist + secrets. Keys go to the locked key store (encrypted vault) and are never shown. Approvals work in CLI fix; Brain is a safety switch; media generation is a safety switch only.",
   connectorsHintConnected:"Connected: Enable saves the key in "+
    "the locked store on this computer, never shown, "+
    "removable any time, and records your permission. "+
    "Apps that are not ready yet have no Enable button "+
    "and ask for no key.",
   channelsHintConnected:"All three channels are wired and start OFF. Telegram polls with a bot token + chat allowlist; Slack and WhatsApp accept signed webhooks only with their allowlist + secrets stored and your HTTPS tunnel or proxy pointing at the webhook path (docs/CHANNELS.md).",
   rawHintConnected:"This only mirrors the page state; your saved settings " +
    "live on this computer, not in this text. You never " +
    "need to edit this.",
   wiz1Connected:"Connected locally. Chat is dummy-labelled " +
    "until your SubQ key connects; real files, editor and " +
    "terminal are in the Workspace IDE.",
   wiz2Connected:"Connected: each row shows scopes offered and provider " +
    "hosts before Enable. Enable grants read-only by " +
    "default, stores keys in the encrypted vault, and " +
    "records consent; placeholder-host connectors are " +
    "seams only, with no Enable and no key stored.",
   wiz3Connected:"Connected: granted scopes below come from the server payload. Chat channels start OFF and each needs its allowlist + secrets.",
   chatHintConnected:"Chat transport is wired: Snap reflex, persona, and " +
    "memory recall run on this machine; Savant answers on " +
    "your own SubQ key when connected, otherwise replies " +
    "are labelled dummy and no model runs.",
   chatBadgeDummy:"Chat wired: dummy until SubQ key connected",
   chatBadgeLive:"Chat live: Savant on your key",
   chatBadgeDrone:"Drone running in background",
   connectStateConnected:"Connected to NeuGI MotherShip v{version} on this computer. Settings are saved here; keys in the locked store (vault): {keys}. Live state, events, blackboard, and approval cards update from the app on this computer; chat works (labelled dummy until your SubQ key is connected); real files, editor, and terminal are in the Workspace IDE (editor.html); chat channels start OFF (allowlist + secrets each); browser and keyless voice are experimental and start OFF.",
   keysNone:"none",
   wizDemo:"Not connected, preview mode.",
   demoBadgeDemo:"Preview: not connected, nothing here is stored, " +
    "connected, or sent.",
   demoDetailFile:"Opened as a file this page is a labelled preview.",
   demoDetailServer:"Not connected to the local server yet.",
   demoDetailDemo:"Launch MotherShip (or run neugi-mothership desktop) and this page connects automatically, loopback only. Chat stays dummy-labelled until your SubQ key connects; chat channels start OFF.",
   settingsModeDemo:"Preview settings: changes are not saved and keys are not stored. Launch MotherShip from its shortcut, or run neugi-mothership desktop, to connect automatically. Chat channels start OFF once connected (allowlist + secrets each).",
   connectorsHintDemo:"Preview: nothing is turned on and no key "+
    "is stored.",
   channelsHintDemo:"Preview: chat channels are wired in the connected app and start OFF (allowlist + secrets required for each).",
   rawHintDemo:"Preview only; this is not your saved configuration. " +
    "You never need to edit this.",
   wiz1Demo:"Nothing connects here yet. Launch " +
    "MotherShip (or run neugi-mothership desktop) and this " +
    "page connects automatically.",
   wiz2Demo:"Scopes and hosts for review; nothing " +
    "is enabled or stored.",
   wiz3Demo:"No scopes are granted here.",
   chatHintDemo:"Replies here are local previews and nothing " +
    "is sent. Connect the local app and this chat streams " +
    "for real: labelled dummy until your SubQ key is " +
    "connected.",
   chatBadgeDemo:"Preview",
   decisionModeConnected:"Connected, single-use, loopback-proven; live held",
   decisionModeDemo:"Sample simulation, not connected",
   rolesBadgeConnected:"Connected, roles and blackboard below come from the " +
    "local server (loopback-proven; live held)",
   rolesBadgeDemo:"Preview, roles and blackboard are sample data; " +
    "connect the local app for real state",
   liveStateConnected:"Connected, polling the local server every 2 seconds. " +
    "Loopback-proven; live held: settings, consent, vault " +
    "names, events, and approval cards are real on this " +
    "machine; no live provider, model, or channel is " +
    "called.",
   liveStateDemo:"Preview mode, no server state. Connect in Settings " +
    "(or the setup wizard) and this panel polls the local " +
    "server for real events: loopback-proven, live held.",
   runStateDemo:"Run: idle (sample). No run is in progress; the " +
    "simulation button below is local and labelled, never " +
    "a real run.",
   eventStreamDemo:"Preview mode, no server events. Connect to stream " +
    "real events here."},
  notWired:"Not wired yet, cannot be saved",
  labels:{},badges:{},help:{},
  chips:{fillLabel:"Fill composer: ",
   fillTip:"Fills the composer, not sent yet",
   droneTip:"Runs now as a background Drone task; the report returns to this chat",
   browserAsk:"Explain this browser page.",
   browserTail:"What matters on it, what are the risks, "+
    "and what is the next step?",
   starter:[
    {label:"Audit my workspace",
     fill:"Audit my workspace: find the biggest risk, show "+
      "the line evidence, then give the safest fix."},
    {label:"Explain the browser page",
     fill:"Explain the page open in the browser drawer: "+
      "what matters, the risks, and the next step."},
    {label:"Review the latest proof",
     fill:"Review the latest Proof evidence: what is "+
      "pending, what is proven, and what is still missing."},
    {label:"Plan a task",
     fill:"Help plan my next task: break it into small "+
      "steps, order the priorities, and mark what needs "+
      "my approval."}],
   followup:[
    {label:"Show the line evidence",
     fill:"Show the line evidence for the main claim in "+
      "your last answer."},
    {label:"Turn it into a plan",
     fill:"Turn your last answer into an ordered, "+
      "executable step plan."},
    {label:"Run it as a Drone",action:"drone",
     fill:"Run it as a Drone: work on your last answer in "+
      "the background and report back to this chat."}]}}};
/* One lookup for dynamic strings in the same I18N owner:
   msg (toast/status), headings (static shell), state
   (connected/demo paragraphs). {var} slots fill from vars;
   server error text rides in {error} untranslated, labelled
   as the server's own words in the coverage report. */
function uiText(key,vars){
  const dict=I18N[state.settings.language]||I18N.English;
  let text=(dict.msg&&dict.msg[key])||
    (dict.headings&&dict.headings[key])||
    (dict.state&&dict.state[key])||key;
  if(vars)for(const[name,value]of Object.entries(vars))
    text=text.split("{"+name+"}").join(String(value));
  return text;}
/* Re-render connected/demo status paragraphs in the active
   language. Only when Indonesian is chosen or the paragraphs
   were already rewritten by setConnectedLabels/setDemoLabels,
   so the authored English preview copy (with its badges)
   survives untouched until then. */
function applyStateLabels(){
  const lang=state.settings.language;
  if(lang!=="Bahasa Indonesia"&&!stateLabelsApplied)return;
  const set=(sel,key,vars)=>{const el=$(sel);
    if(el)el.textContent=uiText(key,vars);};
  if(localConnected){
    const vars={version:connectedVersion,
      keys:vaultKeys.join(", ")||uiText("keysNone")};
    set("#wizard-connect-state","wizConnected",vars);
    set("#wizard-connect","wizReconnect");
    set("#demo-badge","demoBadgeConnected");
    set("#demo-detail","demoDetailConnected");
    set("#settings-mode","settingsModeConnected");
    set("#connectors-hint","connectorsHintConnected");
    set("#channels-hint","channelsHintConnected");
    set("#raw-config-hint","rawHintConnected");
    set("#wizard-1-copy","wiz1Connected");
    set("#wizard-2-hint","wiz2Connected");
    set("#wizard-3-hint","wiz3Connected");
    set("#chat-hint","chatHintConnected");
    set("#connect-state","connectStateConnected",vars);
    set("#decision-mode","decisionModeConnected");
    set("#roles-badge","rolesBadgeConnected");
    set("#live-state","liveStateConnected");
  }else{
    set("#wizard-connect-state","wizDemo");
    set("#wizard-connect","wizConnect");
    set("#demo-badge","demoBadgeDemo");
    const det=$("#demo-detail");
    if(det)det.textContent=uiText(location.protocol==="file:"
      ?"demoDetailFile":"demoDetailServer")+uiText("demoDetailDemo");
    set("#settings-mode","settingsModeDemo");
    set("#connectors-hint","connectorsHintDemo");
    set("#channels-hint","channelsHintDemo");
    set("#raw-config-hint","rawHintDemo");
    set("#wizard-1-copy","wiz1Demo");
    set("#wizard-2-hint","wiz2Demo");
    set("#wizard-3-hint","wiz3Demo");
    set("#chat-hint","chatHintDemo");
    set("#decision-mode","decisionModeDemo");
    set("#roles-badge","rolesBadgeDemo");
    set("#live-state","liveStateDemo");
    set("#run-state","runStateDemo");
    const stream=$("#event-stream");
    if(stream)stream.innerHTML=
      `<li class="hint">${esc(uiText("eventStreamDemo"))}</li>`;
    const cs=$("#connect-state");
    if(cs&&/^(Not connected\.|Tidak tersambung\.)$/
        .test(cs.textContent.trim()))
      cs.textContent=uiText("notConnectedPlain");
  }
  setChatBadge(chatBadgeKey);
}
function applyLanguage(){
  // The language choice actually changes the UI (C-21): nav,
  // wizard steps, settings labels, and the document language.
  const lang=state.settings.language;
  const dict=I18N[lang]||I18N.English;
  document.documentElement.lang=
    lang==="Bahasa Indonesia"?"id":"en";
  navDict=dict.nav;
  /* Rail labels live in span.nav-text (the old code searched
     for a direct text node, found none, and the rail never
     changed language: audit v0.10.11). Visible text,
     aria-label and tooltip move together via setLabel. */
  $$("nav.thumb button[data-view-link]").forEach(b=>{
    const label=dict.nav[b.dataset.navKey||b.dataset.viewLink];
    if(!label)return;
    const text=b.querySelector(".nav-text");
    if(text)text.textContent=label;
    setLabel(b,label,label);});
  $$("[data-nav-label]").forEach(el=>{
    const label=dict.nav[el.dataset.navLabel];
    if(!label)return;
    const text=[...el.childNodes].find(
      n=>n.nodeType===3&&n.textContent.trim());
    if(text)text.textContent=label;});
  const more=$("#nav-more");
  if(more){const text=more.querySelector(".nav-text");
    if(text)text.textContent=dict.nav.proof;
    setLabel(more,dict.nav.proofSurfaces,
      dict.nav.proofSurfaces);}
  /* Proof surfaces follow the language too (lane F2):
     rail links, the Proof view title/hint/expand. */
  if(dict.proof){
    $$("[data-proof]").forEach(a=>{
      const label=dict.proof.links[a.dataset.proof];
      if(label)a.textContent=label;});
    const pt=$("#proof-title");
    if(pt)pt.textContent=dict.proof.title;
    const ph=$("#proof-hint");
    if(ph)ph.textContent=dict.proof.hint;
    const pe=$("#proof-expand");
    if(pe){pe.textContent=dict.proof.expand;
      pe.dataset.tip=dict.proof.expandTip;}}
  setSidebar(document.body.classList
    .contains("sidebar-collapsed"),false);
  const title=$("#settings-title");
  if(title)title.textContent=dict.settingsTitle;
  /* Settings card headings and main static labels follow the
     language in place (data-i18n keys into dict.headings);
     switching back restores English from the same dict. */
  if(dict.headings)$$("[data-i18n]").forEach(el=>{
    const label=dict.headings[el.dataset.i18n];
    if(label)el.textContent=label;});
  if(dict.headings)$$("[data-i18n-aria]").forEach(el=>{
    const label=dict.headings[el.dataset.i18nAria];
    if(label)el.setAttribute("aria-label",label);});
  /* Same headings dictionary, other human-facing attributes:
     placeholder, tooltip (data-tip) and iframe title move
     with the visible text, never one stale. */
  if(dict.headings)$$("[data-i18n-placeholder]").forEach(el=>{
    const label=dict.headings[el.dataset.i18nPlaceholder];
    if(label)el.setAttribute("placeholder",label);});
  if(dict.headings)$$("[data-i18n-tip]").forEach(el=>{
    const label=dict.headings[el.dataset.i18nTip];
    if(label)el.dataset.tip=label;});
  if(dict.headings)$$("[data-i18n-title]").forEach(el=>{
    const label=dict.headings[el.dataset.i18nTitle];
    if(label)el.setAttribute("title",label);});
  if(lastCheckpointData)renderCheckpoints(lastCheckpointData);
  /* Re-render the settings list here so every caller gets the
     no-reload switch (labels/help/badges), not only the change
     handler. All applyLanguage callers run after SETTINGS is
     defined; renderSettings preserves focus. */
  renderSettings();
  /* Chips follow the language too; dataset mode is set by
     renderChips, so early calls before chips exist skip. */
  const chipHost=$("#chat-chips");
  if(chipHost&&chipHost.dataset.chipsMode==="starter")
    renderStarterChips();
  else if(chipHost&&chipHost.dataset.chipsMode==="followup")
    renderFollowupChips();
  /* Chrome around the views follows the same dictionary:
     skip link, About, Browser, groups, footer, Settings
     card titles, header state. theme.js renders the float
     panels, drawer and palette; it receives these labels
     via dataset + the ms-language event and keeps no
     dictionary of its own. Proof/editor iframe content
     stays English, a labelled boundary (next-dev). */
  const c=dict.chrome;
  if(c){
    const skip=$("#skip-link");
    if(skip)skip.textContent=c.skip;
    const foot=$("#app-footer-text");
    if(foot)foot.textContent=c.footer;
    const aboutOpen=$("#about-open");
    if(aboutOpen)setLabel(aboutOpen,c.aboutAria,c.about);
    const aboutClose=$("#about-close");
    if(aboutClose)setLabel(aboutClose,c.closeAbout,c.close);
    const aboutTitle=$("#about-title");
    if(aboutTitle)aboutTitle.textContent=c.aboutTitle;
    const tag=$(".about-tagline");
    if(tag&&tag.firstChild)
      tag.firstChild.textContent=c.aboutTagline;
    const drawerOpen=$("#drawer-open");
    if(drawerOpen){setLabel(drawerOpen,c.browserAria,
        c.browserTip);
      const lbl=drawerOpen.querySelector(".hdr-icon-label");
      if(lbl)lbl.textContent=c.browser;}
    $$(".surfaces[role='group']").forEach(g=>
      g.setAttribute("aria-label",c.surfaces));
    for(const[key,id]of Object.entries({
      memory:"#settings-memory-title",
      experimental:"#settings-experimental-title",
      connectors:"#settings-connectors-title",
      mcp:"#settings-mcp-title",
      egress:"#settings-egress-title",
      skills:"#settings-skills-title",
      channels:"#settings-channels-title",
      senses:"#settings-senses-title"})){
      const el=$(id);
      if(el&&c.settingsCards[key])
        el.textContent=c.settingsCards[key];}
    document.body.dataset.msConnectedLabel=c.connected;
    document.body.dataset.msPreviewLabel=c.preview;
    const hdr=$("#hdr-state"),sl=$("#status-line");
    if(hdr)hdr.textContent=sl&&sl.classList.contains(
      "connected")?c.connected:c.preview;
    document.dispatchEvent(new CustomEvent("ms-language",
      {detail:{lang:lang,nav:dict.nav,chrome:c,
        proof:dict.proof,frame:dict.frame}}));
    try{localStorage.setItem("ms-language",lang);
      localStorage.setItem("ms-frame",
        JSON.stringify(dict.frame||{}));}catch(e){}
    ["#ide-frame","#proof-frame"].forEach(id=>{
      const f=$(id);
      if(f&&f.contentWindow)f.contentWindow
        .postMessage({type:"ms-frame-language",
          lang:lang,frame:dict.frame||{}},
          location.origin==="null"?"*"
            :location.origin);});}
  /* Dynamic main surfaces follow too: connected/demo status
     paragraphs, IDE mode title/hint, preview renderers,
     artifacts badge/hint, composer + voice labels, persona
     and editor state. Server-rendered lists and iframe
     contents stay as they are (labelled boundary). */
  applyStateLabels();
  const ideHost=$("#view-ide");
  const ideMode=(ideHost&&ideHost.dataset.ideMode)||"files";
  if(dict.ide&&dict.ide[ideMode]){
    const it=$("#ide-title"),ih=$("#ide-hint");
    if(it)it.textContent=dict.ide[ideMode].title;
    if(ih)ih.textContent=dict.ide[ideMode].hint;}
  if(!localConnected){
    if(typeof renderMcpPreview==="function")renderMcpPreview();
    if(typeof renderEgressPreview==="function")
      renderEgressPreview();
    if(typeof renderSkillsPreview==="function")
      renderSkillsPreview();
    const fleetLabel=$("#fleet-label");
    if(fleetLabel)fleetLabel.textContent=
      uiText("fleetLabelPreview");}
  if(typeof renderArtifacts==="function")renderArtifacts();
  if(typeof refreshComposer==="function")refreshComposer();
  if(typeof syncVoicePill==="function")syncVoicePill(true);
  const personaState=$("#persona-state");
  if(personaState)personaState.textContent=uiText(
    personaState.dataset.stateKey||"personaStateInitial");
  const editorState=$("#editor-state");
  if(editorState&&editorState.dataset.stateKey)
    editorState.textContent=uiText(editorState.dataset.stateKey);
  const memoryHint=$("#memory-hint");
  if(memoryHint&&memoryHint.dataset.savedId&&
     memoryHint.firstChild)
    memoryHint.firstChild.textContent=uiText("memorySavedHint",
      {id:memoryHint.dataset.savedId,
       count:memoryHint.dataset.savedCount});
  renderWizard();
  if(typeof renderChatSessions==="function")
    renderChatSessions();
  if(typeof patchRollup==="function")patchRollup();
  if(typeof renderCards==="function")renderCards();
  if(typeof renderBlackboard==="function"&&liveBoard)
    renderBlackboard(liveBoard,localConnected?"live":"demo");
  if(typeof renderDecisions==="function"&&lastDecisions)
    renderDecisions(lastDecisions,lastDecisionsMode);
  if(localConnected){
    if(typeof loadMcpServers==="function")
      loadMcpServers().catch(()=>{});
    if(typeof loadEgress==="function")loadEgress().catch(()=>{});
    if(typeof loadSkills==="function")loadSkills().catch(()=>{});
    if(typeof loadApprovalRules==="function")
      loadApprovalRules().catch(()=>{});
    if(typeof loadApprovalHistory==="function")
      loadApprovalHistory().catch(()=>{});
    if(typeof loadReview==="function")loadReview().catch(()=>{});
    if(typeof loadDiscuss==="function")loadDiscuss().catch(()=>{});
    if(typeof loadFleet==="function")loadFleet().catch(()=>{});}
  if(typeof renderBrowser==="function")renderBrowser();
  if(typeof renderAttachments==="function")renderAttachments();
  if(typeof syncComposerLane==="function")syncComposerLane();
  if(typeof renderSurfaces==="function"&&surfacesData)
    renderSurfaces();
  if(typeof renderProjects==="function")
    renderProjects(lastProjectView);
  if(typeof setProofBadge==="function")
    setProofBadge(proofBadgeCount);
}
/* Wizard follows the language switch too: progress line,
   step titles and its buttons re-render in place. The
   long honest copy stays owned by the connected/preview
   label pair; titles and controls are menu chrome. */
function renderOrganismOptin(){
  const on=!!state.settings.proactive_daemon;
  const st=$("#wizard-organism-state");
  if(st)st.textContent=uiText(!localConnected
    ?"wizardOrganismPreviewState":on
    ?"wizardOrganismOnState":"wizardOrganismOffState");
  const bOn=$("#wizard-organism-on"),bOff=$("#wizard-organism-off");
  if(bOn)bOn.setAttribute("aria-pressed",on?"true":"false");
  if(bOff)bOff.setAttribute("aria-pressed",on?"false":"true");}
function renderWizard(){
  const dict=I18N[state.settings.language]||I18N.English;
  const w=dict.wizardFull;
  if(!w)return;
  let step=1;
  [1,2,3].forEach(i=>{
    const el=$("#wizard-"+i);
    if(el&&!el.hidden)step=i;});
  const prog=$("#wizard-progress");
  if(prog)prog.textContent=dict.wizardStep[0]+step+
    dict.wizardStep[1]+dict.wizard[step];
  const t1=$("#welcome-title");
  if(t1)t1.textContent=w.titles[1];
  const t2=$("#wizard-2-title");
  if(t2)t2.textContent=w.titles[2];
  const t3=$("#wizard-3-title");
  if(t3)t3.textContent=w.titles[3];
  const manual=$("#wizard-1 summary");
  if(manual)manual.textContent=w.manual;
  const setBtn=(sel,text)=>{const b=$(sel);
    if(b)b.textContent=text;};
  setBtn('#wizard-1 [data-wizard="2"]',w.start);
  setBtn('#wizard-1 [data-view-link="chat"]',w.skipChat);
  setBtn('#wizard-2 [data-wizard="1"]',w.back);
  setBtn('#wizard-2 [data-wizard="3"]',w.continue);
  setBtn('#wizard-3 [data-wizard="2"]',w.back);
  setBtn('#wizard-3 [data-view-link="chat"]',w.done);
  renderOrganismOptin();
}
/* Settings wiring honesty, mirroring backend schema:
   wired (language menus, approval CLI fix, web search),
   gate-only (model safety gate, media generation), dead
   (channels/voice: backend refuses saves, render
   disabled). */
const SETTINGS=[
 {key:"language",label:"Language",badge:"Labels, lists, frames",
  help:"App labels, lists, cards, toasts and frame chrome.",
  wired:"Changes labels on this page (menus, Settings "+
   "headings, labels and detail text, wizard steps, chips, "+
   "main chat/settings surfaces), its server-rendered "+
   "lists, cards and toasts, and the static chrome inside "+
   "Proof/Editor frames, immediately, no reload. Chat "+
   "replies, recorded/sample content and text sent by the "+
   "server stay as written. It does not change "+
   "the language replies come in, or where live runs send "+
   "your workspace.",
  kind:"choice",choices:["English","Bahasa Indonesia"]},
 {key:"update_check",label:"Check for updates",kind:"toggle",
  badge:"On by default",
  wired:"The backend asks GitHub for the latest stable "+
   "release metadata when the app opens and once an hour; "+
   "no user or machine identifier is sent, and nothing "+
   "downloads or installs from a check.",
  help:"A down-arrow appears beside the version only when "+
   "a newer stable release exists. Clicking the version "+
   "checks by hand any time, even with this off."},
 {key:"model_provider",label:"Assistant (which AI answers you)",
  help:"Which AI answers you in chat.",kind:"choice",
  badge:"Works as a safety switch",
  wired:"Default is SubQ Savant (reads text and images "+
   "itself). This choice works as a safety switch in CLI "+
   "fix/assist: Kilo keyless is an explicit opt-in live brain "+ 
   "(free router, no key; prompts leave this machine to Kilo, "+ 
   "served model may vary, not private). "+
   "Local model drives app chat to a model server on this "+
   "machine only (loopback) when its opt-in below is on. "+
   "Other API drives chat with your own key (BYOK) "+
   "when its approved provider setup (allowlisted config) "+
   "is complete; otherwise it blocks default live runs "+
   "instead of silently sending your workspace to Savant. "+
   "It does NOT keep code on this machine. --live overrides.",
  choices:["SubQ Savant","Kilo keyless (no key)",
   "Local model","Other API"]},
 {key:"byok_base_url",label:"Other provider address (BYOK base URL)",
  kind:"text",badge:"Used when Other API is the brain",
  wired:"The default is SubQ Savant. With Other API as the "+
   "brain, an approved provider (allowlisted host: OpenAI, "+
   "xAI, DeepSeek, Gemini, Groq, OpenRouter, Mistral, or "+
   "Together) plus model, your key in the locked store "+
   "(vault key), and spending permission (scope) drives "+
   "chat. A typed address outside the approved list "+
   "(allowlist) never receives the key, and incomplete "+
   "setup blocks Savant instead of silently using it.",
  help:"The https address of your own provider. Your key goes in the connector's locked key store (vault), never in this box."},
 {key:"byok_model",label:"Other provider model name (BYOK model)",
  kind:"text",badge:"Used when Other API is the brain",
  wired:"Model name sent to your own provider when Other "+
   "API drives chat; see the provider address above (BYOK "+
   "base URL).",
  help:"Model name at your own provider (BYOK)."},
 {key:"local_model_enabled",
  label:"Local model on this machine (opt-in)",kind:"toggle",
  badge:"Off by default, opt-in",
  wired:"Drives app chat when the brain is Local model, "+
   "this opt-in is on, the loopback address below is valid, "+
   "and a model name is set. Otherwise Local model blocks "+
   "Savant instead of silently using it. CLI live runs "+
   "still block: the local brain is chat-only today.",
  help:"Off by default. On lets chat use a model server "+
   "running on this computer only (Ollama, LM Studio, or "+
   "similar) when the brain above is Local model. Nothing "+
   "is contacted while this is off."},
 {key:"local_model_base_url",
  label:"Local model address (loopback only)",kind:"text",
  badge:"Used when Local model is the brain",
  wired:"The loopback endpoint chat calls when Local model "+
   "drives chat; validated loopback-only at save time and "+
   "again at call time, redirects refused, proxy "+
   "environment ignored. Any non-loopback host is refused.",
  help:"OpenAI-compatible address on this machine only: "+
   "127.0.0.1, localhost, or ::1. Default is Ollama; "+
   "LM Studio is usually http://127.0.0.1:1234/v1."},
 {key:"local_model_model",label:"Local model name",
  kind:"text",badge:"Used when Local model is the brain",
  wired:"Model name sent to your local server when Local "+
   "model drives chat; see the local model address above. "+
   "Use Check local model below to see what the server "+
   "lists.",
  help:"Model name exactly as your local server lists it "+
   "(for example llama3.1). No key is required; an "+
   "optional key goes in the vault as local_model_api_key."},
 {key:"approval_mode",label:"Approvals",
  help:"Sending, deleting, spending, publishing always ask.",
  badge:"Works in CLI fix",
  wired:"Works in CLI fix: ask every time means per edit; "+
   "ask for risky things asks once for the exact change "+
   "plus tests; read-only stops before applying anything. "+
   "--approve overrides one run. Sending, deleting, "+
   "spending, and publishing always ask.",
  kind:"choice",choices:["Ask me every time",
  "Ask for risky things","Read-only without asking"]},
 {key:"channels_enabled",label:"Chat channels",kind:"multi",
  choices:["Telegram","WhatsApp","Slack"],
  badge:"All wired, start OFF; allowlist + secrets each",
  wired:"All three wired and born OFF: Telegram long-polls "+
   "only with a bot token (locked key store (vault), "+
   "telegram connector, send permission, or the "+
   "MOTHERSHIP_TELEGRAM_BOT_TOKEN environment variable) and "+
   "a non-empty chat allowlist below. Slack and WhatsApp "+
   "accept signed webhooks only while ticked here, their "+
   "allowlist names a peer, and the signing secret plus "+
   "token are stored (slack/whatsapp connector, send "+
   "permission, or environment); your own HTTPS tunnel or "+
   "reverse proxy must point at the webhook path in "+
   "docs/CHANNELS.md. Anyone not allowlisted is refused "+
   "with no reply; replies are text only; risky actions "+
   "still need an approval card here.",
  help:"Talk to MotherShip through Telegram, WhatsApp, or "+
   "Slack. All start OFF."},
 {key:"telegram_chat_allowlist",
  label:"Telegram chat allowlist",kind:"text",
  badge:"Required: empty means nobody",
  wired:"Wired: Telegram messages from a chat id not in "+
   "this list are refused with no reply. The bot token "+
   "never goes here (locked key store or environment only).",
  help:"Numeric Telegram chat ids allowed to talk to "+
   "MotherShip, comma separated. Empty means nobody."},
 {key:"slack_allowlist",
  label:"Slack allowlist",kind:"text",
  badge:"Required: empty means nobody",
  wired:"Wired: signed Slack events from a user id not in "+
   "this list are refused with no reply; channel ids "+
   "(C..., D...) in the same list only narrow where those "+
   "users may talk, and a channel id alone lets nobody "+
   "in. The bot token and signing secret never go here "+
   "(locked key store or environment only).",
  help:"Slack user ids allowed to talk to MotherShip, "+
   "comma separated (for example U0123ABC456). Empty "+
   "means nobody."},
 {key:"whatsapp_allowlist",
  label:"WhatsApp allowlist",kind:"text",
  badge:"Required: empty means nobody",
  wired:"Wired: signed WhatsApp messages from a number "+
   "not in this list are refused with no reply. The "+
   "access token, app secret and verify token never go "+
   "here (locked key store or environment only).",
  help:"WhatsApp numbers with country code allowed to "+
   "talk to MotherShip, comma separated. Empty means "+
   "nobody."},
 {key:"whatsapp_phone_number_id",
  label:"WhatsApp phone number id",kind:"text",
  badge:"Required for WhatsApp replies",
  wired:"Wired: WhatsApp replies post to "+
   "graph.facebook.com under this id. It is an "+
   "identifier from your Meta WhatsApp app, not a "+
   "secret; the access token stays in the locked key "+
   "store or environment.",
  help:"Numeric phone number id from your Meta WhatsApp "+
   "app (not the phone number itself)."},
 {key:"fake_ip_hosts",
  label:"Fake-IP hosts (TUN proxy consent)",kind:"text",
  badge:"Starts empty: no consent, refused by default",
  wired:"Wired: only the exact hostnames named here may "+
   "resolve into the fake-IP TUN range 198.18.0.0/15, "+
   "https only, for chat, discuss, fix, Frigate, BYOK, "+
   "Telegram, Slack/WhatsApp replies, MCP and update "+
   "checks. Every other host stays refused, and private, "+
   "loopback or metadata answers stay refused even for a "+
   "named host. CLI fix/assist read this too and accept "+
   "one-run --allow-fake-ip-host HOST flags.",
  help:"Only if your network uses a fake-IP TUN proxy "+
   "(public names resolve to 198.18.x.x) and live runs "+
   "are refused for that reason: name the exact provider "+
   "hostnames you consent to, comma separated (for "+
   "example api.subq.ai). Warning: the TUN operator sees "+
   "connection metadata for consented hosts, and without "+
   "a real TUN a hostile DNS answer in that range would "+
   "be connected to as-is; TLS certificate verification "+
   "for the named host must still pass, so your key can "+
   "only reach a server proving it is that host. Empty "+
   "means no consent."},
 {key:"web_search",label:"Web search",kind:"toggle",
  badge:"Works, no key needed",
  wired:"Works: controls built-in web research; off means "+
   "no web requests go out (no egress).",
  help:"Built-in web research. No key, no cost."},
 {key:"voice_replies",label:"Voice replies",kind:"toggle",
  badge:"Free local voice, experimental",
  wired:"Works with no key (SWARAI Duplex Nano System): "+
   "replies are spoken by your browser or system voice "+
   "(speechSynthesis), which is the public path today. The "+
   "local SWARAI Nano voice pack is not distributed yet and "+
   "has no download command; local speech (TTS) only works "+
   "where that pack was installed by hand. Only while "+
   "experimental voice control is ON; the status card names "+
   "the voice that will speak.",
  help:"Speak chat replies aloud."},
 {key:"voice_speaker",label:"Voice speaker",kind:"choice",
  badge:"SWARAI Nano synthetic voices 1-6",
  wired:"Works with no key, local voice pack only: this "+
   "choice is sent as the speaker to the local SWARAI Nano "+
   "voice (TTS) only where that pack was installed by hand "+
   "(it is not distributed and has no download command). "+
   "The browser or system fallback voice, the public path "+
   "today, ignores this choice.",
  help:"Which synthetic voice speaks voice replies.",
  choices:["Synthetic voice 1 (female)",
   "Synthetic voice 2 (female)",
   "Synthetic voice 3 (female)",
   "Synthetic voice 4 (male)",
   "Synthetic voice 5 (male)",
   "Synthetic voice 6 (male)"]},
 {key:"experimental_computer_use",
  label:"Experimental: computer use",kind:"toggle",
  badge:"Experimental, starts OFF, warning",
  wired:"Works behind exact-call approval: a real desktop "+
   "backend is detected on this computer (xdotool "+
   "Linux/X11, ydotool subset Linux/Wayland, cliclick "+
   "macOS; no Windows desktop backend yet) or it stays "+
   "actually OFF with the reason shown; every action "+
   "asks on its own card, kill switch in the status card "+
   "below. PARTIAL, unproven on a physical desktop.",
  help:"Warning: agent could act on the wrong element on "+
   "the desktop outside the browser. Every action needs "+
   "its own exact-call approval; the kill switch stops "+
   "it immediately."},
 {key:"experimental_voice_control",
  label:"Experimental: voice control",kind:"toggle",
  badge:"Experimental, starts OFF, warning",
  wired:"Works with no key (SWARAI Duplex Nano System): "+
   "listening is local SWARAI ASR Nano (based on Whisper "+
   "tiny, MIT; the only voice download, installed "+
   "explicitly: python -m mothership_app.voice_keyless "+
   "download-swarai-asr-nano; models are not in the repo "+
   "and never downloaded silently). Replies use your "+
   "browser or system voice today: the local SWARAI Nano "+
   "voice pack (TTS) is not distributed and has no download "+
   "command, so local speech only works where it was "+
   "installed by hand. Tap-to-talk, one side at a time "+
   "(half-duplex); Indonesian accuracy is limited. The "+
   "transcript is context-checked by Savant before any "+
   "command, and nothing is auto-sent.",
  help:"Warning: experimental, starts OFF; the browser "+
   "listening fallback (speech recognition) may send audio "+
   "to the browser vendor in some browsers."},
 {key:"experimental_screen_watch",
  label:"Experimental: screen watch",kind:"toggle",
  badge:"Experimental, starts OFF, warning",
  wired:"Your opt-in is recorded. No screen-capture "+
   "provider is included, so it stays actually OFF, with "+
   "the reason shown.",
  help:"Warning: screen content is sensitive; secrets are "+
   "redacted before model access."},
 {key:"experimental_browser_control",
  label:"Experimental: browser control",kind:"toggle",
  badge:"Experimental, starts OFF, warning",
  wired:"Works: the Browser drawer drives a real Chromium "+
   "browser on this computer, in a window you do not see "+
   "(headless, over loopback CDP; or attach with "+
   "NEUGI_BROWSER_CDP_URL): navigate, click, type, "+
   "screenshot, takeover. Actions on outside websites ask "+
   "your approval.",
  help:"Warning: page content is untrusted data; takeover "+
   "pauses the agent until you resume."},
 {key:"experimental_memory_provenance",
  label:"Experimental: where memories came from",kind:"toggle",
  badge:"Experimental, starts OFF, warning",
  wired:"Works: new memories record their source, version, "+
   "validity, and relation when saved, so the Memory card "+
   "can explain where a fact came from (provenance). Off "+
   "stores nothing extra.",
  help:"Warning: experimental, starts OFF."},
 {key:"experimental_plan_annotation",
  label:"Experimental: plan annotation",kind:"toggle",
  badge:"Experimental, starts OFF, warning",
  wired:"Works: approval cards that carry a plan freeze "+
   "its lines and fingerprint (hash) so you can comment "+
   "line by line before approving. Off stores no plan on "+
   "cards.",
  help:"Warning: experimental, starts OFF."},
 {key:"experimental_code_graph",
  label:"Experimental: local code graph",kind:"toggle",
  badge:"Experimental, starts OFF, warning",
  wired:"Works: a local symbol/call/dependency graph of the "+
   "root folder below answers explore queries with "+
   "file:line citations before whole files are read. Off "+
   "means the explore tool is not offered at all.",
  help:"Warning: experimental, starts OFF. The graph is an "+
   "index, not proof; verify the cited lines."},
 {key:"code_graph_root",label:"Code graph root folder",
  kind:"text",badge:"Used when the code graph is on",
  wired:"Folder the experimental local code graph indexes. "+
   "Empty means no graph, even with the toggle on.",
  help:"Absolute folder path on this machine."},
 {key:"experimental_searxng_local",
  label:"Experimental: private local search (SearXNG)",
  kind:"toggle",badge:"Experimental, starts OFF, warning",
  wired:"Works: search through your own SearXNG instance on "+
   "this machine (loopback only). MotherShip bundles no "+
   "search server. Off means nothing is queried.",
  help:"Warning: experimental, starts OFF. Your instance "+
   "does its own upstream fetching."},
 {key:"searxng_local_url",
  label:"Local SearXNG address (loopback only)",kind:"text",
  badge:"Used when local search is on",
  wired:"Loopback address of your own SearXNG, validated "+
   "loopback-only on save and again at query time. Enable "+
   "the json format in its settings.yml.",
  help:"For example http://127.0.0.1:8080. Loopback only."},
 {key:"proactive_daemon",label:"Background helper",
  kind:"toggle",badge:"Works, checks in locally",
  wired:"Works: the app on this computer periodically "+
   "checks for things worth surfacing (heartbeat changes, "+
   "schedules, goal signals, digest), only when something "+
   "changed and within anti-spam limits. It sends nothing "+
   "anywhere by itself. Status is in the Roles view.",
  help:"Background checks on this machine only."},
 {key:"media_generation",
  label:"Media generation (optional, not connected yet)",
  kind:"toggle",
  badge:"Safety switch only, generation not built yet",
  wired:"Works as an opt-in safety switch only; generation "+
   "is not built yet. The toggle alone enables nothing and "+
   "makes no call; the connector is an empty placeholder "+
   "slot (seam: no Enable, no key stored) until a real "+
   "provider is connected, and each generation would still "+
   "need your approval (spending permission).",
  help:"Placeholder slot (seam) for making images, speech "+
   "(TTS), or video: no provider is connected yet, so "+
   "there is no Enable and no key is asked for or stored. "+
   "Not required for core chat or for understanding what "+
   "you send; a future generation would ask spending "+
   "approval."}];
/* Settings search (reaudit UI): one filter over the settings
   cards; the bar itself is never hidden. */
const settingsSearch=$("#settings-search");
let settingsLiftTimer=null;
if(settingsSearch)settingsSearch.addEventListener("input",()=>{
  const q=settingsSearch.value.trim().toLowerCase();
  let shown=0;let firstHit=null;
  /* textContent, not innerText: folded (closed details)
     cards must still be findable, and search lifts them. */
  /* Only the first matching fold opens: opening every
     matching fold turned search into a 12k px wall.
     Other hits stay as closed summaries the user can
     open; folds search opened close again on clear. */
  $$("#view-settings details[data-search-opened]").forEach(
    d=>{d.open=false;delete d.dataset.searchOpened;});
  $$("#view-settings > .card, #view-settings > details").forEach(card=>{
    const hit=!q||card.textContent.toLowerCase().includes(q)||(card.dataset.keywords||"").includes(q);
    card.hidden=!hit;
    if(q&&hit&&!firstHit){
      firstHit=card;
      if(card.tagName==="DETAILS"&&!card.open){
        card.open=true;card.dataset.searchOpened="1";}
      card.querySelectorAll("details").forEach(d=>{
        if(!d.open&&(d.textContent.toLowerCase()
            .includes(q)||
           (d.dataset.keywords||"").includes(q))){
          d.open=true;d.dataset.searchOpened="1";}});}
    if(hit)shown++;});
  const none=$("#settings-search-empty");
  if(none)none.hidden=shown>0;
  /* Lift: bring the first matching card/field into view
     and flash it, so "key" lands on the key field, not
     on a wall the user must scroll through. Debounced
     so typing does not yank the page per keystroke. */
  clearTimeout(settingsLiftTimer);
  $$(".search-lift").forEach(el=>el.classList.remove("search-lift"));
  if(q.length>=2&&firstHit)settingsLiftTimer=setTimeout(()=>{
    let target=null;
    if(/key|vault|token|byok|api/.test(q)){
      const scope=$("#view-settings")||document;
      for(const sel of ["[data-vault-key]",
          "[data-extra-key-for]","[data-setting^=byok]",
          "input[type=password]"]){
        target=[...scope.querySelectorAll(sel)].find(el=>
          !el.closest("[hidden]"));
        if(target)break;}}
    if(!target)target=[...firstHit.querySelectorAll(
      ".setting,.conn-card,label")].find(el=>
      el.textContent.toLowerCase().includes(q));
    const lift=target||firstHit;
    /* Open only the lift target's own folds. */
    let anc=lift.closest("details");
    while(anc){if(!anc.open){anc.open=true;
      anc.dataset.searchOpened="1";}
      anc=anc.parentElement
        ?anc.parentElement.closest("details"):null;}
    lift.classList.add("search-lift");
    lift.scrollIntoView({block:"center",behavior:"smooth"});
  },350);});
const GROUP_TITLE={general:"settingsGroupGeneral",
  brain:"settingsGroupBrain",safety:"settingsGroupSafety",
  tools:"settingsGroupTools",channels:"settingsGroupChannels",
  experimental:"settingsGroupExperimental",daemon:"settingsGroupDaemon"};
function settingGroup(key){
  if(key==="language"||key==="update_check")return "general";
  if(/^(experimental_|code_graph|searxng)/.test(key))return "experimental";
  if(/^(model_provider|byok_|local_model_)/.test(key))return "brain";
  if(key==="approval_mode"||key==="fake_ip_hosts")return "safety";
  if(/channels_enabled|allowlist|whatsapp/.test(key))return "channels";
  if(key==="proactive_daemon")return "daemon";
  return "tools";
}
function renderSettings(){
  const savedFocus=captureFocus();
  const dict=I18N[state.settings.language]||I18N.English;
  const settingRow=s=>`
   <div class="setting"><div><strong>${esc(dict.labels[s.key]||s.label)}</strong>
   <div class="hint">${esc(dict.help[s.key]||s.help)}</div>
   <details class="setting-details"><summary>${esc(uiText("moreDetails"))}</summary>
   <div class="hint"><span class="demo-badge">${esc((dict.badges&&dict.badges[s.key])||s.badge||"")}</span>
   ${esc((dict.wired&&dict.wired[s.key])||s.wired||"")}</div></details></div>
   ${s.kind==="toggle"
     ? `<label class="toggle"><input type="checkbox"
        data-setting="${esc(s.key)}" ${state.settings[s.key]?"checked":""}
        ${s.disabled?"disabled aria-disabled=\"true\" data-tip=\"${esc(dict.notWired||'Not wired yet, cannot be saved')}\"":""}
        aria-label="${esc(dict.labels[s.key]||s.label)}"><span></span></label>`
     : s.kind==="multi"
     ? `<div>${s.choices.map(c=>`<label style="display:block">
        <input type="checkbox" data-setting-multi="${esc(s.key)}"
        value="${esc(c)}" ${(s.disabled||(s.disabledChoices||[]).includes(c))?"disabled aria-disabled=\"true\" data-tip=\"${esc(dict.notWired||'Not wired yet, cannot be saved')}\"":""}
        ${Array.isArray(state.settings[s.key])&&state.settings[s.key].includes(c)
          ?"checked":""}> ${esc(c)}${(s.disabledChoices||[]).includes(c)?uiText("notBuiltYetSuffix"):""}</label>`).join("")}</div>`
     : s.kind==="text"
     ? `<input type="text" data-setting="${esc(s.key)}"
        value="${esc(state.settings[s.key]||"")}"
        placeholder="${s.key==="byok_base_url"?"api.example.com/v1 (https)":s.key==="telegram_chat_allowlist"?uiText("telegramIdPlaceholder"):s.key==="slack_allowlist"?uiText("slackIdPlaceholder"):s.key==="whatsapp_allowlist"?uiText("whatsappNumberPlaceholder"):s.key==="whatsapp_phone_number_id"?uiText("whatsappPhoneIdPlaceholder"):s.key==="fake_ip_hosts"?"api.subq.ai":s.key==="local_model_base_url"?"http://127.0.0.1:11434/v1":"model-name"}"
        aria-label="${esc(dict.labels[s.key]||s.label)}">`
     : `<select data-setting="${esc(s.key)}" ${s.disabled?"disabled aria-disabled=\"true\" data-tip=\"${esc(dict.notWired||'Not wired yet, cannot be saved')}\"":""} aria-label="${esc(dict.labels[s.key]||s.label)}">
        ${s.choices.map(c=>`<option value="${esc(c)}" ${c===state.settings[s.key]
          ?"selected":""}>${esc((dict.choices&&dict.choices[c])||c)}</option>`).join("")}</select>`}
   </div>`;
  const groupOrder=["general","brain","safety","tools",
    "channels","experimental","daemon"];
  /* Agent-first settings (Rangga deepening): daily essentials
     visible (language, brain, approval mode, helper); BYOK/
     local, channels, tools and experimental rows live in
     Advanced details, with the experimental ON count and
     warning visible on the summary. Search auto-opens. */
  const essentialKey=k=>["language","update_check",
    "model_provider","approval_mode","proactive_daemon"]
    .includes(k);
  const expOn=SETTINGS.filter(s=>settingGroup(s.key)
    ==="experimental"&&state.settings[s.key]).length;
  let advancedHtml="";
  const essentialHtml=groupOrder.map(g=>{
    const rows=SETTINGS.filter(s=>settingGroup(s.key)===g);
    const vis=rows.filter(s=>essentialKey(s.key));
    const adv=rows.filter(s=>!essentialKey(s.key));
    if(adv.length)advancedHtml+=
      `<h3 class="setting-group">${esc(uiText(GROUP_TITLE[g]))}</h3>`+
      adv.map(settingRow).join("");
    if(!vis.length)return "";
    return `<h3 class="setting-group">${esc(uiText(GROUP_TITLE[g]))}</h3>`+
      vis.map(settingRow).join("");}).join("");
  $("#setting-list").innerHTML=essentialHtml+
   (advancedHtml?`<details class="settings-advanced"><summary>`+
    `${esc(uiText("advancedShort"))} · ${esc(uiText("settingsGroupExperimental"))}`+
    ` ${expOn} ON</summary>${advancedHtml}</details>`:"")+
   `<div class="setting"><div><strong>${esc(uiText("localProbeTitle"))}</strong>
   <div class="hint">${esc(uiText("localProbeHint"))}</div>
   <div class="hint" id="local-probe-result" role="status"></div></div>
   <button type="button" id="local-probe">${esc(uiText("localProbeTitle"))}</button>
   </div>`;
  restoreFocus(savedFocus);
  if(typeof syncSettingsFoldTitles==="function")
    syncSettingsFoldTitles();
}
/* UX deepening collapse (Rangga, all components): manual
   forms and debug surfaces move into Advanced details,
   IDs and wiring untouched, gates stay visible. */
function uxCollapse(el,summaryText,keepFirst){
  if(!el||el.dataset.uxCollapsed)return;
  el.dataset.uxCollapsed="1";
  const det=document.createElement("details");
  det.className="ux-advanced";
  const sum=document.createElement("summary");
  sum.textContent=summaryText;det.appendChild(sum);
  const kids=[...el.childNodes];
  const keep=keepFirst?kids.slice(0,keepFirst):[];
  kids.slice(keepFirst||0).forEach(n=>det.appendChild(n));
  keep.forEach(n=>el.appendChild(n));
  el.appendChild(det);}
function uxDeepenCollapse(){
  const adv=uiText("advancedShort");
  ["#mcp-card","#egress-card","#skills-card",
   "#sense-chain-card"].forEach(sel=>{
    const card=$(sel);if(card)uxCollapse(card,adv,1);});
  ["#goal-form","#idea-form","#feed-prompt-form",
   "#feed-publish-form"].forEach(sel=>{
    const form=$(sel);if(!form)return;
    const det=document.createElement("details");
    det.className="ux-advanced";
    const sum=document.createElement("summary");
    sum.textContent=uiText("addShort");det.appendChild(sum);
    form.before(det);det.appendChild(form);});
  const events=$('[data-panel="events"]');
  if(events)uxCollapse(events,adv,1);
  const evidence=$("#evidence-panel");
  if(evidence&&evidence.parentElement)
    uxCollapse(evidence.parentElement,adv,2);
  const helper=$("#proactive-card .row");
  if(helper&&!helper.dataset.uxCollapsed){
    helper.dataset.uxCollapsed="1";
    const det=document.createElement("details");
    det.className="ux-advanced ux-inline";
    const sum=document.createElement("summary");
    sum.textContent=adv;det.appendChild(sum);
    ["#proactive-tick","#proactive-rearm",
     "#surfaces-refresh"].forEach(sel=>{
      const b=$(sel);if(b)det.appendChild(b);});
    helper.appendChild(det);}
  const composerAdv=["#composer-model","#composer-effort"]
    .map(sel=>$(sel)).filter(Boolean);
  if(composerAdv.length&&!composerAdv[0].dataset.uxCollapsed){
    const det=document.createElement("details");
    det.className="ux-advanced ux-inline";
    const sum=document.createElement("summary");
    sum.textContent=adv;det.appendChild(sum);
    composerAdv[0].before(det);
    composerAdv.forEach(n=>{n.dataset.uxCollapsed="1";
      det.appendChild(n);});}
  const appearance=["#logo-motion-picker","#density-picker",
    "#fontscale-picker","#contrast-picker"].map(sel=>{
      const el=$(sel);return el?el.closest(".setting"):null;})
    .filter(Boolean);
  if(appearance.length&&!appearance[0].dataset.uxCollapsed){
    const det=document.createElement("details");
    det.className="ux-advanced";
    const sum=document.createElement("summary");
    sum.textContent=adv;det.appendChild(sum);
    appearance[0].before(det);
    appearance.forEach(n=>{n.dataset.uxCollapsed="1";
      det.appendChild(n);});
    const hint=det.querySelector(".setting + .hint");
    if(hint)det.appendChild(hint);}
}

/* Settings fold (Rangga, all-pages verdict): daily card
   stays open; every other card folds into a closed
   details with its human title as the summary, so the
   default scroll collapses from ~11.5k px to one screen
   of choices. Search and jump chips lift a fold open;
   consent/remove-key stay one tap inside Connected apps
   and search "key" lifts straight to the key field. */
const SETTINGS_KEYWORDS={
 "memory-persona-card":"memory persona remember recall",
 "experimental-card":"experimental features beta",
 "mcp-card":"mcp mcp servers extra tools",
 "egress-card":"egress websites browser contact allowlist",
 "skills-card":"skills routines browser saved",
 "sense-chain-card":"voice senses seeing hearing mic speech tts asr"};
function foldSettingsCards(){
  const view=$("#view-settings");if(!view)return;
  const cards=$$("#view-settings > .card");
  cards.forEach((card,i)=>{
    if(card.id&&SETTINGS_KEYWORDS[card.id])
      card.dataset.keywords=SETTINGS_KEYWORDS[card.id];
    if(i===0){card.dataset.keywords=
      "general language theme key api key byok vault token "+
      "approval safety assistant brain model helper";return;}
    if(card.parentElement.classList.contains("settings-fold"))
      return;
    const title=card.querySelector("h2");
    const det=document.createElement("details");
    det.className="settings-fold";
    det.dataset.keywords=card.dataset.keywords||"";
    const sum=document.createElement("summary");
    const label=document.createElement("span");
    label.className="settings-fold-title";
    label.textContent=title?title.textContent:"Settings";
    if(title&&title.id)label.dataset.foldFor=title.id;
    sum.appendChild(label);det.appendChild(sum);
    card.before(det);det.appendChild(card);});
  /* Jump chips open their fold before scrolling. */
  $$(".settings-jump a").forEach(a=>{
    if(a.dataset.foldWired)return;a.dataset.foldWired="1";
    a.addEventListener("click",e=>{
      /* In-place: jump inside the floating panel, never a
         page/hash jump that replaces the context. */
      e.preventDefault();
      const id=(a.getAttribute("href")||"").slice(1);
      const el=document.getElementById(id);
      const fold=el&&el.closest(".settings-fold");
      if(fold)fold.open=true;
      if(el)el.scrollIntoView({block:"start",
        behavior:"smooth"});});});}
function syncSettingsFoldTitles(){
  $$(".settings-fold-title").forEach(label=>{
    const title=label.dataset.foldFor&&
      document.getElementById(label.dataset.foldFor);
    if(title)label.textContent=title.textContent;});}

renderSettings();
uxDeepenCollapse();
foldSettingsCards();
document.addEventListener("click",async e=>{
  if(!e.target.closest||!e.target.closest("#local-probe"))return;
  const out=$("#local-probe-result");
  if(out)out.textContent=uiText("localProbeChecking");
  try{
    const data=await api("/api/local-model/probe",{});
    if(out)out.textContent=data.label+
      (data.models&&data.models.length
        ?uiText("localProbeModels",{models:data.models.join(", ")}):"")+
      (data.error?" "+data.error:"");
  }catch(err){
    if(out)out.textContent=uiText("localProbeConnectFirst",{error:err.message});
  }
});

/* Connected local app (v0.6.9): real settings/vault via loopback API.
   v0.6.9 lane B hardening: the settings payload is validated
   whole before anything is applied or the token is stored (a
   malformed response used to half-apply settings, store the
   token, then report "Not connected"); the token field is
   cleared on success; requests time out; a second Connect
   click cannot race the first; header/settings labels stop
   claiming "demo, nothing stored" once connected; and a
   failed save is reported as failed, not as demo. */
/* Token lives in sessionStorage only (per tab, same as
   editor.html): reload and same-tab navigation to the
   Workspace IDE keep it, closing the tab drops it. Never
   localStorage. Access can throw in locked-down contexts,
   so every touch is guarded. */
function storedToken(){try{
  return sessionStorage.getItem("neugi-token")||"";}
  catch(e){return "";}}
function storeToken(v){try{
  if(v)sessionStorage.setItem("neugi-token",v);
  else sessionStorage.removeItem("neugi-token");}
  catch(e){}}
/* First-run handoff: launcher opens app.html#connect=<code>.
   The fragment is never sent to the server or logged; the
   code is single-use and short-lived, and the UI exchanges
   it for the real token over loopback, so the token never
   rides the browser command line. A legacy fragment token
   (manual paste flow) is still honoured. Either way the
   fragment is scrubbed from the address bar at once and
   only the token lands in tab sessionStorage. */
function fragmentHandoff(){
  try{
    const params=new URLSearchParams(location.hash.slice(1));
    const code=params.get("connect")||"";
    const v=params.get("token")||"";
    if(code||v)
      history.replaceState(null,"",location.pathname+location.search);
    if(/^[A-Za-z0-9_-]{16,200}$/.test(code))
      return {code:code,token:""};
    if(/^[A-Za-z0-9_-]{16,200}$/.test(v))
      return {code:"",token:v};
  }catch(e){}
  return {code:"",token:""};}
let pendingConnectCode="";
let localToken=(()=>{const h=fragmentHandoff();
  pendingConnectCode=h.code;
  return h.token||storedToken();})();
if(localToken)storeToken(localToken);
let connectInFlight=false;
/* Per-operation timeouts (audit v0.10.21 #5): a flat 5s
   default aborted slow-but-healthy local operations (folder
   listing on a big drive, MCP registry read, project switch,
   proactive tick, approval resolve executing an action, the
   local-model probe whose server budget is itself 5s). The
   table lives in api() so a new call site cannot forget. */
const API_TIMEOUTS=[
  ["/api/fs/list",30000],["/api/local-model/probe",15000],
  ["/api/mcp/servers",15000],["/api/projects/switch",30000],
  ["/api/projects/add",30000],["/api/proactive/tick",30000],
  ["/api/decisions/resolve",30000],["/api/browser",15000],
  ["/api/state",10000],["/api/events",10000]];
function apiTimeoutFor(path,timeoutMs){
  if(timeoutMs)return timeoutMs;
  for(const [prefix,ms] of API_TIMEOUTS)
    if(path.startsWith(prefix))return ms;
  return 5000;}
async function api(path,body,token,timeoutMs,method,_retried){
  timeoutMs=apiTimeoutFor(path,timeoutMs);
  const ctrl=new AbortController();
  const timer=setTimeout(()=>ctrl.abort(),timeoutMs);
  try{
    const r=await fetch(path,{method:method||(body?"POST":"GET"),
      headers:{"Content-Type":"application/json",
        "X-Neugi-Token":token||localToken},
      body:body?JSON.stringify(body):undefined,
      signal:ctrl.signal});
    const data=await r.json().catch(()=>({}));
    if(!r.ok){const e=new Error(data.error||("HTTP "+r.status));
      e.status=r.status;
      /* Server restarted, tab token stale (reaudit 20 Dec):
         a 401 against the token this tab believes in must
         drop the Connected badge at once, not keep claiming
         Connected while every save fails "token required".
         Probe calls with a different candidate are exempt:
         connectLocal owns their failure labels. */
      if(r.status===401&&localConnected&&
         (!token||token===localToken))markTokenStale();
      throw e;}
    return data;
  }catch(e){
    if(e&&e.name==="AbortError"){
      const timeoutError=new Error(
        "local app did not answer within "+
        Math.round(timeoutMs/1000)+" seconds");
      timeoutError.timeout=true;
      /* One retry for idempotent GET only (audit #5);
         POSTs that execute actions never retry blind. */
      const verb=method||(body?"POST":"GET");
      if(verb==="GET"&&!_retried&&!token){
        await new Promise(r=>setTimeout(r,400));
        return api(path,body,token,timeoutMs,method,true);}
      throw timeoutError;}
    throw e;
  }finally{clearTimeout(timer);}}
async function connectApi(path,candidate){
  /* First connect on a slow machine can miss the 5s
     default while the local app is healthy (auditor v3).
     Idempotent GET only: retry timeout/network once with
     a longer window; auth errors never retry. */
  try{return await api(path,null,candidate,20000);}
  catch(e){
    if(e&&(e.status===401||e.status===403))throw e;
    await new Promise(r=>setTimeout(r,400));
    return api(path,null,candidate,20000);}}
function validatedSettings(health,data){
  if(!health||health.ok!==true||
     health.app!=="NeuGI MotherShip"||
     typeof health.version!=="string"||!health.version)
    throw new Error(uiText("errHealthNotOk"));
  if(!data||!Array.isArray(data.cards)||
     !Array.isArray(data.vault_keys)||
     !data.vault_keys.every(k=>typeof k==="string")||
     new Set(data.vault_keys).size!==data.vault_keys.length)
    throw new Error(uiText("errMalformedSettings"));
  const next={};const seen=new Set();
  for(const card of data.cards){
    if(!card||typeof card.key!=="string"||seen.has(card.key))
      throw new Error(uiText("errMalformedSettings"));
    seen.add(card.key);
    const spec=SETTINGS.find(s=>s.key===card.key);
    if(!spec)continue; // newer server key: ignore, never guess
    const v=card.value;
    const ok=spec.kind==="text"?(typeof v==="string"&&v.length<=300)
      :spec.kind==="toggle"?typeof v==="boolean"
      :spec.kind==="multi"?(Array.isArray(v)&&
        v.every(x=>spec.choices.includes(x))&&
        new Set(v).size===v.length)
      :spec.choices.includes(v);
    if(!ok)throw new Error(uiText("errBadChoice",{key:card.key}));
    next[card.key]=Array.isArray(v)?[...v]:v;}
  for(const spec of SETTINGS)
    if(!(spec.key in next))
      throw new Error(uiText("errMissingSetting",{key:spec.key}));
  const connectors={};
  if(data.connectors!==undefined){
    if(!Array.isArray(data.connectors))
      throw new Error(uiText("errMalformedConnector"));
    for(const card of data.connectors){
      if(!card||typeof card.name!=="string"||
         typeof card.enabled!=="boolean"||
         card.name in connectors)
        throw new Error(uiText("errMalformedConnector"));
      const strArr=v=>v===undefined?undefined:
        (Array.isArray(v)&&v.every(x=>typeof x==="string")
         ?[...v]:null);
      const scopes=strArr(card.scopes),hosts=strArr(card.hosts),
        setup=strArr(card.setup),
        grantedScopes=strArr(card.granted_scopes);
      if(scopes===null||hosts===null||setup===null||
         grantedScopes===null)
        throw new Error(uiText("errMalformedConsent"));
      connectors[card.name]={enabled:card.enabled,
        key_stored:card.key_stored===true,
        placeholder:card.placeholder===true,
        scopes:scopes,hosts:hosts,setup:setup,
        granted_scopes:grantedScopes,
        custom:card.custom===true,
        needs_retest:card.needs_retest===true,
        label:typeof card.label==="string"&&card.label
          ?card.label:card.name,
        reason:typeof card.reason==="string"?card.reason:"",
        wiring:typeof card.wiring==="string"?card.wiring:""};}
    // A response missing a built-in connector must not render
    // that card as "off / no key" from empty state.
    for(const spec of CONNECTORS)
      if(!(spec.name in connectors))
        throw new Error(uiText("errMissingConnector",{name:spec.name}));}
  let channels=null;
  if(data.channels!==undefined){
    for(const key of ["telegram","whatsapp","slack"]){
      const ch=data.channels&&data.channels[key];
      if(!ch||typeof ch.enabled!=="boolean"||
         typeof ch.label!=="string")
        throw new Error(uiText("errMalformedChannel"));}
    channels=data.channels;}
  return {settings:next,connectors:connectors,
    channels:channels,vaultKeys:[...data.vault_keys]};}
function setConnectedLabels(version,keys){
  connectedVersion=version;stateLabelsApplied=true;
  chatBadgeKey="chatBadgeDummy";
  document.body.classList.add("ms-connected");
  const wizState=$("#wizard-connect-state");
  if(wizState)wizState.textContent=uiText("wizConnected",
    {version:version});
  const wizBtn=$("#wizard-connect");
  if(wizBtn)wizBtn.textContent=uiText("wizReconnect");
  const badge=$("#demo-badge");
  if(badge)badge.textContent=uiText("demoBadgeConnected");
  const det=$("#demo-detail");
  if(det)det.textContent=uiText("demoDetailConnected");
  const sl=$("#status-line");
  if(sl)sl.classList.add("connected");
  const hs=$("#hdr-state");
  if(hs){hs.textContent=document.body.dataset.msConnectedLabel||"Connected";hs.classList.add("on");}
  ["#hdr-version","#about-version"].forEach(sel=>{
    const el=$(sel);if(el)el.textContent="v"+version;});
  const mode=$("#settings-mode");
  if(mode)mode.textContent=uiText("settingsModeConnected");
  const ch=$("#connectors-hint");
  if(ch)ch.textContent=uiText("connectorsHintConnected");
  const chan=$("#channels-hint");
  if(chan)chan.textContent=uiText("channelsHintConnected");
  const raw=$("#raw-config-hint");
  if(raw)raw.textContent=uiText("rawHintConnected");
  const w1=$("#wizard-1-copy");
  if(w1)w1.textContent=uiText("wiz1Connected");
  const w2=$("#wizard-2-hint");
  if(w2)w2.textContent=uiText("wiz2Connected");
  const w3=$("#wizard-3-hint");
  if(w3)w3.textContent=uiText("wiz3Connected");
  const chat=$("#chat-hint");
  if(chat)chat.textContent=uiText("chatHintConnected");
  /* Rangga 19 Des: no demo notification in the connected app.
     Recorded/sample surfaces keep their honest copy in the
     surrounding hint text, not a demo badge. */
  $$("[data-still-demo]").forEach(el=>{
    el.style.display="none";});
  setChatBadge(chatBadgeKey);
  $("#connect-state").textContent=
    uiText("connectStateConnected",{version:version,
      keys:keys.join(", ")||uiText("keysNone")});}
function setDemoLabels(){
  stateLabelsApplied=true;chatBadgeKey="chatBadgeDemo";
  /* Undo setConnectedLabels after a failed re-connect: the
     page must not keep claiming "Connected" in the header
     while localConnected is false (v0.6.9 lane B). Every
     indicator flips together: header, wizard, settings,
     live state, drawer (mirrored from the header). */
  document.body.classList.remove("ms-connected");
  const wizState=$("#wizard-connect-state");
  if(wizState)wizState.textContent=uiText("wizDemo");
  const wizBtn=$("#wizard-connect");
  if(wizBtn)wizBtn.textContent=uiText("wizConnect");
  const badge=$("#demo-badge");
  if(badge)badge.textContent=uiText("demoBadgeDemo");
  const det=$("#demo-detail");
  if(det)det.textContent=uiText(location.protocol==="file:"
    ?"demoDetailFile":"demoDetailServer")+uiText("demoDetailDemo");
  const sl=$("#status-line");
  if(sl)sl.classList.remove("connected");
  const hs=$("#hdr-state");
  if(hs){hs.textContent=document.body.dataset.msPreviewLabel||"Preview";hs.classList.remove("on");}
  const mode=$("#settings-mode");
  if(mode)mode.textContent=uiText("settingsModeDemo");
  const ch=$("#connectors-hint");
  if(ch)ch.textContent=uiText("connectorsHintDemo");
  const chan=$("#channels-hint");
  if(chan)chan.textContent=uiText("channelsHintDemo");
  const raw=$("#raw-config-hint");
  if(raw)raw.textContent=uiText("rawHintDemo");
  const w1=$("#wizard-1-copy");
  if(w1)w1.textContent=uiText("wiz1Demo");
  const w2=$("#wizard-2-hint");
  if(w2)w2.textContent=uiText("wiz2Demo");
  const w3=$("#wizard-3-hint");
  if(w3)w3.textContent=uiText("wiz3Demo");
  const chat=$("#chat-hint");
  if(chat)chat.textContent=uiText("chatHintDemo");
  /* Restore visibility only. The authored label text is the
     honest copy ("Preview setup", "Preview, not connected",
     the sample proof line) and must survive a disconnect /
     reconnect cycle intact; overwriting every label with a
     bare "Preview" destroyed that wording permanently
     (v0.10.6 lane A). One owner for connected/demo state:
     this pair of functions plus the body.ms-connected CSS
     rule, which also covers preview artifacts inserted
     after setConnectedLabels already ran. */
  $$("[data-still-demo]").forEach(el=>{
    el.style.display="";});
  const exampleCard=$("#decision-card");
  if(exampleCard)exampleCard.hidden=false;
  setChatBadge(chatBadgeKey);
  if(typeof setProofBadge==="function")setProofBadge(0);
  if(typeof renderMcpPreview==="function")
    renderMcpPreview();
  if(typeof renderEgressPreview==="function")
    renderEgressPreview();
  if(typeof renderSkillsPreview==="function")
    renderSkillsPreview();}
async function refreshConnectedState(){
  /* Slower machines take >5s for the first request after a
     restart; connect/reconnect is not a place to give up. */
  const health=await api("/api/health",null,null,20000);
  const data=await api("/api/settings",null,null,20000);
  const next=validatedSettings(health,data);
  Object.assign(state.settings,next.settings);
  connectorServer=next.connectors;vaultKeys=next.vaultKeys;
  channelStatus=next.channels;
  CHANNELS.forEach(c=>{state.channels[c]=
    state.settings.channels_enabled.includes(c);});
  applyLanguage();renderSettings();renderCards();
  setConnectedLabels(health.version,next.vaultKeys);
  try{const persona=await api("/api/persona",null);
    applyPersona(persona.persona);
    if(health.chat&&localConnected)
      setChatBadge(health.chat.mode==="live"
        ?"chatBadgeLive":"chatBadgeDummy");}
  catch(err){/* persona display is cosmetic; chat still works */}
  loadComposerState().catch(()=>{});
  loadChatSessions().catch(err=>toast(
    uiText("chatSessionsLoadFailed",{error:err.message})));
  checkForUpdate(false);
  loadProjects().catch(err=>toast(
    uiText("errProjectsUnavailable",{error:err.message})));
  loadMcpServers().catch(()=>{});
  loadEgress().catch(()=>{});
  loadSkills().catch(()=>{});
  loadReview().catch(()=>{});
  loadApprovalRules().catch(()=>{});
  loadApprovalHistory().catch(()=>{});
  loadCheckpoints().catch(()=>{});
  loadSurfaces().catch(()=>{});}
async function connectLocal(opts){
  if(connectInFlight)return;
  const input=$("#local-token");
  const candidate=input.value.trim()||localToken;
  if(!candidate){toast(uiText("notConnectedYet"));return;}
  connectInFlight=true;
  const btn=$("#connect-local");btn.disabled=true;
  if(opts&&opts.auto){
    /* Reload with a tab-session token: say so everywhere
       instead of flashing "Not connected, demo mode" while
       validation against the server is in flight. */
    $("#connect-state").textContent=uiText("reconnectingState");
    const ws=$("#wizard-connect-state");
    if(ws)ws.textContent=uiText("reconnectingState");
    const badge=$("#demo-badge");
    if(badge)badge.textContent=uiText("reconnectingBadge");}
  try{
    const health=await connectApi("/api/health",candidate);
    const data=await connectApi("/api/settings",candidate);
    const next=validatedSettings(health,data);
    // Only now: token stored, field cleared, state applied whole.
    localToken=candidate;localConnected=true;
    storeToken(localToken);
    input.value="";
    Object.assign(state.settings,next.settings);
    connectorServer=next.connectors;vaultKeys=next.vaultKeys;
    channelStatus=next.channels;
    CHANNELS.forEach(c=>{state.channels[c]=
      state.settings.channels_enabled.includes(c);});
    applyLanguage();renderSettings();renderCards();
    setConnectedLabels(health.version,next.vaultKeys);
    refreshConnectedState().catch(()=>{});
    startLivePolling();
    renderBrowser();
    if(opts&&opts.auto)show("chat");
    toast(uiText("connectedToast"));
  }catch(e){
    localConnected=false;
    connectorServer={};vaultKeys=[];
    setDemoLabels();renderCards();renderDemoDynamic();
    renderBrowser();
    if(e&&e.status===401&&localToken===candidate){
      /* Only clear the token that was refused; a fresh
         fragment token may have landed via hashchange
         while this attempt was in flight. */
      localToken="";storeToken("");}
    $("#connect-state").textContent=
      uiText("notConnectedError",{error:e.message});
    const ws=$("#wizard-connect-state");
    if(ws)ws.textContent=
      uiText("notConnectedPreviewError",{error:e.message});
    toast(uiText("connectFailed",{error:e.message}));
  }finally{connectInFlight=false;btn.disabled=false;}}
$("#connect-local").addEventListener("click",connectLocal);
async function exchangeConnectCode(code,attempt){
  /* Trade the single-use code for the token, then connect.
     A refused code (replayed/expired) changes nothing: a
     token this tab already holds stays untouched. A 429
     failure lockout does not burn the code, so retry it
     after the server's delay instead of failing the
     launch because something else hammered exchange. */
  try{
    const r=await fetch("/api/connect/exchange",{method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({code:code})});
    const data=await r.json().catch(()=>({}));
    if(r.status===429&&(attempt||0)<3){
      const wait=Math.min(30,Math.max(1,
        Number(data.retry_after_seconds)||10));
      await new Promise(res=>setTimeout(res,wait*1000));
      return exchangeConnectCode(code,(attempt||0)+1);}
    if(!r.ok||typeof data.token!=="string"||!data.token)
      throw new Error(data.error||("HTTP "+r.status));
    localToken=data.token;storeToken(localToken);
    if(location.protocol.startsWith("http"))
      connectLocal({auto:true});
  }catch(e){
    toast(uiText("connectCodeRefused",{error:e.message}));}}
function markTokenStale(){
  localConnected=false;localToken="";storeToken("");
  connectorServer={};vaultKeys=[];
  setDemoLabels();renderCards();renderDemoDynamic();
  renderBrowser();
  $("#connect-state").textContent=uiText("tokenStaleState");
  toast(uiText("tokenStaleToast"));}
/* Same-tab relaunch: launcher opens app.html with a fresh
   connect code (or a legacy fragment token) in the
   already-open tab, which fires hashchange, not a reload.
   Consume the fresh handoff and reconnect instead of
   leaving the stale token (and stale Connected badge). */
window.addEventListener("hashchange",()=>{
  const h=fragmentHandoff();
  if(h.code){exchangeConnectCode(h.code);return;}
  const fresh=h.token;
  if(!fresh||fresh===localToken)return;
  localToken=fresh;storeToken(fresh);
  if(location.protocol.startsWith("http"))
    connectLocal({auto:true});});
/* One save in flight per key: a second change while the
   first is still saving used to capture the optimistic
   value as its "previous", so when both saves were
   refused the second revert restored a value the server
   never accepted (audit: control keeps the new value,
   only a reload reverts it). Refuse the overlap instead
   and snap the control back to the saved value. */
const settingsSaveInFlight=new Set();
async function persistSetting(key){
  // Tri-state: "demo" (never connected) is not "failed"
  // (connected, save refused) -- the old boolean made the
  // caller overwrite "Not saved" with the demo toast.
  if(!localConnected)return "demo";
  try{
    const saved=await api("/api/settings",
      {key:key,value:state.settings[key]});
    if(!saved||saved.saved!==true||saved.key!==key)
      throw new Error(uiText("errSaveUnconfirmed"));
    toast(uiText("savedMachine"));return "saved";
  }catch(e){toast(uiText("notSaved",{error:e.message}));return "failed";}}
if(pendingConnectCode&&location.protocol.startsWith("http")){
  const code=pendingConnectCode;pendingConnectCode="";
  exchangeConnectCode(code);}
else if(localToken&&location.protocol.startsWith("http"))
  connectLocal({auto:true});
document.addEventListener("change", e=>{
  const multi=e.target.closest("[data-setting-multi]");
  if(multi){
    const key=multi.dataset.settingMulti;
    if(settingsSaveInFlight.has(key)){
      toast(uiText("stillSaving"));
      renderSettings();return;}
    settingsSaveInFlight.add(key);
    const prevMulti=[...state.settings[key]];
    state.settings[key]=$$("[data-setting-multi='"+CSS.escape(key)+"']")
      .filter(i=>i.checked).map(i=>i.value);
    CHANNELS.forEach(c=>{
      state.channels[c]=state.settings[key].includes(c);});
    renderCards();
    persistSetting(key).then(r=>{
      settingsSaveInFlight.delete(key);
      if(r==="failed"){state.settings[key]=prevMulti;
        CHANNELS.forEach(c=>{state.channels[c]=
          prevMulti.includes(c);});
        renderCards();renderSettings();
        // Authoritative resync: the control must end on
        // the server value even if local state drifted.
        refreshConnectedState().catch(()=>{});}
      else if(r==="demo")toast(uiText("previewNotSaved"));});
    return;}
  const el=e.target.closest("[data-setting]");if(!el)return;
  const settingKey=el.dataset.setting;
  if(settingsSaveInFlight.has(settingKey)){
    toast(uiText("stillSaving"));
    renderSettings();return;}
  settingsSaveInFlight.add(settingKey);
  const prevValue=state.settings[el.dataset.setting];
  state.settings[el.dataset.setting]=
    el.type==="checkbox"?el.checked:el.value;
  if(el.dataset.setting==="language"){
    applyLanguage();renderSettings();}
  if((el.dataset.setting==="experimental_voice_control"||
      el.dataset.setting==="voice_replies")&&
     !state.settings[el.dataset.setting])stopVoiceLocal();
  renderCards();
  persistSetting(el.dataset.setting).then(r=>{
    settingsSaveInFlight.delete(settingKey);
    if(r==="failed"){state.settings[el.dataset.setting]=prevValue;
      // Snap the control itself back too, not only state:
      // the visible value is what misled in the audit.
      if(el.type==="checkbox")el.checked=!!prevValue;
      else el.value=prevValue==null?"":prevValue;
      if(el.dataset.setting==="language")applyLanguage();
      renderSettings();renderCards();renderBrowser();
      refreshConnectedState().catch(()=>{});return;}
    if(el.dataset.setting==="model_provider"&&
       state.settings.model_provider!=="SubQ Savant")
      toast(uiText("safetyGateSaved"));
    else if(r==="demo")
      toast(uiText("previewNotSaved"));
    if(el.dataset.setting==="experimental_browser_control")
      renderBrowser();
    if(el.dataset.setting.startsWith("experimental_")||
       el.dataset.setting==="voice_replies"||
       el.dataset.setting==="proactive_daemon")
      loadSurfaces().catch(()=>{});});
});

/* Dynamic connected app (v0.7.1): live state/events polling,
   role status from real server events, blackboard verbatim
   evidence, single-use approval cards, wizard granted-scope
   review. Demo mode renders labelled sample data and a local
   simulation only -- it never claims to be live. Connected
   mode is loopback-proven; live held (no live provider, model,
   or channel is called by this page). */
const ROLE_INFO=[["Planner","Breaks goals into steps","rolePlannerDesc"],
 ["Reviewer","Checks every claim against proof","roleReviewerDesc"],
 ["Critic","Argues the other side","roleCriticDesc"],
 ["Executor","Applies approved diffs only","roleExecutorDesc"]];
const DEMO_BOARD=[
 {key:"booking.status",value:"confirmed for Friday",
  evidence:"“The booking is confirmed for Friday.”, notes.md (sample)",
  source:"sample"},
 {key:"budget.ceiling",value:"2,000,000",
  evidence:"“Budget ceiling: 2,000,000.”, notes.md (sample)",
  source:"sample"}];
let liveSeq=0;
let liveTimer=null;
let liveDelay=2000;
let liveBoard=DEMO_BOARD;
let demoDecisions=[];
let demoDecisionSeq=0;
let simulationTimer=null;
let pollCount=0;
const uiTrack={counts:{},lastAt:{},total:0,pending:0,last:0,
costSum:0,costN:0,spanSum:0,spanN:0,seen:0,prevRole:"",prevAt:0,mode:"demo"};
let ttlTimer=null,relTimer=null;
const reducedMotion=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;
const mk=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e;};
function motionEnter(el){if(reducedMotion()||!el.animate)return;
el.animate([{opacity:0,transform:"translateY(4px)"},{opacity:1,transform:"none"}],
{duration:220,easing:"cubic-bezier(.2,.7,.2,1)"});}
function countUp(el,from,to){
if(reducedMotion()||from===to||!$("#view-roles").classList.contains("active")){
el.textContent=to;return;}
const t0=performance.now(),step=t=>{const p=Math.min(1,(t-t0)/360);
el.textContent=Math.round(from+(to-from)*(1-Math.pow(1-p,3)));
if(p<1)requestAnimationFrame(step);};requestAnimationFrame(step);}
function relTime(sec){if(!sec)return", ";const d=Math.max(0,Math.floor(Date.now()/1000-sec));return d<5?uiText("relJustNow"):d<60?uiText("relSecondsAgo",{count:d}):d<3600?uiText("relMinutesAgo",{count:Math.floor(d/60)}):new Date(sec*1000).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"});}
function kindIcon(kind){const k=String(kind||"").split(".")[0];
return{settings:"S",connector:"C",vault:"V",tool:"T",
decision:kind==="decision.approved"?"✓":
/rejected|expired/.test(kind)?"✕":"…"}[k]||"•";}
function statusKey(st){const m=String(st||"").toLowerCase().match(/^(active|blocked|done|failed|simulating|idle)/);return m?m[1]:"unknown";}
function patchRollup(){
const box=$("#run-rollup");if(!box)return;const c=box.children;
const ev=c[0].firstElementChild,pe=c[1].firstElementChild;
countUp(ev,Number(ev.dataset.v||0),uiTrack.total);ev.dataset.v=uiTrack.total;
countUp(pe,Number(pe.dataset.v||0),uiTrack.pending);pe.dataset.v=uiTrack.pending;
c[2].textContent=uiText("rollupLast",{when:uiTrack.last?relTime(uiTrack.last):", "});
c[3].textContent=uiTrack.costN?uiText("rollupCost",{amount:uiTrack.costSum<0.01?
uiTrack.costSum.toFixed(4):uiTrack.costSum.toFixed(2),
reported:uiTrack.costN,seen:uiTrack.seen}):uiText("rollupCostNone");
c[4].textContent=uiTrack.spanN?uiText("rollupSpan",{
seconds:uiTrack.spanSum.toFixed(1),reported:uiTrack.spanN,
seen:uiTrack.seen}):uiText("rollupSpanNone");}
function roleMetaText(name,mode){
if(mode!=="live")return uiText("roleSample");
const n=uiTrack.counts[name]||0;
if(!n&&!uiTrack.lastAt[name])return uiText("roleNoActivity");
return uiText("roleEvents",{count:n,
when:relTime(uiTrack.lastAt[name])});}
document.addEventListener("visibilitychange",()=>document.body.classList.toggle("tab-hidden",document.hidden));
function renderWizardGranted(){
  const box=$("#wizard-granted");if(!box)return;
  if(!localConnected){
    box.innerHTML=`<p class="hint">${esc(uiText("wizardGrantedPreview"))}</p>`;
    return;}
  const allNames=Object.keys(connectorServer).sort();
  const offCount=allNames.filter(n=>!connectorServer[n].enabled).length;
  const rows=allNames.filter(name=>connectorServer[name].enabled).map(name=>{
    const srv=connectorServer[name];
    const granted=Array.isArray(srv.granted_scopes)
      ?srv.granted_scopes.join(", ")||uiText("noneWord")
      :uiText("notReportedPayload");
    return `<div class="setting"><div><strong>${esc(srv.label||name)}</strong>`+
     `<div class="hint">${esc(uiText(srv.enabled?"enabledWord":"offWord"))} · `+
     `${esc(uiText("grantedRow",{granted:granted,hosts:(srv.hosts||[]).join(", ")||uiText("hostsNoneLocalOnly")}))}</div></div>`+
     `<span class="badge ${srv.enabled?"on":""}">${esc(uiText(srv.enabled?"grantedBadge":"notGrantedBadge"))}</span></div>`;});
  box.innerHTML=(rows.join("")||
    `<p class="hint">${esc(uiText("noConnectorsReported"))}</p>`)+
    (offCount?`<p class="hint">${offCount} more stay off. Turn them on any time in Settings.</p>`:"");}
function patchRoles(roles,mode){
uiTrack.mode=mode;
const grid=$("#role-cards");
for(const r of roles){
let card=grid.querySelector('[data-role="'+CSS.escape(r.name)+'"]');
const info=ROLE_INFO.find(x=>x[0]===r.name)||[r.name,""];
if(!card){
card=mk("div","card role-card");card.style.margin="0";
card.dataset.role=r.name;
const roleDesc=info[2]?uiText(info[2]):info[1];
card.innerHTML=`<h3><span class="role-dot" aria-hidden="true"></span>`+
`${esc(r.name)}</h3><p class="hint" data-role-desc>${esc(roleDesc)}</p>`+
`<p class="role-meta"><span class="status-chip" data-chip></span>`+
`<span data-role-meta></span></p>`+
`<p class="hint" data-role-last></p>`;
grid.appendChild(card);}
const descEl=card.querySelector("[data-role-desc]");
if(descEl)descEl.textContent=info[2]?uiText(info[2]):info[1];
const key=statusKey(r.status);
card.dataset.status=key;
const chip=card.querySelector("[data-chip]");
if(chip.textContent!==String(r.status))chip.textContent=r.status;
chip.dataset.status=key;
card.querySelector("[data-role-meta]").textContent=
roleMetaText(r.name,mode);
card.querySelector("[data-role-last]").textContent=mode==="live"
?uiText("roleLastActivity",{summary:r.last_summary||uiText("noneWord")})
:uiText("roleSampleData");
if(mode==="live"&&Number.isFinite(r.last_at)&&r.last_at)
uiTrack.lastAt[r.name]=Math.max(uiTrack.lastAt[r.name]||0,r.last_at);}
patchRollup();
if(!relTimer)relTimer=setInterval(()=>{if(document.hidden||
!$("#view-roles").classList.contains("active"))return;
$$("#role-cards [data-role]").forEach(c=>{c.querySelector("[data-role-meta]")
.textContent=roleMetaText(c.dataset.role,uiTrack.mode);});patchRollup();},30000);}
function renderRoles(roles,mode){patchRoles(roles,mode);}
function renderBlackboard(entries,mode){
liveBoard=entries;
const box=$("#blackboard");
const keys=state.settings.language+"\n"+entries.map(e=>e.key).join("\n");
if(box.dataset.keys===keys&&entries.length){
entries.forEach((e,i)=>{
const row=box.children[i];if(!row)return;
row.querySelector("strong").textContent=e.key;
row.querySelector(".hint").textContent=
e.value+" · "+(e.source||"");});
return;}
box.dataset.keys=keys;
box.innerHTML=entries.length?entries.map((e,i)=>
`<div class="setting"><div><strong>${esc(e.key)}</strong>`+
`<div class="hint">${esc(e.value)} · ${esc(e.source||"")}</div></div>`+
`<button data-board="${esc(i)}">${esc(uiText("seeProof"))}</button></div>`).join("")
:`<p class="hint">${esc(uiText("blackboardEmpty"))}</p>`;}
function showEvidence(entry,btn){
const panel=$("#evidence-panel");
$$("#blackboard .setting").forEach(r=>r.removeAttribute("aria-current"));
if(btn){const row=btn.closest(".setting");
if(row)row.setAttribute("aria-current","true");}
panel.textContent=uiText("evidenceSource",{
evidence:entry.evidence,
source:entry.source||uiText("unknownSource"),
tail:uiText(localConnected?"evidenceLiveTail":"evidenceSampleTail")});
if(!reducedMotion()&&panel.animate)panel.animate([{opacity:0},{opacity:1}],{duration:120});}
function evBodyText(e){
const bits=[uiText("recordedAction"),uiText("evKind",{kind:e.kind}),
uiText("evAttribution",{role:e.role}),uiText("evSeq",{seq:e.seq})];
if(e.tool&&typeof e.tool.name==="string")
bits.push(uiText("evTool",{name:e.tool.name})+
(e.tool.scope?uiText("evScope",{scope:e.tool.scope}):"")+
(e.tool.status?" · "+e.tool.status:""));
if(e.usage&&Number.isFinite(e.usage.cost_usd))
bits.push(uiText("evCost",{amount:e.usage.cost_usd}));
if(Number.isFinite(e.started_at)&&Number.isFinite(e.ended_at))
bits.push(uiText("evSpan",{
seconds:(e.ended_at-e.started_at).toFixed(1)}));
const hit=liveBoard.find(b=>e.summary&&
(e.summary.includes(b.key)||b.key.includes(e.kind)));
if(hit)bits.push(uiText("evProof",{key:hit.key}));
return bits.join(" · ");}
function renderEvents(events){
const list=$("#event-stream");
if(!events.length&&!list.querySelector("li.ev")){
if(!list.children.length)
list.innerHTML=`<li class="hint">${esc(uiText("eventsEmpty"))}</li>`;
return;}
const ph=list.querySelector("li.hint");if(ph)ph.remove();
const nearBottom=list.scrollHeight-list.scrollTop-
list.clientHeight<40||!list.dataset.scrolled;
for(const e of events){
if(list.querySelector('[data-seq="'+e.seq+'"]'))continue;
const at=Number.isFinite(e.at)?e.at:0;
const handoff=e.handoff&&typeof e.handoff.from==="string"&&
typeof e.handoff.to==="string"?e.handoff:null;
if(uiTrack.prevRole&&uiTrack.prevRole!==e.role){
const chip=mk("li","handoff"+(handoff?" solid":""));
chip.setAttribute("aria-hidden","true");const sp=mk("span");
sp.textContent=(handoff?handoff.from:uiTrack.prevRole)+" → "+
(handoff?handoff.to:e.role)+(handoff
?(handoff.reason?" · "+handoff.reason:"")
:uiText("recordedAttribution"));
chip.appendChild(sp);list.appendChild(chip);}
const li=mk("li","ev");li.dataset.seq=e.seq;li.dataset.role=e.role;
li.dataset.family=String(e.kind||"").split(".")[0];
const head=mk("button","ev-head");head.setAttribute("aria-expanded","false");
const ico=mk("span",null,kindIcon(e.kind));ico.setAttribute("aria-hidden","true");
head.append(ico,mk("strong",null,e.role),mk("span","badge","#"+e.seq),
mk("span","ev-summary",e.summary||""));
if(at){const t=mk("time","ev-time");t.dateTime=new Date(at*1000).toISOString();
t.textContent=new Date(at*1000).toLocaleTimeString([],
{hour:"2-digit",minute:"2-digit",second:"2-digit"});
head.appendChild(t);}
if(at&&uiTrack.prevAt&&at>=uiTrack.prevAt){
const gap=at-uiTrack.prevAt,g=mk("span","ev-gap","+"+uiText("gapLabel",{gap:gap<60?gap+"s":gap<3600?Math.floor(gap/60)+"m":Math.floor(gap/3600)+"h"}));
setLabel(g,uiText("gapAria",{seconds:gap}),
uiText("gapTip",{seconds:gap}));
head.appendChild(g);}
const body=mk("div","ev-body"),inner=mk("div");inner.textContent=(e.summary||"")+"\n"+evBodyText(e);
inner.style.whiteSpace="pre-wrap";body.appendChild(inner);
head.addEventListener("click",()=>{
const open=li.classList.toggle("open");
head.setAttribute("aria-expanded",open?"true":"false");});
li.append(head,body);list.appendChild(li);motionEnter(li);
uiTrack.seen+=1;uiTrack.counts[e.role]=(uiTrack.counts[e.role]||0)+1;
if(at){uiTrack.lastAt[e.role]=at;uiTrack.last=
Math.max(uiTrack.last,at);uiTrack.prevAt=at;}
uiTrack.prevRole=e.role;
uiTrack.total=Math.max(uiTrack.total,e.seq);
if(e.usage&&Number.isFinite(e.usage.cost_usd)){
uiTrack.costSum+=e.usage.cost_usd;uiTrack.costN+=1;}
if(Number.isFinite(e.started_at)&&Number.isFinite(e.ended_at)&&
e.ended_at>=e.started_at){
uiTrack.spanSum+=e.ended_at-e.started_at;uiTrack.spanN+=1;}
const card=document.querySelector(
'[data-role="'+CSS.escape(e.role)+'"]');
if(card){card.classList.add("flash");
const chip=card.querySelector("[data-chip]");
const wasIdle=card.dataset.status==="idle";
if(chip&&wasIdle)chip.textContent=uiText("activeJustRecorded");
setTimeout(()=>{card.classList.remove("flash");
if(chip&&wasIdle&&localConnected)chip.textContent="idle";},1200);
const meta=card.querySelector("[data-role-meta]");
if(meta)meta.textContent=roleMetaText(e.role,uiTrack.mode);}}
let evs=$$("li.ev",list);
while(evs.length>50){
const victim=evs.find(x=>!x.classList.contains("open")&&
!x.contains(document.activeElement));
if(!victim)break;
const prev=victim.previousElementSibling;
if(prev&&prev.classList.contains("handoff"))prev.remove();
victim.remove();evs=$$("li.ev",list);}
if(events.length>3)$("#event-summary").textContent=
uiText("newRecordedEvents",{count:events.length});
if(nearBottom){list.scrollTop=list.scrollHeight;
$("#new-events").hidden=true;}
else $("#new-events").hidden=false;
patchRollup();}
/* One diff renderer for every approval surface (decision
   card, Proof review list, approval history): +/- counts,
   truncation and BOM flags, escaped unified diff. */
function diffDetailsHtml(fw){
if(!fw||typeof fw.diff!=="string")return "";
return `<details open><summary>${esc(uiText("diffSummary",{
kind:uiText(fw.is_new?"newFile":"existingFile"),
additions:fw.additions,deletions:fw.deletions,
unchanged:fw.unchanged?uiText("diffUnchanged"):"",
truncated:fw.diff_truncated?uiText("diffTruncated"):"",
bom:fw.existing_bom?uiText("diffBom"):""}))}`+
`</summary><pre class="diff">${esc(fw.diff||uiText("noLineChanges"))}</pre></details>`;}
/* MCP call summary on the approval card: tool name plus
   argument/descriptor hashes, never argument values. */
function mcpCallHtml(mc){
if(!mc)return "";
return `<p class="hint">${esc(uiText("mcpCallSummary",{
tool:mc.tool||"",server:mc.server_id||"",risk:mc.risk||"",
args:String(mc.arguments_hash||"").slice(0,16),
desc:String(mc.descriptor_hash||"").slice(0,16)}))}</p>`;}
/* One Proof summary: exact call, outcome state, evidenced
   requirements and the hash-chained ledger size. */
function proofSummaryHtml(d){
if(!d||!d.call_hash)return "";
const reqs=Array.isArray(d.requirements)?d.requirements:[];
const ledger=Array.isArray(d.proof_ledger)?d.proof_ledger:[];
return esc(uiText("proofSummary",{
hash:String(d.call_hash).slice(0,12),
outcome:d.outcome_state||uiText("pendingWord"),
proof:reqs.length?uiText("proofRequirements",{
done:reqs.filter(r=>r.satisfied).length,total:reqs.length}):"",
ledger:ledger.length?uiText("proofLedger",{count:ledger.length,
plural:ledger.length===1?"y":"ies",
head:String(ledger[ledger.length-1].hash||"").slice(0,12)}):"",
error:d.agent_result&&d.agent_result.error
?" · "+d.agent_result.error:""}));}
function decisionCardHtml(d,mode){
const left=Math.max(0,(d.expires_at||0)-
Math.floor(Date.now()/1000));
return `<div class="card" style="margin:12px 0" `+
`data-decision="${esc(d.id)}" data-expires="${esc(d.expires_at||0)}" `+
`data-created="${esc(d.created_at||0)}"><h3>${esc(d.action)} `+
`<span class="badge">${esc(uiText(mode==="live"?"singleUseBadge":"sampleSimulationBadge"))}</span></h3>`+
`<p>${esc(uiText("detailLabel2",{detail:d.detail}))}<br><span class="badge ${/send|spending|public|write|delete/i.test(d.scope||"")?"scope-risk":"scope-read"}">${esc(uiText("scopeBadge",{scope:d.scope}))}</span><br>`+
`${esc(uiText("statusLabel",{status:""}))}<strong>${esc(d.status)}</strong>`+
(d.status==="pending"
?` · <span data-ttl-text>${esc(uiText("expiresIn",{time:Math.floor(left/60)+":"+String(left%60).padStart(2,"0")}))}</span>`:"")+
`</p>`+(d.status==="pending"
?`<div class="ttl${left<60?" low":""}" aria-hidden="true">`+
`<i style="--ttl:${Math.max(0,Math.min(1,left/Math.max(1,(d.expires_at||0)-(d.created_at||(d.expires_at||0)-300)))).toFixed(3)}"></i></div>`:"")+
`<p class="hint">${esc(d.effect||"")}</p>`+
(d.call_hash?`<p class="hint">${proofSummaryHtml(d)}</p>`:"")+
diffDetailsHtml(d.file_write)+mcpCallHtml(d.mcp_call)+
(d.plan&&Array.isArray(d.plan.lines)
?`<div class="plan-lines"><p class="hint">${esc(uiText("frozenPlan",{
version:d.plan.version,hash:String(d.plan.hash||"").slice(0,12),
annotations:d.plan.annotation_hash?uiText("planAnnotations",{
hash:String(d.plan.annotation_hash).slice(0,12)}):""}))}</p>`+d.plan.lines.map((line,i)=>{
const note=(d.plan.annotations||[]).find(a=>a.line===i+1);
return `<div class="plan-line"><span>${i+1}. `+
`${esc(line)}</span>`+(d.status==="pending"
?`<textarea data-plan-line="${i+1}" rows="1" `+
`maxlength="500" aria-label="${esc(uiText("commentPlanLine",{line:i+1}))}" `+
`placeholder="${esc(uiText("commentThisLine"))}">${esc(note?note.comment:"")}</textarea>`
:(note?`<span class="hint"> — ${esc(note.comment)}</span>`:""))+
`</div>`;}).join("")+(d.status==="pending"
?`<div class="row"><button type="button" class="icon-btn" `+
`data-plan-annotate="${esc(d.id)}" aria-label="${esc(uiText("savePlanComments"))}" `+
`data-tip="${esc(uiText("savePlanCommentsTip"))}">`+
`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>`+
`<span class="sr-only">${esc(uiText("savePlanComments"))}</span></button></div>`:"")+
`</div>`:"")+
(d.status==="pending"
?`<div class="row"><button class="primary" `+
`data-decision-approve="${esc(d.id)}">${esc(uiText("approveOnce"))}</button>`+
(d.always_allowable?`<button data-decision-always="`+
`${esc(d.id)}">${esc(uiText("alwaysAllow"))}</button>`:"")+
`<button data-decision-reject="${esc(d.id)}">${esc(uiText("rejectWord"))}</button></div>`
:"")+`</div>`;}
function tickTtl(){
const cards=$$("#decision-list [data-decision]");
const pending=cards.filter(c=>c.querySelector("[data-ttl-text]"));
if(!pending.length){clearInterval(ttlTimer);ttlTimer=null;return;}
if(document.hidden)return;
const now=Math.floor(Date.now()/1000);
for(const c of pending){
const exp=Number(c.dataset.expires),cre=Number(c.dataset.created)||exp-300;
const left=Math.max(0,exp-now);
c.querySelector("[data-ttl-text]").textContent=uiText("expiresIn",{
time:Math.floor(left/60)+":"+String(left%60).padStart(2,"0")});
const bar=c.querySelector(".ttl");
if(bar){bar.classList.toggle("low",left<60);
bar.firstElementChild.style.setProperty("--ttl",
Math.max(0,Math.min(1,left/Math.max(1,exp-cre))).toFixed(3));}}}
let lastDecisions=null,lastDecisionsMode="demo";
let lastPendingCount=null;
function renderDecisions(list,mode){
lastDecisions=list;lastDecisionsMode=mode;
uiTrack.pending=list.filter(d=>d.status==="pending").length;
const box=$("#decision-list");
const ids=state.settings.language+"\n"+mode+"\n"+list.map(d=>[
  d.id,d.status,d.scope,d.action||"",d.detail||"",
  d.effect||"",d.created_at||"",d.expires_at||"",
  d.always_allowable?"1":"0",
  d.plan?d.plan.version_hash:""].join(":")).join("\n");
const renderedCards=$$("[data-decision]",box).length;
if(box.dataset.ids===ids&&renderedCards===list.length){
for(const d of list){
const card=box.querySelector(
'[data-decision="'+CSS.escape(d.id)+'"]');
if(card){card.dataset.expires=d.expires_at||0;
card.dataset.created=d.created_at||0;}}
}else{
box.dataset.ids=ids;
box.innerHTML=(list.length
?list.map(d=>decisionCardHtml(d,mode)).join("")
:`<div class="empty-state"><span class="empty-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z"/><path d="m9 12 2 2 4-4"/></svg></span><p>${esc(uiText("emptyApprovals"))}</p><button type="button" id="empty-approval-action">${esc(uiText("emptyApprovalsAction"))}</button></div>`)
+(mode==="live"&&Number.isInteger(lastPendingCount)
  &&lastPendingCount>list.length
  ?`<p class="hint">${esc(uiText("morePendingCards",
      {count:lastPendingCount-list.length}))}</p>`:"");
$$("[data-decision]",box).forEach(motionEnter);}
if(uiTrack.pending&&!ttlTimer)ttlTimer=setInterval(tickTtl,1000);
if(!uiTrack.pending&&ttlTimer){clearInterval(ttlTimer);ttlTimer=null;}
patchRollup();}
function validatedLiveState(data){
  if(!data||data.ok!==true||data.app!=="NeuGI MotherShip"||
     !Number.isInteger(data.seq)||data.seq<0||
     !data.run||typeof data.run.status!=="string"||
     !Array.isArray(data.roles)||data.roles.length!==4||
     !Array.isArray(data.blackboard)||
     !Array.isArray(data.decisions)||
     !Array.isArray(data.recent_events))
    throw new Error(uiText("errMalformedLive"));
  for(const r of data.roles)
    if(!ROLE_INFO.some(x=>x[0]===r.name)||
       typeof r.status!=="string")
      throw new Error(uiText("errMalformedRole"));
  for(const e of data.blackboard)
    if(!e||typeof e.key!=="string"||typeof e.value!=="string"||
       typeof e.evidence!=="string")
      throw new Error(uiText("errMalformedBoard"));
  for(const d of data.decisions)
    if(!d||typeof d.id!=="string"||typeof d.action!=="string"||
       typeof d.scope!=="string"||d.status!=="pending")
      throw new Error(uiText("errMalformedCard"));
  return data;}
async function refreshLiveState(){
  const raw=await api("/api/state",null);
  /* Audit v0.10.21 #6: approval render is isolated from
     roles/blackboard validation.  One malformed entry
     elsewhere must not blank the approval list+badge;
     malformed cards are skipped, pending_count (server
     truth) still drives the badge. */
  if(raw&&Array.isArray(raw.decisions)){
    const cards=raw.decisions.filter(d=>d
      &&typeof d.id==="string"
      &&typeof d.action==="string"
      &&typeof d.scope==="string"
      &&d.status==="pending");
    lastPendingCount=Number.isInteger(raw.pending_count)
      ?raw.pending_count:cards.length;
    renderDecisions(cards,"live");
    setProofBadge(lastPendingCount);}
  const data=validatedLiveState(raw);
  liveSeq=Math.max(liveSeq,data.seq);
  $("#live-dot").classList.add("on");
  $("#live-state").textContent=uiText("liveStateConnected");
  $("#run-state").textContent=uiText("runStateConnected",
    {status:data.run.status,detail:data.run.detail||""});
  const badge=$("#roles-badge");
  badge.textContent=uiText("rolesBadgeConnected");
  uiTrack.total=Math.max(uiTrack.total,data.seq);
  renderRoles(data.roles,"live");
  renderBlackboard(data.blackboard,"live");
  /* /api/state is the reconciliation source on every poll:
     badge heals from pending_count even if decision.created
     was missed or /api/review is temporarily unavailable. */
  setProofBadge(Number.isInteger(data.pending_count)
    ?data.pending_count:data.decisions.length);
  return data;}
async function pollLive(){
  if(!localConnected)return;
  try{
    const data=await api("/api/events?since="+liveSeq,null);
    if(!data||!Array.isArray(data.events)||
       !Number.isInteger(data.seq))
      throw new Error(uiText("errMalformedEvents"));
    liveDelay=2000;
    if(data.events.length){
      liveSeq=data.seq;
      renderEvents(data.events);
    }else{liveSeq=Math.max(liveSeq,data.seq);}
    /* Reconcile approval list + badge from /api/state on
       EVERY poll, not only when an event arrives.  A card
       minted through an API path whose event was missed must
       still appear within one poll (reaudit v8.1 section 7d).
       refreshProofBadge cross-checks /api/review; state has
       already healed the badge if review fails. */
    await refreshLiveState();
    await refreshProofBadge().catch(()=>{});
    pollCount+=1;
    if(data.events.length)
      await refreshConnectedState().catch(()=>{});
    else if(pollCount%5===0)
      await Promise.allSettled([loadApprovalRules(),
        loadApprovalHistory(),loadCheckpoints()]);
  }catch(e){
    if(e&&e.status===401){stopLivePolling();
      $("#live-state").textContent=uiText("livePollingStopped");
      return;}
    liveDelay=Math.min(liveDelay*2,15000);
    $("#live-state").textContent=uiText("livePollingInterrupted",
      {error:e.message,seconds:Math.round(liveDelay/1000)});}
  if(localConnected)
    liveTimer=setTimeout(pollLive,
      document.hidden?Math.max(liveDelay,10000):liveDelay);}
function startLivePolling(){
  stopLivePolling();liveDelay=2000;
  $("#decision-card").hidden=true;
  const demoRun=$("#demo-run");if(demoRun)demoRun.hidden=true;
  $("#decision-mode").textContent=uiText("decisionModeConnected");
  refreshLiveState().then(data=>{
    renderEvents(data.recent_events||[]);
    liveTimer=setTimeout(pollLive,liveDelay);
  }).catch(e=>{$("#live-state").textContent=
    uiText("liveStateFailed",{error:e.message});});}
function stopLivePolling(){
  if(liveTimer)clearTimeout(liveTimer);
  liveTimer=null;}
function renderDemoDynamic(){
  stopLivePolling();liveSeq=0;
  Object.assign(uiTrack,{counts:{},lastAt:{},total:0,pending:0,last:0,costSum:0,costN:0,spanSum:0,spanN:0,seen:0,prevRole:"",prevAt:0});
  $("#live-dot").classList.remove("on");
  $("#decision-card").hidden=false;
  const demoRun=$("#demo-run");if(demoRun)demoRun.hidden=false;
  $("#decision-mode").textContent=uiText("decisionModeDemo");
  $("#roles-badge").textContent=uiText("rolesBadgeDemo");
  $("#live-state").textContent=uiText("liveStateDemo");
  $("#run-state").textContent=uiText("runStateDemo");
  $("#event-stream").innerHTML=
   `<li class="hint">${esc(uiText("eventStreamDemo"))}</li>`;
  renderRoles(ROLE_INFO.map(([name])=>({name:name,
    status:"idle",last_summary:""})),"demo");
  renderBlackboard(DEMO_BOARD,"demo");
  renderDecisions(demoDecisions.filter(
    d=>d.status==="pending"),"demo");}
$("#new-events").addEventListener("click",()=>{const l=$("#event-stream");l.scrollTop=l.scrollHeight;$("#new-events").hidden=true;});
document.addEventListener("click",e=>{
  if(e.target.closest("#rail-tab-approval"))
    refreshApprovals().catch(()=>{});});
document.addEventListener("visibilitychange",()=>{
  if(!document.hidden)refreshApprovals().catch(()=>{});});
$("#event-stream").addEventListener("scroll",e=>{e.currentTarget.dataset.scrolled="1";});
document.addEventListener("click",async e=>{
  const board=e.target.closest("[data-board]");
  if(board){const entry=liveBoard[Number(board.dataset.board)];
    if(entry)showEvidence(entry,board);return;}
  const btn=e.target.closest("[data-decision-approve],"+
"[data-decision-always],[data-decision-reject]");
  if(btn){const ds=btn.dataset;
    const id=ds.decisionApprove||ds.decisionAlways||
      ds.decisionReject;
    const verdict=ds.decisionApprove?"approve":
      ds.decisionAlways?"always":"reject";
    btn.disabled=true;
    const cardEl=btn.closest("[data-decision]");
    if(cardEl)cardEl.querySelectorAll("button")
      .forEach(b=>{b.disabled=true;});
    if(localConnected){
      try{
        const known=(lastDecisions||[]).find(
          d=>d.id===id);
        const r=await api("/api/decisions/resolve",
          {id:id,verdict:verdict},null,
          known&&known.scope===
            "workspace:checkpoint-restore"
            ?120000:60000);
        toast(uiText("approvalCardOutcome",{status:r.status,scope:uiText(verdict==="always"?"scopeRemembered":"scopeOnce"),outcome:r.outcome_state||r.status,tail:r.agent_result&&r.agent_result.error?". "+r.agent_result.error:"."}));
        await refreshApprovals();loadReview().catch(()=>{});
      }catch(err){toast(err&&err.status===409
        ?uiText("cardAlreadyDecided")
        :uiText("cardNotResolved",
          {error:err.message+uiText("cardsOnceExpire")}));
        refreshApprovals().catch(()=>{});}
    }else{
      const d=demoDecisions.find(x=>x.id===id);
      if(d&&d.status==="pending"){
        d.status=verdict==="reject"?"rejected":"approved";
        toast(uiText("sampleCardOnce",{status:d.status}));}
      renderDecisions(demoDecisions.filter(
        x=>x.status==="pending"),"demo");}
    return;}
});
$("#decision-create").addEventListener("click",async ()=>{
  const action=$("#decision-action").value.trim();
  const detail=$("#decision-detail").value.trim();
  const scope=$("#decision-scope").value.trim();
  if(!action||!detail||!scope){
    toast(uiText("fillApprovalFirst"));return;}
  if(localConnected){
    try{
      const d=await api("/api/decisions",
        {action:action,detail:detail,scope:scope});
      toast(uiText("approvalCardCreated",
        {action:d.action,scope:d.scope}));
      await refreshApprovals();
    }catch(err){toast(uiText("cardNotCreated",{error:err.message}));}
  }else{
    demoDecisionSeq+=1;
    demoDecisions.push({id:"demo_"+demoDecisionSeq,
      action:action,detail:detail,scope:scope,
      status:"pending",created_at:Math.floor(Date.now()/1000),
      expires_at:Math.floor(Date.now()/1000)+300,
      effect:uiText("sampleEffect")});
    renderDecisions(demoDecisions.filter(
      d=>d.status==="pending"),"demo");
    toast(uiText("sampleCardCreated"));}});
$("#demo-run").addEventListener("click",()=>{
  if(simulationTimer)return;
  const order=["Planner","Reviewer","Critic","Executor"];
  let step=0;
  $("#run-state").textContent=uiText("simRunning");
  const tick=()=>{
    renderRoles(ROLE_INFO.map(([name])=>({name:name,
      status:name===order[step]?uiText("simulatingSample"):"idle",
      last_summary:""})),localConnected?"live":"demo");
    step+=1;
    if(step>order.length){
      clearInterval(simulationTimer);simulationTimer=null;
      $("#run-state").textContent=uiText("simFinished");
      if(localConnected)refreshLiveState().catch(()=>{});
      else renderDemoDynamic();
      return;}};
  tick();simulationTimer=setInterval(tick,700);});
$("#wizard-connect").addEventListener("click",()=>{
  const field=$("#wizard-token");
  $("#local-token").value=field.value;field.value="";
  connectLocal().then(()=>{
    $("#wizard-connect-state").textContent=uiText(localConnected
      ?"wizardConnectedState":"wizardCheckToken");
    if(localConnected)
      document.querySelector('[data-wizard="2"]').click();});});
/* First-run organism opt-in: same one setting as Settings
   Background helper, born OFF. An explicit click is the only
   way on; preview never claims a saved choice. */
async function chooseOrganism(on){
  if(settingsSaveInFlight.has("proactive_daemon")){
    toast(uiText("stillSaving"));return;}
  settingsSaveInFlight.add("proactive_daemon");
  const prev=state.settings.proactive_daemon;
  state.settings.proactive_daemon=on;
  renderSettings();renderOrganismOptin();
  const r=await persistSetting("proactive_daemon");
  settingsSaveInFlight.delete("proactive_daemon");
  if(r==="failed"){state.settings.proactive_daemon=prev;
    renderSettings();renderOrganismOptin();
    refreshConnectedState().catch(()=>{});return;}
  if(r==="demo"){state.settings.proactive_daemon=false;
    renderSettings();renderOrganismOptin();
    toast(uiText("previewNotSaved"));return;}
  renderOrganismOptin();
  loadSurfaces().catch(()=>{});}
const organismOnBtn=$("#wizard-organism-on");
if(organismOnBtn)organismOnBtn.addEventListener("click",
  ()=>chooseOrganism(true));
const organismOffBtn=$("#wizard-organism-off");
if(organismOffBtn)organismOffBtn.addEventListener("click",
  ()=>chooseOrganism(false));
/* Composer + persona + always-allow rules wiring (app-usable):
   model/effort/mode selects are populated from GET /api/composer
   and ride the POST /api/chat body (server validates against its
   allowlists and echoes them in the done event). Attach reads
   text files in the page and sends them as fenced data; PDF and
   image attach is not wired and is refused by name. Stop aborts
   the streaming fetch. Persona saves via POST /api/persona.
   Always-allow rules list via GET /api/approvals/rules and
   revoke via POST /api/approvals/revoke. Experimental surfaces
   (computer-use, voice, screen watch, browser) stay OFF. */
/* One owner for composer state: attachments, the in-flight
   stream, and the send/stop slot all read/write here only. */
let composerAttachments=[];
let chatAbort=null;
let chatInFlight=false;
function refreshComposer(){
  const box=$("#composer-text"),send=$("#composer-send"),
        stop=$("#composer-stop");
  if(box){box.style.height="auto";
    box.style.height=Math.min(box.scrollHeight,160)+"px";
    box.style.overflowY=box.scrollHeight>160?"auto":"hidden";}
  if(send&&stop){
    /* Send and Stop share one 38px slot: streaming swaps the
       occupant, the row never reflows. Empty send stays
       focusable with aria-disabled plus its explanation. */
    stop.hidden=!chatInFlight;
    send.hidden=chatInFlight;
    const ready=!!(box&&box.value.trim())&&!chatInFlight;
    send.setAttribute("aria-disabled",ready?"false":"true");
    setLabel(send,uiText("send"),
      ready?uiText("send"):uiText("typeMessageFirst"));
    setLabel(stop,uiText("stop"),uiText("stop"));}}
function applyPersona(persona){
  if(!persona)return;
  const el=$("#persona-name");
  if(el&&persona.name)el.textContent=persona.name;
  for(const key of ["name","vibe","tone","language"]){
    const field=$("#persona-field-"+key);
    if(field&&typeof persona[key]==="string")
      field.value=persona[key];}
  const st=$("#persona-state");
  if(st){st.dataset.stateKey="personaLoaded";
    st.textContent=uiText("personaLoaded");}}
async function loadComposerState(){
  const data=await api("/api/composer",null);
  const fill=(id,options,current)=>{
    const sel=$(id);if(!sel||!Array.isArray(options))return;
    const keep=sel.value||current||"";
    sel.innerHTML=options.map(o=>{
      const value=typeof o==="string"?o:o.id;
      const label=typeof o==="string"?o:o.label;
      return `<option value="${esc(value)}">${esc(label)}</option>`;
    }).join("");
    if([...sel.options].some(o=>o.value===keep))sel.value=keep;};
  fill("#composer-model",data.models,"");
  fill("#composer-effort",data.efforts,data.effort);
  fill("#composer-mode",data.modes,data.mode);
  syncComposerLane();
  return data;}
function syncComposerLane(){
  const lane=$("#composer-lane"),mode=$("#composer-mode");
  if(lane&&mode)lane.textContent=uiText(
    {hybrid:"laneHybrid",plan:"lanePlan",build:"laneBuild",
     discuss:"laneDiscuss"}[mode.value]||"laneHybrid");
  /* Human words for cryptic values (Default/default/hybrid):
     option values stay the exact API strings, only the
     visible label changes, in the current language. */
  const relabel=(sel,map)=>{
    const el=$(sel);if(!el)return;
    [...el.options].forEach(o=>{
      if(map[o.value])o.textContent=uiText(map[o.value]);});};
  relabel("#composer-model",{"":"modelDefault"});
  relabel("#composer-effort",{default:"composerEffortDefault",
    low:"composerEffortLow",high:"composerEffortHigh",
    max:"composerEffortMax"});
  relabel("#composer-mode",{hybrid:"composerModeHybrid",
    plan:"composerModePlan",build:"composerModeBuild",
    discuss:"composerModeDiscuss"});}
$("#composer-mode").addEventListener("change",syncComposerLane);
function renderAttachments(){
  const box=$("#composer-attachments");if(!box)return;
  box.innerHTML=composerAttachments.map((a,i)=>
    `<span class="badge">${esc(uiText("attachmentBadge",{name:a.name,count:a.text.length}))} `+
    `<button type="button" data-attach-remove="${esc(i)}" `+
    `aria-label="${esc(uiText("removeAttachmentAria",{name:a.name}))}" `+
    `data-tip="${esc(uiText("removeAttachmentTip"))}">${esc(uiText("removeWord"))}</button></span>`
  ).join("");}
document.addEventListener("click",e=>{
  const btn=e.target.closest("[data-attach-remove]");if(!btn)return;
  composerAttachments.splice(Number(btn.dataset.attachRemove),1);
  renderAttachments();});
$("#composer-attach-btn").addEventListener("click",()=>{
  $("#composer-attach").click();});
$("#composer-attach").addEventListener("change",async e=>{
  const files=[...e.target.files];e.target.value="";
  for(const file of files){
    if(composerAttachments.length>=5){
      toast(uiText("attachMax"));break;}
    const textLike=file.type.startsWith("text/")||
      /\.(md|py|js|json|csv|log|txt)$/i.test(file.name);
    if(!textLike){
      toast(uiText("attachNotText",{name:file.name}));continue;}
    const text=await file.text().catch(()=>"");
    if(!text.trim()){
      toast(uiText("attachEmpty",{name:file.name}));continue;}
    if(text.length>16000){
      toast(uiText("attachTooLong",{name:file.name,count:text.length}));continue;}
    const total=composerAttachments.reduce(
      (n,a)=>n+a.text.length,0)+text.length;
    if(total>32000){
      toast(uiText("attachTotalTooLong",{count:total}));continue;}
    composerAttachments.push({name:file.name,text:text});}
  renderAttachments();
  if(composerAttachments.length)toast(uiText("attachmentsReady",
    {count:composerAttachments.length}));});
$("#composer-stop").addEventListener("click",()=>{
  if(chatAbort)chatAbort.abort();});
/* Keyboard contract, one submit path: Enter sends/discusses
   per the selected mode, Ctrl+Enter (Cmd+Enter on Mac) builds
   with approval, Shift+Enter is a newline. The form submit
   (Send button) funnels into the same submitComposer. */
$("#composer-text").addEventListener("keydown",e=>{
  if(e.key!=="Enter"||e.isComposing||e.shiftKey)return;
  e.preventDefault();
  submitComposer((e.ctrlKey||e.metaKey)?"build":"send");});
$("#composer-text").addEventListener("input",refreshComposer);
refreshComposer();
async function submitComposer(intent){
  const input=$("#composer-text"), text=input.value.trim();
  if(chatInFlight)return false;
  if(!text){refreshComposer();
    input.focus({preventScroll:true});return false;}
  const modeSel=$("#composer-mode");
  let mode=modeSel?modeSel.value:"hybrid";
  if(intent==="build"){
    /* Ctrl+Enter: direct to Build, approval cards still gate
       risky actions server-side. Selector moves visibly so
       the mode state is never hidden from the user. */
    mode="build";
    if(modeSel&&modeSel.value!=="build"){
      modeSel.value="build";syncComposerLane();}}
  if(localConnected&&!chatSessionId)
    await createChatSession({quiet:true,keepLog:true});
  const sentAttachments=composerAttachments.slice();
  clearChips();
  $("#chat-log").insertAdjacentHTML("beforeend",
    `<div class="msg me"></div>`);
  $("#chat-log").lastElementChild.textContent=text;
  input.value="";refreshComposer();
  if(!localConnected){
    /* The whole preview reply is a preview artifact: it
       carries data-still-demo so connecting hides it whole
       (CSS rule, even if this timer lands after connect)
       instead of leaving "Connect the local app" and a
       preview proof line inside the real conversation.
       Disconnecting brings it back, still honestly
       labelled. The static greeting sample line in
       app.html uses the same single mechanism. */
    setTimeout(()=>{$("#chat-log").insertAdjacentHTML("beforeend",
      `<div class="msg" data-still-demo>${esc(uiText("previewReply"))}<div class="proof">`+
      `${esc(uiText("previewReplyProof"))}</div></div>`);
      renderFollowupChips();
      window.scrollTo(0,document.body.scrollHeight);},350);
    return false;}
  chatInFlight=true;syncVoicePill();refreshComposer();
  const turnSource=voiceTurnPending?"voice":undefined;
  voiceTurnPending=false;
  try{
    const ok=await streamChat(text,sentAttachments,mode,
      turnSource);
    if(ok)clearChatDraft();
    if(ok){
      composerAttachments=composerAttachments.filter(
        a=>!sentAttachments.includes(a));
      renderAttachments();}
    else if(!input.value.trim())input.value=text;
    if(!ok)saveChatDraft();
    return ok;
  }finally{chatInFlight=false;syncVoicePill();
    refreshComposer();}}
/* One refresh for the whole Approvals panel: pending cards,
   always-allow rules and history move together, so the panel
   can never show a created/approved card as missing. */
async function refreshApprovals(){
  if(!localConnected)return;
  /* Badge included: this is the periodic/visibility/float
     reconciliation owner, and the badge must heal here
     even when an event-driven loadReview was lost. The
     badge-only fetch does not re-render the review strip,
     so plan-annotation drafts in Proof are never clobbered
     by the periodic tick. */
  await Promise.allSettled([refreshLiveState(),
    loadApprovalRules(),loadApprovalHistory(),
    loadCheckpoints(),refreshProofBadge()]);}
async function loadApprovalRules(){
  const box=$("#approval-rules");if(!box)return;
  if(!localConnected){
    box.innerHTML=`<p class="hint" data-i18n="alwaysAllowConnect">`+
      `${esc(uiText("alwaysAllowConnect"))}</p>`;return;}
  const data=await api("/api/approvals/rules",null);
  const rules=Array.isArray(data.rules)?data.rules:[];
  if(!rules.length){
    box.innerHTML=`<p class="hint">${esc(uiText("noAlwaysAllow"))}</p>`;
    return;}
  box.innerHTML=rules.map(r=>
    `<div class="setting"><div><strong>${esc(r.connector)}`+
    `</strong> ${esc(r.action)} <span class="badge">`+
    `${esc(r.risk||"")} · ${esc(r.mode||"")}</span><div class="hint">${esc(uiText("ruleRow",{id:r.id,expiry:r.expires_at?uiText("ruleExpires",{when:new Date(r.expires_at*1000).toLocaleString()}):uiText("ruleNoExpiry")}))}</div></div>`+
    `<button type="button" data-rule-revoke="${esc(r.id)}">`+
    `${esc(uiText("revokeWord"))}</button></div>`).join("");}
$("#approval-rules-refresh").addEventListener("click",()=>{
  if(!localConnected){toast(
    uiText("previewLoadRules"));
    return;}
  loadApprovalRules().then(()=>toast(uiText("rulesRefreshed")))
    .catch(err=>toast(uiText("rulesNotLoaded",{error:err.message})));});
async function loadApprovalHistory(){
  const box=$("#approval-history");if(!box)return;
  if(!localConnected){
    box.innerHTML=`<p class="hint" data-i18n="approvalHistoryConnect">`+
      `${esc(uiText("approvalHistoryConnect"))}</p>`;return;}
  const data=await api("/api/state",null);
  const rows=Array.isArray(data.approval_history)
    ?data.approval_history:[];
  if(data.decision_store_error){
    box.innerHTML=`<p class="hint">${esc(
      data.decision_store_error)}</p>`;return;}
  if(!rows.length){
    box.innerHTML=`<p class="hint">${esc(uiText("noApprovalCards"))}</p>`;
    return;}
  box.innerHTML=rows.map(d=>
    `<div class="setting"><div><strong>${esc(d.action)}`+
    `</strong> <span class="badge">${esc(d.status)} · `+
    `${esc(d.scope)}</span><div class="hint">`+
    `${esc(uiText("historyCard",{detail:d.detail||"",id:d.id,when:new Date(d.created_at*1000).toLocaleString()}))}`+
    (d.call_hash?` · ${proofSummaryHtml(d)}`:"")+
    `</div>`+diffDetailsHtml(d.file_write)+mcpCallHtml(d.mcp_call)+mcpCallHtml(d.mcp_call)+
    (d.outcome_state==="uncertain"
    ?`<div class="hint">${esc(uiText("outcomeUncertain"))}</div><div class="row">`+
    `<button data-reconcile="succeeded" `+
    `data-card="${esc(d.id)}">${esc(uiText("reconcileSucceeded"))}`+
    `</button><button data-reconcile="failed" `+
    `data-card="${esc(d.id)}">${esc(uiText("reconcileFailed"))}`+
    `</button></div>`:"")+
    `</div></div>`).join("");}
$("#approval-history-refresh").addEventListener("click",()=>{
  if(!localConnected){toast(
    uiText("previewLoadHistory"));
    return;}
  loadApprovalHistory().then(()=>toast(uiText("historyRefreshed")))
    .catch(err=>toast(uiText("historyNotLoaded",{error:err.message})));});
/* Checkpoint timeline (rewind): one owner, this chat panel.
   Snapshot/list call /api/checkpoints directly; Restore only
   mints the exact-call approval card (POST .../restore) and
   scrolls to it in the approval cards below, so the rewind
   itself always runs through the single-use card resolve,
   never from this button. */
function renderCheckpoints(data){
  lastCheckpointData=data;
  const box=$("#checkpoint-list");if(!box)return;
  const emptyState=(textKey,actionKey,action)=>{
    box.innerHTML=`<p class="hint">`+
      `${esc(uiText(textKey))}</p>`+
      `<div class="row"><button type="button" `+
      `class="primary" data-checkpoint-empty-action="`+
      `${action}">${esc(uiText(actionKey))}</button></div>`;};
  if(!localConnected){
    emptyState("checkpointConnect",
      "checkpointConnectAction","connect");return;}
  if(!data||data.open!==true){
    emptyState("checkpointNoProject",
      "checkpointNoProjectAction","project");return;}
  const rows=Array.isArray(data.checkpoints)
    ?data.checkpoints:[];
  if(!rows.length){
    emptyState("checkpointEmpty",
      "checkpointEmptyAction","snapshot");return;}
  box.innerHTML=rows.map(r=>
    `<div class="setting"><div><strong>${esc(r.label)}`+
    `</strong> <span class="badge">`+
    `${esc(String(r.id||"").slice(0,12))}</span>`+
    `<div class="hint">${esc(new Date(
      (r.ts||0)*1000).toLocaleString())}</div></div>`+
    `<button type="button" data-checkpoint-restore=`+
    `"${esc(r.id)}" data-checkpoint-label="${esc(r.label)}" data-tip="`+
    `${esc(uiText("checkpointRestoreTip"))}">`+
    `${esc(uiText("checkpointRestore"))}</button></div>`
    ).join("");}
document.addEventListener("click",e=>{
  const btn=e.target.closest
    ?e.target.closest("[data-checkpoint-empty-action]"):null;
  if(!btn)return;
  const act=btn.dataset.checkpointEmptyAction;
  if(act==="connect")show("welcome");
  else if(act==="project"){
    const add=$("#project-add-open");
    if(add&&!add.disabled)add.click();
    else{const sel=$("#project-switcher");
      if(sel)sel.focus();}}
  else{const label=$("#checkpoint-label");
    if(label)label.focus();}});
async function loadCheckpoints(){
  if(!localConnected){renderCheckpoints(null);return;}
  renderCheckpoints(await api("/api/checkpoints",null,
    null,15000));}
$("#checkpoint-form").addEventListener("submit",async e=>{
  e.preventDefault();
  if(!localConnected){toast(
    uiText("checkpointPreview"));return;}
  const btn=$("#checkpoint-snapshot");
  const label=$("#checkpoint-label").value.trim();
  btn.disabled=true;
  try{
    const data=await api("/api/checkpoints",
      label?{label:label}:{},null,120000);
    $("#checkpoint-label").value="";
    renderCheckpoints({open:true,
      checkpoints:data.checkpoints});
    toast(uiText("checkpointSnapshotDone",
      {label:data.checkpoint
        ?data.checkpoint.label:label}));
  }catch(err){toast(uiText("checkpointSnapshotFailed",
    {error:err.message}));}
  finally{btn.disabled=false;}});
$("#checkpoint-refresh").addEventListener("click",()=>{
  if(!localConnected){toast(
    uiText("checkpointPreview"));return;}
  loadCheckpoints().catch(err=>toast(
    uiText("checkpointLoadFailed",{error:err.message})));});
/* Destructive rollback confirm (Rangga 22 Dec): Restore only
   arms this inline confirm; nothing is requested until the
   user confirms, and the approval card still gates the
   actual rewind after that. */
let pendingCheckpointRestore=null;
function setCheckpointConfirm(id,label){
  pendingCheckpointRestore=id?{id:id,label:label||id}:null;
  const box=$("#checkpoint-confirm");
  if(!box)return;
  box.hidden=!id;
  if(id){
    $("#checkpoint-confirm-text").textContent=
      uiText("checkpointConfirmText",{label:label||id});
    const go=$("#checkpoint-confirm-go");
    if(go)go.focus({preventScroll:true});}}
document.addEventListener("click",async e=>{
  if(e.target.closest("#checkpoint-confirm-cancel")){
    setCheckpointConfirm(null);return;}
  const btn=e.target.closest("[data-checkpoint-restore]");
  if(btn&&!btn.disabled){
    if(!localConnected){toast(
      uiText("checkpointPreview"));return;}
    setCheckpointConfirm(btn.dataset.checkpointRestore,
      btn.dataset.checkpointLabel);return;}
  const go=e.target.closest("#checkpoint-confirm-go");
  if(!go||go.disabled||!pendingCheckpointRestore)return;
  const pending=pendingCheckpointRestore;
  go.disabled=true;
  try{
    await api("/api/checkpoints/"+
      encodeURIComponent(pending.id)+
      "/restore",{},null,15000);
    setCheckpointConfirm(null);
    toast(uiText("checkpointRestoreProposed"));
    await refreshApprovals();
    setCheckpoint(false,false);
    const live=$("#decision-live");
    if(live)live.scrollIntoView(
      {behavior:"smooth",block:"start"});
  }catch(err){toast(uiText("checkpointRestoreFailed",
    {error:err.message}));}
  finally{go.disabled=false;}});
document.addEventListener("click",async e=>{
  const rec=e.target.closest("[data-reconcile]");
  if(rec){
    const evidence=window.prompt(uiText("evidencePrompt"),"");
    if(!evidence||!evidence.trim())return;
    rec.disabled=true;
    try{
      await api("/api/decisions/reconcile",
        {id:rec.dataset.card,outcome:rec.dataset.reconcile,
         evidence:evidence.trim()});
      toast(uiText("reconciledAs",{value:rec.dataset.reconcile}));
      loadApprovalHistory();
    }catch(err){rec.disabled=false;
      toast(uiText("notReconciled",{error:err.message}));}
    return;}
  const btn=e.target.closest("[data-rule-revoke]");if(!btn)return;
  btn.disabled=true;
  try{
    await api("/api/approvals/revoke",
      {rule_id:btn.dataset.ruleRevoke});
    toast(uiText("ruleRevoked"));
    await refreshApprovals();
  }catch(err){btn.disabled=false;
    toast(uiText("ruleNotRevoked",{error:err.message}));}});
$("#persona-form").addEventListener("submit",async e=>{
  e.preventDefault();
  if(!localConnected){toast(
    uiText("personaPreview"));return;}
  const fields={};
  for(const key of ["name","vibe","tone","language"]){
    const value=$("#persona-field-"+key).value.trim();
    if(value)fields[key]=value;}
  if(!Object.keys(fields).length){
    toast(uiText("personaFillFirst"));return;}
  try{
    const saved=await api("/api/persona",{fields:fields});
    applyPersona(saved.persona);
    const personaStateEl=$("#persona-state");
    personaStateEl.dataset.stateKey="personaSavedState";
    personaStateEl.textContent=uiText("personaSavedState");
    toast(uiText("personaSaved"));
  }catch(err){toast(uiText("personaNotSaved",{error:err.message}));}});
/* Chat + decision card */
/* Real chat transport (app-usable Turn 1): when connected to
   the local server the composer streams POST /api/chat SSE
   (route -> recall -> token* -> done|error) and renders token
   by token with a proof line naming the mode honestly
   (dummy/mock/live), recalled memories, and first-token ms.
   Not connected: labelled demo preview, nothing sent. */
let chatHistory=[];
/* Persistent chat sessions: the server owns saved
   conversations (/api/chat/sessions); this page keeps only
   the active id + per-session composer drafts in
   localStorage, so a reload resumes where the human left
   off instead of starting amnesiac. */
let chatSessions=[];
let chatSessionId=null;
try{chatSessionId=localStorage.getItem("ms-chat-session")||null;}
catch(_e){chatSessionId=null;}
/* Pin the log to the bottom while streaming, unless the
   reader scrolled up (composer itself is fixed by CSS). */
(function(){
  const log=$("#chat-log"); if(!log)return;
  let pinned=true;
  log.addEventListener("scroll",()=>{
    pinned=log.scrollHeight-log.scrollTop-log.clientHeight<80;
  },{passive:true});
  new MutationObserver(()=>{
    if(pinned)log.scrollTop=log.scrollHeight;
  }).observe(log,{childList:true,characterData:true,subtree:true});
})();
/* Chat experience (20 Dec 2026, Rangga): safe markdown render
   for assistant replies, collapsible Thoughts, and a reveal
   that actually feels like streaming. Model text is NEVER
   injected as HTML: every node is built with createElement /
   createTextNode, links are http(s)-only with rel=noopener,
   images degrade to links (no remote loads, CSP-clean). */
const MD_INLINE=/(`+)([\s\S]*?)\1|!\[([^\]\n]*)\]\((https?:\/\/[^\s)]+)\)|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|\*\*([\s\S]+?)\*\*|__([\s\S]+?)__|\*([^*\n]+?)\*|_([^_\n]+?)_|~~([\s\S]+?)~~|(https?:\/\/[^\s<]+[^\s<.,;:!?)\]])/g;
function mdEl(tag,cls,text){const n=document.createElement(tag);
  if(cls)n.className=cls;
  if(text!=null)n.textContent=text;return n;}
function mdLink(parent,label,url,depth){
  let parsed=null;
  try{parsed=new URL(url);}catch(_e){parsed=null;}
  if(!parsed||(parsed.protocol!=="http:"&&
      parsed.protocol!=="https:")){
    parent.appendChild(document.createTextNode(label));return;}
  const a=mdEl("a",null);a.href=parsed.href;
  a.target="_blank";a.rel="noopener noreferrer";
  appendInline(a,label,depth+1);parent.appendChild(a);}
function appendInline(parent,text,depth){
  depth=depth||0;
  if(depth>4||!text){
    if(text)parent.appendChild(document.createTextNode(text));
    return;}
  /* Fresh regex per call: appendInline recurses for bold/
     link text, and a shared global lastIndex would be
     clobbered by the inner call, looping the outer scan. */
  const re=new RegExp(MD_INLINE.source,"g");
  let last=0,m;
  while((m=re.exec(text))!==null){
    if(m.index>last)parent.appendChild(
      document.createTextNode(text.slice(last,m.index)));
    const [whole,,code,imgAlt,imgUrl,linkText,linkUrl,
      boldStar,boldUnder,italStar,italUnder,strike,bare]=m;
    if(code!=null){
      parent.appendChild(mdEl("code","md-inline-code",
        code.replace(/^ | $/g,"")));}
    else if(imgUrl!=null){
      mdLink(parent,imgAlt||imgUrl,imgUrl,depth);}
    else if(linkUrl!=null){
      mdLink(parent,linkText,linkUrl,depth);}
    else if(boldStar!=null||boldUnder!=null){
      const s=mdEl("strong");
      appendInline(s,boldStar!=null?boldStar:boldUnder,depth+1);
      parent.appendChild(s);}
    else if(italStar!=null||italUnder!=null){
      /* snake_case_words are not italics: underscore emphasis
         needs a non-word boundary before the opener. */
      const before=m.index>0?text[m.index-1]:"";
      if(italUnder!=null&&/[\w]/.test(before)){
        parent.appendChild(document.createTextNode(whole));}
      else{const s=mdEl("em");
        appendInline(s,italStar!=null?italStar:italUnder,
          depth+1);
        parent.appendChild(s);}}
    else if(strike!=null){
      const s=mdEl("s");appendInline(s,strike,depth+1);
      parent.appendChild(s);}
    else if(bare!=null){mdLink(parent,bare,bare,depth);}
    last=m.index+whole.length;
    if(whole.length===0)re.lastIndex++;}
  if(last<text.length)parent.appendChild(
    document.createTextNode(text.slice(last)));}
const COPY_PATHS=["M9 9h11v11H9z",
  "M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"];
function copyIcon(){return svgIcon(COPY_PATHS);}
async function copyTextToClipboard(text){
  try{
    if(navigator.clipboard&&window.isSecureContext){
      await navigator.clipboard.writeText(text);return true;}
  }catch(_e){/* fall through to the legacy path */}
  try{
    const ta=document.createElement("textarea");
    ta.value=text;ta.setAttribute("readonly","");
    ta.style.position="fixed";ta.style.opacity="0";
    document.body.appendChild(ta);ta.select();
    const ok=document.execCommand("copy");
    ta.remove();return ok;
  }catch(_e){return false;}}
function makeCopyButton(cls,label,tip,getText){
  const btn=mdEl("button",cls);
  btn.type="button";setLabel(btn,tip,tip);
  btn.appendChild(copyIcon());
  const span=mdEl("span",null,label);btn.appendChild(span);
  let timer=null;
  btn.addEventListener("click",async()=>{
    const ok=await copyTextToClipboard(getText());
    span.textContent=uiText(ok?"copiedWord":"copyFailed");
    setLabel(btn,span.textContent,span.textContent);
    btn.classList.toggle("copied",ok);
    clearTimeout(timer);
    timer=setTimeout(()=>{span.textContent=label;
      setLabel(btn,tip,tip);
      btn.classList.remove("copied");},1600);});
  return btn;}
function mdCodeBlock(lang,code,path){
  const wrap=mdEl("div","md-code");
  const head=mdEl("div","md-code-head");
  /* A mothership-file block is a file-write proposal, not
     plain code: name the target path in the header and
     state it is not saved yet. The working action is the
     approval card rendered under this reply (or the
     disabled action with its reason when no card could be
     created); Copy stays secondary. */
  const isProposal=lang==="mothership-file"&&path;
  if(isProposal)wrap.classList.add("md-proposal");
  head.appendChild(mdEl("span","md-code-lang",
    isProposal?uiText("fileProposalLabel",{path:path})
      :(lang||"code")));
  head.appendChild(makeCopyButton("md-copy",uiText("copyWord"),
    uiText(isProposal?"copyProposalTip":"copyCodeTip"),
    ()=>code));
  const pre=mdEl("pre");
  pre.appendChild(mdEl("code",null,code));
  wrap.appendChild(head);wrap.appendChild(pre);
  return wrap;}
function mdTable(rows){
  const wrap=mdEl("div","md-table-wrap");
  const table=mdEl("table","md-table");
  rows.forEach((cells,r)=>{
    const tr=mdEl("tr");
    for(const cell of cells){
      const td=mdEl(r===0?"th":"td");
      appendInline(td,cell,0);tr.appendChild(td);}
    table.appendChild(tr);});
  wrap.appendChild(table);return wrap;}
function splitTableRow(line){
  return line.trim().replace(/^\||\|$/g,"")
    .split("|").map(c=>c.trim());}
/* Fence info string: language plus the one structured
   extra MotherShip emits, path=<relative> on
   mothership-file proposals. Without the path group the
   proposal fence never matched, the file content was
   inline-rendered as prose, and the closing fence opened
   a stray code block: proposal shown with only Copy. */
const MD_FENCE=/^\s*(```+|~~~+)\s*([\w+-]*)(?:[ \t]+path=([^\s`]+))?\s*$/;
const MD_HEADING=/^(#{1,6})\s+(.+?)\s*#*\s*$/;
const MD_HR=/^\s*([-*_])(\s*\1){2,}\s*$/;
const MD_UL=/^(\s*)[-*+]\s+(.*)$/;
const MD_OL=/^(\s*)\d+[.)]\s+(.*)$/;
const MD_QUOTE=/^\s*>\s?(.*)$/;
function mdIsBlockStart(line,next){
  return MD_FENCE.test(line)||MD_HEADING.test(line)||
    MD_HR.test(line)||MD_UL.test(line)||MD_OL.test(line)||
    MD_QUOTE.test(line)||
    (line.includes("|")&&next!=null&&
     /^\s*\|?[\s:|-]+\|?\s*$/.test(next)&&next.includes("-"));}
function renderMarkdownInto(container,source,depth){
  depth=depth||0;
  container.replaceChildren();
  const lines=String(source||"").replace(/\r\n?/g,"\n")
    .split("\n");
  let i=0;
  while(i<lines.length){
    const line=lines[i];
    if(!line.trim()){i++;continue;}
    const fence=line.match(MD_FENCE);
    if(fence){
      const marker=fence[1][0],lang=fence[2]||"";
      const buf=[];i++;
      while(i<lines.length){
        const close=lines[i].match(MD_FENCE);
        if(close&&close[1][0]===marker){i++;break;}
        buf.push(lines[i]);i++;}
      container.appendChild(
        mdCodeBlock(lang,buf.join("\n"),fence[3]));
      continue;}
    const heading=line.match(MD_HEADING);
    if(heading){
      const h=mdEl("h"+Math.min(6,heading[1].length+2),
        "md-heading");
      appendInline(h,heading[2],0);
      container.appendChild(h);i++;continue;}
    if(MD_HR.test(line)){
      container.appendChild(mdEl("hr","md-hr"));i++;continue;}
    if(MD_QUOTE.test(line)){
      const buf=[];
      while(i<lines.length&&MD_QUOTE.test(lines[i])){
        buf.push(lines[i].match(MD_QUOTE)[1]);i++;}
      const quote=mdEl("blockquote","md-quote");
      if(depth<3)renderMarkdownInto(quote,buf.join("\n"),
        depth+1);
      else appendInline(quote,buf.join(" "),0);
      container.appendChild(quote);continue;}
    if(line.includes("|")&&i+1<lines.length&&
        /^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i+1])&&
        lines[i+1].includes("-")){
      const rows=[splitTableRow(line)];i+=2;
      while(i<lines.length&&lines[i].includes("|")&&
          lines[i].trim()){
        rows.push(splitTableRow(lines[i]));i++;}
      container.appendChild(mdTable(rows));continue;}
    if(MD_UL.test(line)||MD_OL.test(line)){
      const stack=[];
      let root=null;
      while(i<lines.length){
        const item=lines[i].match(MD_UL)||
          lines[i].match(MD_OL);
        if(!item)break;
        const indent=item[1].replace(/\t/g,"  ").length;
        const ordered=MD_OL.test(lines[i]);
        while(stack.length&&
            indent<stack[stack.length-1].indent)stack.pop();
        if(!stack.length||
            indent>stack[stack.length-1].indent){
          const list=mdEl(ordered?"ol":"ul","md-list");
          if(stack.length){
            const parentLi=stack[stack.length-1].list
              .lastElementChild;
            if(parentLi)parentLi.appendChild(list);
            else container.appendChild(list);}
          else{root=list;container.appendChild(list);}
          stack.push({indent:indent,list:list});}
        const li=mdEl("li");
        let content=item[2];
        const task=content.match(/^\[([ xX])\]\s+(.*)$/);
        if(task){
          const box=document.createElement("input");
          box.type="checkbox";box.disabled=true;
          box.checked=task[1].toLowerCase()==="x";
          box.className="md-task";
          li.appendChild(box);content=task[2];}
        appendInline(li,content,0);
        stack[stack.length-1].list.appendChild(li);
        i++;}
      continue;}
    const buf=[line];i++;
    while(i<lines.length&&lines[i].trim()&&
        !mdIsBlockStart(lines[i],lines[i+1])){
      buf.push(lines[i]);i++;}
    const p=mdEl("p","md-p");
    buf.forEach((part,idx)=>{
      if(idx>0)p.appendChild(document.createElement("br"));
      appendInline(p,part,0);});
    container.appendChild(p);}}
function fmtElapsed(ms){
  const s=ms/1000;
  if(s<60)return (s<10?s.toFixed(1):String(Math.round(s)))+"s";
  return Math.floor(s/60)+"m "+
    String(Math.round(s%60)).padStart(2,"0")+"s";}
/* Chat file-write approval card (v0.10.5 lane B): the
   server turned a mothership-file proposal into a card on
   the existing decision store. Approve/reject here reuse
   the single-use /api/decisions/resolve endpoint; the
   write itself is the workspace API owner server-side and
   the result is recorded in Proof. DOM + textContent only. */
function renderChatApprovalCard(card,label,browserTool){
  const log=$("#chat-log");if(!log||!card)return;
  const box=mdEl("div","msg");
  const title=mdEl("strong","",card.action||uiText("approvalCardTitle"));
  const detail=mdEl("div","hint",
    (card.detail||"")+" "+(card.effect||label||""));
  const status=mdEl("div","proof",uiText("chatCardStatus",{
    id:card.id,status:card.status,
    project:card.project_name?uiText("chatCardProject",
      {name:card.project_name}):""}));
  const row=mdEl("div","row");
  const isBrowser=card.scope==="browser:external"&&
    browserTool&&browserTool.action;
  const approve=mdEl("button","primary",
    uiText(isBrowser?"approveBrowserAction"
    :card.scope==="workspace:file-write"?"approveOnceWrite"
    :card.scope==="mcp:tool-call"?"approveOnceRun":"approveOnce"));
  approve.type="button";
  const reject=mdEl("button","",uiText("rejectWord"));
  reject.type="button";
  async function resolve(verdict){
    approve.disabled=true;reject.disabled=true;
    try{
      const r=await api("/api/decisions/resolve",
        {id:card.id,verdict});
      const result=r.agent_result||{};
      if(isBrowser&&verdict==="approve"&&
         (r.status==="consumed"||
          r.outcome_state==="succeeded"||
          r.outcome_state==="uncertain")){
        /* The server already ran the exact action once
           through the same /api/browser owner and consumed
           the card; report its recorded outcome, never
           re-run it from here. */
        status.textContent=r.outcome_state==="succeeded"
          ?uiText("browserRan",{name:browserTool.name,
            url:result.url?uiText("browserRanUrl",{url:result.url}):"",
            title:result.title?" ("+result.title+")":""})
          :uiText("approvedOutcome",{outcome:r.outcome_state,
            error:result.error||uiText("seeProofShort")});
        toast(status.textContent);
        if(typeof refreshApprovals==="function")
          refreshApprovals().catch(()=>{});
        if(typeof loadReview==="function")
          loadReview().catch(()=>{});
        return;}
      if(isBrowser&&verdict==="approve"&&
         r.status==="approved"){
        /* Authorised but not run (card carried no stored
           action, or a pre-gate refusal): same /api/browser
           owner and fingerprint gate as the drawer, the
           approved card authorises exactly this action
           once, then it is consumed. */
        try{
          const ran=await api("/api/browser",
            Object.assign({action:browserTool.action,
              source:"agent",approval_id:card.id},
              browserTool.arguments||{}));
          const out=ran.result||{};
          status.textContent=ran.needs_approval
            ?uiText("stillHeldApproval")
            :uiText("browserRan",{name:browserTool.name,
              url:out.url?uiText("browserRanUrl",{url:out.url}):"",
              title:out.title?" ("+out.title+")":""});
        }catch(err2){
          status.textContent=uiText("approvedBrowserFailed",
            {error:err2.message});}
        toast(status.textContent);
        if(typeof refreshApprovals==="function")
          refreshApprovals().catch(()=>{});
        if(typeof loadReview==="function")
          loadReview().catch(()=>{});
        return;}
      status.textContent=result.saved
        ?uiText("writtenProof",{path:result.path,size:result.size,
          hash:String(result.sha256||"").slice(0,12)})
        :result.error
          ?uiText("notWritten",{error:result.error})
          :uiText("cardNothingWritten",{status:r.status});
      toast(status.textContent);
      if(typeof refreshApprovals==="function")
        refreshApprovals().catch(()=>{});
      if(typeof loadReview==="function")
        loadReview().catch(()=>{});
    }catch(err){
      approve.disabled=false;reject.disabled=false;
      toast(uiText("cardNotResolved",{error:err.message}));}}
  approve.addEventListener("click",()=>resolve("approve"));
  reject.addEventListener("click",()=>resolve("reject"));
  row.appendChild(approve);row.appendChild(reject);
  box.appendChild(title);box.appendChild(detail);
  /* Proposal diff (lane F): the exact unified diff the
     approval authorises, textContent only, never HTML. */
  const fw=card.file_write;
  if(fw&&typeof fw.diff==="string"){
    const det=mdEl("details","proposal-diff");
    det.open=true;
    det.appendChild(mdEl("summary","",uiText("diffSummaryChat",{
      kind:uiText(fw.is_new?"newFile":"existingFile"),
      additions:fw.additions,deletions:fw.deletions,
      unchanged:fw.unchanged?uiText("diffUnchanged"):"",
      truncated:fw.diff_truncated?uiText("diffTruncatedChat"):"",
      bom:fw.existing_bom?uiText("diffBomChat"):""})));
    det.appendChild(mdEl("pre","diff",
      fw.diff||uiText("noLineChanges")));
    box.appendChild(det);}
  box.appendChild(row);box.appendChild(status);
  log.appendChild(box);
  window.scrollTo(0,document.body.scrollHeight);}
/* File proposal that could not become an approval card
   (discuss mode, no workspace, refused path/content): the
   server sends a structured file_proposal event and chat
   renders the same action row as a card, disabled, with
   the honest reason. Never a silent Copy-only proposal. */
function renderChatFileProposalUnavailable(event){
  const log=$("#chat-log");if(!log||!event)return;
  const box=mdEl("div","msg");
  box.appendChild(mdEl("strong","",uiText("writeFileTitle",
    {path:event.path||uiText("proposedPath")})));
  box.appendChild(mdEl("div","hint",
    (event.reason||uiText("noCardCreated"))+
    uiText("nothingWrittenTail")));
  const row=mdEl("div","row");
  const approve=mdEl("button","primary",uiText("approveOnceWrite"));
  approve.type="button";approve.disabled=true;
  approve.setAttribute("aria-disabled","true");
  setLabel(approve,event.reason||uiText("unavailableWord"),
    event.reason||uiText("unavailableWord"));
  const reject=mdEl("button","",uiText("rejectWord"));
  reject.type="button";reject.disabled=true;
  row.appendChild(approve);row.appendChild(reject);
  box.appendChild(row);
  box.appendChild(mdEl("div","proof",uiText("noCardUnavailable")));
  log.appendChild(box);
  window.scrollTo(0,document.body.scrollHeight);}
async function streamChat(text,sentAttachments,mode,source){
  const log=$("#chat-log");
  const bubble=mdEl("div","msg msg-assistant streaming");
  /* Thoughts panel: only ever shown when the server really
     sends thought events; never fabricated. Open/closed
     preference persists across replies. */
  const thoughts=mdEl("details","thoughts");
  thoughts.hidden=true;
  const summary=mdEl("summary","thoughts-summary");
  summary.appendChild(mdEl("span","thoughts-label",uiText("thoughtsLabel")));
  const thoughtsMeta=mdEl("span","thoughts-meta","");
  summary.appendChild(thoughtsMeta);
  const thoughtsBody=mdEl("div","thoughts-body");
  thoughts.appendChild(summary);
  thoughts.appendChild(thoughtsBody);
  let thoughtsInit=true;
  try{thoughts.open=
    localStorage.getItem("ms-thoughts-open")==="1";}
  catch(_e){thoughts.open=false;}
  thoughts.addEventListener("toggle",()=>{
    if(thoughtsInit)return;
    try{localStorage.setItem("ms-thoughts-open",
      thoughts.open?"1":"0");}catch(_e){}});
  const body=mdEl("div","msg-body md");
  const foot=mdEl("div","msg-foot");
  const proof=mdEl("span","proof");
  proof.textContent=uiText("thinkingEllipsis");
  const copyAnswer=makeCopyButton("msg-copy",uiText("copyWord"),
    uiText("copyWholeAnswer"),()=>answer);
  copyAnswer.hidden=true;
  foot.appendChild(proof);foot.appendChild(copyAnswer);
  bubble.appendChild(thoughts);bubble.appendChild(body);
  bubble.appendChild(foot);
  log.appendChild(bubble);
  requestAnimationFrame(()=>{thoughtsInit=false;});
  let answer="",thoughtText="",thoughtOpaque=false,recalled=0;
  let shown=0,rafId=null,streamEnded=false,finished=false;
  let doneReceived=false,errorShown=false;
  const startedAt=performance.now();
  let firstTokenAt=null,thoughtStartAt=null,thoughtEndAt=null;
  const reduced=window.matchMedia&&
    window.matchMedia("(prefers-reduced-motion: reduce)")
      .matches;
  function paint(){
    if(errorShown)return;
    renderMarkdownInto(body,answer.slice(0,shown));
    if(!finished){
      const cursor=mdEl("span","stream-cursor");
      cursor.setAttribute("aria-hidden","true");
      let host=body,last=body.lastElementChild;
      while(last&&/^(P|LI|H[3-6]|BLOCKQUOTE|TD|TH|STRONG|EM|A)$/
          .test(last.tagName)){
        host=last;last=last.lastElementChild;}
      host.appendChild(cursor);}}
  function maybeFinish(){
    if(finished||!streamEnded||shown<answer.length)return;
    finished=true;
    clearInterval(timer);
    bubble.classList.remove("streaming");
    paint();
    copyAnswer.hidden=!answer;
    if(answer)renderFollowupChips();
    if(thoughtText||thoughtOpaque){
      const end=thoughtEndAt||performance.now();
      thoughtsMeta.textContent=uiText("thoughtFor",{
        elapsed:fmtElapsed(end-(thoughtStartAt||startedAt))});}}
  function revealTick(){
    rafId=null;
    const backlog=answer.length-shown;
    if(backlog>0){
      /* Adaptive: small backlog trickles, big backlog drains
         in ~5 frames so the reveal never lags the wire. */
      let step=reduced?backlog:
        Math.max(2,Math.ceil(backlog/5));
      shown=Math.min(answer.length,shown+step);
      const code=answer.charCodeAt(shown-1);
      if(shown<answer.length&&code>=0xd800&&code<=0xdbff)
        shown++;
      paint();}
    if(shown<answer.length)
      rafId=requestAnimationFrame(revealTick);
    maybeFinish();}
  function scheduleReveal(){
    if(reduced){shown=answer.length;paint();maybeFinish();
      return;}
    if(rafId==null)rafId=requestAnimationFrame(revealTick);}
  const timer=setInterval(()=>{
    if(finished||doneReceived||streamEnded)return;
    const elapsed=fmtElapsed(performance.now()-startedAt);
    proof.textContent=uiText(firstTokenAt?"streamingElapsed"
      :"thinkingElapsed",{elapsed:elapsed});
    if((thoughtText||thoughtOpaque)&&!firstTokenAt)
      thoughtsMeta.textContent=uiText("thinkingElapsed",
        {elapsed:elapsed});
  },100);
  paint();
  chatAbort=new AbortController();
  refreshComposer();
  try{
    const r=await fetch("/api/chat",{method:"POST",
      headers:{"Content-Type":"application/json",
        "X-Neugi-Token":localToken},
      signal:chatAbort.signal,
      body:JSON.stringify({message:text,
        request_id:(window.crypto&&crypto.randomUUID)
          ?crypto.randomUUID()
          :("req-"+Date.now()+"-"+Math.random().toString(36).slice(2)),
        /* With a session the server owns history and
           appends this turn; client history is only the
           no-session fallback. */
        session_id:chatSessionId||undefined,
        /* Voice-originated turn: transcript landed in the
           composer, this send tags the saved messages. */
        source:source||undefined,
        history:chatSessionId?[]:chatHistory.slice(-20),
        model:$("#composer-model").value,
        effort:$("#composer-effort").value,
        composer_mode:mode||$("#composer-mode").value,
        attachments:sentAttachments||[]})});
    if(!r.ok){const d=await r.json().catch(()=>({}));
      throw new Error(d.error||uiText("chatFailedHttp",
        {status:r.status}));}
    const reader=r.body.getReader(),
          decoder=new TextDecoder();
    let buffer="";
    for(;;){
      const {done,value}=await reader.read();
      if(done)break;
      buffer+=decoder.decode(value,{stream:true});
      let cut;
      while((cut=buffer.indexOf("\n\n"))>=0){
        const frame=buffer.slice(0,cut);
        buffer=buffer.slice(cut+2);
        const line=frame.split("\n").find(
          l=>l.startsWith("data: "));
        if(!line)continue;
        const event=JSON.parse(line.slice(6));
        if(event.type==="thought"){
          if(!thoughtText&&!thoughtOpaque){
            thoughtStartAt=performance.now();
            thoughts.hidden=false;}
          if(event.opaque){thoughtOpaque=true;
            thoughtsBody.textContent="";}
          else{thoughtText+=String(event.text||"");
            thoughtsBody.textContent=thoughtText;}
          if(thoughts.open)
            thoughtsBody.scrollTop=thoughtsBody.scrollHeight;
          if(!firstTokenAt)thoughtsMeta.textContent=
            uiText("thinkingElapsed",{elapsed:
            fmtElapsed(performance.now()-startedAt)});}
        else if(event.type==="token"){
          if(!firstTokenAt){
            firstTokenAt=performance.now();
            if((thoughtText||thoughtOpaque)&&!thoughtEndAt)
              thoughtEndAt=firstTokenAt;
            proof.textContent=uiText("streamingElapsed",{elapsed:
              fmtElapsed(firstTokenAt-startedAt)});}
          answer+=event.text;scheduleReveal();}
        else if(event.type==="retry"){
          proof.textContent=uiText("emptyReplyRetry",
            {max:event.max_tokens||""});}
        else if(event.type==="recall"){
          recalled=event.memories.length;}
        else if(event.type==="done"){
          doneReceived=true;
          if((thoughtText||thoughtOpaque)&&!thoughtEndAt)
            thoughtEndAt=performance.now();
          const comp=event.composer||{};
          const full=uiText("doneProofFull",{label:event.label,
            count:recalled,ms:Math.round(event.first_token_ms),
            persona:event.persona_name,model:comp.model||"",
            effort:comp.effort||"",max:comp.max_tokens||"",
            mode:comp.composer_mode||"",
            attached:(comp.attachments||[]).length
              ?uiText("doneAttached",
                {names:comp.attachments.join(", ")}):""});
          proof.textContent=uiText("doneProof",{label:event.label,
            count:recalled,ms:Math.round(event.first_token_ms),
            retry:event.empty_reply_retries
              ?uiText("emptyRetried"):"",
            truncated:event.truncated?uiText("replyTruncated"):"",
            reasoning:event.surfaced_reasoning
              ?uiText("reasoningInstead"):""});
          if(event.session_saved===false)toast(uiText(
            "chatSessionNotSaved",
            {error:event.session_error||""}));
          proof.setAttribute("aria-label",full);
          if(localConnected)setChatBadge(event.mode==="live"
            ?"chatBadgeLive":event.mode==="drone"
            ?"chatBadgeDrone":"chatBadgeDummy");}
        else if(event.type==="tool"){
          proof.textContent=uiText("browserToolStatus",{
            tool:event.tool,status:event.status,
            error:event.error?" ("+event.error+")":""});}
        else if(event.type==="approval"){
          renderChatApprovalCard(event.card,event.label,
            event.browser_tool);}
        else if(event.type==="file_proposal"){
          renderChatFileProposalUnavailable(event);}
        else if(event.type==="error"){
          errorShown=true;
          /* A partial reply already on screen is never
             wiped by a later error (P1 #2): keep the
             truncated text, append the error below it. */
          if(answer){shown=answer.length;
            renderMarkdownInto(body,answer);
            const note=mdEl("div","proof");
            note.textContent="["+event.message+"]";
            body.appendChild(note);}
          else{body.replaceChildren();
            body.textContent=event.message;}
          proof.textContent=(event.setup_steps||[]).join(" ");}
        window.scrollTo(0,document.body.scrollHeight);}}}
  catch(err){
    if(err&&err.name==="AbortError"){
      if(!answer&&!errorShown){
        errorShown=true;body.textContent=uiText("stoppedParen");}
      proof.textContent=uiText("stoppedByYou");
      proof.setAttribute("aria-label",uiText("stoppedAria"));
    }else{
      if(!answer){
        errorShown=true;
        body.replaceChildren();
        body.textContent=err.message||uiText("chatFailedRetry");}
      proof.textContent=uiText("nothingCharged");}}
  finally{chatAbort=null;}
  streamEnded=true;
  if((thoughtText||thoughtOpaque)&&!thoughtEndAt)thoughtEndAt=performance.now();
  if(reduced||errorShown){shown=answer.length;paint();}
  scheduleReveal();maybeFinish();
  /* Thoughts are display-only: history and voice get the
     answer alone, exactly as before. */
  if(answer){chatHistory.push(
    {role:"user",content:text},
    {role:"assistant",content:answer.slice(0,4000)});
    speakReply(answer);}
  /* Successful send only when the done event landed clean:
     abort/error keeps the message attachments for retry. */
  if(doneReceived&&chatSessionId)
    fetchChatSessions().catch(()=>{});
  return doneReceived&&!errorShown;}
$("#composer").addEventListener("submit",e=>{
  e.preventDefault();submitComposer("send");});
/* Persistent chat sessions UI: list + new + resume +
   delete against /api/chat/sessions, draft autosave per
   session in localStorage, restore after reload. DOM +
   textContent only; titles are human/model text, never
   HTML. */
function chatDraftKey(){
  return "ms-chat-draft:"+(chatSessionId||"new");}
function saveChatDraft(){
  try{const box=$("#composer-text");if(!box)return;
    if(box.value)localStorage.setItem(
      chatDraftKey(),box.value);
    else localStorage.removeItem(chatDraftKey());
  }catch(_e){/* draft is best-effort, chat still works */}}
function restoreChatDraft(){
  try{const box=$("#composer-text");if(!box)return;
    box.value=localStorage.getItem(chatDraftKey())||"";
    refreshComposer();
  }catch(_e){/* see saveChatDraft */}}
function clearChatDraft(){
  try{localStorage.removeItem(chatDraftKey());}catch(_e){}}
function setActiveChatSession(id){
  chatSessionId=id||null;
  try{if(id)localStorage.setItem("ms-chat-session",id);
    else localStorage.removeItem("ms-chat-session");
  }catch(_e){/* active id is a convenience, list is truth */}}
function chatSessionTitle(session){
  return (session&&session.title)||
    uiText("chatSessionUntitled");}
function renderChatStickyTab(){
  const title=$("#chat-sticky-title");if(!title)return;
  const active=chatSessions.find(s=>s.id===chatSessionId);
  title.textContent=active?chatSessionTitle(active)
    :uiText("chatSessionUntitled");
  const tab=$("#chat-sticky-tab");
  if(tab)tab.dataset.tip=title.textContent;}
function setChatSessionsOpen(open){
  const pop=$("#chat-sessions");if(!pop)return;
  pop.hidden=!open;
  ["#chat-sessions-open","#chat-sticky-tab"].forEach(sel=>{
    const b=$(sel);if(b)b.setAttribute(
      "aria-expanded",open?"true":"false");});
  if(open){const first=$("#chat-session-list button");
    if(first)first.focus({preventScroll:true});}}
function renderChatSessions(){
  const list=$("#chat-session-list");if(!list)return;
  renderChatStickyTab();
  list.replaceChildren();
  if(!localConnected){
    list.appendChild(mdEl("p","hint",
      uiText("chatSessionsPreview")));return;}
  if(!chatSessions.length){
    list.appendChild(mdEl("p","hint",
      uiText("chatSessionsEmpty")));return;}
  for(const session of chatSessions){
    const row=mdEl("div","chat-session-row"+
      (session.id===chatSessionId?" active":""));
    row.setAttribute("role","listitem");
    const title=chatSessionTitle(session);
    const resume=mdEl("button","chat-session-resume");
    resume.type="button";
    resume.dataset.sessionResume=session.id;
    setLabel(resume,uiText("chatSessionResumeAria",
      {title:title}),title);
    if(session.id===chatSessionId)
      resume.setAttribute("aria-current","true");
    resume.appendChild(mdEl("span","chat-session-title",
      title+(session.id===chatSessionId
        ?" · "+uiText("chatSessionActive"):"")));
    resume.appendChild(mdEl("span","chat-session-meta",
      uiText("chatSessionMeta",{
        count:session.message_count||0,
        when:session.updated_at?new Date(
          session.updated_at*1000).toLocaleString():""})));
    const del=mdEl("button","chat-session-delete icon-btn ghost-btn");
    del.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true">'
      +'<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/></svg>'
      +'<span class="sr-only"></span>';
    del.querySelector(".sr-only").textContent=uiText("removeWord");
    del.type="button";
    del.dataset.sessionDelete=session.id;
    del.dataset.sessionTitle=title;
    setLabel(del,uiText("chatSessionDeleteAria",
      {title:title}),uiText("chatSessionDeleteAria",
      {title:title}));
    row.appendChild(resume);row.appendChild(del);
    list.appendChild(row);}}
function renderChatSessionMessages(messages){
  const log=$("#chat-log");if(!log)return;
  log.replaceChildren();
  chatHistory=(messages||[]).map(m=>({
    role:m.role,content:String(m.content||"").slice(0,4000)}));
  if(!messages||!messages.length){
    const greet=mdEl("div","msg");
    greet.appendChild(mdEl("span",null,
      uiText("chatGreeting")));
    log.appendChild(greet);return;}
  for(const message of messages){
    if(message.role==="user"){
      log.appendChild(mdEl("div","msg me",
        String(message.content||"")));continue;}
    const bubble=mdEl("div","msg msg-assistant");
    const body=mdEl("div","msg-body md");
    renderMarkdownInto(body,String(message.content||""));
    const foot=mdEl("div","msg-foot");
    foot.appendChild(makeCopyButton("msg-copy",
      uiText("copyWord"),uiText("copyWholeAnswer"),
      ()=>String(message.content||"")));
    bubble.appendChild(body);bubble.appendChild(foot);
    log.appendChild(bubble);}
  log.scrollTop=log.scrollHeight;}
async function fetchChatSessions(){
  const data=await api("/api/chat/sessions",null);
  chatSessions=Array.isArray(data.sessions)
    ?data.sessions:[];
  renderChatSessions();
  return chatSessions;}
async function resumeChatSession(id){
  if(id!==chatSessionId)saveChatDraft();
  const session=await api(
    "/api/chat/sessions/"+encodeURIComponent(id),null);
  setActiveChatSession(session.id);
  renderChatSessionMessages(session.messages||[]);
  restoreChatDraft();
  renderChatSessions();
  return session;}
async function createChatSession(opts){
  opts=opts||{};
  try{
    if(!opts.keepLog)saveChatDraft();
    const session=await api("/api/chat/sessions",{});
    setActiveChatSession(session.id);
    if(!opts.keepLog){
      renderChatSessionMessages([]);
      restoreChatDraft();}
    await fetchChatSessions().catch(()=>renderChatSessions());
    return session;
  }catch(err){
    if(!opts.quiet)toast(uiText("chatSessionCreateFailed",
      {error:err.message}));
    return null;}}
async function loadChatSessions(){
  if(!localConnected){renderChatSessions();return;}
  await fetchChatSessions();
  /* Restore after reload: the stored active session wins,
     else the most recently updated, else a fresh one so
     the first send is already saved. */
  const target=chatSessions.find(
    s=>s.id===chatSessionId)||chatSessions[0]||null;
  if(target)await resumeChatSession(target.id);
  else await createChatSession({});}
async function deleteChatSession(id){
  const data=await api(
    "/api/chat/sessions/"+encodeURIComponent(id),
    null,null,5000,"DELETE");
  try{localStorage.removeItem("ms-chat-draft:"+id);}
  catch(_e){}
  const wasActive=id===chatSessionId;
  if(wasActive)setActiveChatSession(null);
  await fetchChatSessions();
  if(wasActive){
    if(chatSessions.length)
      await resumeChatSession(chatSessions[0].id);
    else await createChatSession({});}
  return data;}
$("#chat-session-new").addEventListener("click",async()=>{
  if(chatInFlight)return;
  if(!localConnected){
    saveChatDraft();
    setActiveChatSession(null);
    renderChatSessionMessages([]);
    restoreChatDraft();
    renderChatSessions();
    toast(uiText("chatSessionsPreview"));
    return;}
  const active=chatSessions.find(
    s=>s.id===chatSessionId);
  if(active&&!active.message_count&&!chatHistory.length){
    $("#composer-text").focus({preventScroll:true});
    return;}
  const created=await createChatSession({});
  if(created)$("#composer-text").focus(
    {preventScroll:true});});
$("#chat-session-list").addEventListener("click",async e=>{
  const del=e.target.closest("[data-session-delete]");
  if(del){
    if(chatInFlight)return;
    if(!window.confirm(
      uiText("chatSessionDeleteConfirm")))return;
    del.disabled=true;
    try{
      await deleteChatSession(del.dataset.sessionDelete);
      toast(uiText("chatSessionDeleted"));
    }catch(err){
      del.disabled=false;
      toast(uiText("chatSessionDeleteFailed",
        {error:err.message}));}
    return;}
  const resume=e.target.closest("[data-session-resume]");
  if(!resume||chatInFlight)return;
  if(resume.dataset.sessionResume===chatSessionId)return;
  try{await resumeChatSession(
    resume.dataset.sessionResume);
    setChatSessionsOpen(false);}
  catch(err){toast(uiText("chatSessionResumeFailed",
    {error:err.message}));}});
$("#composer-text").addEventListener("input",saveChatDraft);
["#chat-sessions-open","#chat-sticky-tab"].forEach(sel=>{
  const b=$(sel);if(b)b.addEventListener("click",()=>{
    const pop=$("#chat-sessions");
    setChatSessionsOpen(!!(pop&&pop.hidden));});});
const chatSessionsClose=$("#chat-sessions-close");
if(chatSessionsClose)chatSessionsClose.addEventListener(
  "click",()=>setChatSessionsOpen(false));
const chatSearchOpen=$("#chat-search-open");
if(chatSearchOpen)chatSearchOpen.addEventListener("click",()=>{
  const palette=$("#palette-open");if(palette)palette.click();});
document.addEventListener("click",e=>{
  const pop=$("#chat-sessions");
  if(!pop||pop.hidden)return;
  if(e.target.closest("#chat-sessions,#chat-toolbar"))return;
  setChatSessionsOpen(false);});
document.addEventListener("keydown",e=>{
  if(e.key!=="Escape")return;
  const pop=$("#chat-sessions");
  if(pop&&!pop.hidden)setChatSessionsOpen(false);});
renderChatSessions();
restoreChatDraft();
$("#memory-form").addEventListener("submit", async e=>{
  e.preventDefault();
  const input=$("#memory-text"), text=input.value.trim();
  if(!text)return;
  if(!localConnected){toast(uiText("memoryPreview"));return;}
  try{
    /* One idempotency key per unsaved text: a double submit
       or retry after a lost response dedupes server-side. */
    if(window._memKeyText!==text){window._memKeyText=text;
      window._memKey=(window.crypto&&crypto.randomUUID)
        ?crypto.randomUUID()
        :("mem-"+Date.now()+"-"+Math.random().toString(36).slice(2));}
    const saved=await api("/api/memory",
      {text,idempotency_key:window._memKey});
    window._memKeyText=null;window._memKey=null;
    input.value="";
    const memoryHintEl=$("#memory-hint");
    memoryHintEl.dataset.savedId=saved.memory.id;
    memoryHintEl.dataset.savedCount=saved.memories;
    memoryHintEl.firstChild.textContent=
      uiText("memorySavedHint",{id:saved.memory.id,
        count:saved.memories});
    renderMemoryProvenance(saved.memory);
    toast(uiText("memorySaved"));}
  catch(err){toast(err.message);}});
/* Memory provenance (experimental, default OFF): one line +
   why button in the existing Memory & persona card, only
   when the saved memory carries provenance fields. */
function renderMemoryProvenance(memory){
  const box=$("#memory-provenance");if(!box)return;
  if(!memory||memory.version==null){box.innerHTML="";return;}
  box.innerHTML=`<p class="hint">${esc(uiText("provenanceLine",{
   source:memory.source||"user",version:memory.version,
   relation:memory.relation?" · "+memory.relation+" "+
    (memory.related_id||""):""}))}`+
   ` <button type="button" class="icon-btn" `+
   `data-memory-why="${esc(memory.id)}" `+
   `aria-label="${esc(uiText("whyRemembered"))}" `+
   `data-tip="${esc(uiText("whyRememberedTip"))}">`+
   `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.4 2.3c-.6.3-.9.7-.9 1.7"/><path d="M12 17h.01"/></svg>`+
   `<span class="sr-only">${esc(uiText("whyWord"))}</span></button></p>`+
   `<div id="memory-why" aria-live="polite"></div>`;}
document.addEventListener("click",async e=>{
  const why=e.target.closest("[data-memory-why]");
  if(why){
    try{
      const data=await api("/api/memory/explain",
        {id:why.dataset.memoryWhy});
      const m=data.memory,box=$("#memory-why");
      if(box)box.innerHTML=`<p class="hint">`+
       (m.provenance_recorded
        ?esc(uiText("provenanceRecorded",{source:m.source,
          version:m.version,
          from:m.valid_from?new Date(m.valid_from*1000).toLocaleString():uiText("unknownSource"),
          until:m.valid_until?uiText("provenanceUntil",{when:new Date(m.valid_until*1000).toLocaleString()}):"",
          relation:m.relation?", "+m.relation+" "+(m.related_id||""):"",
          chain:(m.chain||[]).map(c=>c.id+" v"+(c.version==null?"?":c.version)).join(" → ")}))
        :esc(uiText("provenanceNone")))+
       `</p>`;
    }catch(err){toast(uiText("memoryNotExplained",{error:err.message}));}
    return;}
  const ann=e.target.closest("[data-plan-annotate]");
  if(ann){
    const card=ann.closest("[data-decision]")||
      ann.closest("[data-review-item]");
    const notes=card?$$("[data-plan-line]",card)
      .filter(t=>t.value.trim())
      .map(t=>({line:Number(t.dataset.planLine),
        comment:t.value.trim()})):[];
    if(!notes.length){toast(uiText("writePlanCommentFirst"));
      return;}
    ann.disabled=true;
    try{
      const r=await api("/api/decisions/annotate",
        {id:ann.dataset.planAnnotate,annotations:notes});
      toast(uiText("planCommentsSaved",{version:r.plan_version}));
      await refreshApprovals();loadReview().catch(()=>{});
    }catch(err){ann.disabled=false;
      toast(uiText("planCommentsNotSaved",{error:err.message}));}
    return;}});
/* Review strip (one door in Proof): aggregates existing
   approval cards, history and discuss handoffs from
   GET /api/review. Approve/revise reuse the existing
   single-use decision endpoint; plan revise annotates.
   proofBadgeSeq is the badge write token shared with
   refreshProofBadge below: only the latest-issued review
   read may write the pending badge. */
let proofBadgeSeq=0;
async function loadReview(){
  const box=$("#review-strip");
  if(!box||!localConnected){setProofBadge(0);return;}
  const badgeSeq=++proofBadgeSeq;
  const data=await api("/api/review",null);
  /* Same sequence token as refreshProofBadge: only the
     latest-issued review read may write the badge. */
  if(badgeSeq===proofBadgeSeq)
    setProofBadge(data.pending_count);
  const items=Array.isArray(data.items)?data.items:[];
  const head=(data.decision_store_error
   ?`<p class="hint">${esc(data.decision_store_error)}</p>`:"")+
   `<div class="row" style="justify-content:space-between">`+
   `<strong>${esc(uiText("reviewTitle"))}</strong><span class="hint">`+
   `${esc(uiText("reviewHead",{pending:data.pending_count||0,
     items:items.length,diff:data.workspace_diff_reason
     ?uiText("reviewDiff",{reason:data.workspace_diff_reason}):""}))}</span>`+
   `<button type="button" class="icon-btn" id="review-refresh" `+
   `aria-label="${esc(uiText("refreshReview"))}" data-tip="${esc(uiText("refreshReview"))}">`+
   `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5"/></svg>`+
   `<span class="sr-only">${esc(uiText("refreshReview"))}</span></button></div>`;
  box.innerHTML=head+(items.length?items.map(item=>{
    const card=item.card||{};
    const plan=card.plan;
    return `<div class="setting" data-review-item="${esc(item.id)}">`+
     `<div><strong>${esc(item.title)}</strong> `+
     `<span class="badge">${esc(item.intent)} · `+
     `${esc(item.status)}</span>`+
     `<div class="hint">${esc(item.detail||"")}`+
     ((item.commands||[]).length?esc(uiText("reviewCmd",
      {commands:item.commands.join("; ")})):"")+
     (item.test_evidence?esc(uiText("reviewEvidence",
      {evidence:typeof item.test_evidence==="string"
        ?item.test_evidence.slice(0,160)
        :JSON.stringify(item.test_evidence).slice(0,160)})):"")+
     esc(uiText("reviewSnapshot",
      {hash:String(item.snapshot_hash||"").slice(0,12)}))+
     (card.call_hash?`<br>${proofSummaryHtml(card)}`:"")+
     (card.scope==="browser:external"&&
      item.status==="pending"
      ?(card.browser_runnable
        ?`<br>${esc(uiText("approveRunsBrowser"))}`
        :`<br>${esc(uiText("approveAuthorisesOnly"))}`):"")+
     `</div>`+diffDetailsHtml(card.file_write)+mcpCallHtml(card.mcp_call)+
     (plan?`<div class="plan-lines">`+plan.lines.map((line,i)=>{
       const note=(plan.annotations||[]).find(a=>a.line===i+1);
       return `<div class="plan-line"><span>${i+1}. `+
        `${esc(line)}</span>`+(item.status==="pending"
        ?`<textarea data-plan-line="${i+1}" rows="1" `+
         `maxlength="500" aria-label="${esc(uiText("commentPlanLine",{line:i+1}))}" `+
         `placeholder="${esc(uiText("commentThisLine"))}">${esc(note?note.comment:"")}</textarea>`
        :(note?`<span class="hint"> — ${esc(note.comment)}</span>`:""))+
        `</div>`;}).join("")+`</div>`:"")+
     `</div>`+
     (item.kind==="approval"&&item.status==="pending"
      ?`<div class="row">`+
       `<button type="button" class="icon-btn primary" `+
       `data-review-approve="${esc(item.id)}" `+
       `aria-label="${esc(uiText("approveOnce"))}" data-tip="${esc(uiText("approveOnceTip"))}">`+
       `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12.5l5 5L20 6.5"/></svg>`+
       `<span class="sr-only">${esc(uiText("approveOnce"))}</span></button>`+
       (plan?`<button type="button" class="icon-btn" `+
        `data-plan-annotate="${esc(item.id)}" `+
        `aria-label="${esc(uiText("revisePlan"))}" data-tip="${esc(uiText("revisePlanTip"))}">`+
        `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>`+
        `<span class="sr-only">${esc(uiText("revisePlan"))}</span></button>`:"")+
       `<button type="button" class="icon-btn danger" `+
       `data-review-revise="${esc(item.id)}" `+
       `aria-label="${esc(uiText("sendBack"))}" data-tip="${esc(uiText("sendBackTip"))}">`+
       `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3"/></svg>`+
       `<span class="sr-only">${esc(uiText("sendBack"))}</span></button></div>`
      :"")+`</div>`;}).join("")
   :`<p class="hint">${esc(uiText("reviewEmpty"))}</p>`);
  const refresh=$("#review-refresh",box);
  if(refresh)refresh.addEventListener("click",()=>
    loadReview().catch(err=>
      toast(uiText("reviewNotLoaded",{error:err.message}))));}
document.addEventListener("click",async e=>{
  const btn=e.target.closest(
    "[data-review-approve],[data-review-revise]");
  if(!btn)return;
  const verdict=btn.dataset.reviewApprove?"approve":"reject";
  const id=btn.dataset.reviewApprove||btn.dataset.reviewRevise;
  btn.disabled=true;
  try{
    const r=await api("/api/decisions/resolve",
      {id:id,verdict:verdict});
    toast(uiText("approvalCardOnce",{status:r.status,outcome:r.outcome_state||r.status,tail:r.agent_result&&r.agent_result.error?". "+r.agent_result.error:"."}));
    await refreshApprovals();await loadReview();
  }catch(err){btn.disabled=false;
    toast(uiText("cardNotResolved",{error:err.message}));}});
/* Companion surface (v0.10.0): starter + follow-up chips (one
   component, two lists), Proof pending badge, MCP server card,
   voice state pill, browser co-pilot ask. Everything reuses
   the existing api()/toast()/show() and the existing voice and
   browser state machines; no second pipeline is started here.
   MCP contract (backend lane): GET /api/mcp/servers ->
   {servers:[{id,name,kind:"default"|"custom",transport,
   target,enabled,status,tools:[...]}]}; mutations POST
   /api/mcp/servers (add {name,transport,command|url,
   bearer_env?} where bearer_env is the NAME of an env var
   holding an http server's token, never the token) and
   /api/mcp/servers/{id}/test|toggle|remove (toggle body is
   exactly {enabled:boolean}; test/remove take {}).
   Server data is rendered with DOM nodes + textContent only,
   never HTML strings. */
function chipText(){
  return (I18N[state.settings.language]||I18N.English).chips;}
function starterChips(){return chipText().starter;}
function followupChips(){return chipText().followup;}
function fillComposer(text){
  const box=$("#composer-text");if(!box)return;
  box.value=box.value.trim()
    ?box.value.replace(/\s+$/,"")+" "+text:text;
  refreshComposer();
  box.focus({preventScroll:true});
  try{box.setSelectionRange(box.value.length,
    box.value.length);}catch(e){}}
/* Drone chip is a real action, not composer filler
   (v0.10.5 lane B): it dispatches one background Drone
   task through the existing Fleet API on the last answer,
   progress renders in the Fleet card and the handoff
   report is appended to this chat by renderFleet. The
   typed command in chat dispatches server-side too. */
async function runDroneFromChat(){
  if(!localConnected){toast(
    "Preview: connect the local app to launch a Drone; "+
    "nothing ran.");return;}
  const last=[...chatHistory].reverse()
    .find(t=>t.role==="assistant"&&t.content.trim());
  if(!last){toast(
    "Nothing to hand to a Drone yet: ask something first, "+
    "then run the answer as a Drone.");return;}
  const prompt=("Work on this in the background and report "+
    "back concretely:\n"+last.content).slice(0,3900);
  const data=await fleetAction({action:"dispatch",prompt,
    idempotency_key:"chat-chip-"+Date.now()+"-"+
      Math.random().toString(36).slice(2,10)});
  if(!data||!data.task)return;
  const log=$("#chat-log");
  log.insertAdjacentHTML("beforeend",
    `<div class="msg"><span></span><div class="proof"></div></div>`);
  const bubble=log.lastElementChild;
  bubble.querySelector("span").textContent=
    "Drone launched: task "+data.task.id+" is "+
    data.task.status+" in the background. Progress shows "+
    "in the Fleet card; the handoff report will appear "+
    "in this chat.";
  bubble.querySelector(".proof").textContent=
    "Drone background task · "+data.task.id;
  window.scrollTo(0,document.body.scrollHeight);}
function renderChips(chips,mode){
  const host=$("#chat-chips");if(!host)return;
  host.dataset.chipsMode=mode||"";
  host.replaceChildren();
  for(const chip of chips){
    const btn=document.createElement("button");
    btn.type="button";btn.className="chat-chip";
    btn.textContent=chip.label;
    if(chip.action==="drone"){
      setLabel(btn,chip.label,chipText().droneTip);
      btn.addEventListener("click",()=>runDroneFromChat());
    }else{
      setLabel(btn,chipText().fillLabel+chip.label,
        chipText().fillTip);
      btn.addEventListener("click",()=>fillComposer(chip.fill));}
    host.appendChild(btn);}}
function clearChips(){renderChips([]);}
function renderStarterChips(){
  const log=$("#chat-log");
  /* Starter chips only while the log is still the greeting:
     any user bubble means the conversation already started. */
  if(log&&log.querySelector(".msg.me")){clearChips();return;}
  renderChips(starterChips(),"starter");}
function renderFollowupChips(){
  renderChips(followupChips(),"followup");}
renderStarterChips();

/* Proof badge: pending approvals from the same GET /api/review
   payload the review strip renders (pending_count). Hidden at
   zero and in preview. Refresh owners: loadReview (Proof
   opens, approval decisions, connect) and refreshProofBadge,
   which rides refreshApprovals so the periodic poll tick,
   visibilitychange and the approvals float reconcile the
   badge too. Without that, one failed /api/review (or a
   consumed event whose refresh failed) left the badge stale
   forever while the decision cards beside it refreshed:
   the event was already marked seen, so nothing retried
   the badge. Badge writes carry a sequence token so a slow
   older response can never overwrite a newer count. */
async function refreshProofBadge(){
  if(!localConnected){setProofBadge(0);return;}
  const seq=++proofBadgeSeq;
  try{
    const data=await api("/api/review",null);
    if(seq===proofBadgeSeq)setProofBadge(data.pending_count);
  }catch(e){/* Keep the last known count; the periodic
    refreshApprovals tick retries. A 401 already cleared
    the badge via markTokenStale inside api(). */}}
function setProofBadge(count){
  const n=Number(count)||0;
  proofBadgeCount=n;
  const showBadge=localConnected&&n>0;
  /* One badge, two placements: the Proof rail button
     (mobile/collapsed) and the sidebar Proof label
     (desktop, where the rail button is hidden). */
  for(const badge of $$(".proof-badge")){
    badge.hidden=!showBadge;
    badge.textContent=showBadge?String(n):"";}
  const btn=$("#nav-more");
  const dict=I18N[state.settings.language]||I18N.English;
  const c=dict.chrome||{};
  const pending=n===1?(c.pendingOne||"1 pending approval")
    :n+(c.pendingMany||" pending approvals");
  if(btn)setLabel(btn,showBadge
    ?dict.nav.proofSurfaces+", "+pending
    :dict.nav.proofSurfaces,
    showBadge?pending:dict.nav.proofSurfaces);
  /* One badge source: /api/review pending_count drives the
     Proof badge AND the Approvals float badge (theme.js
     listens; it no longer counts #decision-list cards,
     which could disagree with the review payload). */
  document.body.dataset.approvalCount=String(
    showBadge?n:0);
  document.dispatchEvent(new CustomEvent(
    "ms-approval-count",{detail:{count:showBadge?n:0}}));}

/* Voice pill: one derivation over the existing state machine.
   Listening = mic capture live, speaking = TTS playback live
   (local audio or browser speech), thinking = reply streaming
   or local transcription running, otherwise off. Callers are
   the existing transition points; the pill starts nothing. */
let voiceTranscribing=false,voiceSpeaking=false;
function syncVoicePill(force){
  const pill=$("#voice-pill");if(!pill)return;
  /* Honest pill: permission pending (voiceStarting) is not
     Listening yet, and synth with no audio playing yet is
     not Speaking; both read as Thinking (working). */
  const listening=!!(voicePcmStop||
    (voiceRecorder&&voiceRecorder.state==="recording")||
    voiceRec);
  const speaking=!listening&&(!!voiceAudio||
    ("speechSynthesis" in window&&speechSynthesis.speaking));
  const thinking=!listening&&!speaking&&
    (chatInFlight||voiceTranscribing||voiceStarting||
     voiceSpeaking);
  const stateName=listening?"listening"
    :speaking?"speaking":thinking?"thinking":"off";
  if(pill.dataset.state===stateName&&!force)return;
  pill.dataset.state=stateName;
  const label=uiText("voice"+stateName[0].toUpperCase()+
    stateName.slice(1));
  $("#voice-pill-text").textContent=label;
  pill.setAttribute("aria-label",uiText("voiceStateAria",
    {state:label.toLowerCase()}));}

/* Browser co-pilot: reuse the drawer session state already in
   this page (browserState + screenshot element). No endpoint,
   no second browser, screenshot pixels are never pasted into
   the composer: only its captured/not-captured state. */
function askAboutPage(){
  if(!localConnected){toast(uiText("askPagePreview"));return;}
  const url=browserState&&browserState.url;
  if(!browserState||!browserState.running||!url||
     url==="about:blank"){toast(uiText("askPageNoPage"));return;}
  const view=browserEl("#drawer-view"),
        img=browserEl("#drawer-img");
  const shot=!!(view&&!view.hidden&&img&&
    img.getAttribute("src"));
  const context=chipText().browserAsk+"\n"+
    uiText("browserPageContext",{
      title:browserState.title||uiText("untitledWord"),url:url,
      shot:uiText(shot?"shotCaptured":"shotNotCaptured")})+
    "\n"+chipText().browserTail;
  const close=browserEl("#drawer-close");
  if(close)close.click();
  show("chat");
  const box=$("#composer-text");
  if(box){box.value=box.value.trim()
      ?box.value.replace(/\s+$/,"")+"\n\n"+context:context;
    refreshComposer();
    box.focus({preventScroll:true});
    try{box.setSelectionRange(box.value.length,
      box.value.length);}catch(e){}}
  toast(uiText("pageContextReady"));}

/* MCP servers card (Settings). Built-in rows get Test/Toggle, never Remove.
   Custom rows get all three icon actions with
   tooltip + aria. Test only lists tools server-side; a tool
   runs only behind its approval card (chat proposal or the
   registry call route), never from this card directly. */
const MCP_ICONS={
 test:["M9 3H7a2 2 0 0 0-2 2v4a2 2 0 0 1-2 2 2 2 0 0 1 2 2v4a2 2 0 0 0 2 2h2",
       "M15 3h2a2 2 0 0 1 2 2v4a2 2 0 0 0 2 2 2 2 0 0 0-2 2v4a2 2 0 0 1-2 2h-2"],
 toggle:["M4 7h10M18 7h2M4 17h4M12 17h8",
         "M16 4.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
         "M10 14.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"],
 remove:["M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
         "M10 11v6M14 11v6"],
 reapprove:["M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z",
         "M9 12l2 2 4-4"]};
function svgIcon(paths){
  const svg=document.createElementNS(
    "http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 24 24");
  svg.setAttribute("aria-hidden","true");
  for(const d of paths){
    const p=document.createElementNS(
      "http://www.w3.org/2000/svg","path");
    p.setAttribute("d",d);svg.appendChild(p);}
  return svg;}
function mcpEl(tag,cls,text){
  const n=document.createElement(tag);
  if(cls)n.className=cls;
  if(text!=null)n.textContent=text;return n;}
function setMcpFormEnabled(on){
  for(const id of ["#mcp-name","#mcp-transport",
      "#mcp-target","#mcp-bearer-env","#mcp-add"]){
    const el=$(id);if(el)el.disabled=!on;}}
function renderMcpPreview(){
  const list=$("#mcp-list");if(!list)return;
  const mode=$("#mcp-mode");
  if(mode)mode.textContent=uiText("mcpModePreview");
  setMcpFormEnabled(false);
  const previewP=mcpEl("p","hint",uiText("mcpPreview"));
  previewP.dataset.i18n="mcpPreview";
  list.replaceChildren(previewP);}
function mcpIsBuiltin(s){
  return s.kind==="default"||s.builtin===true||
    s.kind==="builtin"||s.source==="builtin"||
    s.custom===false;}
function mcpToolCount(s){
  if(Number.isInteger(s.tool_count))return s.tool_count;
  if(Number.isInteger(s.tools_count))return s.tools_count;
  if(Array.isArray(s.tools))return s.tools.length;
  return null;}
function mcpTarget(s){
  if(typeof s.target==="string"&&s.target)return s.target;
  if(typeof s.url==="string"&&s.url)return s.url;
  const cmd=typeof s.command==="string"?s.command:"";
  const args=Array.isArray(s.args)
    ?s.args.filter(a=>typeof a==="string").join(" "):"";
  return (cmd+(args?" "+args:"")).trim();}
function mcpIconButton(action,server,label,tip,pressed){
  const btn=mcpEl("button","icon-btn"+
    (action==="remove"?" danger":""));
  btn.type="button";
  btn.dataset.mcpAction=action;
  btn.dataset.mcpId=String(server.id);
  btn.setAttribute("aria-label",label);
  btn.dataset.tip=tip;
  if(pressed!=null)btn.setAttribute("aria-pressed",
    pressed?"true":"false");
  btn.appendChild(svgIcon(MCP_ICONS[action]));
  btn.appendChild(mcpEl("span","sr-only",label));
  return btn;}
function renderMcpServers(servers){
  const list=$("#mcp-list");if(!list)return;
  const mode=$("#mcp-mode");
  if(mode)mode.textContent=uiText("connectedThisMachine");
  setMcpFormEnabled(true);
  list.replaceChildren();
  if(!servers.length){
    list.appendChild(mcpEl("p","hint",uiText("mcpEmpty")));return;}
  for(const s of servers){
    const builtin=mcpIsBuiltin(s);
    const enabled=s.enabled!==false;
    const status=typeof s.status==="string"&&s.status
      ?s.status:(enabled?"enabled":"disabled");
    const tools=status==="untested"?null:mcpToolCount(s);
    const row=mcpEl("div","mcp-row");
    const dot=mcpEl("span","mcp-status-dot"+
      (/error|fail|down|needs_reapprove/i.test(status)?" error"
        :enabled?" on":""));
    dot.setAttribute("aria-hidden","true");
    row.appendChild(dot);
    const main=mcpEl("div","mcp-main");
    const nameRow=mcpEl("div","mcp-name");
    nameRow.appendChild(mcpEl("span",null,
      String(s.name||s.id||uiText("unnamedWord"))));
    nameRow.appendChild(mcpEl("span","badge",
      uiText(builtin?"builtinBadge":"customWord")));
    main.appendChild(nameRow);
    const target=mcpTarget(s);
    const meta=mcpEl("div","mcp-meta",
      [String(s.transport||"stdio"),target,status,
       tools==null?uiText("toolsNotListed")
         :uiText("toolCount",{count:tools})]
        .filter(Boolean).join(" · "));
    if(target)meta.title=target;
    main.appendChild(meta);
    for(const t of (Array.isArray(s.tools)?s.tools:[])){
      const hash=typeof t.descriptor_hash==="string"
        ?t.descriptor_hash.slice(0,12):uiText("noHash");
      const pin=String(t.pin_status||"unpinned");
      const line=mcpEl("div","mcp-meta",
        [String(t.name||uiText("toolWord")),String(t.risk||"write"),
         "sha256:"+hash,pin,
         uiText(t.scope_enabled?"scopeOnMeta":"scopeOffMeta")]
          .join(" \u00b7 "));
      if(pin==="needs_reapprove")
        line.dataset.tip=uiText("descriptorChangedTip");
      const scopeBtn=mcpEl("button","badge",
        uiText(t.scope_enabled?"scopeOn":"scopeOff"));
      scopeBtn.type="button";
      scopeBtn.dataset.mcpScope="1";
      scopeBtn.dataset.mcpId=String(s.id);
      scopeBtn.dataset.mcpTool=String(t.name||"");
      scopeBtn.dataset.mcpScopeOn=t.scope_enabled?"1":"0";
      scopeBtn.setAttribute("aria-pressed",
        t.scope_enabled?"true":"false");
      scopeBtn.setAttribute("aria-label",
        uiText(t.scope_enabled?"disableScopeAria"
          :"enableScopeAria",
          {tool:String(t.name||uiText("toolWord"))}));
      scopeBtn.dataset.tip=uiText(
        pin!=="pinned"&&!t.scope_enabled
        ?"pinFirstTip":"leastPrivilegeTip");
      line.appendChild(document.createTextNode(" "));
      line.appendChild(scopeBtn);
      main.appendChild(line);}
    row.appendChild(main);
    {const actions=mcpEl("div","mcp-actions");
      actions.appendChild(mcpIconButton("test",s,
        uiText("testServerAria",{name:s.name||s.id}),
        uiText("testServerTip")));
      const toggleBtn=mcpIconButton("toggle",s,
        uiText(enabled?"disableServerAria":"enableServerAria",
          {name:s.name||s.id}),
        uiText(enabled?"disableServerTip":"enableServerTip"),
        enabled);
      toggleBtn.dataset.mcpEnabled=enabled?"1":"0";
      actions.appendChild(toggleBtn);
      if(/needs_reapprove/.test(status)||
          (Array.isArray(s.tools)&&s.tools.some(
            t=>t.pin_status==="needs_reapprove")))
        actions.appendChild(mcpIconButton("reapprove",s,
          uiText("reapproveDescriptorsAria",{name:s.name||s.id}),
          uiText("reapproveDescriptorsTip")));
      if(!builtin)actions.appendChild(mcpIconButton("remove",s,
        uiText("removeServerAria",{name:s.name||s.id}),
        uiText("removeServerTip")));
      row.appendChild(actions);}
    list.appendChild(row);}}
/* Multi-project switcher (header): the select is the one
   control; add/remove sit beside it with tooltips. The
   server registry is the owner (projects.json in the home);
   this renders its list, posts switch/add/remove, and on a
   real switch reloads the Workspace IDE frame so files,
   editor and terminal show the new project, never a stale
   tree from the previous one. Native select = keyboard
   accessible (arrows + type-ahead) with no custom menu. */
let projectList=[];
function ideWindow(){
  const frame=$("#ide-frame");
  try{return frame?frame.contentWindow:null;}
  catch(e){return null;}}
function ideEditorDirty(){
  const w=ideWindow();
  try{return !!(w&&typeof w.msEditorDirty==="function"
    &&w.msEditorDirty());}catch(e){return false;}}
function storedBuffer(id){
  try{const raw=sessionStorage.getItem("ms-buffer:"+id);
    const list=raw?JSON.parse(raw):null;
    return Array.isArray(list)&&list.length?list:null;}
  catch(e){return null;}}
function guardProjectLeave(previousId){
  /* P1-B: never drop an unsaved editor buffer silently.
     Confirm first; on confirm keep the buffer under the
     leaving project's id so returning offers restore. */
  if(!previousId||!ideEditorDirty())return true;
  if(!window.confirm(uiText("projectDirtyConfirm")))
    return false;
  try{const w=ideWindow();
    const list=w&&typeof w.msEditorBuffers==="function"
      ?w.msEditorBuffers():[];
    if(list.length)sessionStorage.setItem(
      "ms-buffer:"+previousId,JSON.stringify(list));}
  catch(e){}
  return true;}
function offerBufferRestore(projectId){
  const list=projectId?storedBuffer(projectId):null;
  if(!list)return;
  const frame=$("#ide-frame");
  if(!frame)return;
  frame.addEventListener("load",async()=>{
    if(!window.confirm(uiText("projectBufferRestore")))
      return;
    const w=ideWindow();
    try{if(w&&typeof w.msRestoreBuffers==="function"
        &&await w.msRestoreBuffers(list))
      sessionStorage.removeItem("ms-buffer:"+projectId);}
    catch(e){}},{once:true});}
function renderProjectTabs(view){
  const strip=$("#project-tabs");
  if(!strip)return;
  const projects=view&&Array.isArray(view.projects)
    ?view.projects:[];
  strip.hidden=projects.length<2;
  strip.replaceChildren();
  if(projects.length<2)return;
  strip.setAttribute("aria-label",
    uiText("projectTabsLabel"));
  const scroll=document.createElement("div");
  scroll.className="project-tabs-scroll";
  scroll.setAttribute("role","tablist");
  for(const proj of projects){
    const active=proj.id===view.active_id;
    const dirty=!!storedBuffer(proj.id)
      ||(active&&ideEditorDirty());
    const tab=document.createElement("span");
    tab.className="project-tab"+(active?" active":"");
    const btn=document.createElement("button");
    btn.type="button";btn.setAttribute("role","tab");
    btn.setAttribute("aria-selected",String(active));
    btn.tabIndex=active?0:-1;
    btn.textContent=proj.name;
    btn.setAttribute("aria-label",dirty
      ?uiText("projectTabDirty",{name:proj.name})
      :proj.name);
    btn.addEventListener("click",()=>{
      if(!active)switchProject(proj.id);});
    btn.addEventListener("keydown",e=>{
      const keys=["ArrowLeft","ArrowRight","Home","End"];
      if(!keys.includes(e.key))return;
      e.preventDefault();
      const tabs=[...scroll.querySelectorAll(
        'button[role="tab"]')];
      const i=tabs.indexOf(btn);
      const n=e.key==="Home"?0:e.key==="End"
        ?tabs.length-1:(i+(e.key==="ArrowRight"?1:-1)
        +tabs.length)%tabs.length;
      tabs[n].focus();tabs[n].click();});
    tab.appendChild(btn);
    if(dirty){const dot=document.createElement("span");
      dot.className="project-tab-dot";
      dot.setAttribute("aria-hidden","true");
      tab.appendChild(dot);}
    const close=document.createElement("button");
    close.type="button";close.className="project-tab-close";
    close.textContent="\u00d7";
    close.setAttribute("aria-label",
      uiText("projectTabClose",{name:proj.name}));
    close.addEventListener("click",e=>{
      e.stopPropagation();removeProjectById(proj.id);});
    tab.appendChild(close);
    scroll.appendChild(tab);}
  const prev=document.createElement("button");
  prev.type="button";prev.className="project-tabs-nav";
  prev.textContent="\u2039";prev.hidden=true;
  prev.setAttribute("aria-label","Scroll project tabs left");
  prev.addEventListener("click",()=>{
    scroll.scrollBy({left:-160,behavior:"smooth"});});
  const next=document.createElement("button");
  next.type="button";next.className="project-tabs-nav";
  next.textContent="\u203a";next.hidden=true;
  next.setAttribute("aria-label","Scroll project tabs right");
  next.addEventListener("click",()=>{
    scroll.scrollBy({left:160,behavior:"smooth"});});
  const add=document.createElement("button");
  add.type="button";add.className="project-tabs-add";
  add.textContent="+";
  add.setAttribute("aria-label",uiText("projectAddTipEmpty"));
  add.addEventListener("click",()=>{
    if(typeof setProjectPopover==="function")
      setProjectPopover(true,true);});
  strip.append(prev,scroll,next,add);
  requestAnimationFrame(()=>{
    const overflow=scroll.scrollWidth>scroll.clientWidth+1;
    prev.hidden=!overflow;next.hidden=!overflow;});}
function renderProjects(view){
  const sel=$("#project-switcher");
  if(!sel)return;
  lastProjectView=view;
  projectList=view&&Array.isArray(view.projects)
    ?view.projects:[];
  const activeId=view?view.active_id:null;
  sel.replaceChildren();
  if(!projectList.length){
    const opt=document.createElement("option");
    opt.value="";opt.textContent=uiText("projectNone");
    sel.appendChild(opt);}
  for(const p of projectList){
    const opt=document.createElement("option");
    opt.value=p.id;
    opt.textContent=p.name+(p.exists===false
      ?uiText("projectFolderMissing"):"");
    sel.appendChild(opt);}
  const manage=document.createElement("option");
  manage.value="__manage__";
  manage.textContent=uiText("projectManage")+"…";
  sel.appendChild(manage);
  sel.value=activeId||"";
  const connected=localConnected===true;
  sel.disabled=!connected;
  const addBtn=$("#project-add-open");
  if(addBtn)addBtn.disabled=!connected;
  const removeBtn=$("#project-remove");
  if(removeBtn)removeBtn.disabled=!connected||!activeId;
  const active=projectList.find(p=>p.id===activeId);
  setLabel(sel,active
    ?uiText("projectActiveName",{name:active.name})
    :uiText("projectActiveNone"),
    active?uiText("projectSwitchTipName",
      {name:active.name,path:active.path||""})
      :uiText("projectAddTipEmpty"));
  renderProjectTabs(view);
  syncProjectMirror();
  if(view&&view.error)
    toast(uiText("projectError",{error:view.error}));}
async function loadProjects(){
  if(!localConnected){renderProjects(null);return;}
  /* A slow first request left the switcher saying "No project"
     while it was simply loading; say what is happening. */
  const sel=$("#project-switcher");
  if(sel&&!projectList.length){
    const opt=document.createElement("option");
    opt.value="";opt.textContent=uiText("projectLoading");
    sel.replaceChildren(opt);sel.disabled=true;}
  const view=await api("/api/projects",null);
  renderProjects(view);}
function reloadIdeFrame(){
  const frame=$("#ide-frame");
  if(frame&&frame.getAttribute("src"))
    frame.src=frame.getAttribute("src");}
async function switchProject(id){
  if(!id)return;
  const previousId=lastProjectView
    ?lastProjectView.active_id:null;
  if(id===previousId)return;
  const sel=$("#project-switcher");
  if(!guardProjectLeave(previousId)){
    if(sel)sel.value=previousId||"";
    return;}
  if(sel)sel.disabled=true;
  try{
    const view=await api("/api/projects/switch",{id:id});
    renderProjects(view);
    offerBufferRestore(view.active_id);
    reloadIdeFrame();
    refreshLiveState().catch(()=>{});
    loadCheckpoints().catch(()=>{});
    toast(uiText("projectSwitched",
      {name:view.active?view.active.name:id}));
  }catch(err){
    toast(uiText("projectSwitchFailed",{error:err.message}));
    loadProjects().catch(()=>{});}}
/* Mobile header carries a project icon instead of the
   select (390px cannot hold logo + Preview + full select
   + icons); the popover mirror is the same control, synced
   from the one switcher, never a second project state. */
function syncProjectMirror(){
  const sel=$("#project-switcher"),mir=$("#project-switcher-mobile");
  if(!sel||!mir)return;
  mir.replaceChildren(...[...sel.options].map(o=>{
    const c=document.createElement("option");
    c.value=o.value;c.textContent=o.textContent;return c;}));
  mir.value=sel.value;mir.disabled=sel.disabled;}
function setProjectPopover(open,focus){
  const pop=$("#project-popover");
  const btn=$("#project-add-open");
  if(!pop)return;
  pop.hidden=!open;
  if(btn)btn.setAttribute("aria-expanded",String(open));
  const opener=$("#project-open");
  if(opener)opener.setAttribute("aria-expanded",String(open));
  if(open)syncProjectMirror();
  if(open){
    renderRecentProjects();
    const err=$("#project-error");
    if(err)err.hidden=true;
    if(focus)$("#project-path").focus();}
  else if(focus&&btn)btn.focus();}
/* The active project switcher already lists every project;
   inside Add project the same list is one-click "continue". */
function renderRecentProjects(){
  const box=$("#project-recent");
  if(!box)return;
  if(!projectList.length){box.replaceChildren();return;}
  const head=document.createElement("p");
  head.className="hint"; head.textContent=uiText("recentProjects");
  const activeId=lastProjectView?lastProjectView.active_id:null;
  box.replaceChildren(head,...projectList.map(p=>{
    const b=document.createElement("button");
    b.type="button"; b.className="btn";
    b.dataset.projectSwitch=p.id;
    b.textContent=(p.id===activeId
      ?uiText("projectCurrentShort")+" ":"")+p.name;
    return b;}));}
document.addEventListener("click",e=>{
  const b=e.target.closest("[data-project-switch]");
  if(!b)return;
  switchProject(b.dataset.projectSwitch)
    .then(()=>setProjectPopover(false,true));});
/* Folder picker for Add project (21 Dec 2026): read-only folder
   browsing through /api/fs/list (drives first on Windows), never
   file contents, so an existing project folder is one click away. */
let fpPath="", fpParent=null;
async function fpLoad(path){
  const list=$("#fp-list"), label=$("#fp-path");
  if(!list)return;
  try{
    const data=await api("/api/fs/list?path="+
      encodeURIComponent(path||""));
    fpPath=data.path||""; fpParent=data.parent;
    if(label)label.textContent=data.path||uiText("thisComputer");
    const showHidden=$("#fp-show-hidden")?.checked;
    const entries=(data.entries||[]).filter(e=>
      showHidden||(!e.name.startsWith(".")&&!e.name.startsWith("$")));
    list.replaceChildren(...entries.map(e=>{
      const li=document.createElement("li");
      const b=document.createElement("button");
      b.type="button"; b.className="fp-entry";
      b.dataset.fpPath=e.path;
      b.textContent=e.name;
      li.appendChild(b); return li;}));
    const up=$("#fp-up"); if(up)up.disabled=!data.parent;
    const empty=$("#fp-empty");
    if(empty)empty.hidden=entries.length>0;
    $("#folder-picker").hidden=false;
  }catch(err){toast(err.message);}}
document.addEventListener("change",e=>{
  if(e.target&&e.target.id==="fp-show-hidden")fpLoad(fpPath);});
document.addEventListener("click",e=>{
  if(e.target.closest("#project-browse")){
    fpLoad($("#project-path")?.value.trim()||"");return;}
  const entry=e.target.closest("[data-fp-path]");
  if(entry){fpLoad(entry.dataset.fpPath);return;}
  if(e.target.closest("#fp-up")){fpLoad(fpParent||"");return;}
  if(e.target.closest("#fp-close")){
    const box=$("#folder-picker");if(box)box.hidden=true;return;}
  if(e.target.closest("#fp-use")){
    const inp=$("#project-path");
    if(inp)inp.value=fpPath;
    const box=$("#folder-picker");if(box)box.hidden=true;return;}});
async function addProject(){
  const pathEl=$("#project-path");
  const nameEl=$("#project-name");
  const errEl=$("#project-error");
  const btn=$("#project-add");
  const previousId=lastProjectView
    ?lastProjectView.active_id:null;
  if(!guardProjectLeave(previousId))return;
  btn.disabled=true;
  try{
    const view=await api("/api/projects",{
      path:pathEl.value.trim(),
      name:nameEl.value.trim()||undefined});
    renderProjects(view);
    offerBufferRestore(view.active_id);
    reloadIdeFrame();
    loadCheckpoints().catch(()=>{});
    pathEl.value="";nameEl.value="";
    setProjectPopover(false,true);
    toast(uiText("projectAdded"));
  }catch(err){
    if(errEl){errEl.textContent=err.message;
      errEl.hidden=false;}
    toast(uiText("projectAddFailed",{error:err.message}));
  }finally{btn.disabled=false;}}
async function removeProjectById(id){
  const active=projectList.find(p=>p.id===id);
  if(!active)return;
  const isActive=lastProjectView
    &&lastProjectView.active_id===id;
  if(isActive&&!guardProjectLeave(id))return;
  if(!window.confirm(uiText("projectRemoveConfirm",
      {name:active.name})))
    return;
  try{
    const view=await api("/api/projects/remove",{id:id});
    renderProjects(view);
    offerBufferRestore(view.active_id);
    reloadIdeFrame();
    refreshLiveState().catch(()=>{});
    loadCheckpoints().catch(()=>{});
    toast(uiText("projectRemoved"));
  }catch(err){
    toast(uiText("projectRemoveFailed",{error:err.message}));}}
async function removeActiveProject(){
  const sel=$("#project-switcher");
  return removeProjectById(sel?sel.value:"");}
document.addEventListener("keydown",e=>{
  const tag=(e.target&&e.target.tagName)||"";
  if(tag==="INPUT"||tag==="TEXTAREA"||tag==="SELECT"
     ||(e.target&&e.target.isContentEditable))return;
  const cycle=(e.ctrlKey&&e.key==="Tab")
    ||e.key==="PageDown"||e.key==="PageUp";
  if(!cycle||projectList.length<2)return;
  e.preventDefault();
  const back=e.shiftKey||e.key==="PageUp";
  const idx=projectList.findIndex(p=>lastProjectView
    &&p.id===lastProjectView.active_id);
  const next=projectList[(idx+(back?-1:1)
    +projectList.length)%projectList.length];
  if(next)switchProject(next.id);});
const projectSwitcherEl=$("#project-switcher");
if(projectSwitcherEl)projectSwitcherEl.addEventListener(
  "change",e=>{
    if(e.target.value==="__manage__"){
      e.target.value=(lastProjectView
        &&lastProjectView.active_id)||"";
      setProjectPopover(true,true);return;}
    switchProject(e.target.value);});
const projectMirrorEl=$("#project-switcher-mobile");
if(projectMirrorEl)projectMirrorEl.addEventListener(
  "change",e=>{
    if(e.target.value==="__manage__"){syncProjectMirror();return;}
    switchProject(e.target.value);});
document.addEventListener("click",e=>{
  if(e.target.closest("#project-open")){
    const pop=$("#project-popover");
    if(pop&&pop.hidden){setProjectPopover(true,false);
      const mir=$("#project-switcher-mobile");
      if(mir)mir.focus({preventScroll:true});}
    else setProjectPopover(false,false);
    return;}
  if(e.target.closest("#project-add-open")){
    if($("#project-popover").hidden)
      setProjectPopover(true,true);
    else{const i=$("#project-path");if(i)i.focus();}
    return;}
  if(e.target.closest("#project-add-close")){
    setProjectPopover(false,true);return;}
  if(e.target.closest("#project-add")){
    addProject();return;}
  if(e.target.closest("#project-remove")){
    removeActiveProject();return;}
  const pop=$("#project-popover");
  if(pop&&!pop.hidden&&
     !e.target.closest("#project-popover"))
    setProjectPopover(false,false);});
document.addEventListener("keydown",e=>{
  const pop=$("#project-popover");
  if(e.key==="Escape"&&pop&&!pop.hidden)
    setProjectPopover(false,true);
  if(e.key==="Enter"&&pop&&!pop.hidden&&
     (e.target.id==="project-path"||
      e.target.id==="project-name")){
    e.preventDefault();addProject();}});
async function loadMcpServers(){
  if(!localConnected){renderMcpPreview();return;}
  const data=await api("/api/mcp/servers",null);
  const servers=Array.isArray(data.servers)?data.servers
    :Array.isArray(data)?data:[];
  renderMcpServers(servers.filter(
    s=>s&&typeof s==="object"));}
async function mcpAction(action,id,btn){
  if(btn)btn.disabled=true;
  const body=action==="toggle"
    ?{enabled:btn.dataset.mcpEnabled!=="1"}:{};
  try{
    const data=await api("/api/mcp/servers/"+
      encodeURIComponent(id)+"/"+action,
      body,null,action==="test"?60000:15000);
    if(action==="test"){
      const status=data&&typeof data.status==="string"
        ?data.status:"";
      if(/^error/i.test(status))
        toast(uiText("mcpTestFailed",{status:status}));
      else{
        const n=data?mcpToolCount(data):null;
        toast(uiText("mcpTestOk",{listed:n==null?"":uiText("mcpToolsListed",{count:n})}));}}
    else toast(action==="remove"
      ?"Your extra tool was removed (custom MCP server)."
      :action==="reapprove"
      ?"Tool descriptions re-approved and locked in (pinned). "+
       "Tool permissions reset to the safest minimum (least "+
       "privilege); enable the server when ready."
      :"Extra tool server (MCP) "+
       (body.enabled?"enabled":"disabled")+".");
    await loadMcpServers();
  }catch(err){
    if(btn)btn.disabled=false;
    toast(uiText("mcpActionFailed",{action:action,error:err.message}));}}
const mcpListEl=$("#mcp-list");
if(mcpListEl)mcpListEl.addEventListener("click",async e=>{
  const scopeBtn=e.target.closest("[data-mcp-scope]");
  if(scopeBtn){
    if(scopeBtn.disabled)return;
    if(!localConnected){toast(
      uiText("previewOpenFirst"));
      return;}
    scopeBtn.disabled=true;
    try{
      await api("/api/mcp/servers/"+
        encodeURIComponent(scopeBtn.dataset.mcpId)+
        "/tool-scope",
        {tool:scopeBtn.dataset.mcpTool,
         enabled:scopeBtn.dataset.mcpScopeOn!=="1"},
        null,15000);
      toast(uiText("toolPermissionUpdated",{tool:scopeBtn.dataset.mcpTool}));
      await loadMcpServers();
    }catch(err){
      scopeBtn.disabled=false;
      toast(uiText("toolPermissionNotChanged",{error:err.message}));}
    return;}
  const btn=e.target.closest("[data-mcp-action]");
  if(!btn||btn.disabled)return;
  if(!localConnected){toast(
    uiText("previewOpenFirst"));
    return;}
  mcpAction(btn.dataset.mcpAction,btn.dataset.mcpId,btn);});
const mcpFormEl=$("#mcp-form");
if(mcpFormEl)mcpFormEl.addEventListener("submit",async e=>{
  e.preventDefault();
  if(!localConnected){toast(
    uiText("previewAddMcp"));return;}
  const name=$("#mcp-name").value.trim();
  const transport=$("#mcp-transport").value;
  const target=$("#mcp-target").value.trim();
  if(!name||!target){toast(uiText("nameTargetRequired",
    {target:uiText(transport==="http"?"urlWord":"commandWord")}));return;}
  const body={name:name,transport:transport};
  const bearerEnv=$("#mcp-bearer-env").value.trim();
  if(transport==="http"){body.url=target;
    if(bearerEnv)body.bearer_env=bearerEnv;}
  else if(bearerEnv){toast(
    uiText("bearerHttpOnly"));
    return;}
  else body.command=target;
  const add=$("#mcp-add");add.disabled=true;
  try{
    await api("/api/mcp/servers",body,null,15000);
    $("#mcp-name").value="";$("#mcp-target").value="";
    $("#mcp-bearer-env").value="";
    toast(uiText("mcpAddedOff"));
    await loadMcpServers();
  }catch(err){toast(uiText("mcpNotAdded",{error:err.message}));}
  finally{add.disabled=!localConnected;}});
const mcpRefreshEl=$("#mcp-refresh");
if(mcpRefreshEl)mcpRefreshEl.addEventListener("click",()=>{
  if(!localConnected){renderMcpPreview();toast(
    uiText("previewListMcp"));
    return;}
  loadMcpServers()
    .then(()=>toast(uiText("mcpListRefreshed")))
    .catch(err=>toast(
      uiText("mcpListNotLoaded",{error:err.message})));});
renderMcpPreview();
/* Browser egress (M4) + skills (M5) cards (Settings). One
   owner for both surfaces, reusing api()/toast()/mcpEl()/
   svgIcon() from the MCP card above; server data renders
   with DOM nodes + textContent only, never HTML strings.
   Contract: GET /api/browser/egress, POST .../egress/rules,
   .../egress/rules/{id}/remove, .../egress/default,
   .../egress/page-mode; GET /api/browser/skills, POST
   .../skills, .../skills/{id}/toggle|reapprove|remove|run.
   Preview state mirrors the MCP card: controls disabled,
   nothing listed or stored. */
const BP_RUN_ICON=["M7 4l13 8-13 8z"];
function bpIconButton(action,id,label,tip,pressed){
  const btn=mcpEl("button","icon-btn"+
    (action==="remove"?" danger":""));
  btn.type="button";
  btn.dataset.bpAction=action;
  btn.dataset.bpId=String(id);
  btn.setAttribute("aria-label",label);
  btn.dataset.tip=tip;
  if(pressed!=null)btn.setAttribute("aria-pressed",
    pressed?"true":"false");
  btn.appendChild(svgIcon(action==="run"?BP_RUN_ICON
    :MCP_ICONS[action]));
  btn.appendChild(mcpEl("span","sr-only",label));
  return btn;}
function setEgressFormEnabled(on){
  for(const id of ["#egress-default","#egress-page-mode",
      "#egress-effect","#egress-host","#egress-method-get",
      "#egress-method-interact","#egress-add"]){
    const el=$(id);if(el)el.disabled=!on;}}
function renderEgressPreview(){
  const mode=$("#egress-mode");
  if(mode)mode.textContent=uiText("mcpModePreview");
  setEgressFormEnabled(false);
  const status=$("#egress-status");
  if(status)status.textContent=uiText("egressPreviewStatus");
  const list=$("#egress-list");
  if(list)list.replaceChildren();
  const audit=$("#egress-audit");
  if(audit)audit.replaceChildren(mcpEl("p","hint",
    uiText("egressNoDecisionsPreview")));}
function renderEgress(view,counters){
  const mode=$("#egress-mode");
  if(mode)mode.textContent=uiText("connectedThisMachine");
  setEgressFormEnabled(true);
  const def=$("#egress-default");
  if(def)def.value=view.default==="deny"?"deny":"approval";
  const pageMode=$("#egress-page-mode");
  if(pageMode)pageMode.value=
    ["deny_list","pinned"].includes(view.page_egress)
      ?view.page_egress:"off";
  const status=$("#egress-status");
  if(status){
    const c=counters||{};
    const proxy=c.pinned_proxy||{};
    status.textContent=
      view.page_egress==="pinned"
      ?uiText("egressPinnedStatus",{intercepted:c.intercepted_tabs||0,
        total:c.total_tabs||0,blocked:c.blocked||0,
        proxy:proxy.running
          ?uiText("egressProxyLive",{tunnels:proxy.tunnels||0,
            refused:proxy.refused_policy||0})
          :uiText("egressProxyStarts")})
      :view.page_egress==="deny_list"
      ?uiText("egressOnStatus",{intercepted:c.intercepted_tabs||0,
        total:c.total_tabs||0,paused:c.paused||0,
        continued:c.continued||0,blocked:c.blocked||0})
        +(proxy.running?uiText("egressProxyKeepsPinning"):"")
      :uiText("egressOffStatus")
        +(proxy.running?uiText("egressProxyKeepsPinning"):"");}
  const list=$("#egress-list");
  if(list){
    list.replaceChildren();
    const rules=Array.isArray(view.rules)?view.rules:[];
    if(!rules.length)list.appendChild(mcpEl("p","hint",
      uiText("egressEmpty")));
    for(const rule of rules){
      const row=mcpEl("div","mcp-row");
      const dot=mcpEl("span","mcp-status-dot"+
        (rule.effect==="deny"?" error":" on"));
      dot.setAttribute("aria-hidden","true");
      row.appendChild(dot);
      const main=mcpEl("div","mcp-main");
      const nameRow=mcpEl("div","mcp-name");
      nameRow.appendChild(mcpEl("span",null,
        String(rule.host||"")));
      nameRow.appendChild(mcpEl("span","badge",
        String(rule.effect||"")));
      main.appendChild(nameRow);
      main.appendChild(mcpEl("div","mcp-meta",
        (Array.isArray(rule.methods)
          ?rule.methods.join(" + "):"")+
        " · "+String(rule.id||"")));
      row.appendChild(main);
      const actions=mcpEl("div","mcp-actions");
      actions.appendChild(bpIconButton("remove",rule.id,
        uiText("removeEgressAria",{host:rule.host}),
        uiText("removeEgressTip")));
      row.appendChild(actions);
      list.appendChild(row);}}
  const audit=$("#egress-audit");
  if(audit){
    audit.replaceChildren();
    const tail=Array.isArray(view.audit_tail)
      ?view.audit_tail.slice(-8).reverse():[];
    if(!tail.length)audit.appendChild(mcpEl("p","hint",
      uiText("egressNoDecisions")));
    for(const entry of tail){
      const row=mcpEl("div","mcp-row");
      const main=mcpEl("div","mcp-main");
      main.appendChild(mcpEl("div","mcp-meta",
        [entry.event,entry.host,entry.method,
         entry.decision,entry.detail]
          .filter(Boolean).join(" · ")));
      row.appendChild(main);
      audit.appendChild(row);}}}
async function loadEgress(){
  if(!localConnected){renderEgressPreview();return;}
  const view=await api("/api/browser/egress",null);
  let counters=null;
  try{
    const browser=await api("/api/browser",null);
    counters=browser.page_egress||null;
  }catch(err){/* counters are status only */}
  renderEgress(view,counters);}
const egressListEl=$("#egress-list");
if(egressListEl)egressListEl.addEventListener("click",
  async e=>{
    const btn=e.target.closest("[data-bp-action]");
    if(!btn||btn.disabled)return;
    if(!localConnected){toast(
      uiText("previewOpenFirst"));
      return;}
    btn.disabled=true;
    try{
      await api("/api/browser/egress/rules/"+
        encodeURIComponent(btn.dataset.bpId)+"/remove",
        {},null,15000);
      toast(uiText("egressRuleRemoved"));
      await loadEgress();
    }catch(err){
      btn.disabled=false;
      toast(uiText("egressRuleNotRemoved",{error:err.message}));}});
const egressFormEl=$("#egress-form");
if(egressFormEl)egressFormEl.addEventListener("submit",
  async e=>{
    e.preventDefault();
    if(!localConnected){toast(
      uiText("previewAddEgress"));return;}
    const host=$("#egress-host").value.trim();
    const methods=[];
    if($("#egress-method-get").checked)methods.push("GET");
    if($("#egress-method-interact").checked)
      methods.push("INTERACT");
    if(!host||!methods.length){toast(
      uiText("hostMethodRequired"));return;}
    const add=$("#egress-add");add.disabled=true;
    try{
      await api("/api/browser/egress/rules",
        {effect:$("#egress-effect").value,host:host,
         methods:methods},null,15000);
      $("#egress-host").value="";
      toast(uiText("egressRuleAdded"));
      await loadEgress();
    }catch(err){toast(uiText("egressRuleNotAdded",{error:err.message}));}
    finally{add.disabled=!localConnected;}});
const egressDefaultEl=$("#egress-default");
if(egressDefaultEl)egressDefaultEl.addEventListener(
  "change",async ()=>{
    if(!localConnected){renderEgressPreview();return;}
    try{
      await api("/api/browser/egress/default",
        {default:egressDefaultEl.value},null,15000);
      toast(uiText("egressDefaultSet",{value:egressDefaultEl.value}));
      await loadEgress();
    }catch(err){
      toast(uiText("egressDefaultNotChanged",{error:err.message}));
      loadEgress().catch(()=>{});}});
const egressPageModeEl=$("#egress-page-mode");
if(egressPageModeEl)egressPageModeEl.addEventListener(
  "change",async ()=>{
    if(!localConnected){renderEgressPreview();return;}
    const chosen=egressPageModeEl.value;
    egressPageModeEl.disabled=true;
    try{
      const data=await api(
        "/api/browser/egress/page-mode",
        {mode:chosen},null,15000);
      const tabs=Array.isArray(data.tabs)?data.tabs:[];
      const failed=tabs.filter(t=>t.error);
      toast(chosen==="pinned"
        ?uiText("egressPinnedOn",{failed:failed.length
          ?uiText("egressTabsRefused",{count:failed.length}):""})
        :chosen==="deny_list"
        ?uiText("egressCheckingOn",{failed:failed.length
          ?uiText("egressTabsRefused",{count:failed.length}):""})
        :uiText("egressCheckingOff"));
      await loadEgress();
    }catch(err){
      toast(uiText("egressModeNotChanged",{error:err.message}));
      loadEgress().catch(()=>{});}
    finally{egressPageModeEl.disabled=!localConnected;}});
const egressRefreshEl=$("#egress-refresh");
if(egressRefreshEl)egressRefreshEl.addEventListener(
  "click",()=>{
    if(!localConnected){renderEgressPreview();toast(
      uiText("previewListEgress"));return;}
    loadEgress()
      .then(()=>toast(uiText("egressListRefreshed")))
      .catch(err=>toast(
        uiText("egressNotLoaded",{error:err.message})));});
renderEgressPreview();

function setSkillFormEnabled(on){
  for(const id of ["#skill-name","#skill-description",
      "#skill-hosts","#skill-steps","#skill-add"]){
    const el=$(id);if(el)el.disabled=!on;}}
function renderSkillsPreview(){
  const mode=$("#skills-mode");
  if(mode)mode.textContent=uiText("mcpModePreview");
  setSkillFormEnabled(false);
  const list=$("#skills-list");
  if(list){const previewP=mcpEl("p","hint",uiText("skillsPreview"));
    previewP.dataset.i18n="skillsPreview";
    list.replaceChildren(previewP);}}
let skillRunHeld=null;
function renderSkillRunStatus(text){
  const el=$("#skill-run-status");
  if(el)el.textContent=text||"";}
function renderSkills(skills){
  const mode=$("#skills-mode");
  if(mode)mode.textContent=uiText("connectedThisMachine");
  setSkillFormEnabled(true);
  const list=$("#skills-list");
  if(!list)return;
  list.replaceChildren();
  if(!skills.length){
    list.appendChild(mcpEl("p","hint",uiText("skillsEmpty")));return;}
  for(const skill of skills){
    const enabled=skill.enabled===true;
    const pin=String(skill.pin_status||"unpinned");
    const row=mcpEl("div","mcp-row");
    const dot=mcpEl("span","mcp-status-dot"+
      (pin==="needs_reapprove"?" error"
        :enabled?" on":""));
    dot.setAttribute("aria-hidden","true");
    row.appendChild(dot);
    const main=mcpEl("div","mcp-main");
    const nameRow=mcpEl("div","mcp-name");
    nameRow.appendChild(mcpEl("span",null,
      String(skill.name||skill.id||uiText("unnamedWord"))));
    nameRow.appendChild(mcpEl("span","badge",
      uiText(enabled?"enabledWord":"disabledBadge")));
    nameRow.appendChild(mcpEl("span","badge",pin));
    main.appendChild(nameRow);
    if(skill.description)main.appendChild(
      mcpEl("div","mcp-meta",String(skill.description)));
    const scope=skill.scope||{};
    const steps=Array.isArray(skill.steps)
      ?skill.steps.length:0;
    main.appendChild(mcpEl("div","mcp-meta",uiText("skillMeta",{
      steps:steps,
      tools:Array.isArray(scope.tools)?scope.tools.join(", "):"",
      hosts:Array.isArray(scope.hosts)&&scope.hosts.length
        ?scope.hosts.join(", "):uiText("noneWord"),
      hash:String(skill.descriptor_hash||"").slice(0,12)})));
    row.appendChild(main);
    const actions=mcpEl("div","mcp-actions");
    const runBtn=bpIconButton("run",skill.id,
      uiText("runSkillAria",{name:skill.name||skill.id}),
      uiText(enabled?"runSkillTip":"enableSkillFirstTip"));
    runBtn.disabled=!enabled;
    actions.appendChild(runBtn);
    const toggleBtn=bpIconButton("toggle",skill.id,
      uiText(enabled?"disableServerAria":"enableServerAria",
        {name:skill.name||skill.id}),
      uiText(enabled?"disableSkillTip":"enableSkillTip"),
      enabled);
    toggleBtn.dataset.bpEnabled=enabled?"1":"0";
    actions.appendChild(toggleBtn);
    if(pin==="needs_reapprove")
      actions.appendChild(bpIconButton("reapprove",
        skill.id,
        uiText("reapproveSkillAria",{name:skill.name||skill.id}),
        uiText("reapproveSkillTip")));
    actions.appendChild(bpIconButton("remove",skill.id,
      uiText("removeSkillAria",{name:skill.name||skill.id}),
      uiText("removeSkillTip")));
    row.appendChild(actions);
    list.appendChild(row);}}
async function loadSkills(){
  if(!localConnected){renderSkillsPreview();return;}
  const data=await api("/api/browser/skills",null);
  const skills=Array.isArray(data.skills)?data.skills:[];
  renderSkills(skills.filter(
    s=>s&&typeof s==="object"));}
async function skillRun(skillId,body,btn){
  if(btn)btn.disabled=true;
  /* A run against a stopped browser fails its first step
     and still consumes run quota server-side, so check
     first and say what to do instead. Resuming a held run
     skips the check: its browser was running when held. */
  if(!body.run_id){
    try{
      const browser=await api("/api/browser",null);
      if(!browser.running){
        renderSkillRunStatus(uiText("skillBrowserNotStarted"));
        toast(uiText("browserDrawerFirst"));
        if(btn)btn.disabled=false;
        return;}
    }catch(err){/* server run will report honestly */}}
  renderSkillRunStatus(uiText("runningSkill"));
  try{
    const data=await api("/api/browser/skills/"+
      encodeURIComponent(skillId)+"/run",body,null,120000);
    const results=Array.isArray(data.results)
      ?data.results:[];
    const summary=results.map(r=>uiText("skillStepResult",{
      step:r.step,status:r.status,
      error:r.error?" ("+r.error+")":""})).join("; ");
    if(data.status==="needs_approval"){
      skillRunHeld={skillId:skillId,runId:data.run_id,
        approvalId:data.card&&data.card.id};
      renderSkillRunStatus(uiText("skillHeldStatus",{
        step:results.length,summary:summary}));
      toast(uiText("skillHeldApproval"));
    }else{
      skillRunHeld=null;
      renderSkillRunStatus(uiText("skillRunSummary",{
        status:data.status,summary:summary?": "+summary:"."}));
      toast(uiText("skillRunStatus",{status:data.status}));}
    await loadSkills();
    loadEgress().catch(()=>{});
  }catch(err){
    renderSkillRunStatus(uiText("skillRunFailedStatus",{error:err.message}));
    toast(uiText("skillRunFailed",{error:err.message}));
  }finally{if(btn)btn.disabled=false;}}
const skillsListEl=$("#skills-list");
if(skillsListEl)skillsListEl.addEventListener("click",
  async e=>{
    const btn=e.target.closest("[data-bp-action]");
    if(!btn||btn.disabled)return;
    if(!localConnected){toast(
      "Preview: open MotherShip on this computer first; nothing ran.");
      return;}
    const action=btn.dataset.bpAction;
    const id=btn.dataset.bpId;
    if(action==="run"){
      if(skillRunHeld&&skillRunHeld.skillId===id
          &&skillRunHeld.runId&&skillRunHeld.approvalId){
        const held=skillRunHeld;skillRunHeld=null;
        skillRun(id,{run_id:held.runId,
          approval_id:held.approvalId},btn);
      }else skillRun(id,{},btn);
      return;}
    btn.disabled=true;
    const body=action==="toggle"
      ?{enabled:btn.dataset.bpEnabled!=="1"}:{};
    try{
      await api("/api/browser/skills/"+
        encodeURIComponent(id)+"/"+action,body,null,15000);
      toast(action==="remove"?uiText("skillRemoved")
        :action==="reapprove"?uiText("skillReapproved")
        :uiText("skillToggled",{state:uiText(body.enabled
          ?"enabledBadge":"disabledBadge")}));
      await loadSkills();
    }catch(err){
      btn.disabled=false;
      toast(uiText("skillActionFailed",{action:action,error:err.message}));}});
const skillFormEl=$("#skill-form");
if(skillFormEl)skillFormEl.addEventListener("submit",
  async e=>{
    e.preventDefault();
    if(!localConnected){toast(
      uiText("previewAddSkill"));return;}
    const name=$("#skill-name").value.trim();
    const description=$("#skill-description").value.trim();
    const hosts=$("#skill-hosts").value.split(",")
      .map(h=>h.trim()).filter(Boolean);
    let steps;
    try{steps=JSON.parse($("#skill-steps").value);}
    catch(err){toast(uiText("stepsJsonList",{error:err.message}));return;}
    if(!Array.isArray(steps)||!steps.length){
      toast(uiText("stepsNonEmpty"));return;}
    const tools=[...new Set(steps.map(
      s=>s&&s.tool).filter(t=>typeof t==="string"))];
    const add=$("#skill-add");add.disabled=true;
    try{
      await api("/api/browser/skills",
        {name:name,description:description,steps:steps,
         scope:{tools:tools,hosts:hosts,
                max_steps:steps.length}},null,15000);
      $("#skill-name").value="";
      $("#skill-description").value="";
      $("#skill-hosts").value="";
      $("#skill-steps").value="";
      toast(uiText("routineAddedOff"));
      await loadSkills();
    }catch(err){toast(uiText("routineNotAdded",{error:err.message}));}
    finally{add.disabled=!localConnected;}});
const skillsRefreshEl=$("#skills-refresh");
if(skillsRefreshEl)skillsRefreshEl.addEventListener(
  "click",()=>{
    if(!localConnected){renderSkillsPreview();toast(
      uiText("previewListSkills"));return;}
    loadSkills()
      .then(()=>toast(uiText("routineListRefreshed")))
      .catch(err=>toast(
        uiText("skillsNotLoaded",{error:err.message})));});
renderSkillsPreview();

let voiceStatusCache=null,voiceRecorder=null,voiceChunks=[];
let voiceTurnPending=false;
let voiceDiscardRecording=false;
let voiceStarting=false,voiceRec=null,voicePcmStop=null;
/* AEC-first barge-in: the browser cancels its own TTS
   echo before capture (echoCancellation + noiseSuppression
   + autoGainControl), so the server EnergyVAD judges
   cleaned audio and only needs its stricter while-speaking
   threshold as the second guard. voiceTurnId is monotonic:
   every spoken reply, capture and barge-in advances it,
   VAD chunks and barge-in are tagged with it, and the
   server drops frames from older turns. voiceSpoken is
   the heard marker: how much of the reply actually played
   before a barge-in cut it. */
let voiceTurnId=0,voiceAecSettings=null;
let voiceSpoken={turn_id:0,heard_chars:0,total_chars:0};
function nextVoiceTurn(){return ++voiceTurnId;}
function adoptVoiceTurn(id){
  if(Number.isInteger(id)&&id>voiceTurnId)voiceTurnId=id;
  return voiceTurnId;}
async function openMicStreamAecFirst(){
  let stream,fallback=false;
  try{stream=await navigator.mediaDevices.getUserMedia(
    {audio:{echoCancellation:true,
            noiseSuppression:true,
            autoGainControl:true}});}
  catch(err){
    /* Only a constraints rejection falls back to plain
       audio; permission/hardware errors stay errors. */
    if(!err||(err.name!=="OverconstrainedError"&&
       err.name!=="ConstraintNotSatisfiedError"))
      throw err;
    stream=await navigator.mediaDevices
      .getUserMedia({audio:true});
    fallback=true;}
  const track=stream.getAudioTracks&&
    stream.getAudioTracks()[0];
  const applied=(track&&track.getSettings)?
    track.getSettings():{};
  const pick=k=>(applied[k]===true||applied[k]===false)?
    applied[k]:null;
  voiceAecSettings={
    requested:{echoCancellation:true,
               noiseSuppression:true,
               autoGainControl:true},
    applied:{echoCancellation:pick("echoCancellation"),
             noiseSuppression:pick("noiseSuppression"),
             autoGainControl:pick("autoGainControl")},
    fallback_plain_audio:fallback};
  return stream;}
function aecStatusText(){
  if(!voiceAecSettings)return uiText("aecUnknown");
  const a=voiceAecSettings.applied;
  const fmt=v=>uiText(v===true?"onWord":v===false?"offBadge":"unknownSource");
  return uiText("aecStatus",{echo:fmt(a.echoCancellation),
    noise:fmt(a.noiseSuppression),gain:fmt(a.autoGainControl),
    fallback:voiceAecSettings.fallback_plain_audio
      ?uiText("aecFallback"):""});}
function setVoiceBtn(on){const b=$("#voice-btn");if(!b)return;
  b.setAttribute("aria-pressed",on?"true":"false");
  setLabel(b,uiText(on?"stopVoiceNote":"voiceNote"),
    uiText(on?"stopVoiceNote":"voiceNoteTip"));
  b.classList.toggle("recording",!!on);
  syncVoicePill();}
function insertTranscript(text){
  /* Append to the draft, never clobber what the human
     typed while transcription was running; an empty
     (silence-gated) transcript changes nothing. */
  const box=$("#composer-text"),heard=String(text||"").trim();
  if(!heard)return false;
  box.value=box.value.trim()?box.value.replace(/\s+$/,"")+
    " "+heard:heard;
  voiceTurnPending=true;
  refreshComposer();saveChatDraft();
  return true;}
async function loadVoiceStatus(){
  if(!localConnected)return null;
  try{voiceStatusCache=await api("/api/voice",null,null,30000);}
  catch(e){voiceStatusCache=null;}
  return voiceStatusCache;}
$("#voice-btn").addEventListener("click",async ()=>{
  if(!state.settings.experimental_voice_control){
    /* Never a dead click: land on the exact toggle,
       highlighted, with the warning beside it. */
    show("settings");
    const toggle=document.querySelector(
      '[data-setting="experimental_voice_control"]');
    if(toggle){toggle.scrollIntoView({block:"center"});
      toggle.focus({preventScroll:true});
      const row=toggle.closest(".setting")||toggle;
      row.classList.add("ms-highlight");
      setTimeout(()=>row.classList.remove(
        "ms-highlight"),2400);}
    toast(uiText("voiceExperimentalOff"));return;}
  if(voicePcmStop){voicePcmStop("manual");return;}
  if(voiceRecorder&&voiceRecorder.state==="recording"){
    voiceRecorder.stop();return;}
  if(voiceRec){voiceRec.stop();return;}
  if(voiceStarting)return; /* double-tap: one mic stream */
  voiceStarting=true;
  /* Instant feedback (reaudit P2-6): a click must never look
     dead while the browser permission prompt is pending. */
  setVoiceBtn(true);
  toast(uiText("micOpening"));
  try{await startVoiceInput();}
  catch(err){toast(uiText("voiceInputFailed",{error:err&&err.message?err.message:err}));}
  finally{voiceStarting=false;
    if(!voicePcmStop&&!(voiceRecorder&&
        voiceRecorder.state==="recording")&&!voiceRec)
      setVoiceBtn(false);}});

function bytesToB64(bytes){
  let bin="";
  for(let i=0;i<bytes.length;i+=8192)
    bin+=String.fromCharCode.apply(null,
      bytes.subarray(i,i+8192));
  return btoa(bin);}
async function transcribeLocalAudio(blob){
  voiceTranscribing=true;syncVoicePill();
  const buf=await blob.arrayBuffer();
  toast(uiText("transcribingLocal"));
  try{
    const data=await api("/api/voice/stt",
      {audio_base64:bytesToB64(new Uint8Array(buf)),
       mime:blob.type,language:null},null,180000);
    if(!insertTranscript(data.text)){
      toast(uiText("noSpeechGated"));
      return;}
    toast(uiText("heardLocal",{seconds:Math.round(data.latency_ms/100)/10,provider:data.provider,text:data.text,tail:uiText(data.gate&&data.gate.human_confirmation_required?"heardCommandLike":"heardReviewSend")}));
  }catch(err){toast(uiText("localTranscriptionFailed",{error:err.message}));}
  finally{voiceTranscribing=false;syncVoicePill();}}
function pcmWavBlob(chunks,total){
  /* 16 kHz mono PCM16 WAV: the format whisper-cli and
     the server energy gate both accept. MediaRecorder
     webm reached neither (ggml-only machines got 503,
     silence bypassed the gate). */
  const bytes=new Uint8Array(44+total*2);
  const view=new DataView(bytes.buffer);
  const tag=(off,text)=>{for(let i=0;i<text.length;i++)
    view.setUint8(off+i,text.charCodeAt(i));};
  tag(0,"RIFF");view.setUint32(4,36+total*2,true);
  tag(8,"WAVE");tag(12,"fmt ");
  view.setUint32(16,16,true);view.setUint16(20,1,true);
  view.setUint16(22,1,true);view.setUint32(24,16000,true);
  view.setUint32(28,32000,true);view.setUint16(32,2,true);
  view.setUint16(34,16,true);tag(36,"data");
  view.setUint32(40,total*2,true);
  let off=44;
  for(const chunk of chunks)
    for(let i=0;i<chunk.length;i++,off+=2)
      view.setInt16(off,chunk[i],true);
  return new Blob([bytes],{type:"audio/wav"});}
async function startPcmCapture(stream){
  /* Tap-to-talk start, streaming-VAD end: PCM chunks go
     to /api/voice/vad (judged locally, discarded) and
     speech_end stops the turn hands-free. Returns false
     when this browser has no AudioContext, so the
     caller falls back to MediaRecorder. */
  const AC=window.AudioContext||window.webkitAudioContext;
  if(!AC)return false;
  const ctx=new AC();
  try{await ctx.resume();}catch(e){}
  const source=ctx.createMediaStreamSource(stream);
  const processor=ctx.createScriptProcessor(4096,1,1);
  const mute=ctx.createGain();mute.gain.value=0;
  const session="vad-"+Date.now()+"-"+
    Math.random().toString(36).slice(2,10);
  const chunks=[];let total=0,pending=[],pendingN=0;
  let turnId=nextVoiceTurn();
  let heard=false,vadOk=false,vadFails=0,first=true;
  let chain=Promise.resolve(),done=false;
  let carry=new Float32Array(0),phase=0;
  const ratio=ctx.sampleRate/16000;
  function flushVad(){
    if(!pendingN||vadFails>3)return;
    const merged=new Int16Array(pendingN);let at=0;
    for(const c of pending){merged.set(c,at);at+=c.length;}
    pending=[];pendingN=0;
    const reset=first;first=false;
    chain=chain.then(async ()=>{
      if(done)return;
      try{
        const data=await api("/api/voice/vad",
          {session_id:session,sample_rate:16000,
           speaking_tts:false,reset:reset,
           turn_id:turnId,
           pcm16_base64:bytesToB64(
             new Uint8Array(merged.buffer))},
          null,10000);
        vadOk=true;
        /* Server ahead (reload): resync the tag instead
           of feeding stale-turn chunks forever. */
        if(Number.isInteger(data.turn_id)&&
           data.turn_id>turnId)
          turnId=adoptVoiceTurn(data.turn_id);
        for(const ev of (data.events||[])){
          if(ev.event==="speech_start"||
             ev.event==="barge_in")heard=true;
          if(ev.event==="speech_end"&&heard)
            finish("endpoint");}}
      catch(e){vadFails++;}});}
  function finish(reason){
    if(done)return;done=true;voicePcmStop=null;setVoiceBtn(false);
    clearTimeout(noSpeechTimer);
    try{processor.disconnect();}catch(e){}
    try{source.disconnect();}catch(e){}
    try{mute.disconnect();}catch(e){}
    ctx.close().catch(()=>{});
    stream.getTracks().forEach(t=>t.stop());
    if(reason==="silence"){
      toast(uiText("noSpeech15s"));return;}
    if(reason==="off"){
      toast(uiText("voiceOffDiscarded"));return;}
    if(total<1600){
      toast(uiText("recordingTooShort"));return;}
    transcribeLocalAudio(pcmWavBlob(chunks,total));}
  const noSpeechTimer=setTimeout(()=>{
    /* Only auto-stop on silence when VAD answers; a
       dead VAD endpoint must not kill manual recording. */
    if(vadOk&&!heard)finish("silence");},15000);
  processor.onaudioprocess=e=>{
    if(done)return;
    const input=e.inputBuffer.getChannelData(0);
    const joined=new Float32Array(carry.length+
      input.length);
    joined.set(carry);joined.set(input,carry.length);
    const out=[];
    let pos=phase;
    while(pos+1<joined.length){
      const lo=Math.floor(pos),frac=pos-lo;
      const v=joined[lo]*(1-frac)+joined[lo+1]*frac;
      out.push(Math.max(-32768,Math.min(32767,
        Math.round(v*32767))));
      pos+=ratio;}
    carry=joined.slice(Math.floor(pos));
    phase=pos-Math.floor(pos);
    if(!out.length)return;
    const pcm=Int16Array.from(out);
    chunks.push(pcm);total+=pcm.length;
    pending.push(pcm);pendingN+=pcm.length;
    if(pendingN>=3200)flushVad(); /* 200 ms chunks */
    if(total>=16000*60)finish("max");};
  source.connect(processor);
  processor.connect(mute);mute.connect(ctx.destination);
  voicePcmStop=finish;
  toast(uiText("recordingVad",{mic:aecStatusText()}));
  return true;}
async function startVoiceInput(){
  if(voiceAudio||("speechSynthesis" in window&&
     speechSynthesis.speaking))await bargeInVoice();
  const status=await loadVoiceStatus();
  /* Server gate wins over a stale client setting: never
     open the mic or SpeechRecognition while voice is OFF
     server-side (recording first, 403 after, is a lie). */
  if(status&&status.experimental_on===false){
    toast(uiText("voiceOffMachine"));return;}
  const localStt=status&&status.stt&&status.stt.available;
  if(localStt&&navigator.mediaDevices&&
     navigator.mediaDevices.getUserMedia&&
     (window.AudioContext||window.webkitAudioContext||
      window.MediaRecorder)){
    try{
      const stream=await openMicStreamAecFirst();
      if(await startPcmCapture(stream))return;
      if(!window.MediaRecorder){
        stream.getTracks().forEach(t=>t.stop());
        throw new Error("no PCM capture or MediaRecorder");}
      voiceChunks=[];
      voiceRecorder=new MediaRecorder(stream);
      voiceRecorder.ondataavailable=e=>{
        if(e.data.size)voiceChunks.push(e.data);};
      voiceRecorder.onerror=()=>{
        stream.getTracks().forEach(t=>t.stop());
        voiceRecorder=null;setVoiceBtn(false);
        toast(uiText("recordingFailed"));};
      voiceRecorder.onstop=()=>{
        stream.getTracks().forEach(t=>t.stop());
        const mimeType=voiceRecorder.mimeType||"audio/webm";
        voiceRecorder=null;setVoiceBtn(false);
        /* Voice toggled OFF mid-recording discards the
           audio, same as the PCM path; never transcribe
           after OFF. */
        if(voiceDiscardRecording){
          voiceDiscardRecording=false;voiceChunks=[];
          toast(uiText("voiceTurnedOff"));return;}
        transcribeLocalAudio(
          new Blob(voiceChunks,{type:mimeType}));};
      voiceRecorder.start();
      toast(uiText("recordingTapStop",{mic:aecStatusText()}));
      return;
    }catch(err){
      /* Permission/hardware errors get the next step, not
         a SpeechRecognition fallback that fails the same
         way with no guidance. */
      if(err&&(err.name==="NotAllowedError"||
         err.name==="SecurityError")){
        toast(uiText("micDenied"));return;}
      if(err&&(err.name==="NotFoundError"||
         err.name==="OverconstrainedError")){
        toast(uiText("micNotFound"));return;}
      toast(uiText("micUnavailableFallback",{error:err.message}));}}
  const Rec=window.SpeechRecognition||
    window.webkitSpeechRecognition;
  if(!Rec){toast(uiText("noSttProvider",{tail:status&&status.stt&&status.stt.install_command?uiText("installVoicePack",{command:status.stt.install_command}):uiText("seeVoiceStatus")}));
    return;}
  const rec=new Rec();voiceRec=rec;
  rec.lang=state.settings.language==="Bahasa Indonesia"
    ?"id-ID":"en-US";
  rec.interimResults=true;
  const baseDraft=$("#composer-text").value;
  rec.onresult=e=>{
    let text="",final=false;
    for(const r of e.results){text+=r[0].transcript;
      if(r.isFinal)final=true;}
    /* Interim results ride on the draft captured at start,
       never clobbering text typed before recording. */
    $("#composer-text").value=baseDraft.trim()?
      baseDraft.replace(/\s+$/,"")+" "+text:text;
    refreshComposer();
    if(final)toast(uiText("heardBrowserFallback",{text:text}));};
  rec.onerror=e=>{voiceRec=null;setVoiceBtn(false);
    toast(uiText("voiceInputFailed",{error:e.error}));};
  rec.onend=()=>{if(voiceRec===rec){voiceRec=null;setVoiceBtn(false);}};
  toast(uiText("listeningBrowserFallback"));
  try{rec.start();}
  catch(err){voiceRec=null;setVoiceBtn(false);
    toast(uiText("voiceCouldNotStart",{error:err.message}));}}
let decisionDone=false;
let decisionSeconds=300;
function finishDecision(text){
  if(decisionDone)return;
  decisionDone=true;
  $("#decision-approve").disabled=true;
  $("#decision-deny").disabled=true;
  $("#decision-result").textContent=text;
  toast(text);}
$("#decision-approve").addEventListener("click",()=>
  finishDecision(uiText("decisionApprovedPreview")));
$("#decision-deny").addEventListener("click",()=>
  finishDecision(uiText("decisionDeniedPreview")));
setInterval(()=>{
  if(decisionDone)return;
  decisionSeconds-=1;
  if(decisionSeconds<=0){
    $("#decision-expiry").textContent=uiText("decisionExpired");
    $("#decision-expiry").setAttribute("aria-label",
      uiText("decisionExpiredAria"));
    finishDecision(uiText("decisionExpiredPreview"));
    return;}
  const m=Math.floor(decisionSeconds/60);
  const sec=String(decisionSeconds%60).padStart(2,"0");
  $("#decision-expiry").textContent=uiText("decisionExpiresIn",
    {time:m+":"+sec});
  // Screen readers hear the same countdown sighted users see
  // (C-23), not a stale "five minutes".
  $("#decision-expiry").setAttribute("aria-label",
    uiText("decisionExpiresAria",{minutes:m,seconds:sec}));
},1000);

/* Discuss -> one-tap options -> Gas -> background -> handoff.
   Discuss executes nothing; a preference tap records only;
   Gas runs one background task server-side, progress polls
   here, the handoff report is appended to chat once, and
   follow-through options render under it. */
let discussScope=null, discussHandoffSeen=new Set();
function discussOptionHtml(o){
  return `<div class="msg" style="max-width:100%;margin:8px 0">
   <strong>${esc(o.label)}</strong>
   <div class="proof">${esc(uiText("discussOptionMeta",{kind:o.kind,source:o.source,preference:o.preference?uiText("preferenceRecorded"):"",consumed:o.consumed?uiText("gassedTail"):""}))}</div>
   <div class="row" style="margin-top:8px">
    <button data-discuss-pref="${esc(o.option_id)}" ${o.consumed?"disabled":""}>${esc(uiText("preferThis"))}</button>
    <button class="primary" data-discuss-gas="${esc(o.option_id)}" ${o.consumed?"disabled":""}>${esc(uiText("runBackgroundGas"))}</button>
   </div></div>`;}
function renderDiscuss(data){
  discussScope=data.scope_hash;
  const box=$("#discuss-options");
  if(box)box.innerHTML=(data.options||[]).length
    ? `<p class="hint">${esc(uiText("discussHint"))}</p>`
      +data.options.map(discussOptionHtml).join("") : "";
  const tasks=$("#discuss-tasks");
  if(tasks)tasks.innerHTML=(data.tasks||[]).map(t=>
    `<div class="msg" style="max-width:100%;margin:8px 0">
     <strong>${esc(uiText("backgroundTask",{label:t.label}))}</strong>
     <div class="proof">${esc(uiText("taskMeta",{status:t.status,stage:t.stage,progress:t.progress,handoff:t.handoff_id?uiText("handoffTail",{id:t.handoff_id}):""}))}</div>
     ${t.status==="done"&&t.result?`<div>${esc(t.result.answer)}</div>
       <div class="proof">${esc(uiText("handoffReport",{mode:t.result.mode,model:t.result.model?", "+t.result.model:""}))}</div>`:""}
     ${t.status==="failed"?`<div class="proof">${esc(uiText("failedLabel",{error:t.error||""}))}</div>`:""}
     ${t.follow?`<p class="hint">${esc(t.follow.label)} ${(t.follow.suggestions||[]).map(x=>esc(x.prepare)).join(" ")}</p>`:""}
    </div>`).join("");
  for(const t of data.tasks||[]){
    if(t.status==="done"&&t.result&&!t.session_saved&&
        !discussHandoffSeen.has(t.id)){
      discussHandoffSeen.add(t.id);
      $("#chat-log").insertAdjacentHTML("beforeend",
        `<div class="msg"><span></span><div class="proof"></div></div>`);
      const bubble=$("#chat-log").lastElementChild;
      bubble.querySelector("span").textContent=uiText(
        "handoffChat",{label:t.label,answer:t.result.answer});
      bubble.querySelector(".proof").textContent=uiText(
        "handoffProof",{mode:t.result.mode});
      chatHistory.push({role:"assistant",
        content:("Handoff: "+t.label+" "+t.result.answer).slice(0,4000)});}}}
async function loadDiscuss(){
  if(!localConnected)return;
  renderDiscuss(await api("/api/discuss",null));}
$("#discuss-form").addEventListener("submit",async e=>{
  e.preventDefault();
  const input=$("#discuss-text"), text=input.value.trim();
  if(!text)return;
  if(!localConnected){toast(uiText("discussPreview"));return;}
  $("#discuss-send").disabled=true;
  try{
    /* Discuss is a full model turn, not a 5 s local call
       (P1 #5): generous timeout, and one bounded retry
       on timeout only, carrying the same request_id so
       the server joins/replays the first call instead of
       running the model twice or minting duplicate
       options. HTTP errors (incl. 429) never retry. */
    const discussRequestId=(window.crypto&&crypto.randomUUID)
      ?crypto.randomUUID()
      :("discuss-"+Date.now()+"-"+
        Math.random().toString(36).slice(2));
    const discussBody={message:text,
      request_id:discussRequestId,
      /* Same persistent session as chat: the discuss turn
         and its later handoff land there, not only here. */
      session_id:chatSessionId||undefined};
    let data;
    try{data=await api("/api/discuss",discussBody,null,240000);}
    catch(err){
      if(!err||!err.timeout)throw err;
      toast(uiText("discussWaiting"));
      data=await api("/api/discuss",discussBody,null,240000);}
    input.value="";
    $("#chat-log").insertAdjacentHTML("beforeend",
      `<div class="msg me"></div>`);
    $("#chat-log").lastElementChild.textContent=
      uiText("discussChatPrefix",{text:text});
    clearChips();
    const ans=$("#discuss-answer");
    ans.innerHTML=`<div class="msg" style="max-width:100%;margin:8px 0"><span></span>
      <div class="proof">${esc(uiText("discussAnswerProof",{label:data.label,mode:data.mode,source:data.options_source}))}</div></div>`;
    ans.querySelector("span").textContent=data.answer;
    chatHistory.push({role:"user",content:text},
      {role:"assistant",content:data.answer.slice(0,4000)});
    if(data.session_saved===false)toast(uiText(
      "chatSessionNotSaved",
      {error:data.session_error||""}));
    if(chatSessionId)fetchChatSessions().catch(()=>{});
    await loadDiscuss();
  }catch(err){toast(uiText("discussFailed",{error:err.message}));}
  finally{$("#discuss-send").disabled=false;}});
document.addEventListener("click",async e=>{
  const pref=e.target.closest("[data-discuss-pref]");
  const gas=e.target.closest("[data-discuss-gas]");
  if(!pref&&!gas)return;
  const optionId=(pref||gas).dataset.discussPref||(pref||gas).dataset.discussGas;
  try{
    const data=await api("/api/discuss/choose",
      {option_id:optionId,scope_hash:discussScope,execute:!!gas});
    toast(data.label);
    await loadDiscuss();
  }catch(err){toast(uiText("choiceRefused",{error:err.message}));}});
setInterval(()=>{loadDiscuss().catch(()=>{});},2000);
/* Fleet: Wingman lanes + Drone tasks (/api/fleet). One line per
   lane, dispatch/kill per lane, global stop. Handoffs render
   in the fleet card; the captain chat stays the one door. */
let fleetHandoffSeen=new Set();
function renderFleet(data){
  const label=$("#fleet-label"); if(label&&data.label)label.textContent=data.label+
    (data.byok?uiText("fleetByok",{label:data.byok.label}):"")+
    (data.local?uiText("fleetLocal",{label:data.local.label}):"")+
    (data.global_stopped?uiText("fleetGlobalStop"):"");
  const list=$("#fleet-list");
  if(list)list.innerHTML=(data.wingmen||[]).map(w=>
   `<div class="msg" style="max-width:100%;margin:8px 0">
     <strong>${esc(w.name)}</strong> ${esc(w.role||"")}
     <div class="proof">${esc(uiText("wingmanMeta",{status:w.status,pin:w.provider_pin,memory:w.memory_scope,count:(w.handoffs||[]).length}))}</div>
     ${(w.handoffs||[]).slice(-1).map(h=>`<div>${esc(h.answer)}</div><div class="proof">${esc(uiText("handoffMode",{mode:h.mode||"",model:h.model?", "+h.model:""}))}</div>`).join("")}
     ${w.status==="active"?`<div class="row" style="margin-top:8px">
       <button data-fleet-dispatch="${esc(w.id)}">${esc(uiText("dispatchTaskAbove"))}</button>
       <button data-fleet-kill="${esc(w.id)}">${esc(uiText("killSwitch"))}</button></div>`:""}
    </div>`).join("")||`<p class="hint">${esc(uiText("noWingmen"))}</p>`;
  const tasks=$("#fleet-tasks");
  if(tasks)tasks.innerHTML=(data.tasks||[]).slice(0,5).map(t=>
   `<div class="msg" style="max-width:100%;margin:8px 0">
     <strong>${esc(t.kind)}${t.wingman_name?" "+esc(t.wingman_name):""}: ${esc(t.prompt)}</strong>
     <div class="proof">${esc(uiText("fleetTaskMeta",{status:t.status,stage:t.stage,progress:t.progress,pin:t.provider_pin}))}</div>
     ${t.status==="done"&&t.result?`<div>${esc(t.result.answer)}</div><div class="proof">${esc(uiText("handoffMode",{mode:t.result.mode||"",model:""}))}</div>`:""}
     ${t.error?`<div class="proof">${esc(t.error)}</div>`:""}
     ${(t.status==="queued"||t.status==="running")?`<div class="row"><button type="button" data-fleet-cancel="${esc(t.id)}" aria-label="Stop task" data-tip="Stop this task; result discarded, lane stays alive">Stop task</button></div>`:""}
    </div>`).join("");
  for(const t of data.tasks||[]){
    if(t.status==="done"&&t.result&&!t.session_saved&&
        !fleetHandoffSeen.has(t.id)){
      fleetHandoffSeen.add(t.id);
      $("#chat-log").insertAdjacentHTML("beforeend",
        `<div class="msg"><span></span><div class="proof"></div></div>`);
      const bubble=$("#chat-log").lastElementChild;
      bubble.querySelector("span").textContent=uiText(
        t.kind==="drone"?"droneHandoff":"wingmanHandoff",
        {prompt:t.prompt,answer:t.result.answer});
      bubble.querySelector(".proof").textContent=uiText(
        "fleetHandoffProof",{mode:t.result.mode});
      chatHistory.push({role:"assistant",
        content:("Fleet handoff: "+t.result.answer).slice(0,4000)});}}}
async function loadFleet(){
  if(!localConnected)return;
  renderFleet(await api("/api/fleet",null));}
async function fleetAction(body){
  if(!localConnected){toast(uiText("fleetPreview"));return null;}
  try{const data=await api("/api/fleet",body);
    if(data.label)toast(data.label);
    await loadFleet(); return data;}
  catch(err){toast(uiText("fleetRefused",{error:err.message})); return null;}}
$("#fleet-create-form").addEventListener("submit",async e=>{
  e.preventDefault();
  const name=$("#fleet-name").value.trim(); if(!name)return;
  const data=await fleetAction({action:"create_wingman",name,
    role:$("#fleet-role").value.trim(),
    provider_pin:$("#fleet-pin").value});
  if(data){$("#fleet-name").value="";$("#fleet-role").value="";}});
$("#fleet-drone-form").addEventListener("submit",async e=>{
  e.preventDefault();
  const prompt=$("#fleet-prompt").value.trim(); if(!prompt)return;
  const data=await fleetAction({action:"dispatch",prompt,
    session_id:chatSessionId||undefined,
    idempotency_key:"ui-"+Date.now()+"-"+Math.random().toString(36).slice(2,10)});
  if(data)$("#fleet-prompt").value="";});
$("#fleet-stop").addEventListener("click",()=>fleetAction({action:"global_stop"}));
$("#fleet-resume").addEventListener("click",()=>fleetAction({action:"resume"}));
document.addEventListener("click",async e=>{
  const cancel=e.target.closest("[data-fleet-cancel]");
  if(cancel)return fleetAction({action:"cancel_task",
    task_id:cancel.dataset.fleetCancel});
  const kill=e.target.closest("[data-fleet-kill]");
  const disp=e.target.closest("[data-fleet-dispatch]");
  if(kill)return fleetAction({action:"kill_wingman",
    wingman_id:kill.dataset.fleetKill});
  if(disp){const prompt=$("#fleet-prompt").value.trim();
    if(!prompt){toast(uiText("fleetTypeFirst"));return;}
    const data=await fleetAction({action:"dispatch",prompt,
      session_id:chatSessionId||undefined,
      wingman_id:disp.dataset.fleetDispatch,
      idempotency_key:"ui-"+Date.now()+"-"+Math.random().toString(36).slice(2,10)});
    if(data)$("#fleet-prompt").value="";}});
setInterval(()=>{loadFleet().catch(()=>{});},3000);

/* Files + editor */
const FILES={"notes.md":"# Trip notes\nThe booking is confirmed "
  +"for Friday.\nBudget ceiling: 2,000,000.\n",
 "plan.md":"# Plan\n1. Book flights\n2. Reserve hotel\n",
 "src/app.py":"def main():\n    print('hello')\n"};
$("#file-tree").innerHTML=Object.keys(FILES).map(f=>
  `<li><button data-file="${esc(f)}">${esc(f)}</button></li>`).join("");
function syncLines(){const n=$("#editor-text").value
  .split("\n").length;
  $("#editor-lines").textContent=
    Array.from({length:n},(_,i)=>i+1).join("\n");
  $("#editor-lines").scrollTop=$("#editor-text").scrollTop;}
$("#editor-text").addEventListener("scroll",()=>{
  $("#editor-lines").scrollTop=$("#editor-text").scrollTop;});
function lcsDiff(before,after){
  // Real LCS diff (C-24): inserting one line marks one line,
  // not every line after it. The DP table is O(n*m) memory, so
  // a huge paste is refused by name instead of freezing the tab.
  if(before.length*after.length>4000000)
    return [uiText("diffTooLarge",{before:before.length,
      after:after.length})];
  const dp=Array.from({length:before.length+1},
    ()=>new Array(after.length+1).fill(0));
  for(let i=before.length-1;i>=0;i--)
    for(let j=after.length-1;j>=0;j--)
      dp[i][j]=before[i]===after[j]?dp[i+1][j+1]+1
        :Math.max(dp[i+1][j],dp[i][j+1]);
  const lines=[];let i=0,j=0;
  while(i<before.length&&j<after.length){
    if(before[i]===after[j]){lines.push("  "+after[j]);i++;j++;}
    else if(dp[i+1][j]>=dp[i][j+1]){
      lines.push("- "+before[i]);i++;}
    else{lines.push("+ "+after[j]);j++;}}
  while(i<before.length)lines.push("- "+before[i++]);
  while(j<after.length)lines.push("+ "+after[j++]);
  return lines;
}
$("#editor-text").addEventListener("input",()=>{
  syncLines();const editorStateEl=$("#editor-state");
  editorStateEl.dataset.stateKey="editorUnsaved";
  editorStateEl.textContent=uiText("editorUnsaved");
  $("#editor-state").classList.remove("on");});
function editorDirty(){
  return $("#editor-text").value!==
    (FILES[$("#editor-title").textContent]||"");}
document.addEventListener("click",e=>{
  const f=e.target.closest("[data-file]");if(!f)return;
  if(editorDirty() && !window.confirm(uiText("discardEdits",
      {name:$("#editor-title").textContent})))return;
  $("#editor-title").textContent=f.dataset.file;
  $("#editor-text").value=FILES[f.dataset.file];syncLines();
  $("#editor-diff").hidden=true;
  const editorStateEl=$("#editor-state");
  editorStateEl.dataset.stateKey="editorStateUnmodified";
  editorStateEl.textContent=uiText("editorStateUnmodified");
  editorStateEl.classList.add("on");show("editor");});
$("#editor-propose").addEventListener("click",()=>{
  const before=(FILES[$("#editor-title").textContent]||"")
    .split("\n");
  const after=$("#editor-text").value.split("\n");
  const lines=lcsDiff(before,after);
  const diff=$("#editor-diff");
  diff.textContent=editorDirty()
    ? lines.join("\n")
    : uiText("editorNoChanges");
  diff.hidden=false;
  toast(uiText("editorDiffPreview"));});
$("#editor-revert").addEventListener("click",()=>{
  $("#editor-text").value=FILES[$("#editor-title").textContent]||"";
  syncLines();$("#editor-diff").hidden=true;
  const editorStateEl=$("#editor-state");
  editorStateEl.dataset.stateKey="editorStateUnmodified";
  editorStateEl.textContent=uiText("editorStateUnmodified");
  editorStateEl.classList.add("on");});
syncLines();
/* Terminal (demo shell) */
$("#terminal-form").addEventListener("submit",async e=>{
  e.preventDefault();
  const input=$("#terminal-text"), cmd=input.value.trim();
  input.value="";const out=$("#terminal-out");
  let statusLine=uiText("terminalSampleStatus");
  if(cmd==="status"&&localConnected){
    try{const st=validatedLiveState(
        await api("/api/state",null));
      statusLine=uiText("terminalConnected",{status:st.run.status,
        seq:st.seq,cards:st.decisions.length,
        entries:st.blackboard.length});
    }catch(err){statusLine=uiText("terminalStatusFailed",
      {error:err.message});}}
  const answers={help:uiText("terminalHelp"),
   status:statusLine,
   roles:"Planner · Reviewer · Critic · Executor",
   clear:""};
  out.innerHTML+=`<span class="prompt">mothership&gt;</span> `
    +esc(cmd)+"\n"
    +(Object.prototype.hasOwnProperty.call(answers,cmd)
      ?answers[cmd]+"\n"
      :esc(uiText("terminalUnknown"))+"\n");
  if(cmd==="clear")out.innerHTML=
    `<span class="prompt">mothership&gt;</span> `;
});
/* Real surfaces (app-usable wiring sisa): artifacts/feed/
   ideas/goals from GET /api/surfaces, actions POST the same
   endpoint; proactive daemon status + manual tick;
   experimental effective state from GET /api/experimental.
   Demo mode keeps labelled sample artifacts only. */
let surfacesData=null;
function renderArtifacts(){
  const box=$("#artifact-cards");if(!box)return;
  if(!localConnected||!surfacesData){
    $("#artifacts-badge").textContent=
      uiText("artifactsBadgePreview");
    $("#artifacts-hint").textContent=
      uiText("artifactsHintPreview");
    box.innerHTML=[
     [uiText("sampleTripReport"),uiText("sampleTripDesc")],
     [uiText("sampleBudget"),uiText("sampleBudgetDesc")],
     [uiText("sampleProofBundle"),uiText("sampleProofDesc")]]
     .map(([t,d])=>`<div class="card" style="margin:0">`+
      `<h3>${esc(t)}</h3><p class="hint">${esc(d)}</p>`+
      `<button data-artifact="${esc(t)}">${esc(uiText("openWord"))}</button></div>`)
     .join("");return;}
  $("#artifacts-badge").textContent=uiText("artifactsBadgeReal");
  $("#artifacts-hint").textContent=uiText("artifactsHintReal");
  const rows=surfacesData.artifacts||[];
  box.innerHTML=rows.length?rows.map(a=>
   `<div class="card" style="margin:0"><h3>${esc(a.title)}</h3>`+
   `<p class="hint">${esc(uiText("artifactMeta",{path:a.path,
     hash:String(a.sha256).slice(0,16),size:a.size,
     verified:a.verified?uiText("verifiedWord")
       :uiText("notVerified",{reason:a.verify_reason
         ||uiText("changedWord")})}))}</p>`+
   `<button data-artifact-verify="${esc(a.id)}">${esc(uiText("verifyWord"))}`+
   `</button></div>`).join("")
   :`<p class="hint">${esc(uiText("artifactsEmpty"))}</p>`;}
function renderSurfaces(){
  renderArtifacts();
  if(!surfacesData)return;
  const pro=surfacesData.proactive||{};
  $("#proactive-status").textContent=uiText("proactiveStatusLive",{
    running:uiText(pro.daemon_running?"daemonRunning":"daemonNotRunning"),
    enabled:uiText(pro.enabled?"settingOn":"settingOff"),
    ticks:pro.ticks||0,signals:pro.last_signals||0,
    lastTick:pro.last_tick_at?uiText("proactiveLastTick",{time:
      new Date(pro.last_tick_at*1000).toLocaleTimeString()}):"",
    label:pro.label||"",
    error:pro.last_error?uiText("lastErrorTail",{error:pro.last_error}):""})
   +uiText("organismKillStatus",{
     state:uiText((pro.kill_switch||{}).engaged
       ?"organismKillEngaged":"organismKillClear"),
     by:(pro.kill_switch||{}).by
       ?uiText("organismKillBy",
         {by:(pro.kill_switch||{}).by}):""});
  const goals=(surfacesData.goals||{}).items||[];
  const signals=(surfacesData.goals||{}).signals||[];
  $("#goal-list").innerHTML=(goals.length?goals.map(g=>
   `<div class="setting"><div><strong>${esc(g.title)}</strong> `+
   `<span class="badge">${esc(g.kind)} · ${esc(g.status)}`+
   `</span><div class="hint">${esc(g.id)}`+
   `${g.due_at?esc(uiText("goalDue",{when:new Date(g.due_at*1000)
     .toLocaleDateString()})):""} · `+
   `${esc(uiText("goalProgress",{count:(g.progress||[]).length}))}`+
   `</div></div>`+
   (g.status==="active"
     ?`<button data-goal-cancel="${esc(g.id)}">${esc(uiText("cancelWord"))}</button>`
     :"")+"</div>").join("")
   :`<p class="hint">${esc(uiText("goalsEmpty"))}</p>`)+
   (signals.length?`<p class="hint">${esc(uiText("signalsLabel",
     {signals:signals.map(x=>x.kind+": "+x.title)
     .join("; ")}))}</p>`:"");
  const ideas=surfacesData.ideas||[];
  $("#idea-list").innerHTML=ideas.length?ideas.map(i=>
   `<div class="setting"><div><strong>${esc(i.title)}</strong> `+
   `<span class="badge">${esc(i.status)}</span>`+
   `<div class="hint">${esc(uiText("ideaSource",
     {summary:i.summary,source:i.source}))}</div></div>`+
   (i.status==="saved"
     ?`<span><button data-idea-act="${esc(i.id)}">${esc(uiText("actWord"))}</button> `+
      `<button data-idea-dismiss="${esc(i.id)}">${esc(uiText("dismissWord"))}`+
      `</button></span>`:"")+"</div>").join("")
   :`<p class="hint">${esc(uiText("ideasEmpty"))}</p>`;
  const feed=surfacesData.feed||{};
  $("#feed-status").textContent=uiText("feedStatusLive",{
    prompt:feed.config?uiText("feedPromptLive",{
      prompt:feed.config.prompt,
      topics:(feed.config.topics||[]).join(", ")}):uiText("feedPromptNone"),
    due:uiText((feed.due||{}).due?"yesWord":"noWord"),
    reason:(feed.due||{}).reason||""});
  const units=feed.units||[];
  $("#feed-list").innerHTML=units.length?units.map(u=>
   `<div class="card" style="margin:0 0 10px"><h3>`+
   `${esc(u.title)}</h3><p>${esc(u.body)}</p>`+
   `<p class="hint">${esc(uiText("feedUnitMeta",{
     topics:(u.topics||[]).join(", "),
     quote:((u.citations||[])[0]||{}).quote||"",
     source:((u.citations||[])[0]||{}).source_ref||""}))}</p>`+
   `<button data-feed-archive="${esc(u.id)}">${esc(uiText("archiveWord"))}`+
   `</button></div>`).join("")
   :`<p class="hint">${esc(uiText("feedEmpty"))}</p>`;
  renderExperimental(surfacesData.experimental);}
function renderExperimental(exp){
  const box=$("#experimental-status");if(!box||!exp)return;
  const feats=exp.features||{};
  box.innerHTML=Object.keys(feats).map(name=>{
    const f=feats[name];
    return `<div class="setting"><div><strong>${esc(name)}`+
     `</strong> <span class="badge">${esc(uiText(f.effective
       ?"effectiveOn":"effectiveOff"))}</span>`+
     `<div class="hint">${esc(uiText("experimentalMeta",{
       optin:uiText(f.opt_in?"settingOn":"settingOff"),
       provider:f.provider||uiText("noneWord"),
       reason:f.reason?" · "+f.reason:""}))}</div>`+
     `<div class="hint">${esc(f.warning||"")}</div>`+
     (name==="computer_use"
       ?`<div class="hint"><button type="button" `+
        `id="computer-kill" data-tip="${esc(uiText("computerKillTip"))}">`+
        `${esc(uiText("computerKillWord"))}</button> `+
        `<button type="button" id="computer-rearm" `+
        `data-tip="${esc(uiText("computerRearmTip"))}">`+
        `${esc(uiText("computerRearmWord"))}</button></div>`
       :"")+
     `</div></div>`;
  }).join("")+
   `<p class="hint">${esc(uiText("voiceSettingStatus",{
     voice:uiText(exp.voice_replies?"settingOn":"settingOff"),
     synth:uiText("speechSynthesis" in window?"availableWord"
       :"notOfferedBrowser"),
     recog:uiText((window.SpeechRecognition
       ||window.webkitSpeechRecognition)?"availableWord"
       :"notOfferedBrowser")}))}</p>`+
   `<p class="hint" id="voice-pack-status"></p>`;
  loadVoiceStatus().then(status=>{
    const el=$("#voice-pack-status");
    if(!el||!status||!status.voice_pack_status)return;
    const pack=status.voice_pack_status;
    const model=pack.model||{},cli=pack.whisper_cli||{};
    el.textContent=uiText("voicePackStatus",{
      ready:uiText(pack.ready?"readyWord":"notReadyWord"),
      model:uiText(model.present?(model.verified
        ?"modelVerified":"modelNotVerified"):"missingWord"),
      cli:uiText(cli.executable?"cliExecutable"
        :cli.present?"cliNotExecutable":"missingWord"),
      next:(pack.next_steps||[]).length?uiText("nextSteps",
        {steps:pack.next_steps.join("; ")}):"",
      speaker:status.speaker||"voice-1"});
  }).catch(()=>{});
  const killBtn=$("#computer-kill"),rearmBtn=$("#computer-rearm");
  const killCall=async action=>{
    if(!localConnected){toast(uiText("previewSaveSurface"));return;}
    try{const data=await api("/api/computer-use/kill",{action});
      toast(uiText(action==="engage"
        ?"computerKillOn":"computerKillOff"));
      loadSurfaces().catch(()=>{});
    }catch(err){toast(uiText("computerKillFailed",
      {error:err.message}));}};
  if(killBtn)killBtn.addEventListener("click",()=>killCall("engage"));
  if(rearmBtn)rearmBtn.addEventListener("click",()=>killCall("rearm"));
  refreshBrowser().catch(()=>{});}
let modulePreviewState=null;
function modulePanelEmbed(m){
  /* Embed only an exact loopback panel origin; the server CSP
     frame-src names installed+consented origins only, this is
     the matching client-side guard. Sandbox tokens, each
     needed by the panel itself: allow-scripts (panel app),
     allow-forms (login + data forms), allow-same-origin (the
     panel's own cookies/storage on ITS origin, a different
     port than MotherShip, so it cannot reach this page),
     allow-downloads (backup/export/document downloads). No
     top-navigation, popups, or modals; the Open panel link
     stays as the new-tab fallback. */
  const url=String(m.panel_embed_url||"");
  if(!/^http:\/\/(127\.0\.0\.1|localhost|\[::1\]):\d+\//.test(url))return"";
  return `<iframe class="module-panel-frame" src="${esc(url)}" `+
   `title="${esc(uiText("modulePanelTitle",{label:m.label}))}" `+
   `sandbox="allow-scripts allow-forms allow-same-origin allow-downloads" `+
   `referrerpolicy="no-referrer" loading="lazy"></iframe>`;}
function renderModuleInstall(){
  const box=$("#module-install");if(!box||box.dataset.built)return;
  box.dataset.built="1";
  box.innerHTML=`<details><summary>${esc(uiText("moduleInstallTitle"))}</summary>`+
   `<p class="hint">${esc(uiText("moduleInstallHint"))}</p>`+
   `<label>${esc(uiText("moduleManifestLabel"))}`+
   `<textarea id="module-manifest-input" spellcheck="false"></textarea></label>`+
   `<label>${esc(uiText("moduleYourNameLabel"))}`+
   `<input id="module-install-by" type="text" autocomplete="name"></label>`+
   `<div class="row"><button type="button" id="module-preview-btn">${esc(uiText("modulePreviewBtn"))}</button>`+
   `<button type="button" class="primary" id="module-install-btn" disabled>${esc(uiText("moduleInstallBtn"))}</button></div>`+
   `<div id="module-consent" aria-live="polite"></div></details>`;
  const input=$("#module-manifest-input"),by=$("#module-install-by"),
   previewBtn=$("#module-preview-btn"),installBtn=$("#module-install-btn"),
   consent=$("#module-consent");
  input.addEventListener("input",()=>{modulePreviewState=null;
   installBtn.disabled=true;consent.innerHTML="";});
  previewBtn.addEventListener("click",async()=>{
   let manifest;
   try{manifest=JSON.parse(input.value);}
   catch(err){toast(uiText("modulePreviewFailed",{error:err.message}));return;}
   try{
    const data=await api("/api/modules/preview",{manifest});
    modulePreviewState={manifest,hash:data.permission_hash};
    const perms=(data.manifest||{}).permissions||{};
    const list=v=>(v&&v.length?v.join(", "):uiText("noneWord"));
    let origin="";try{origin=new URL(data.manifest.panel.embed_url).origin;}catch(e){}
    consent.innerHTML=`<div class="module-consent">`+
     `<p>${esc(data.consent_text||"")}</p>`+
     `<p class="hint">${esc(uiText("moduleConsentRead",{list:list(perms.read)}))}</p>`+
     `<p class="hint">${esc(uiText("moduleConsentWrite",{list:list(perms.agent_write)}))}</p>`+
     `<p class="hint">${esc(uiText("moduleConsentHuman",{list:list(perms.human_only)}))}</p>`+
     `<p class="hint">${esc(uiText("moduleConsentOrigin",{origin}))}</p>`+
     `<p class="hint">${esc(uiText("moduleConsentHash",{hash:data.permission_hash||""}))}</p>`+
     ((data.probe&&data.probe.warnings)||[]).map(w=>
      `<p class="hint">${esc(uiText("moduleProbeWarning",{warning:w}))}</p>`).join("")+
     `</div>`;
    installBtn.disabled=false;
   }catch(err){modulePreviewState=null;installBtn.disabled=true;
    toast(uiText("modulePreviewFailed",{error:err.message}));}});
  installBtn.addEventListener("click",async()=>{
   if(!modulePreviewState)return;
   if(!by.value.trim()){toast(uiText("moduleNameFirst"));return;}
   try{
    const data=await api("/api/modules/install",
     {manifest:modulePreviewState.manifest,
      consent_hash:modulePreviewState.hash,by:by.value.trim()});
    const label=(data.modules&&data.modules[0]&&data.modules[0].label)||"";
    installBtn.disabled=true;modulePreviewState=null;
    consent.innerHTML=`<div class="module-consent"><p>`+
     `${esc(uiText("moduleInstalled",{label}))}</p>`+
     `<button type="button" id="module-reload-btn">${esc(uiText("moduleReloadBtn"))}</button></div>`;
    const reloadBtn=$("#module-reload-btn");
    if(reloadBtn)reloadBtn.addEventListener("click",()=>location.reload());
    loadSurfaces().catch(()=>{});
   }catch(err){toast(uiText("moduleInstallFailed",{error:err.message}));}});}
function renderModules(data){
  const box=$("#module-list");if(!box||!data)return;
  renderModuleInstall();
  const mods=data.modules||[],lessons=data.lessons||[];
  moduleRows=mods;
  box.innerHTML=(mods.length?mods.map(m=>
   `<div class="setting"><div><strong>${esc(m.label)}</strong> `+
   `<span class="badge">v${esc(m.version)}</span>`+
   `<div class="hint">${esc(uiText("moduleOutcomes",m.outcomes||{}))}</div></div>`+
   `<button type="button" data-module-open="${esc(m.name)}">${esc(uiText("moduleOpenPanel"))}</button></div>`).join("")
   :`<p class="hint">${esc(uiText("modulesEmpty"))}</p>`)+
   lessons.map(l=>`<p class="hint">${esc(uiText(l.status==="promoted"?"lessonPromoted":"lessonCandidate"))}: ${esc(l.text)}</p>`).join("");}
let moduleRows=[];
function openModuleFloat(name){
  const m=moduleRows.find(x=>x.name===name);if(!m)return;
  const box=$("#module-float"),body=$("#module-float-body");
  if(!box||!body)return;
  $("#module-float-title").textContent=m.label||name;
  body.innerHTML=modulePanelEmbed(m)||
   `<p class="hint"><strong>${esc(m.label||name)}</strong> `+
   `<span class="badge">v${esc(m.version||"")}</span></p>`+
   `<p class="hint">${esc(uiText("moduleOutcomes",m.outcomes||{}))}</p>`+
   `<p class="hint">${esc(uiText("moduleNoPanel"))}</p>`;
  box.hidden=false;box.classList.remove("minimized");}
document.addEventListener("click",e=>{
  const open=e.target.closest("[data-module-open]");
  if(open){openModuleFloat(open.dataset.moduleOpen);return;}
  if(e.target.closest("#module-float-close")){
    const box=$("#module-float");if(box)box.hidden=true;
    const body=$("#module-float-body");if(body)body.innerHTML="";
    return;}
  if(e.target.closest("#module-float-min")){
    const box=$("#module-float");
    if(box)box.classList.toggle("minimized");}});
(function(){
  const head=$("#module-float-head"),box=$("#module-float");
  if(!head||!box)return;
  head.addEventListener("pointerdown",e=>{
    if(e.target.closest("button")||innerWidth<=759)return;
    e.preventDefault();
    const r=box.getBoundingClientRect();
    const sx=e.clientX,sy=e.clientY,ox=r.left,oy=r.top;
    box.style.left=ox+"px";box.style.top=oy+"px";
    box.style.right="auto";
    const move=ev=>{
      box.style.left=Math.max(8,Math.min(
        innerWidth-160,ox+ev.clientX-sx))+"px";
      box.style.top=Math.max(56,Math.min(
        innerHeight-160,oy+ev.clientY-sy))+"px";};
    const up=()=>{document.removeEventListener(
      "pointermove",move);document.removeEventListener(
      "pointerup",up);};
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",up);});})();
async function loadSurfaces(){
  if(!localConnected)return;
  surfacesData=await api("/api/surfaces",null);
  try{renderModules(await api("/api/modules",null));}catch(err){}
  try{const pro=await api("/api/proactive",null);
    if(pro&&pro.proactive)surfacesData.proactive=pro.proactive;
  }catch(err){/* surfaces payload already carries it */}
  renderSurfaces();}
async function surfaceAction(body,okText){
  if(!localConnected){toast(uiText("previewSaveSurface"));return;}
  try{
    const data=await api("/api/surfaces",body);
    surfacesData=data.surfaces;renderSurfaces();
    toast(okText);
  }catch(err){toast(uiText("notSaved",{error:err.message}));}}
$("#surfaces-refresh").addEventListener("click",()=>{
  if(!localConnected){toast(uiText("previewLoadSurfaces"));
    return;}
  loadSurfaces().then(()=>toast(uiText("surfacesRefreshed")))
   .catch(err=>toast(uiText("surfacesNotLoaded",
     {error:err.message})));});
$("#proactive-tick").addEventListener("click",async ()=>{
  if(!localConnected){toast(uiText("previewTick"));return;}
  try{
    const data=await api("/api/proactive/tick",{});
    toast(uiText("tickDone",{signals:(data.report.goal_signals||[]).length,deltas:data.report.deltas}));
    await loadSurfaces();
  }catch(err){toast(uiText("tickFailed",{error:err.message}));}});
async function organismKillCall(action){
  if(!localConnected){toast(uiText("previewTick"));return;}
  const by=window.prompt(uiText(action==="engage"
    ?"organismKillWord":"organismRearmWord"),"");
  if(!by||!by.trim())return;
  try{await api("/api/proactive/kill",
      {action,by:by.trim(),reason:"MotherShip UI"});
    toast(uiText(action==="engage"
      ?"organismKillOn":"organismKillOff"));
    await loadSurfaces();
  }catch(err){toast(uiText("organismKillFailed",
    {error:err.message}));}}
$("#proactive-kill").addEventListener("click",
  ()=>organismKillCall("engage"));
$("#proactive-rearm").addEventListener("click",
  ()=>organismKillCall("rearm"));
$("#artifact-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"artifact_register",
    title:$("#artifact-title").value.trim(),
    path:$("#artifact-path").value.trim()},
    uiText("artifactPinned"));});
$("#goal-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"goal_create",kind:"goal",
    title:$("#goal-title").value.trim(),
    evidence_source:$("#goal-evidence-source").value.trim(),
    evidence_quote:$("#goal-evidence-quote").value.trim()},
    uiText("goalCreated"));});
$("#idea-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"idea_save",
    title:$("#idea-title").value.trim(),
    summary:$("#idea-summary").value.trim()},
    uiText("ideaSaved"));});
$("#feed-prompt-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"feed_prompt",
    prompt:$("#feed-prompt").value.trim(),
    topics:$("#feed-topics").value.trim(),
    interval_seconds:86400},uiText("feedPromptSaved"));});
$("#feed-publish-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"feed_publish",
    title:$("#feed-unit-title").value.trim(),
    body:$("#feed-unit-body").value.trim(),
    topics:$("#feed-topics").value.trim(),
    evidence_source:$("#feed-evidence-source").value.trim(),
    evidence_quote:$("#feed-evidence-quote").value.trim()},
    uiText("feedPublished"));});
document.addEventListener("click",e=>{
  const verify=e.target.closest("[data-artifact-verify]");
  if(verify){surfaceAction({action:"artifact_verify",
    id:verify.dataset.artifactVerify},uiText("artifactReverified"));
    return;}
  const act=e.target.closest("[data-idea-act]");
  if(act){surfaceAction({action:"idea_act",
    id:act.dataset.ideaAct},
    uiText("ideaActed"));
    return;}
  const dismiss=e.target.closest("[data-idea-dismiss]");
  if(dismiss){surfaceAction({action:"idea_dismiss",
    id:dismiss.dataset.ideaDismiss},uiText("ideaDismissed"));return;}
  const cancel=e.target.closest("[data-goal-cancel]");
  if(cancel){surfaceAction({action:"goal_cancel",
    id:cancel.dataset.goalCancel,
    reason:uiText("goalCancelReason")},uiText("goalCancelled"));return;}
  const archive=e.target.closest("[data-feed-archive]");
  if(archive){surfaceAction({action:"feed_archive",
    id:archive.dataset.feedArchive},uiText("feedArchived"));
    return;}});
/* Voice: keyless local first (SWARAI Nano TTS via
   /api/voice/tts), browser speechSynthesis fallback,
   experimental-gated. Provider is named, never faked. */
let voiceProviderNamed="",voiceAudio=null,voiceGen=0;
const VOICE_SPEAKERS={"Synthetic voice 1 (female)":"voice-1",
 "Synthetic voice 2 (female)":"voice-2",
 "Synthetic voice 3 (female)":"voice-3",
 "Synthetic voice 4 (male)":"voice-4",
 "Synthetic voice 5 (male)":"voice-5",
 "Synthetic voice 6 (male)":"voice-6"};
function voiceSpeakerId(){
  return VOICE_SPEAKERS[state.settings.voice_speaker]||
    "voice-1";}
let voicePlayResolve=null;
function stopVoicePlayback(){
  voiceGen++;
  if(voiceAudio){voiceAudio.pause();voiceAudio=null;}
  /* pause() fires neither onended nor onerror: resolve the
     playback promise or speakReply hangs forever. */
  if(voicePlayResolve){const res=voicePlayResolve;
    voicePlayResolve=null;res();}
  if("speechSynthesis" in window)speechSynthesis.cancel();
  syncVoicePill();}
function stopVoiceLocal(){
  /* Toggle OFF stops everything now, not at next reply. */
  stopVoicePlayback();
  if(voicePcmStop)voicePcmStop("off");
  if(voiceRecorder&&voiceRecorder.state==="recording"){
    voiceDiscardRecording=true;voiceRecorder.stop();}
  if(voiceRec){voiceRec.stop();voiceRec=null;}setVoiceBtn(false);}
async function bargeInVoice(){
  const interruptedTurn=voiceTurnId;
  const heard=voiceSpoken.heard_chars;
  const total=voiceSpoken.total_chars;
  /* Flush the playback queue first (pause + cancel +
     generation bump), then tell the server which turn
     died and how much of it was heard; the turn advances
     so late VAD frames from it drop as stale. */
  stopVoicePlayback();
  nextVoiceTurn();
  voiceSpoken={turn_id:voiceTurnId,heard_chars:0,
               total_chars:0};
  try{
    const data=await api("/api/voice/barge-in",
      {turn_id:interruptedTurn,heard_chars:heard},
      null,10000);
    adoptVoiceTurn(data&&data.turn_id);}
  catch(e){}
  toast(uiText("bargeInStopped",{tail:total?uiText("bargeInTail",{heard:heard,total:total}):""}));}
async function speakReply(text){
  if(!state.settings.experimental_voice_control||
     !state.settings.voice_replies)return;
  voiceSpeaking=true;syncVoicePill();
  try{await speakReplyInner(text);}
  finally{voiceSpeaking=false;syncVoicePill();}}
async function speakReplyInner(text){
  const clean=String(text||"").slice(0,2400);
  if(!clean.trim())return;
  const gen=++voiceGen;
  voiceSpoken={turn_id:nextVoiceTurn(),heard_chars:0,
               total_chars:clean.length};
  let playedAny=false;
  if(localConnected){
    try{
      const plan=await api("/api/voice/tts",
        {text:clean,plan:true},null,30000);
      adoptVoiceTurn(plan.turn_id);
      voiceSpoken.turn_id=voiceTurnId;
      /* Server spoken marker joins chunks with one space;
         count heard the same way. */
      voiceSpoken.total_chars=plan.chunks.join(" ").length;
      let heardBase=0;
      const synth=i=>api("/api/voice/tts",
        {text:plan.chunks[i],speaker:voiceSpeakerId()},
        null,120000);
      let next=synth(0),first=true;
      for(let i=0;i<plan.chunks.length;i++){
        const data=await next; /* prefetched while playing */
        if(gen!==voiceGen)return;
        if(i+1<plan.chunks.length)next=synth(i+1);
        if(first){first=false;
          if(voiceProviderNamed!==data.provider){
            voiceProviderNamed=data.provider;
            toast(uiText("speakingProvider",{provider:data.provider}));}}
        const chunkLen=plan.chunks[i].length;
        voiceSpoken.heard_chars=heardBase;
        await new Promise(res=>{
          voicePlayResolve=res;
          voiceAudio=new Audio(
            "data:audio/wav;base64,"+data.audio_base64);
          voiceAudio.onended=()=>{res();syncVoicePill();};
          voiceAudio.onerror=()=>{res();syncVoicePill();};
          voiceAudio.ontimeupdate=()=>{
            if(voiceAudio&&voiceAudio.duration>0)
              voiceSpoken.heard_chars=heardBase+Math.floor(
                chunkLen*Math.min(1,
                  voiceAudio.currentTime/
                  voiceAudio.duration));};
          playedAny=true;
          voiceAudio.play().catch(res);});
        voiceAudio=null;voicePlayResolve=null;
        syncVoicePill();
        if(gen!==voiceGen)return;
        heardBase+=chunkLen+(i+1<plan.chunks.length?1:0);
        voiceSpoken.heard_chars=heardBase;}
      return;
    }catch(err){
      /* Browser fallback only when nothing was spoken yet:
         replaying the whole reply after partial local
         playback would say the first half twice. */
      if(playedAny||gen!==voiceGen)return;}}
  if(!("speechSynthesis" in window))return;
  speechSynthesis.cancel();
  const utter=new SpeechSynthesisUtterance(clean);
  utter.onboundary=e=>{
    if(Number.isInteger(e.charIndex))
      voiceSpoken.heard_chars=Math.min(
        clean.length,e.charIndex);};
  utter.onend=()=>syncVoicePill();
  utter.onerror=()=>syncVoicePill();
  speechSynthesis.speak(utter);syncVoicePill();
  if(voiceProviderNamed!=="browser"){
    voiceProviderNamed="browser";
    toast(uiText("speakingBrowser"));}}
/* Browser drawer: real loopback CDP via /api/browser.
   Manual driving only in takeover; agent actions pause
   during takeover; external actions return an approval
   card that must be approved before the retry runs.
   Takeover human input: clicking the screenshot sends
   0..1 ratios, the type box sends text/keys, all into the
   same page/session. Human input content is never logged
   or kept in the drawer after sending. */
let browserState=null,pendingBrowserAction=null;
let browserHumanBusy=false;
/* Tab action guard only: the tab list itself always comes
   from the backend (browserState.tabs). */
let browserTabBusy=false;
function browserEl(id){return document.querySelector(id);}
function placeHumanInputBox(){
  /* Markup lives in app.html (#drawer-human); the drawer
     itself is built by theme.js, so move the box under
     the screenshot once it exists. */
  const box=browserEl("#drawer-human");
  const view=browserEl("#drawer-view");
  if(!box||!view||box.dataset.placed)return;
  view.after(box);box.dataset.placed="1";}
function renderBrowser(){
  const badge=browserEl("#drawer-mode-badge");
  if(!badge)return;
  const on=!!state.settings.experimental_browser_control;
  const running=!!(browserState&&browserState.running);
  const takeover=!!(browserState&&browserState.takeover);
  /* Activation path is always live, never inert: connect,
     then enable the experimental toggle right here (same
     settings save as Settings), then Start. External
     actions still ask a single-use approval. */
  const enable=browserEl("#drawer-enable");
  if(enable){
    enable.disabled=false;
    enable.textContent=uiText(!localConnected
      ?"connectShort":!on?"enableBrowserControl"
      :"browserControlOnSettings");
    setLabel(enable,enable.textContent,uiText(!localConnected
      ?"connectThenEnable":!on?"experimentalAskApproval"
      :"alreadyEnabledSettings"));}
  badge.textContent=uiText(!localConnected
    ?"badgePreviewConnect":!on?"badgeBornOff"
    :!running?"badgeOnNotStarted"
    :takeover?"badgeTakenOver":"badgeAgentDriving");
  const note=browserEl("#drawer-browser-note");
  if(note)note.textContent=uiText(!localConnected
    ?"drawerNotePreview":!on?"drawerNoteOff"
    :!running?"drawerNoteNotRunning"
    :!takeover?"drawerNoteAgent":"drawerNoteDriving");
  const why=uiText(!localConnected?"connectAppFirst"
    :!on?"enableAboveFirst":!running?"startBrowserFirst"
    :"takeOverFirstShort");
  const dis=(id,off)=>{const el=browserEl(id);if(!el)return;
    if(el.dataset.tipBase==null){
      el.dataset.tipBase=el.dataset.tip||"";
      el.dataset.ariaBase=el.getAttribute("aria-label")||"";}
    /* Buttons stay focusable with aria-disabled + explanation
       (click guard in wireBrowserDrawer); text inputs keep a
       real disabled lock with the same explanation. This
       function is the one lock owner for the drawer: theme.js
       births the text inputs readonly (the locked initial
       state), so unlocking here must clear readOnly too or
       Address stays untypeable during takeover and Go is
       useless (auditor v0.10.4: readOnly:true in takeover).
       The theme.js bridge never fires for these inputs
       because this lock sets data-tip, not title. */
    if(el.tagName==="BUTTON")el.disabled=false;
    else{el.disabled=off;
      if(/INPUT|TEXTAREA/.test(el.tagName))el.readOnly=off;}
    el.setAttribute("aria-disabled",off?"true":"false");
    if(off)setLabel(el,uiText("lockedAria",{
      label:el.dataset.ariaBase||el.textContent.trim(),why:why}),
      uiText("unlockTip",{why:why}));
    else setLabel(el,el.dataset.ariaBase||
      el.textContent.trim(),el.dataset.tipBase||null);};
  dis("#drawer-start",!localConnected||!on||running);
  dis("#drawer-takeover",!localConnected||!on||!running);
  dis("#drawer-close-browser",!localConnected||!on||!running);
  const drive=!localConnected||!on||!running||!takeover;
  ["#drawer-address","#drawer-go","#drawer-selector",
   "#drawer-click","#drawer-type-text","#drawer-type"]
   .forEach(id=>dis(id,drive));
  dis("#drawer-shot",!localConnected||!on||!running);
  dis("#drawer-back",drive||!(browserState&&
    browserState.can_back));
  dis("#drawer-forward",drive||!(browserState&&
    browserState.can_forward));
  dis("#drawer-reload",drive);
  /* Tabs are manual driving too: switch/open/close unlock
     only in takeover, same lock owner and reason as Go. */
  dis("#drawer-tab-new",drive);
  renderBrowserTabs(drive,why);
  const addrEl=browserEl("#drawer-address");
  if(addrEl){
    /* Mirror the live URL only over an empty field or our
       own last mirror, never over an address the human
       typed but has not sent yet. */
    if(browserState&&browserState.url&&
       document.activeElement!==addrEl&&
       browserState.url!=="about:blank"&&
       (!addrEl.value||
        addrEl.value===addrEl.dataset.mirroredUrl)){
      addrEl.value=browserState.url;
      addrEl.dataset.mirroredUrl=browserState.url;}
    else if(browserState&&
       browserState.url==="about:blank"&&addrEl.value&&
       addrEl.value===addrEl.dataset.mirroredUrl){
      /* Switched/opened onto a blank tab: drop our stale
         mirror, never a hand-typed unsent address. */
      addrEl.value="";delete addrEl.dataset.mirroredUrl;}
    /* Who is driving, on the field itself: locked state
       already carries the unlock reason from dis() above. */
    if(!drive)setLabel(addrEl,uiText("addressDrivingAria"),
      uiText("addressDrivingTip"));}
  const take=browserEl("#drawer-takeover");
  if(take){take.textContent=uiText(takeover
      ?"resumeAgent":"takeOverWord");
    if(take.getAttribute("aria-disabled")!=="true")
      setLabel(take,take.textContent,take.textContent);}
  /* Human input box + screenshot clicking exist only in
     takeover: one input owner, never both. */
  placeHumanInputBox();
  const human=browserEl("#drawer-human");
  const humanOn=localConnected&&on&&running&&takeover;
  if(human)human.hidden=!humanOn;
  if(!humanOn){const field=browserEl("#drawer-human-text");
    if(field)field.value="";}
  const img=browserEl("#drawer-img");
  if(img){img.style.cursor=humanOn?"pointer":"";
    if(humanOn)setLabel(img,uiText("screenshotAria"),
      uiText("screenshotTip"));
    else{img.removeAttribute("aria-label");
      delete img.dataset.tip;}}
  const status=browserEl("#drawer-status");
  if(status&&browserState)status.textContent=
    (browserState.title||"")+
    (browserState.url?" · "+browserState.url:"")+
    (browserState.ready==="loading"?uiText("loadingTail"):"")+
    (browserState.provider
      ?" · "+browserState.provider:"");}
function shortTabUrl(url){
  const u=String(url||"").trim();
  if(!u||u==="about:blank")return u;
  try{const p=new URL(u);
    return p.host+(p.pathname&&p.pathname!=="/"
      ?p.pathname:"");}
  catch(e){return u;}}
function browserTabStripHtml(tabs,activeId,locked,why){
  /* Pure render of backend tab state; titles/urls are
     untrusted page data, escaped like every other label. */
  const activeIdx=tabs.findIndex(t=>
    String(t.tab_id||t.tabId||"")===String(activeId||""));
  return tabs.map((tab,i)=>{
    const id=String(tab.tab_id||tab.tabId||"");
    const active=i===activeIdx;
    const url=shortTabUrl(tab.url);
    const title=String(tab.title||"").trim()||
      (url==="about:blank"?uiText("blankPage"):url)||
      uiText("untitledTab");
    const label=uiText(active?"currentTab":"tabLabel",
      {title:title})+(url&&url!==title?", "+url:"");
    const tip=locked?uiText("unlockTip",{why:why})
      :uiText(active?"currentTab":"switchToTab",{title:title})+
       uiText("deleteClosesTab");
    return '<span class="drawer-tab'+
      (active?" is-active":"")+'">'+
      '<button type="button" role="tab"'+
      ' id="drawer-tab-'+esc(id)+'"'+
      ' data-tab-id="'+esc(id)+'"'+
      ' aria-selected="'+active+'"'+
      ' aria-keyshortcuts="Delete"'+
      ' tabindex="'+((active||activeIdx<0&&i===0)?0:-1)+'"'+
      ' aria-disabled="'+locked+'"'+
      ' aria-label="'+esc(locked?uiText("lockedAria",{label:label,why:why}):label)+'"'+
      ' data-tip="'+esc(tip)+'">'+
      '<span class="drawer-tab-title">'+esc(title)+
      '</span>'+
      (url&&url!==title
        ?'<span class="drawer-tab-url">'+esc(url)+'</span>'
        :"")+
      '</button>'+
      '<button type="button" class="drawer-tab-close"'+
      ' data-tab-close="'+esc(id)+'" tabindex="-1"'+
      ' aria-disabled="'+locked+'"'+
      ' aria-label="'+esc(uiText("closeTab",{title:title})+
        (locked?": "+why:""))+'"'+
      ' data-tip="'+esc(locked
        ?uiText("unlockTip",{why:why}):uiText("closeTabShort"))+'">'+
      '<svg viewBox="0 0 24 24" aria-hidden="true">'+
      '<path d="M6 6l12 12M18 6L6 18"/></svg></button>'+
      '</span>';}).join("");}
function renderBrowserTabs(locked,why){
  const wrap=browserEl("#drawer-tabs"),
        strip=browserEl("#drawer-tab-strip");
  if(!wrap||!strip)return;
  const tabs=(browserState&&browserState.running&&
    Array.isArray(browserState.tabs))
    ?browserState.tabs:[];
  if(!tabs.length){wrap.hidden=true;strip.innerHTML="";
    delete strip.dataset.tabsSig;return;}
  wrap.hidden=false;
  const sig=JSON.stringify([state.settings.language,
    tabs.map(t=>[t.tab_id||t.tabId,t.title,t.url]),
    browserState.active_tab_id,locked,why]);
  /* Signature lives on the strip element: it only avoids
     rebuilding identical DOM on every render. */
  if(sig===strip.dataset.tabsSig)return;
  /* Rebuild must not drop keyboard focus mid-strip. */
  const focused=document.activeElement;
  const inStrip=focused&&strip.contains(focused);
  const focusId=inStrip?(focused.dataset.tabId||
    focused.dataset.tabClose||null):null;
  const focusClose=!!(inStrip&&focused.dataset.tabClose);
  strip.dataset.tabsSig=sig;
  strip.innerHTML=browserTabStripHtml(tabs,
    browserState.active_tab_id,locked,why);
  if(focusId){
    const el=[...strip.querySelectorAll("button")].find(
      b=>(focusClose?b.dataset.tabClose:b.dataset.tabId)
        ===focusId);
    if(el)el.focus({preventScroll:true});}}
async function refreshBrowser(){
  if(!localConnected){renderBrowser();return;}
  const data=await api("/api/browser",null);
  browserState=data;renderBrowser();}
async function refreshBrowserTabs(){
  /* Status first (fresh running/takeover truth), then in
     takeover the tabs action itself, which also adopts
     page-opened tabs server-side. Outside takeover the
     status payload already carries the registry, and a
     manual tabs call would be refused by design. */
  if(!localConnected){renderBrowser();return;}
  await refreshBrowser();
  if(!(browserState&&browserState.running&&
       browserState.takeover))return;
  try{
    const data=await api("/api/browser",
      {action:"tabs",source:"manual"},null,90000);
    if(data.browser)browserState=data.browser;
    if(data.result&&Array.isArray(data.result.tabs)){
      browserState.tabs=data.result.tabs;
      browserState.active_tab_id=
        data.result.active_tab_id;}
  }catch(e){/* keep the status tabs already rendered */}
  renderBrowser();}
async function browserTabAction(body,okText){
  /* Same /api/browser owner as every drawer action.
     Manual tab actions never need an approval card (no
     external navigation is requested here), so errors,
     e.g. closing the last tab, surface verbatim. */
  if(browserTabBusy)return null;
  if(!localConnected){toast(
    uiText("previewNoBrowser"));
    return null;}
  browserTabBusy=true;
  const prevActive=browserState&&
    browserState.active_tab_id;
  try{
    const data=await api("/api/browser",body,null,90000);
    if(data.browser)browserState=data.browser;
    renderBrowser();
    await refreshBrowserTabs().catch(()=>{});
    if(okText)toast(okText);
    return {data:data,prevActive:prevActive};
  }catch(err){
    await refreshBrowserTabs().catch(()=>{});
    toast(uiText("browserError",{error:err.message}));
    const status=browserEl("#drawer-status");
    if(status)status.textContent=err.message;
    return null;
  }finally{browserTabBusy=false;}}
function focusActiveBrowserTab(){
  const strip=browserEl("#drawer-tab-strip");
  if(!strip||strip.contains(document.activeElement))
    return;
  const el=strip.querySelector(
    '[role="tab"][aria-selected="true"]');
  if(el)el.focus({preventScroll:true});}
async function switchBrowserTab(tabId){
  if(!tabId||(browserState&&
     browserState.active_tab_id===tabId))return;
  const strip=browserEl("#drawer-tab-strip");
  const hadFocus=!!(strip&&
    strip.contains(document.activeElement));
  const r=await browserTabAction(
    {action:"tab_switch",source:"manual",tab_id:tabId},
    null);
  if(r){await browserShot();
    if(hadFocus)focusActiveBrowserTab();}}
async function closeBrowserTab(tabId){
  if(!tabId)return;
  const strip=browserEl("#drawer-tab-strip");
  const hadFocus=!!(strip&&
    strip.contains(document.activeElement));
  const r=await browserTabAction(
    {action:"tab_close",source:"manual",tab_id:tabId},
    uiText("tabClosed"));
  if(r){
    if(browserState&&
       browserState.active_tab_id!==r.prevActive)
      await browserShot();
    if(hadFocus)focusActiveBrowserTab();}}
async function openBrowserTab(){
  const r=await browserTabAction(
    {action:"tab_open",source:"manual"},
    uiText("newTabOpen"));
  if(!r)return;
  await browserShot();
  const addr=browserEl("#drawer-address");
  if(addr){addr.value="";
    delete addr.dataset.mirroredUrl;
    addr.focus({preventScroll:true});}}
async function browserAction(body,okText){
  if(!localConnected){toast(
    uiText("previewNoBrowser"));
    return null;}
  try{
    const data=await api("/api/browser",body,null,90000);
    if(data.browser)browserState=data.browser;
    if(data.needs_approval){
      pendingBrowserAction=body;
      const box=browserEl("#drawer-approval");
      if(box){box.hidden=false;box.innerHTML=
        "<p><strong>"+esc(uiText("approvalNeeded"))+"</strong> "+
        esc(data.card.action)+": "+esc(data.card.detail)+
        "<br>"+esc(data.card.effect)+"</p>"+
        '<div class="drawer-controls">'+
        '<button type="button" class="primary" '+
        'id="drawer-approve">'+esc(uiText("approveOnce"))+'</button>'+
        '<button type="button" id="drawer-reject">'+
        esc(uiText("rejectWord"))+"</button></div>";
        browserEl("#drawer-approve").addEventListener(
          "click",async ()=>{
            try{
              const r=await api("/api/decisions/resolve",
                {id:data.card.id,verdict:"approve"});
              box.hidden=true;
              refreshApprovals().catch(()=>{});
              loadReview().catch(()=>{});
              if(r.outcome_state==="approved"){
                /* Authorised but not run server-side:
                   run the exact held action once here. */
                await browserAction(Object.assign({},
                  pendingBrowserAction,
                  {approval_id:data.card.id}),
                  uiText("approvedActionDone"));
              }else{
                toast(r.outcome_state==="succeeded"
                  ?uiText("approvedActionDone")
                  :uiText("approvedOutcome",{
                    outcome:r.outcome_state,
                    error:(r.agent_result||{}).error
                      ||uiText("seeProofShort")}));
                await refreshBrowser().catch(()=>{});
              }
              await refreshBrowserTabs().catch(()=>{});
              pendingBrowserAction=null;
            }catch(err){toast(uiText("approvalFailed",{error:err.message}));}});
        browserEl("#drawer-reject").addEventListener(
          "click",async ()=>{
            try{await api("/api/decisions/resolve",
              {id:data.card.id,verdict:"reject"});}
            catch(err){}
            box.hidden=true;pendingBrowserAction=null;
            refreshApprovals().catch(()=>{});
            loadReview().catch(()=>{});
            toast(uiText("rejectedNothing"));});}
      toast(data.label);renderBrowser();return data;}
    renderBrowser();
    if(okText)toast(okText);
    return data;
  }catch(err){toast(uiText("browserError",{error:err.message}));
    refreshBrowser().catch(()=>{});return null;}}
async function browserShot(){
  const data=await browserAction(
    {action:"screenshot",source:"manual"},null);
  if(!data||!data.result)return;
  const img=browserEl("#drawer-img");
  const view=browserEl("#drawer-view");
  const empty=browserEl("#drawer-empty");
  if(img)img.src="data:image/png;base64,"+
    data.result.png_base64;
  if(view)view.hidden=false;
  if(empty)empty.hidden=true;
  const cap=browserEl("#drawer-caption");
  if(cap)cap.textContent=(data.result.title||"")+" · "+
    data.result.url+" · "+data.result.bytes+" bytes · "+
    data.result.latency_ms+"ms";}
async function humanBrowserAction(body){
  /* Takeover-only human input. Refused client-side too so
     a stale screenshot click can never race the agent;
     the server/controller refuse it again. */
  if(!(browserState&&browserState.takeover)){
    toast(uiText("takeOverFirst"));
    return null;}
  if(browserHumanBusy)return null;
  browserHumanBusy=true;
  try{
    const data=await browserAction(body,null);
    if(data&&!data.needs_approval)await browserShot();
    return data;
  }finally{browserHumanBusy=false;}}
function wireBrowserDrawer(){
  const on=(id,fn)=>{const el=browserEl(id);
    if(el)el.addEventListener("click",e=>{
      if(el.getAttribute("aria-disabled")==="true"){
        toast(el.dataset.tip||
          uiText("controlLocked"));return;}
      fn(e);});};
  on("#drawer-enable",async ()=>{
    if(!localConnected){
      const close=browserEl("#drawer-close");
      if(close)close.click();
      show("welcome");
      const field=$("#wizard-token");
      if(field)field.focus({preventScroll:true});
      toast(uiText("connectFirstBrowser"));
      return;}
    if(state.settings.experimental_browser_control){
      const close=browserEl("#drawer-close");
      if(close)close.click();
      show("settings");
      const toggle=document.querySelector(
        '[data-setting="experimental_browser_control"]');
      if(toggle){toggle.scrollIntoView({block:"center"});
        toggle.focus({preventScroll:true});}
      return;}
    const btn=browserEl("#drawer-enable");
    if(btn)btn.disabled=true;
    state.settings.experimental_browser_control=true;
    const r=await persistSetting(
      "experimental_browser_control");
    if(r==="saved"){
      renderSettings();renderBrowser();
      loadSurfaces().catch(()=>{});
      toast(uiText("browserControlEnabled"));
    }else{
      state.settings.experimental_browser_control=false;
      renderSettings();renderBrowser();
      if(r==="demo")toast(uiText("previewBrowserNotEnabled"));
    }
    if(btn)btn.disabled=false;});
  on("#drawer-start",async ()=>{
    toast(uiText("startingChromium"));
    const data=await browserAction(
      {action:"start",source:"manual"},
      "Browser live. Take over to drive it yourself.");
    if(data){await refreshBrowserTabs().catch(()=>{});
      await browserShot();}});
  on("#drawer-takeover",async ()=>{
    const takeover=browserState&&browserState.takeover;
    const data=await browserAction(
      {action:takeover?"resume":"takeover",
       source:"manual"},
      takeover?"Agent resumed on the same page."
        :"You are driving. Click the screenshot or type "+
         "below; agent paused, input not logged.");
    if(data)await refreshBrowserTabs().catch(()=>{});
    if(data&&browserState&&browserState.takeover){
      await browserShot();
      const field=browserEl("#drawer-human-text");
      if(field)field.focus({preventScroll:true});}});
  on("#drawer-close-browser",async ()=>{
    await browserAction({action:"close",source:"manual"},
      "Browser closed.");
    const view=browserEl("#drawer-view");
    if(view)view.hidden=true;
    const empty=browserEl("#drawer-empty");
    if(empty)empty.hidden=false;});
  on("#drawer-go",async ()=>{
    const url=browserEl("#drawer-address").value.trim();
    if(!url){toast(uiText("typeAddressFirst"));return;}
    /* Honest loading state: Go can take the whole
       navigation budget (45s default, env-tunable) on a
       slow page; say so and lock Go instead of looking
       dead. No hard-coded seconds in the copy: the
       budget is server-side configuration. */
    const go=browserEl("#drawer-go");
    const status=browserEl("#drawer-status");
    if(go)go.disabled=true;
    if(status)status.textContent=
      "Loading "+url+" … (slow pages can take a while)";
    try{
      const data=await browserAction(
        {action:"navigate",source:"manual",url:url},
        "Page loaded in the drawer browser.");
      if(data&&!data.needs_approval){
        await refreshBrowserTabs().catch(()=>{});
        await browserShot();}
    }finally{if(go)go.disabled=false;renderBrowser();}});
  on("#drawer-shot",browserShot);
  on("#drawer-ask",askAboutPage);
  ["back","forward","reload"].forEach(kind=>{
    on("#drawer-"+kind,async ()=>{
      const data=await browserAction(
        {action:kind,source:"manual"},
        kind==="reload"?"Page reloaded.":
        "Went "+kind+".");
      if(data&&!data.needs_approval){
        await refreshBrowserTabs().catch(()=>{});
        await browserShot();}
    });});
  /* Persistent session: reopening the panel re-reads the
     live page and refreshes the screenshot; closing the
     panel never closed the browser. */
  document.addEventListener("ms-browser-open",async ()=>{
    if(!localConnected){renderBrowser();return;}
    try{await refreshBrowserTabs();
      if(browserState&&browserState.running)
        await browserShot();
    }catch(e){renderBrowser();}});
  /* Tab strip: one delegated listener survives re-renders.
     Locked tabs explain themselves via data-tip and never
     act; arrows/Home/End move and (unlocked) activate,
     Delete closes the focused tab. */
  on("#drawer-tab-new",openBrowserTab);
  const tabStrip=browserEl("#drawer-tab-strip");
  if(tabStrip){
    tabStrip.addEventListener("click",e=>{
      const closeBtn=e.target.closest("[data-tab-close]");
      if(closeBtn){
        if(closeBtn.getAttribute("aria-disabled")!=="true")
          closeBrowserTab(closeBtn.dataset.tabClose);
        return;}
      const tabBtn=e.target.closest("[data-tab-id]");
      if(tabBtn&&
         tabBtn.getAttribute("aria-disabled")!=="true")
        switchBrowserTab(tabBtn.dataset.tabId);});
    tabStrip.addEventListener("keydown",e=>{
      const tabBtn=e.target.closest('[role="tab"]');
      if(!tabBtn)return;
      const els=[...tabStrip.querySelectorAll(
        '[role="tab"]')];
      const i=els.indexOf(tabBtn);if(i<0)return;
      if(e.key==="Delete"){e.preventDefault();
        if(tabBtn.getAttribute("aria-disabled")!=="true")
          closeBrowserTab(tabBtn.dataset.tabId);
        return;}
      if(!["ArrowRight","ArrowLeft","Home","End"]
          .includes(e.key))return;
      e.preventDefault();
      const next=e.key==="Home"?els[0]
        :e.key==="End"?els[els.length-1]
        :els[(i+(e.key==="ArrowRight"?1:-1)+
          els.length)%els.length];
      next.focus({preventScroll:true});
      if(next.getAttribute("aria-disabled")!=="true")
        switchBrowserTab(next.dataset.tabId);});}
  on("#drawer-click",async ()=>{
    const sel=browserEl("#drawer-selector").value.trim();
    if(!sel){toast(uiText("typeSelectorFirst"));
      return;}
    const body=sel.startsWith("#")||sel.startsWith(".")||
      sel.includes("[")||sel.includes(">")
      ?{action:"click",source:"manual",selector:sel}
      :{action:"click",source:"manual",text:sel};
    const data=await browserAction(body,"Clicked.");
    if(data&&!data.needs_approval)await browserShot();});
  on("#drawer-type",async ()=>{
    const text=browserEl("#drawer-type-text").value;
    if(!text){toast(uiText("typeTextFirst"));return;}
    const sel=browserEl("#drawer-selector").value.trim();
    const body={action:"type",source:"manual",text:text,
      submit:!!browserEl("#drawer-submit").checked};
    if(sel&&(sel.startsWith("#")||sel.startsWith(".")))
      body.selector=sel;
    const data=await browserAction(body,"Typed.");
    if(data&&!data.needs_approval)await browserShot();});
  const addr=browserEl("#drawer-address");
  if(addr)addr.addEventListener("keydown",e=>{
    if(e.key==="Enter"){e.preventDefault();
      browserEl("#drawer-go").click();}});
  /* Screenshot click = human click, takeover only. Ratios
     of the displayed image; the controller scales them to
     the live viewport. */
  const shot=browserEl("#drawer-img");
  if(shot)shot.addEventListener("click",async e=>{
    if(!(browserState&&browserState.takeover)){
      toast(uiText("takeOverFirst"));
      return;}
    const rect=shot.getBoundingClientRect();
    if(!rect.width||!rect.height)return;
    const clamp=v=>Math.min(1,Math.max(0,v));
    await humanBrowserAction({action:"human_click",
      source:"manual",
      x_ratio:clamp((e.clientX-rect.left)/rect.width),
      y_ratio:clamp((e.clientY-rect.top)/rect.height)});});
  const sendHumanText=async ()=>{
    const field=browserEl("#drawer-human-text");
    if(!field||!field.value){
      toast(uiText("typeSomethingFirst"));
      return;}
    const text=field.value;
    field.value="";  /* never keep human input around */
    await humanBrowserAction({action:"human_type",
      source:"manual",text:text});
    field.focus({preventScroll:true});};
  on("#drawer-human-send",sendHumanText);
  const humanText=browserEl("#drawer-human-text");
  if(humanText)humanText.addEventListener("keydown",e=>{
    if(e.key==="Enter"){e.preventDefault();
      sendHumanText();}});
  [["#drawer-human-enter","Enter"],
   ["#drawer-human-tab","Tab"],
   ["#drawer-human-backspace","Backspace"]]
   .forEach(([id,key])=>on(id,async ()=>{
     await humanBrowserAction({action:"human_key",
       source:"manual",key:key});
     const field=browserEl("#drawer-human-text");
     if(field)field.focus({preventScroll:true});}));
  const showHuman=browserEl("#drawer-human-show");
  if(showHuman)showHuman.addEventListener("change",()=>{
    const field=browserEl("#drawer-human-text");
    if(field)field.type=showHuman.checked
      ?"text":"password";});
  renderBrowser();}
document.addEventListener("DOMContentLoaded",
  wireBrowserDrawer);
renderArtifacts();
document.addEventListener("click",e=>{
  const a=e.target.closest("[data-artifact]");
  if(a)toast(uiText("previewArtifactNotOpen",{name:a.dataset.artifact}));});
renderDemoDynamic();
/* No custom connector button: building one is CLI-only
   today, and the card says so instead of offering a button
   that builds nothing (lane F2). */
document.addEventListener("keydown", e=>{
  if(e.key==="Escape"){$("#toast").style.display="none";}
});
renderCards();renderDemoDynamic();
/* New shell took control: reload once so this tab never runs
   a stale UI against a newer server (reaudit v0.9.6). Only
   when a previous controller existed, so first install does
   not reload, and sessionStorage guards against loops. */
/* SW update banner lives in theme.js (all surfaces,
   per-version guard); no once-per-tab auto reload here
   (audit v0.10.21 #4). */

/* Update arrow (21 Dec 2026, Rangga): icon only right of the
   version, tooltip carries the words, hidden unless a newer
   stable release is detected. Three check mechanisms, one
   backend owner: on open/connect, hourly, and clicking the
   version by hand (manual works even with auto-check off). */
let updateState=null,updateDismissedFor="";
async function checkForUpdate(manual){
  if(!localConnected)return;
  if(!manual&&state.settings.update_check===false)return;
  try{
    const data=await api(
      "/api/update/status"+(manual?"?force=1":""),null,null,8000);
    updateState=data;
    const btn=$("#hdr-update");
    const show=!!(data.update_available&&
      updateDismissedFor!==data.latest_version);
    if(btn){
      btn.hidden=!show;
      if(show)setLabel(btn,
        uiText("updateAvailableTip",{version:data.latest_version}),
        uiText("updateAvailableTip",{version:data.latest_version}));}
    if(manual&&!data.update_available)
      toast(data.latest_version
        ?uiText("updateUpToDate",{version:data.current_version})
        :uiText("updateCheckFailed"));
  }catch(e){
    if(manual)toast(uiText("updateCheckFailed"));}}
setInterval(()=>checkForUpdate(false),3600000);
document.addEventListener("click",e=>{
  const t=e.target.closest?e.target:null;
  if(!t)return;
  if(t.closest("#about-update-check")){checkForUpdate(true);return;}
  const pop=$("#update-popover"),btn=$("#hdr-update");
  if(t.closest("#hdr-update")&&updateState){
    const open=pop.hidden;
    pop.hidden=!open;
    btn.setAttribute("aria-expanded",String(open));
    if(open){
      $("#update-detail").textContent=uiText("updateDetail",
        {current:updateState.current_version,
         latest:updateState.latest_version});
      const link=$("#update-open");
      if(updateState.release_url)link.href=updateState.release_url;}
    return;}
  if(t.closest("#update-later")){
    if(updateState)
      updateDismissedFor=updateState.latest_version;
    pop.hidden=true;if(btn){btn.hidden=true;
      btn.setAttribute("aria-expanded","false");}
    return;}
  if(t.closest("#update-close")){
    pop.hidden=true;
    if(btn)btn.setAttribute("aria-expanded","false");}});

/* ===== UX shipping-grade shell (22 Dec 2026, Rangga gaspol) =====
   One owner for palette/global search, right panel tabs,
   organism status, checklist, empty states, skeleton, density,
   keyboard map, actionable badges, per-project layout.
   Reuses show()/toast()/uiText(); no duplicate components. */
const uxStore={
  get(k,d){try{const v=localStorage.getItem(k);
    return v==null?d:JSON.parse(v);}catch(e){return d;}},
  set(k,v){try{localStorage.setItem(k,JSON.stringify(v));}catch(e){}}};
let uxPrefs=Object.assign({density:"comfortable",fontScale:"100",
  contrast:"normal"},uxStore.get("ms-ux-prefs",{}));
function uxProjectKey(){
  const sel=$("#project-switcher");
  return "ms-layout-"+((sel&&sel.value)||"default");}
function uxApplyPrefs(){
  const root=document.documentElement;
  root.dataset.density=uxPrefs.density;
  root.dataset.fontScale=uxPrefs.fontScale;
  root.dataset.contrast=uxPrefs.contrast;
  const d=$("#density-picker"),f=$("#fontscale-picker"),
    c=$("#contrast-picker");
  if(d)d.value=uxPrefs.density;
  if(f)f.value=uxPrefs.fontScale;
  if(c)c.value=uxPrefs.contrast;}
function uxSetPref(key,value){
  const before=Object.assign({},uxPrefs);
  uxPrefs[key]=value;uxStore.set("ms-ux-prefs",uxPrefs);
  uxApplyPrefs();
  toast(uiText("uxApplied"),{undo:()=>{
    uxPrefs=before;uxStore.set("ms-ux-prefs",uxPrefs);
    uxApplyPrefs();}});}
["density-picker:density","fontscale-picker:fontScale",
 "contrast-picker:contrast"].forEach(pair=>{
  const[id,key]=pair.split(":");
  const el=document.getElementById(id);
  if(el)el.addEventListener("change",()=>uxSetPref(key,el.value));});

/* Skeleton: non-blocking shimmer while a view/search settles. */
function msSkeleton(host,rows){
  if(!host)return()=>{};
  const box=document.createElement("div");
  box.className="skeleton-box";box.setAttribute("aria-hidden","true");
  for(let i=0;i<(rows||3);i++){
    const r=document.createElement("div");r.className="skeleton-row";
    box.appendChild(r);}
  host.appendChild(box);
  return()=>box.remove();}
const uxShowBase=show;
show=function(view){
  uxShowBase(view);
  const main=$("#main");
  if(main){main.setAttribute("aria-busy","true");
    const done=msSkeleton(main,2);
    setTimeout(()=>{done();main.removeAttribute("aria-busy");},180);}
  uxRefreshStatus();};

/* Actionable badges only: counts that need the human. */
function uxPendingApprovals(){
  /* One badge source: /api/review pending_count mirrored to
     body dataset by patchRollup; sample cards never count. */
  return Number(document.body.dataset.approvalCount||0)||0;}
let uxPendingSeen=null;
function uxRefreshStatus(){
  const pending=uxPendingApprovals();
  /* Approval arrival is badge only (Rangga canon): never
     auto-expand, auto-switch tab, or steal focus. */
  uxPendingSeen=pending;
  const on=!!(state.settings&&state.settings.proactive_daemon);
  const stateKey=pending?"activityAttention"
    :(on?"activityOn":"activityOff");
  ["#organism-dot","#activity-dot"].forEach(sel=>{
    const dot=$(sel);if(!dot)return;
    dot.dataset.state=pending?"attention":(on?"on":"off");});
  const badge=$("#organism-badge"),ab=$("#approval-badge");
  [badge,ab,$("#rail-approval-badge"),$("#edge-approval-badge")].forEach(b=>{if(!b)return;
    b.hidden=!pending;b.textContent=pending?String(pending):"";});
  const set=(sel,txt)=>{const el=$(sel);if(el)el.textContent=txt;};
  set("#activity-state",uiText(stateKey));
  set("#activity-helper",on?uiText("activityOn"):uiText("activityOff"));
  set("#activity-approvals",String(pending));
  set("#activity-last",uiTrack.last?relTime(uiTrack.last):"\u2014");
  set("#approval-summary",pending
    ?uiText("approvalSome",{count:pending}):uiText("approvalNone"));
  set("#rail-status",uiText(stateKey)+" · "+(pending
    ?uiText("approvalSome",{count:pending})
    :uiText("approvalNone")));
  uxRenderRailSummary(pending,on);
  uxRenderChecklist();}
/* Rail summary: every value is read from live DOM state
   (session list, memory provenance, checkpoint list,
   drawer aria), never invented backend data. Preview
   says preview. One next-step action at a time. */
function uxCountReal(sel){
  const host=$(sel);if(!host)return 0;
  return [...host.children].filter(el=>
    !el.classList.contains("empty-state")
    &&!el.classList.contains("hint")).length;}
function uxRenderRailSummary(pending,on){
  const set=(sel,txt)=>{const el=$(sel);
    if(el&&el.textContent!==txt)el.textContent=txt;};
  const title=($("#chat-sticky-title")||{}).textContent
    ||uiText("chatSessionUntitled");
  set("#rail-session-value",title);
  set("#rail-session-sub",uiText("railSavedSessions",
    {count:uxCountReal("#chat-session-list")})+" · "
    +uiText("railMessages",
      {count:$$("#chat-log .msg").length}));
  const mem=uxCountReal("#memory-provenance");
  set("#rail-memory-value",localConnected
    ?uiText("railMemorySaved",{count:mem}):"\u2014");
  set("#rail-memory-sub",localConnected
    ?(mem?uiText("railMemorySaved",{count:mem})
      :uiText("railMemoryNone"))
    :uiText("railMemoryPreview"));
  set("#rail-helper-value",uiText(on
    ?"activityOn":"activityOff"));
  set("#rail-helper-sub",uiText(on
    ?"railHelperOnSub":"railHelperOffSub"));
  set("#rail-approval-value",String(pending));
  set("#rail-approval-sub",uiText(pending
    ?"railApprovalSomeSub":"railApprovalNoneSub"));
  set("#rail-approval-summary",pending
    ?uiText("approvalSome",{count:pending})
    :uiText("approvalNone"));
  const sel=$("#project-switcher");
  const project=sel&&sel.selectedOptions[0]
    ?sel.selectedOptions[0].textContent:uiText("projectNone");
  const cps=uxCountReal("#checkpoint-list");
  set("#rail-checkpoint-summary",uiText(cps
    ?"railCheckpointSummary":"railCheckpointNone",
    {project:project,count:cps}));
  set("#rail-browser-connection",uiText(localConnected
    ?"railConnected":"railNotConnected"));
  const drawer=$("#drawer-open");
  set("#rail-browser-drawer-state",uiText(drawer
    &&drawer.getAttribute("aria-expanded")==="true"
    ?"railDrawerOpen":"railDrawerClosed"));
  set("#rail-browser-project",project);
  set("#rail-browser-approvals",String(pending));
  const checked=uiText("activityLast")+" "
    +(uiTrack.last?relTime(uiTrack.last):"\u2014");
  set("#rail-activity-foot",checked);
  set("#rail-browser-foot",checked);
  set("#rail-checkpoint-foot",uiText(localConnected
    ?"railConnected":"railNotConnected"));
  const nextText=$("#rail-next-text"),
    nextBtn=$("#rail-next-action");
  if(nextText&&nextBtn){
    const step=!localConnected
      ?{text:"railNextConnect",action:"checklistConnect",
        run:"connect"}
      :pending
      ?{text:"railNextApproval",action:"approvalJump",
        run:"approval"}
      :{text:"railNextChat",action:"railNextChatAction",
        run:"chat"};
    set("#rail-next-text",uiText(step.text));
    set("#rail-next-action",uiText(step.action));
    nextBtn.dataset.run=step.run;}}
document.addEventListener("click",e=>{
  const t=e.target.closest?e.target:null;if(!t)return;
  const tile=t.closest("[data-rail-action]");
  if(tile){
    const act=tile.dataset.railAction;
    if(act==="session"){
      const b=$("#chat-sticky-tab");if(b)b.click();}
    else if(act==="memory"){show("settings");
      const i=$("#memory-text");if(i)i.focus();}
    else if(act==="helper")show("settings");
    else if(act==="approval")
      uxSelectRailTab("approval",true);
    return;}
  const next=t.closest("#rail-next-action");
  if(next){
    if(next.dataset.run==="connect")show("welcome");
    else if(next.dataset.run==="approval")
      uxSelectRailTab("approval",true);
    else{const i=$("#composer-text");if(i)i.focus();}}});

/* Right panel: one container, tabs, drag-resize, layout per
   project. Checkpoint card moves in (not an iframe, safe);
   browser drawer stays its own surface over the panel. */
let rightTab="activity",rightLastFocus=null;
function uxRightWidth(){
  const layout=uxStore.get(uxProjectKey(),{});
  let saved=0;
  try{saved=parseInt(localStorage.getItem("ms-drawer-w"),10)||0;}
  catch(e){}
  return Math.min(520,Math.max(360,
    layout.rightWidth||saved||440));}
function uxApplyRightWidth(){
  const width=uxRightWidth();
  document.documentElement.style.setProperty(
    "--drawer-w",width+"px");
  const panel=$("#right-panel");
  if(panel)panel.style.width="min("+width+"px,96vw)";}
function setRightPanel(open,tab){
  const panel=$("#right-panel");if(!panel)return;
  if(tab)uxSelectRightTab(tab);
  panel.classList.toggle("open",open);
  /* right-open pushes main + hides rail: only for the
     floating host, never when inline in rail/right pane. */
  const floatingHost=panel.parentElement===document.body
    ||panel.parentElement.classList.contains("app-shell");
  document.body.classList.toggle("right-open",
    open&&floatingHost);
  panel.setAttribute("aria-hidden",open?"false":"true");
  if(open){panel.removeAttribute("inert");
    rightLastFocus=document.activeElement;
    uxRefreshStatus();
    const c=$("#right-close");if(c)c.focus({preventScroll:true});}
  else{panel.setAttribute("inert","");
    if(rightLastFocus&&rightLastFocus.focus)
      rightLastFocus.focus({preventScroll:true});}
  const btn=$("#organism-open");
  if(btn)btn.setAttribute("aria-expanded",open?"true":"false");}
function uxSelectRightTab(tab){
  rightTab=tab;
  $$("[data-right-tab]").forEach(b=>{
    const on=b.dataset.rightTab===tab;
    b.setAttribute("aria-selected",on?"true":"false");
    b.tabIndex=on?0:-1;});
  $$(".right-pane").forEach(p=>{
    p.hidden=p.id!=="right-pane-"+tab;});
  if(tab==="checkpoint"){
    const card=$("#checkpoint-card"),host=$("#right-checkpoint-host");
    if(card&&host&&card.parentElement!==host)host.appendChild(card);
    if(typeof setCheckpoint==="function")setCheckpoint(true,false);}
  uxRefreshStatus();}
/* Right-edge rail: Activity/Approval/Checkpoint/Browser
   always discoverable, even when the panel is closed,
   the browser floats, or it is collapsed to the dock. */
$$("[data-edge-tab]").forEach(b=>{
  b.addEventListener("click",()=>{
    const tab=b.dataset.edgeTab;
    if(tab==="browser"){
      const open=$("#drawer-open");if(open)open.click();
      return;}
    const panel=$("#right-panel");
    const already=panel&&panel.classList.contains("open")
      &&rightTab===tab;
    setRightPanel(!already,tab);});});
$$("[data-right-tab]").forEach(b=>{
  b.addEventListener("click",()=>uxSelectRightTab(b.dataset.rightTab));
  b.addEventListener("keydown",e=>{
    if(e.key!=="ArrowRight"&&e.key!=="ArrowLeft")return;
    const tabs=$$("[data-right-tab]");
    let i=tabs.indexOf(b)+(e.key==="ArrowRight"?1:-1);
    i=(i+tabs.length)%tabs.length;
    uxSelectRightTab(tabs[i].dataset.rightTab);tabs[i].focus();});});
let railTab="activity";
function uxSelectRailTab(tab,focus){
  railTab=tab;
  $$("[data-rail-tab]").forEach(b=>{
    const on=b.dataset.railTab===tab;
    b.setAttribute("aria-selected",on?"true":"false");
    b.tabIndex=on?0:-1;
    if(on&&focus)b.focus({preventScroll:true});});
  $$(".rail-pane").forEach(pn=>{
    pn.hidden=pn.id!=="rail-pane-"+tab;});
  if(tab==="checkpoint"){
    const card=$("#checkpoint-card"),
      host=$("#rail-checkpoint-host");
    if(card&&host&&card.parentElement!==host)
      host.appendChild(card);
    if(typeof setCheckpoint==="function")
      setCheckpoint(true,false);}
  uxRefreshStatus();}
function uxChatActive(){
  const v=$("#view-chat");
  return !!(v&&v.classList.contains("active"));}
$$("[data-rail-tab]").forEach(b=>{
  b.addEventListener("click",()=>
    uxSelectRailTab(b.dataset.railTab,false));
  b.addEventListener("keydown",e=>{
    if(e.key!=="ArrowRight"&&e.key!=="ArrowLeft")return;
    const tabs=$$("[data-rail-tab]");
    let i=tabs.indexOf(b)+(e.key==="ArrowRight"?1:-1);
    i=(i+tabs.length)%tabs.length;
    uxSelectRailTab(tabs[i].dataset.railTab,true);});});
document.addEventListener("click",e=>{
  const t=e.target.closest?e.target:null;if(!t)return;
  if(t.closest("#empty-approval-action")){
    const i=$("#decision-action");if(i)i.focus();return;}
  if(t.closest("#rail-browser-open")){
    const open=$("#drawer-open");if(open)open.click();return;}
  if(t.closest("#organism-open")&&uxChatActive()){
    uxSelectRailTab("activity",true);
    const rail=$("#chat-rail");
    if(rail&&window.innerWidth<1100)
      rail.scrollIntoView({behavior:"smooth",block:"start"});
    return;}
  if(t.closest("#organism-open")){
    const panel=$("#right-panel");
    setRightPanel(!(panel&&panel.classList.contains("open")),
      "activity");return;}
  if(t.closest("#right-close")){setRightPanel(false);return;}
  if(t.closest("#checkpoint-open")&&uxChatActive()){
    e.stopPropagation();
    uxSelectRailTab("checkpoint",true);return;}
  if(t.closest("#checkpoint-open")){
    e.stopPropagation();
    const panel=$("#right-panel");
    const open=panel&&panel.classList.contains("open")
      &&rightTab==="checkpoint";
    setRightPanel(!open,"checkpoint");return;}
  if(t.closest("#approval-jump")){
    setRightPanel(false);show("chat");
    uxSelectRailTab("approval",false);
    const card=$("#decision-live");
    if(card)card.scrollIntoView({behavior:"smooth",block:"start"});
    return;}
  if(t.closest("#browser-jump")){
    const open=$("#drawer-open");if(open)open.click();return;}
  if(t.closest("#activity-settings")){setRightPanel(false);
    show("settings");return;}
  if(t.closest("#activity-checklist")){
    uxStore.set("ms-checklist-skipped",false);
    uxStore.set("ms-checklist-done",false);
    setRightPanel(false);show("chat");uxRenderChecklist();return;}
  if(t.closest("#checklist-skip")){
    uxStore.set("ms-checklist-skipped",true);
    uxRenderChecklist();return;}
  if(t.closest("#checklist-toggle")){
    const card=$("#onboarding-checklist");
    const now=!(card&&card.classList.contains("collapsed"));
    uxStore.set("ms-checklist-collapsed",now);
    uxRenderChecklist();return;}},true);
/* Drag-resize + keyboard resize, persisted per project. */
(function(){
  const handle=$("#right-resize"),panel=$("#right-panel");
  if(!handle||!panel)return;
  let dragging=false;
  handle.addEventListener("pointerdown",e=>{
    dragging=true;handle.setPointerCapture(e.pointerId);});
  handle.addEventListener("pointermove",e=>{
    if(!dragging)return;
    const width=Math.min(520,Math.max(360,
      window.innerWidth-e.clientX));
    document.documentElement.style.setProperty(
      "--drawer-w",width+"px");
    panel.style.width="min("+width+"px,96vw)";
    try{localStorage.setItem("ms-drawer-w",String(width));}
    catch(err){}
    const layout=uxStore.get(uxProjectKey(),{});
    layout.rightWidth=width;uxStore.set(uxProjectKey(),layout);});
  handle.addEventListener("pointerup",()=>{dragging=false;});
  handle.addEventListener("keydown",e=>{
    if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight")return;
    e.preventDefault();
    const layout=uxStore.get(uxProjectKey(),{});
    layout.rightWidth=Math.min(520,Math.max(360,
      uxRightWidth()+(e.key==="ArrowLeft"?24:-24)));
    uxStore.set(uxProjectKey(),layout);uxApplyRightWidth();});
  handle.addEventListener("dblclick",()=>{
    const before=uxStore.get(uxProjectKey(),{});
    uxStore.set(uxProjectKey(),{});uxApplyRightWidth();
    toast(uiText("layoutReset"),{undo:()=>{
      uxStore.set(uxProjectKey(),before);uxApplyRightWidth();}});});
  const sel=$("#project-switcher");
  if(sel)sel.addEventListener("change",uxApplyRightWidth);
})();

/* Onboarding checklist: real progress, skippable, no nag. */
function uxChecklistItems(){
  const sel=$("#project-switcher");
  const msgs=$$("#chat-log .msg").length;
  return [
    {key:"checklistConnect",short:"checklistShortConnect",
     icon:'<path d="M9 15l6-6M11 5l1.5-1.5a4 4 0 0 1 5.7 5.7L16.7 10.7M13 19l-1.5 1.5a4 4 0 0 1-5.7-5.7L7.3 13.3"/>',
     done:!!localConnected,run:()=>show("welcome")},
    {key:"checklistProject",short:"checklistShortProject",
     icon:'<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M12 11v6M9 14h6"/>',
     done:!!(sel&&sel.value),
     run:()=>{const b=$("#project-add-open");
       if(b&&!b.disabled)b.click();
       else if(window.innerWidth<760){
         const o=$("#project-open");if(o)o.click();}
       else show("chat");}},
    {key:"checklistOrganism",short:"checklistShortOrganism",
     icon:'<path d="M20 13A8 8 0 1 1 11 4a6.5 6.5 0 0 0 9 9z"/>',
     done:!!uxStore.get("ms-organism-chosen",false)
       ||!!(state.settings&&state.settings.proactive_daemon),
     run:()=>show("welcome")},
    {key:"checklistChat",short:"checklistShortChat",
     icon:'<path d="M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5z"/>',
     done:msgs>1,run:()=>show("chat")}];}
function uxRenderChecklist(){
  const card=$("#onboarding-checklist");if(!card)return;
  /* Skipped or finished once: gone for good, across
     reloads, even if a step later un-completes. Only the
     explicit Getting started button in the panel reopens
     it. */
  if(uxStore.get("ms-checklist-skipped",false)
      ||uxStore.get("ms-checklist-done",false)){
    card.hidden=true;return;}
  const items=uxChecklistItems();
  const done=items.filter(i=>i.done).length;
  if(done===items.length){
    uxStore.set("ms-checklist-done",true);
    card.hidden=true;return;}
  card.hidden=false;
  /* Collapsible strip: phones start collapsed so chat
     owns the first screen; the choice persists. */
  const stored=uxStore.get("ms-checklist-collapsed",null);
  const collapsed=stored===null
    ?window.innerWidth<760:!!stored;
  card.classList.toggle("collapsed",collapsed);
  const toggle=$("#checklist-toggle");
  if(toggle){
    toggle.setAttribute("aria-expanded",String(!collapsed));
    const label=uiText(collapsed
      ?"checklistExpand":"checklistCollapse");
    toggle.setAttribute("aria-label",label);
    toggle.dataset.tip=label;}
  const list=$("#checklist-items");list.replaceChildren();
  items.forEach(item=>{
    const li=document.createElement("li");
    li.className=item.done?"done":"";
    const btn=document.createElement("button");
    btn.type="button";btn.disabled=item.done;
    /* Short chip label + icon; the full step stays the
       accessible name and tooltip. */
    btn.setAttribute("aria-label",uiText(item.key));
    btn.dataset.tip=uiText(item.key);
    const ic=document.createElement("span");
    ic.className="checklist-chip-icon";
    ic.setAttribute("aria-hidden","true");
    ic.innerHTML='<svg viewBox="0 0 24 24">'
      +(item.done?'<path d="m5 13 4 4L19 7"/>':item.icon)
      +"</svg>";
    const tx=document.createElement("span");
    tx.textContent=uiText(item.short);
    btn.append(ic,tx);
    btn.addEventListener("click",item.run);
    li.appendChild(btn);list.appendChild(li);});
  const prog=$("#checklist-progress");
  if(prog)prog.textContent=done+" / "+items.length;
  const fill=$("#checklist-bar-fill");
  if(fill)fill.style.width=(done/items.length*100)+"%";}

/* Empty states: one real action, never bare text. */
const uxEmptyTargets=[
  {sel:"#decision-list",text:"emptyApprovals",
   action:"emptyApprovalsAction",
   run:()=>{show("chat");const i=$("#decision-action");
     if(i)i.focus();}},
  {sel:"#memory-provenance",text:"emptyMemory",
   action:"emptyMemoryAction",
   run:()=>{show("settings");const i=$("#memory-text");
     if(i)i.focus();}},
  {sel:"#chat-session-list",text:"emptySessions",
   action:"emptySessionsAction",
   run:()=>{const b=$("#chat-session-new");if(b)b.click();}}];
function uxEmptyStates(){
  uxEmptyTargets.forEach(t=>{
    const host=$(t.sel);if(!host)return;
    const real=[...host.children].filter(
      el=>!el.classList.contains("empty-state"));
    const existing=host.querySelector(".empty-state");
    if(real.length||host.textContent.trim()
        &&!existing){if(existing)existing.remove();return;}
    if(existing)return;
    const box=document.createElement("div");
    box.className="empty-state";
    const ic=document.createElement("span");
    ic.className="empty-icon";ic.setAttribute("aria-hidden","true");
    ic.innerHTML='<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5h.01"/></svg>';
    const p=document.createElement("p");p.textContent=uiText(t.text);
    const btn=document.createElement("button");
    btn.type="button";btn.textContent=uiText(t.action);
    btn.addEventListener("click",t.run);
    box.append(ic,p,btn);host.appendChild(box);});}

/* Command palette canon lives in theme.js (Ctrl/Cmd+K);
   this shell only opens it, never a second palette. */
function openPalette(){
  uxStore.set("ms-palette-used",true);
  document.dispatchEvent(new KeyboardEvent("keydown",
    {key:"k",ctrlKey:true,bubbles:true}));}
function setShortcuts(open){
  const box=$("#shortcuts"),scrim=$("#palette-scrim");
  if(!box)return;
  box.hidden=!open;if(scrim)scrim.hidden=!open;
  if(open){const c=$("#shortcuts-close");if(c)c.focus();}}
document.addEventListener("click",e=>{
  const t=e.target.closest?e.target:null;if(!t)return;
  if(t.closest("#palette-open")){openPalette();return;}
  if(t.closest("#palette-scrim")){setShortcuts(false);return;}
  if(t.closest("#shortcuts-close"))setShortcuts(false);});

/* Keyboard map: palette, help, views, Esc layering. */
document.addEventListener("keydown",e=>{
  const tag=(e.target&&e.target.tagName)||"";
  const typing=tag==="INPUT"||tag==="TEXTAREA"||tag==="SELECT"
    ||(e.target&&e.target.isContentEditable);
  if(e.key==="Escape"){
    const sc=$("#shortcuts"),panel=$("#right-panel");
    if(sc&&!sc.hidden){setShortcuts(false);return;}
    if(panel&&panel.classList.contains("open")){
      setRightPanel(false);return;}
    return;}
  if(typing)return;
  if(e.key==="?"){e.preventDefault();setShortcuts(true);return;}
  if(e.altKey&&["1","2","3","4","5"].includes(e.key)){
    e.preventDefault();
    show(["chat","files","artifacts","roles","settings"]
      [Number(e.key)-1]);}});

/* Boot + light refresh (status, empty states, checklist). */
document.addEventListener("click",e=>{
  if(e.target.closest&&e.target.closest(
    "#wizard-organism-on,#wizard-organism-off")){
    uxStore.set("ms-organism-chosen",true);
    setTimeout(uxRefreshStatus,50);}});
uxApplyPrefs();uxApplyRightWidth();uxRefreshStatus();uxEmptyStates();
setInterval(()=>{uxRefreshStatus();uxEmptyStates();},4000);
