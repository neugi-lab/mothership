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
  proactive_daemon:true,byok_base_url:"",byok_model:"",
  telegram_chat_allowlist:"",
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
let lastProjectView=null;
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
function toast(text){const t=$("#toast");
  $("#toast-text").textContent=text;
  t.style.display="flex";
  document.body.classList.add("toast-open");
  // A second toast must not be hidden by the first one's timer.
  clearTimeout(toastTimer);
  toastTimer=setTimeout(hideToast,6000);}
document.addEventListener("click",e=>{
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
function show(view){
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
    const on=b.dataset.viewLink===view;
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
}

/* Retractable sidebar: smooth width transition in app-shell.css,
   state persisted, [ toggles when not typing. */
function setSidebar(collapsed){
  document.body.classList.toggle("sidebar-collapsed",collapsed);
  const t=$("#sidebar-toggle");
  if(t){t.setAttribute("aria-expanded",collapsed?"false":"true");
    const d=navDict||{collapse:"Collapse",expand:"Expand",
      collapseSidebar:"Collapse sidebar",
      expandSidebar:"Expand sidebar"};
    setLabel(t,collapsed?d.expandSidebar:d.collapseSidebar,
      (collapsed?d.expandSidebar:d.collapseSidebar)+" ( [ )");
    const tx=$("#sidebar-toggle-text");
    if(tx)tx.textContent=collapsed?d.expand:d.collapse;}
  try{localStorage.setItem("ms-sidebar",
    collapsed?"collapsed":"expanded");}catch(e){}}
try{setSidebar(localStorage.getItem("ms-sidebar")==="collapsed");}
catch(e){}
document.addEventListener("click",e=>{
  if(e.target.closest("#sidebar-toggle"))
    setSidebar(!document.body.classList
      .contains("sidebar-collapsed"));});
document.addEventListener("keydown",e=>{
  if(e.key!=="["||e.metaKey||e.ctrlKey||e.altKey)return;
  const tag=(e.target&&e.target.tagName)||"";
  if(tag==="INPUT"||tag==="TEXTAREA"||tag==="SELECT"||
     (e.target&&e.target.isContentEditable))return;
  setSidebar(!document.body.classList
    .contains("sidebar-collapsed"));});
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
if(proofFrameEl)proofFrameEl.addEventListener("load",()=>{
  if(!proofExpected)return;
  let path="";
  try{path=proofFrameEl.contentWindow.location.pathname;}
  catch(_){path="";}
  if(!path||path.endsWith("/"+proofExpected))
    clearProofLoading();});
document.addEventListener("click", e=>{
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
    show("proof");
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
  if(link){show(link.dataset.viewLink);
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
  help:"The one wired chat channel, starts OFF. Long-polling "+
   "runs only while Telegram is ticked, the allowlist names "+
   "your chat id, and this connector is enabled. Replies are "+
   "text only; risky actions still need an approval card."},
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
function consentHtml(c,srv){
  const scopes=(srv&&srv.scopes)||c.scopes||[];
  const hosts=(srv&&srv.hosts)||c.hosts||[];
  const setup=(srv&&srv.setup)||c.setup||[];
  let h=`<p class="hint">Scopes offered: ${esc(scopes.join(", ")||"none")}`;
  /* Granted scopes (v0.7.1 lane B P1-2): what consent was
     actually recorded, from the server payload, never
     inferred from the offered list. Absent field = honest
     unknown, not a guess. */
  if(srv&&srv.enabled){
    if(Array.isArray(srv.granted_scopes)){
      const notGranted=scopes.filter(
        x=>!srv.granted_scopes.includes(x));
      h+=`<br>Permissions you granted (granted scopes): ${esc(srv.granted_scopes.join(", ")||"none")}`+
       (notGranted.length?`<br>Not granted: ${esc(notGranted.join(", "))}`:"");
    }else h+=`<br>Permissions you granted: the app did not `+
     `report them (no server payload field); check with the `+
     `settings list on this machine`;
  }else if(srv)h+=`<br>Permissions you granted: none (not turned on)`;
  else h+=`<br>Permissions you granted: none (preview, nothing turned on)`;
  h+=
   `<br>Websites it would contact (provider hosts): ${esc(hosts.length?hosts.join(", "):"none (stays on this computer only)")}`;
  if(setup.length)h+=`<br>How to set up: ${esc(setup.join("; "))}`;
  if(c.name==="files")h+=`<br>Folder: no folder chosen yet; `+
   `enabling only records your permission (consent), and no `+
   `folder is picked, read, or written.`;
  return h+"</p>";}
function scopeOptIns(c,srv){
  const scopes=(srv&&srv.scopes)||c.scopes||[];
  const extra=scopes.filter(x=>x!=="read");
  if(!extra.length)return "";
  return extra.map(x=>`<label class="hint" style="display:block">`+
   `<input type="checkbox" data-scope-for="${esc(c.name)}" `+
   `value="${esc(x)}"> Also allow "${esc(x)}" (extra `+
   `permission, off by default; Enable alone allows reading `+
   `only)</label>`
  ).join("");}
function channelCard(name){
  /* Telegram is the one wired channel (born OFF, allowlist
     + vault/env token required); WhatsApp and Slack have no
     transport, backend refuses saves, disabled in both
     states and labelled as such. */
  if(name!=="Telegram")
    return `<article class="conn-row"><div class="conn-main"><h3>${esc(name)}
   <span class="badge">not built yet</span></h3>
   <p class="hint">Not built yet: MotherShip cannot send or
   receive ${esc(name)} messages yet (no transport), so this
   cannot be saved or connected here.</p></div>
   <div class="conn-side"><button type="button" data-channel="${esc(name)}"
   aria-disabled="true"
   aria-label="${esc(name)} channel not available yet"
   data-tip="Not wired yet: no ${esc(name)} transport exists">
   Not available yet</button></div></article>`;
  const on=!!state.channels.Telegram;
  const st=localConnected&&channelStatus
    ?channelStatus.telegram:null;
  const status=st&&typeof st.label==="string"?st.label
    :(on?"Enabled in this page; connect the local app for "+
      "the real polling status."
      :"OFF (starts disabled): enable, add your chat id to "+
      "the allowlist, and store the bot token to poll.");
  return `<article class="conn-row"><div class="conn-main"><h3>Telegram
   <span class="badge ${on?"on":""}">${on?"enabled":"off"}</span>
   ${st&&st.running?`<span class="badge on">polling</span>`:""}</h3>
   <p class="hint">${esc(status)} Text replies only; risky
   actions still need an approval card in this app.</p></div>
   <div class="conn-side"><button type="button" data-channel="Telegram"
   aria-label="${on?"Disable":"Enable"} Telegram channel"
   data-tip="${on?"Stop Telegram polling":"Enable Telegram (allowlist + bot token still required)"}">
   ${on?"Disable":"Enable"}</button></div></article>`;
}
function connectorCard(c){
  if(localConnected){
    const srv=connectorServer[c.name]||{};
    const on=!!srv.enabled;
    const keyStored=!!srv.key_stored||
      (c.vaultKey&&vaultKeys.includes(c.vaultKey));
    const seam=!!(c.placeholder||srv.placeholder);
    const wiring=seam
      ? "Not connected yet: this is an empty placeholder slot "+
        "(seam), so there is nothing to turn on here and no "+
        "key is asked for or stored."
      : (typeof srv.wiring==="string"&&srv.wiring
        ? srv.wiring+"."
        : "Turning it on records your permission (consent) "+
          "on this computer.");
    return `<article class="conn-row"><div class="conn-main"><h3>${esc(c.label)}
     <span class="badge ${on?"on":""}">${seam?"not connected yet":on?"enabled":"off"}</span>
     ${srv.custom?`<span class="badge">custom</span>`:""}
     ${srv.needs_retest?`<span class="badge">needs retest</span>`:""}
     ${c.needsKey?`<span class="badge ${keyStored?"on":""}">${keyStored?"key saved in locked store":"no key"}</span>`:""}</h3>
     <p class="hint">${esc(c.help)} ${esc(wiring)}${srv.needs_retest&&srv.reason?" "+esc(srv.reason):""}</p>
     ${consentHtml(c,srv)}
     ${on||srv.custom||seam?"":scopeOptIns(c,srv)}</div><div class="conn-side">
     ${seam&&!on?`<p class="hint">Not available yet: no `+
        `provider is connected, so there is no Enable `+
        `and no key to paste.</p>`
       :c.needsKey&&!on?`<input type="password" autocomplete="new-password"
       data-key-for="${esc(c.name)}"
       placeholder="${keyStored?"Key already saved, paste to replace it":"Paste API key; it is stored locked away (encrypted vault)"}"
       aria-label="${esc(c.label)} API key">`:""}
     ${seam&&!on?""
       :srv.custom&&!on&&!srv.needs_retest
       ?`<p class="hint">Custom connectors activate only `+
        `through the library-API quarantine test + your `+
        `approval (no CLI builder); there is no one-tap `+
        `enable here.</p>`
       :`<button data-connector="${esc(c.name)}" aria-label="${on||srv.needs_retest?"Turn off ":"Enable "}${esc(c.label)}">
     ${on||srv.needs_retest?"Turn off":"Enable"}</button>`}
     ${c.vaultKey&&keyStored?`<button data-vault-revoke="${esc(c.name)}">
     Remove key</button>`:""}</div></article>`;
  }
  const on=state.connectors[c.name];
  if(c.placeholder){
    return `<article class="conn-row"><div class="conn-main"><h3>${esc(c.label)}
     <span class="badge">not connected yet</span></h3>
     <p class="hint">${esc(c.help)} Preview: nothing is turned
     on or stored, and no key is asked for while this is only
     a placeholder.</p>
     ${consentHtml(c,null)}</div><div class="conn-side">
     <p class="hint">Not available yet: no provider is
     connected, so there is no Enable and no key to paste.</p>
     </div></article>`;}
  return `<article class="conn-row"><div class="conn-main"><h3>${esc(c.label)}
   <span class="badge ${on?"on":""}">${on?"preview on":"off"}</span></h3>
   <p class="hint">${esc(c.help)} Preview: nothing is turned on
   or stored. Open MotherShip on this computer
   (<code>neugi-mothership app</code>) to save keys in the
   locked key store (vault) and record your permission
   (consent).</p>
   ${consentHtml(c,null)}</div><div class="conn-side">
   ${c.needsKey&&!on?`<input type="password" autocomplete="new-password"
     data-key-for="${esc(c.name)}"
     placeholder="Paste API key (preview: not stored)"
     aria-label="${esc(c.label)} API key">`:""}
   <button data-connector="${esc(c.name)}" aria-label="${on?"Turn off ":"Enable "}${esc(c.label)} (preview)">
   ${on?"Turn off (preview)":"Enable (preview)"}</button></div></article>`;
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
        help:"Custom connector from this machine's server "+
         "payload (quarantine-tested scopes; revoke here, "+
         "activate via the CLI)."});}).join(""):"";
  $("#connector-cards").innerHTML=
    CONNECTORS.map(connectorCard).join("")+customCards;
  $("#wizard-connectors").innerHTML=CONNECTORS
    .map(connectorCard).join("");
  renderWizardGranted();
  $("#raw-config").textContent=JSON.stringify(state,null,2);
  restoreFocus(savedFocus);
}
document.addEventListener("click", async e=>{
  const ch=e.target.closest("[data-channel]");
  if(ch){if(ch.getAttribute("aria-disabled")==="true"){
      toast(uiText("channelNotBuilt"));return;}
    const n=ch.dataset.channel;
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
  const vr=e.target.closest("[data-vault-revoke]");
  if(vr&&localConnected){
    const spec=CONNECTORS.find(c=>c.name===vr.dataset.vaultRevoke);
    if(!spec||!spec.vaultKey)return;
    vr.disabled=true;
    try{
      const r=await api("/api/vault/revoke",{name:spec.vaultKey});
      if(!r||r.revoked!==true)
        throw new Error("the app did not confirm the key was removed");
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
            throw new Error("the app did not confirm turn-off");
          await refreshConnectedState();
          toast(uiText("connectorOff",{label:spec.label}));
        }else{
          if(spec.needsKey&&typed){
            const put=await api("/api/vault/put",
              {name:spec.vaultKey,secret:typed});
            if(!put||put.stored!==true)
              throw new Error("the app did not confirm the key was stored");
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
            throw new Error("server did not confirm enable");
          await refreshConnectedState();
          toast(spec.label+" enabled on this machine"+
            (spec.needsKey?"; key is saved in the locked store":"")+
            ". Permissions granted (scopes): "+
            (Array.isArray(r.scopes)?r.scopes.join(", ")
             :granted.join(", "))+
            (n==="subq"
             ? ". Frigate agent runs now execute one capped "+
               "Savant call per approval on your key."
             : ". No live provider is called yet; this only "+
               "records your permission on this computer (live held)."));}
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
  nav:{chat:"Obrolan",files:"Berkas",editor:"Editor",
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
    "editor.html":"IDE Workspace",
    "workspace.html":"Workspace terekam",
    "inspector.html":"Inspektur bukti",
    "memory.html":"Memori","meter.html":"Meteran",
    "v050.html":"Lompatan terukur"}},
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
   footer:"NeuGI MotherShip: model mengusulkan, kode "+
    "deterministik memutuskan. Permukaan contoh berlabel "+
    "pratinjau sampai aplikasi lokal tersambung; saat "+
    "tersambung, berkas, editor, dan terminal asli hidup "+
    "di Workspace IDE.",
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
    palette:"Palet perintah",palettePlaceholder:"Lompat ke… (Esc menutup)",
    paletteJump:"Lompat ke",browserPanel:"Panel browser (Ctrl+B)",
    cycleTheme:"Ganti tema",
    sidepanel:"Ciutkan / lebarkan panel sisi",
    proofSurfaces:"Permukaan bukti"}},
  wizardFull:{titles:{1:"Sambungkan mesin ini",
    2:"Persetujuan konektor: cakupan dan host",
    3:"Cakupan diberikan: tinjau dan selesai"},
   manual:"Cadangan token manual",start:"Mulai penyiapan",
   skipChat:"Lewati, langsung obrolan",back:"Kembali",
   continue:"Lanjut",done:"Selesai, mulai obrolan"},
  wizardStep:["Langkah "," dari 3, "],
  wizard:{1:"Selamat datang, sambungkan",
   2:"Persetujuan konektor, cakupan dan host",
   3:"Cakupan diberikan, tinjau dan selesai"},
  settingsTitle:"Pengaturan",
  headings:{settingsMemory:"Memori & persona",
   settingsExperimental:"Fitur eksperimental: yang benar-benar berjalan",
   settingsConnectors:"Konektor",settingsMcp:"Alat tambahan yang kamu pasang (server MCP)",
   settingsEgress:"Situs yang boleh dihubungi browser agen (egress browser, M4)",
   settingsSkills:"Rutinitas browser tersimpan (skill browser, M5)",
   settingsChannels:"Kanal obrolan",
   settingsSenses:"Melihat dan mendengar: model cadangan gratis, selalu berlabel",
   theme:"Tema",logoMotion:"Animasi logo",
   manualToken:"Fallback token manual",connect:"Sambungkan",
   customConnector:"Lanjutan: tambah konektor sendiri (konektor kustom)",
   egressDecisions:"Keputusan terakhir soal kontak situs (keputusan egress)",
   previewSetup:"Penyiapan pratinjau",
   preview:"Pratinjau",
   localToken:"Token lokal",
   manualFallbackOnly:"Hanya cadangan manual",
   wizardChannelsTitle:"Kanal obrolan",
   wizardChannelsHint:"Telegram terhubung dan mulai MATI (daftar izin plus token bot wajib). WhatsApp dan Slack belum dibangun: kontrol mati, tidak bisa disimpan, tidak menyambungkan apa pun.",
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
   effortTip:"Anggaran berpikir",
   modeLabel:"Mode",
   modeTip:"Enter diskusi, Ctrl+Enter bangun dengan persetujuan",
   fleetTitle:"Armada: MotherShip, Drone, Wingman",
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
   rolesTitle:"Peran dan papan tulis",
   liveStateTitle:"Keadaan langsung",
   demoRun:"Jalankan simulasi lokal",
   demoRunTip:"Jalankan simulasi lokal (hanya contoh)",
   recordedNotSteps:"Terekam, bukan langkah.",
   proactiveTitle:"Daemon proaktif",
   tickNow:"Tick sekarang",
   tickNowTip:"Tick daemon proaktif sekarang",
   refreshSurfaces:"Muat ulang permukaan",
   goalsTitle:"Tujuan dan pelacakan",
   goalsConnect:"Sambungkan aplikasi lokal: GoalStore asli, kemajuan " +
    "dan penyelesaian butuh bukti persis kata.",
   goalTitleLabel:"Judul tujuan",
   evidenceSourceLabel:"Teks sumber bukti (kamu pin sendiri)",
   verbatimQuoteLabel:"Kutipan persis dari sumber itu",
   createGoal:"Buat tujuan dengan bukti",
   createGoalTip:"Buat tujuan dengan bukti (bukti persis kata)",
   ideasTitle:"Ide",
   ideasConnect:"Sambungkan aplikasi lokal: IdeaStore asli. Menyimpan " +
    "tidak menjalankan apa pun; bertindak/menolak adalah " +
    "ketukanmu.",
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
   blackboardTitle:"Papan tulis",
   blackboardHint:"Memori bersama. Ketuk entri untuk melihat bukti " +
    "persisnya.",
   verbatimEvidenceTitle:"Bukti persis kata",
   eventStreamTitle:"Aliran peristiwa",
   eventHint:"Hanya peristiwa server asli (pengaturan, persetujuan " +
    "konektor, nama vault, kartu persetujuan), berurutan. " +
    "Tidak ada kemajuan simulasi di sini.",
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
   demoConnectors:"Konektor demo",
   customConnectorHint:"Tidak ada tombol bangun di sini dan tidak ada " +
    "pembangun konektor baris perintah (tidak ada CLI " +
    "connector builder) hari ini: konektormu sendiri " +
    "dibangun hanya lewat API library. Buat drafnya, lolos " +
    "cek keamanan (karantina), lolos tes latihan (mock " +
    "test), lalu persetujuanmu. Setelah aktif di komputer " +
    "ini, konektormu muncul di daftar di atas dan bisa " +
    "dimatikan di sini.",
   mcpRefresh:"Muat ulang daftar alat tambahan (server MCP)",
   mcpHint:"Ini alat tambahan yang bisa dipakai MotherShip " +
    "(server MCP). Yang bawaan tidak bisa diubah. Punyamu " +
    "sendiri (kustom) bisa dites, dinyalakan atau " +
    "dimatikan, atau dihapus di sini. Tes menjalankan " +
    "perintah yang kamu pilih di komputer ini dan hanya " +
    "mendaftar kemampuan alat itu; tes tidak memakai " +
    "alatnya. Alat itu sendiri hanya berjalan saat kamu " +
    "minta di obrolan (atau lewat jalur panggilan " +
    "registry), setelah kamu menyetujui kartu persetujuan " +
    "sekali pakai yang terikat ke alat dan permintaan " +
    "persis itu (nama alat dan hash argumen), dan tanda " +
    "terimanya masuk ke Bukti.",
   mcpPreview:"Pratinjau: buka MotherShip di komputer ini untuk " +
    "melihat alat tambahan bawaan dan punyamu sendiri " +
    "(server MCP). Tidak ada yang didaftar, dites, atau " +
    "disimpan di sini.",
   mcpNameAria:"Nama alat tambahanmu (server MCP kustom)",
   mcpTransportAria:"Cara alat tambahan tersambung (transport server MCP " +
    "kustom)",
   mcpTargetPlaceholder:"Program untuk dijalankan, atau alamat web (perintah " +
    "untuk stdio, URL untuk http)",
   mcpTargetAria:"Program untuk dijalankan atau alamat web alat " +
    "tambahanmu (perintah atau URL server MCP kustom)",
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
    "jujurnya: lalu lintas WebSocket, service-worker, dan " +
    "WebRTC tidak diintersep (egress), dan jawaban DNS " +
    "tidak dipin ke alamat yang pertama dicek, jadi " +
    "hostname yang belakangan menunjuk alamat privat " +
    "(rebinding) dinilai dari namanya saja.",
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
   notBuiltYet:"Telegram mulai MATI; WhatsApp/Slack belum dibangun",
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
   dismiss:"Tutup"},
  /* Settings wired detail + choice display labels:
     Indonesian here, English falls back to SETTINGS
     (one English owner, stored values never change). */
  wired:{
   language:"Mengubah label di halaman ini saja (menu, judul dan " +
    "label Pengaturan, langkah wizard, chip, permukaan " +
    "utama obrolan dan pengaturan, pesan umum), seketika, " +
    "tanpa muat ulang. Isi halaman Bukti/Editor di dalam " +
    "iframe dan teks dari server tetap Bahasa Inggris. Ini " +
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
   channels_enabled:"Belum dibangun: MotherShip belum bisa mengobrol lewat " +
    "kanal ini (tidak ada transport), jadi penyimpanan " +
    "ditolak. Kotak dimatikan; ini tidak menyambungkan apa " +
    "pun dan tidak memulai apa pun.",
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
   experimental_computer_use:"Opt-in-mu dicatat di komputer ini. Tidak ada penyedia " +
    "kendali komputer yang disertakan, jadi ia tetap " +
    "benar-benar MATI; alasannya ada di kartu status di " +
    "bawah.",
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
   telegram_chat_allowlist:"Terhubung: pesan Telegram dari ID chat yang tidak ada di daftar ini ditolak tanpa balasan dan teksnya tidak disimpan. Kosong berarti tidak ada yang boleh, jadi polling tidak pernah mulai; maks 20 ID numerik."},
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
  msg:{
   savedMachine:"Tersimpan di mesin ini.",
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
   connectedToast:"Tersambung. Pengaturan, penyimpanan kunci terkunci, izinmu, obrolan, permukaan, dan pembantu latar asli di komputer ini; kanal Telegram mulai MATI dan fitur eksperimental mulai MATI.",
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
   projectAdded:"Proyek ditambah. Ganti ke proyek itu di pengalih proyek header kapan pun; proyek aktif diingat lintas mulai ulang.",
   projectAddFailed:"Tambah proyek gagal: {error}",
   projectRemoved:"Proyek dihapus dari pengalih; berkas di disk tidak disentuh.",
   projectRemoveFailed:"Hapus gagal: {error}",
   projectRemoveConfirm:"Hapus proyek \"{name}\" dari pengalih? Berkas di disk tetap tidak disentuh.",
   connectFailed:"Sambungan gagal: {error}",
   connectCodeRefused:"Kode sambungan ditolak: {error}",
   notChanged:"Tidak berubah: {error}",
   keyNotRemoved:"Kunci tidak terhapus: {error}",
   channelNotBuilt:"Belum dibangun: MotherShip belum bisa mengobrol lewat " +
    "kanal ini (tidak ada transport), jadi ini tidak bisa " +
    "disimpan atau disambungkan.",
   channelEnabled:"{name} dinyalakan. Polling hanya mulai dengan token bot (vault atau environment) dan daftar izin chat tidak kosong; cek status di kartu.",
   channelDisabled:"{name} dimatikan. Polling berhenti; tidak ada yang tersambung.",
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
    "coba lagi."},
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
   demoDetailConnected:"Asli di sini: pengaturan, vault, persetujuan konektor, keadaan langsung dan peristiwa, bukti papan tulis, dan kartu persetujuan sekali pakai (terbukti loopback, live ditahan). Obrolan, kontrol composer, persona, dan aturan selalu-izinkan juga terhubung. Berkas, editor, dan terminal asli ada di IDE Workspace (editor.html), terhubung dari tab Berkas, Editor, dan Terminal; workspace terekam hanya data terekam. Kanal Telegram terhubung, mulai MATI; WhatsApp/Slack belum dibangun. Laci browser dan suara tanpa kunci eksperimental, lahir MATI, terhubung saat kamu menyalakannya.",
   settingsModeConnected:"Tersambung: pengaturan tersimpan di komputer ini. Kanal Telegram mulai MATI dan butuh daftar izin + token bot; WhatsApp/Slack belum dibangun. Kunci masuk penyimpanan kunci terkunci (vault terenkripsi) dan tidak pernah ditampilkan. Persetujuan bekerja di CLI fix; Otak adalah saklar keamanan; pembuatan media hanya saklar keamanan.",
   connectorsHintConnected:"Tersambung: Enable menyimpan kunci di penyimpanan " +
    "kunci terkunci di komputer ini (vault terenkripsi, " +
    "tidak pernah ditampilkan, bisa dihapus kapan pun) dan " +
    "mencatat izinmu (persetujuan konektor) di sini. " +
    "Konektor yang penyedianya belum tersambung adalah " +
    "slot placeholder (seam): tidak ada Enable, dan tidak " +
    "ada kunci diminta atau disimpan.",
   channelsHintConnected:"Telegram terhubung dan mulai MATI: nyalakan, simpan token bot (konektor telegram), dan masukkan ID chat numerikmu ke daftar izin. WhatsApp dan Slack belum dibangun dan tidak bisa disimpan.",
   rawHintConnected:"Ini hanya mencerminkan keadaan halaman; pengaturan " +
    "tersimpanmu ada di komputer ini, bukan di teks ini. " +
    "Kamu tidak pernah perlu mengubah ini.",
   wiz1Connected:"Tersambung ke MotherShip lokal: pengaturan, vault, " +
    "dan persetujuan konektor asli di mesin ini. Transport " +
    "obrolan terhubung (berlabel dummy sampai kunci " +
    "SubQ-mu tersambung); berkas, editor, dan terminal " +
    "asli ada di IDE Workspace (editor.html); artefak " +
    "adalah registry asli.",
   wiz2Connected:"Tersambung: tiap baris menunjukkan cakupan yang " +
    "ditawarkan dan host penyedia sebelum Enable. Enable " +
    "memberi hanya-baca secara bawaan, menyimpan kunci di " +
    "vault terenkripsi, dan mencatat persetujuan; konektor " +
    "host-placeholder hanya seam, tanpa Enable dan tanpa " +
    "kunci disimpan.",
   wiz3Connected:"Tersambung: cakupan yang diberikan di bawah berasal dari payload server. Telegram mulai MATI dan butuh daftar izin + token bot; WhatsApp/Slack belum dibangun.",
   chatHintConnected:"Transport obrolan terhubung: refleks Snap, persona, " +
    "dan ingatan memori berjalan di mesin ini; Savant " +
    "menjawab dengan kunci SubQ-mu sendiri saat " +
    "tersambung, kalau tidak balasan berlabel dummy dan " +
    "tidak ada model berjalan.",
   chatBadgeDummy:"Obrolan terhubung: dummy sampai kunci SubQ tersambung",
   chatBadgeLive:"Obrolan langsung: Savant dengan kuncimu",
   chatBadgeDrone:"Drone berjalan di latar",
   connectStateConnected:"Tersambung ke NeuGI MotherShip v{version} di komputer ini. Pengaturan tersimpan di sini; kunci di penyimpanan terkunci (vault): {keys}. Keadaan langsung, peristiwa, papan tulis, dan kartu persetujuan diperbarui dari aplikasi di komputer ini; obrolan bekerja (berlabel dummy sampai kunci SubQ-mu tersambung); berkas, editor, dan terminal asli ada di IDE Workspace (editor.html); kanal Telegram mulai MATI, WhatsApp/Slack belum dibangun; browser dan suara tanpa kunci eksperimental dan mulai MATI.",
   keysNone:"tidak ada",
   wizDemo:"Tidak tersambung, mode pratinjau.",
   demoBadgeDemo:"Pratinjau: tidak tersambung, tidak ada di sini yang " +
    "disimpan, disambungkan, atau dikirim.",
   demoDetailFile:"Dibuka sebagai berkas, halaman ini pratinjau " +
    "berlabel.",
   demoDetailServer:"Belum tersambung ke server lokal.",
   demoDetailDemo:"Jalankan MotherShip dari shortcut-nya atau jalankan neugi-mothership desktop; ia menyambung otomatis. Tempel token manual di Pengaturan hanya cadangan. Tersambung, pengaturan, vault, persetujuan konektor, keadaan langsung dan peristiwa, bukti papan tulis, dan kartu persetujuan sekali pakai asli di mesin ini (hanya loopback). Obrolan terhubung setelah tersambung (berlabel dummy sampai kunci SubQ-mu tersambung); berkas, editor, dan terminal asli ada di IDE Workspace (editor.html); artefak adalah registry asli setelah tersambung; kanal Telegram mulai MATI, WhatsApp/Slack belum dibangun.",
   settingsModeDemo:"Pengaturan pratinjau: perubahan tidak tersimpan dan kunci tidak disimpan. Jalankan MotherShip dari shortcut-nya, atau jalankan neugi-mothership desktop, untuk menyambung otomatis. Kanal Telegram mulai MATI setelah tersambung; WhatsApp/Slack belum dibangun.",
   connectorsHintDemo:"Konektor pratinjau: tidak ada yang dinyalakan dan " +
    "tidak ada kunci disimpan.",
   channelsHintDemo:"Pratinjau: Telegram terhubung di aplikasi tersambung dan mulai MATI (daftar izin + token bot wajib). WhatsApp dan Slack belum dibangun.",
   rawHintDemo:"Hanya pratinjau; ini bukan konfigurasi tersimpanmu. " +
    "Kamu tidak pernah perlu mengubah ini.",
   wiz1Demo:"Wizard ini pratinjau: dibuka sebagai berkas ia tidak " +
    "menyambungkan apa pun. Untuk menyambung asli, " +
    "jalankan MotherShip dari shortcut-nya atau jalankan " +
    "neugi-mothership desktop; ia menyambung otomatis.",
   wiz2Demo:"Pratinjau: cakupan dan host ditampilkan untuk " +
    "ditinjau; tidak ada yang diaktifkan dan kunci yang " +
    "diketik di sini tidak disimpan di mana pun di mode " +
    "pratinjau.",
   wiz3Demo:"Pratinjau: cakupan yang diberikan, tidak ada. Telegram mulai MATI setelah tersambung; WhatsApp/Slack belum dibangun; tidak ada kanal langsung yang disambungkan halaman ini.",
   chatHintDemo:"Pratinjau: balasan di sini pratinjau lokal dan tidak " +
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
  labels:{language:"Bahasa",model_provider:"Otak (AI mana yang berpikir)",
   byok_base_url:"Alamat penyedia lain (URL dasar BYOK)",
   byok_model:"Nama model penyedia lain (model BYOK)",
   local_model_enabled:"Model lokal di mesin ini (opt-in)",
   local_model_base_url:"Alamat model lokal (loopback saja)",
   local_model_model:"Nama model lokal",
   approval_mode:"Persetujuan",channels_enabled:"Kanal obrolan",
   telegram_chat_allowlist:"Daftar izin chat Telegram",
   web_search:"Pencarian web",voice_replies:"Balasan suara",
   voice_speaker:"Suara pembicara",
   experimental_computer_use:"Eksperimental: kendali komputer",
   experimental_voice_control:"Eksperimental: kendali suara",
   experimental_screen_watch:"Eksperimental: pantau layar",
   experimental_browser_control:"Eksperimental: kendali browser",
   experimental_memory_provenance:"Eksperimental: asal-usul memori",
   experimental_plan_annotation:"Eksperimental: anotasi rencana",
   proactive_daemon:"Pembantu latar (daemon proaktif)",
   media_generation:"Pembuatan media (opsional, belum terhubung)"},
  badges:{language:"Label halaman saja",
   model_provider:"Terhubung sebagai gerbang keamanan",
   byok_base_url:"Menggerakkan obrolan via Other API",
   byok_model:"Menggerakkan obrolan via Other API",
   local_model_enabled:"Default MATI, opt-in",
   local_model_base_url:"Menggerakkan obrolan via Local model",
   local_model_model:"Menggerakkan obrolan via Local model",
   approval_mode:"Terhubung di CLI fix",
   channels_enabled:"Telegram terhubung, mulai MATI; WhatsApp/Slack belum dibangun",
   telegram_chat_allowlist:"Wajib: kosong berarti tidak ada yang boleh",
   web_search:"Terhubung, tanpa kunci",
   voice_replies:"Suara lokal tanpa kunci, gerbang eksperimental",
   voice_speaker:"Suara sintetik SWARAI Nano 1-6",
   experimental_computer_use:"Eksperimental, default MATI, peringatan",
   experimental_voice_control:"Eksperimental, default MATI, peringatan",
   experimental_screen_watch:"Eksperimental, default MATI, peringatan",
   experimental_browser_control:"Eksperimental, default MATI, peringatan",
   experimental_memory_provenance:"Eksperimental, default MATI, peringatan",
   experimental_plan_annotation:"Eksperimental, default MATI, peringatan",
   proactive_daemon:"Terhubung, loop tick lokal",
   media_generation:"Gerbang saja, pembuatan belum terhubung"},
  help:{language:"Bahasa menu dan label halaman ini; langsung "+
    "berubah tanpa muat ulang. Detail teknis di bawah tiap "+
    "pengaturan ikut berubah; isi iframe Bukti/Editor dan "+
    "teks server tetap Bahasa Inggris.",
   model_provider:"Tempat proses berpikir terjadi.",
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
   channels_enabled:"Ngobrol dengan MotherShip lewat Telegram. "+
    "WhatsApp dan Slack belum dibangun.",
   telegram_chat_allowlist:"ID chat Telegram numerik yang boleh "+
    "ngobrol dengan MotherShip, pisah koma. Kosong berarti "+
    "tidak ada yang boleh.",
   web_search:"Riset bawaan tanpa kunci. Tanpa kunci, tanpa biaya.",
   voice_replies:"Bacakan balasan obrolan dengan suara.",
   voice_speaker:"Suara sintetik mana yang membacakan balasan suara.",
   experimental_computer_use:"Peringatan: agen bisa salah baca "+
    "layar atau bertindak pada elemen yang salah. Tindakan "+
    "berisiko tetap bertanya.",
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
  nav:{chat:"Chat",files:"Files",editor:"Editor",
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
    "editor.html":"Workspace IDE",
    "workspace.html":"Recorded workspace",
    "inspector.html":"Evidence inspector",
    "memory.html":"Memory","meter.html":"Meter",
    "v050.html":"Measured leaps"}},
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
   footer:"NeuGI MotherShip: the model proposes, "+
    "deterministic code disposes. Sample surfaces are "+
    "labelled preview until you connect the local app; "+
    "connected, real files, editor and terminal live in "+
    "the Workspace IDE.",
   pendingOne:"1 pending approval",
   pendingMany:" pending approvals",
   settingsCards:{memory:"Memory & persona",
    experimental:"Experimental features: what is actually running",
    connectors:"Connectors",mcp:"Extra tools you plug in (MCP servers)",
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
    palettePlaceholder:"Jump to… (Esc closes)",
    paletteJump:"Jump to",browserPanel:"Browser panel (Ctrl+B)",
    cycleTheme:"Cycle theme",
    sidepanel:"Collapse / expand sidepanel",
    proofSurfaces:"Proof surfaces"}},
  wizardFull:{titles:{1:"Connect this machine",
    2:"Connector consent: scopes and hosts",
    3:"Granted scopes: review and finish"},
   manual:"Manual token fallback",start:"Start setup",
   skipChat:"Skip, just chat",back:"Back",
   continue:"Continue",done:"Done, start chatting"},
  wizardStep:["Step "," of 3, "],
  wizard:{1:"Welcome, connect",
   2:"Connector consent: scopes and hosts",
   3:"Granted scopes: review and finish"},
  settingsTitle:"Settings",
  headings:{settingsMemory:"Memory & persona",
   settingsExperimental:"Experimental features: what is actually running",
   settingsConnectors:"Connectors",settingsMcp:"Extra tools you plug in (MCP servers)",
   settingsEgress:"Websites the agent browser may contact (browser egress, M4)",
   settingsSkills:"Saved browser routines (browser skills, M5)",
   settingsChannels:"Chat channels",
   settingsSenses:"Seeing and hearing: free backup models, always labelled",
   theme:"Theme",logoMotion:"Logo animation",
   manualToken:"Manual token fallback",connect:"Connect",
   customConnector:"Advanced: add your own connector (custom connector)",
   egressDecisions:"Recent decisions about website contact (egress decisions)",
   previewSetup:"Preview setup",
   preview:"Preview",
   localToken:"Local token",
   manualFallbackOnly:"Manual fallback only",
   wizardChannelsTitle:"Chat channels",
   wizardChannelsHint:"Telegram is wired and starts OFF (allowlist plus bot token required). WhatsApp and Slack are not built yet: controls disabled, cannot be saved, connects nothing.",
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
   effortTip:"Thinking budget",
   modeLabel:"Mode",
   modeTip:"Enter discuss, Ctrl+Enter build with approval",
   fleetTitle:"Fleet: MotherShip, Drone, Wingman",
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
   rolesTitle:"Roles and blackboard",
   liveStateTitle:"Live state",
   demoRun:"Run local simulation",
   demoRunTip:"Run local simulation (sample only)",
   recordedNotSteps:"Recorded, not steps.",
   proactiveTitle:"Proactive daemon",
   tickNow:"Tick now",
   tickNowTip:"Tick proactive daemon now",
   refreshSurfaces:"Refresh surfaces",
   goalsTitle:"Goals and tracking",
   goalsConnect:"Connect the local app: real GoalStore, progress and " +
    "completion need verbatim evidence.",
   goalTitleLabel:"Goal title",
   evidenceSourceLabel:"Evidence source text (pinned by you)",
   verbatimQuoteLabel:"Verbatim quote from that source",
   createGoal:"Create goal with proof",
   createGoalTip:"Create goal with proof (verbatim evidence)",
   ideasTitle:"Ideas",
   ideasConnect:"Connect the local app: real IdeaStore. Saving " +
    "executes nothing; act/dismiss is your tap.",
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
   blackboardTitle:"Blackboard",
   blackboardHint:"Shared memory. Tap an entry to see its verbatim " +
    "evidence.",
   verbatimEvidenceTitle:"Verbatim evidence",
   eventStreamTitle:"Event stream",
   eventHint:"Real server events only (settings, connector consent, " +
    "vault names, approval cards), in order. Nothing here " +
    "is simulated progress.",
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
   demoConnectors:"Demo connectors",
   customConnectorHint:"There is no build button here and no command-line " +
    "builder for connectors (no CLI connector builder) " +
    "today: your own connectors are built through the " +
    "library API only. Draft it, pass a safety check " +
    "(quarantine), pass a practice test (mock test), then " +
    "your approval. Once active on this computer, your " +
    "connector appears in the list above and can be turned " +
    "off here.",
   mcpRefresh:"Refresh extra tools list (MCP servers)",
   mcpHint:"These are extra tools MotherShip can use (MCP " +
    "servers). The built-in ones cannot be changed. Your " +
    "own (custom) ones can be tested, switched on or off, " +
    "or removed here. Test runs the command you chose on " +
    "this computer and only lists what the tool can do; it " +
    "does not use the tool. A tool itself runs only when " +
    "you ask in chat (or through the registry call route), " +
    "after you approve a one-time approval card tied to " +
    "that exact tool and request (the tool name and " +
    "argument hash), and the receipt lands in Proof.",
   mcpPreview:"Preview: open MotherShip on this computer to see the " +
    "built-in extra tools and your own (MCP servers). " +
    "Nothing is listed, tested, or stored here.",
   mcpNameAria:"Name for your extra tool (custom MCP server)",
   mcpTransportAria:"How the extra tool connects (custom MCP server " +
    "transport)",
   mcpTargetPlaceholder:"Program to run, or web address (command for stdio, " +
    "URL for http)",
   mcpTargetAria:"Program to run or web address for your extra tool " +
    "(custom MCP server command or URL)",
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
   mcpAdd:"Add your own extra tool (custom MCP server)",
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
    "page requests (subresources). Honest limits: " +
    "WebSocket, service-worker and WebRTC traffic is not " +
    "intercepted (egress), and DNS answers are not pinned " +
    "to the address first checked, so a hostname that " +
    "later points to a private address (rebinding) is " +
    "judged by its name only.",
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
   notBuiltYet:"Telegram starts OFF; WhatsApp/Slack not built",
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
   dismiss:"Dismiss"},
  /* Settings wired detail + choice display labels:
     Indonesian here, English falls back to SETTINGS
     (one English owner, stored values never change). */
  wired:{},
  choices:{},
  /* Dynamic common messages / IDE shell / connected-
     demo status text, same one I18N owner. */
  msg:{
   savedMachine:"Saved on this machine.",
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
   connectedToast:"Connected. Settings, locked key store, your permissions, chat, surfaces, and the background helper are real on this computer; Telegram channel starts OFF and experimental features start OFF.",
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
   projectAdded:"Project added. Switch to it in the header project switcher any time; the active project is remembered across restarts.",
   projectAddFailed:"Add project failed: {error}",
   projectRemoved:"Project removed from the switcher; files on disk were not touched.",
   projectRemoveFailed:"Remove failed: {error}",
   projectRemoveConfirm:"Remove project \"{name}\" from the switcher? Files on disk stay untouched.",
   connectFailed:"Connect failed: {error}",
   connectCodeRefused:"Connect code refused: {error}",
   notChanged:"Not changed: {error}",
   keyNotRemoved:"Key not removed: {error}",
   channelNotBuilt:"Not built yet: MotherShip cannot chat through this " +
    "channel yet (no transport), so this cannot be saved " +
    "or connected.",
   channelEnabled:"{name} enabled. Polling starts only with a bot token (vault or environment) and a non-empty chat allowlist; check the status on the card.",
   channelDisabled:"{name} disabled. Polling stops; nothing is connected.",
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
    "retry."},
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
   demoDetailConnected:"Real here: settings, vault, connector consent, live state and events, blackboard evidence, and single-use approval cards (loopback-proven, live held). Chat, composer controls, persona, and always-allow rules are wired too. Real files, editor and terminal live in the Workspace IDE (editor.html), linked from the Files, Editor and Terminal tabs; the recorded workspace is recorded data only. Telegram channel wired, starts OFF; WhatsApp/Slack not built. Browser drawer and keyless voice are experimental, born OFF, wired when you turn them on.",
   settingsModeConnected:"Connected: settings save on this computer. Telegram channel starts OFF and needs an allowlist + bot token; WhatsApp/Slack not built. Keys go to the locked key store (encrypted vault) and are never shown. Approvals work in CLI fix; Brain is a safety switch; media generation is a safety switch only.",
   connectorsHintConnected:"Connected: Enable stores the key in the locked key " +
    "store on this computer (encrypted vault, never shown, " +
    "removable any time) and records your permission " +
    "(connector consent) here. Connectors whose provider " +
    "is not connected yet are placeholder slots (seams): " +
    "no Enable, and no key asked for or stored.",
   channelsHintConnected:"Telegram is wired and starts OFF: enable it, store the bot token (telegram connector), and put your numeric chat id in the allowlist. WhatsApp and Slack are not built yet and cannot be saved.",
   rawHintConnected:"This only mirrors the page state; your saved settings " +
    "live on this computer, not in this text. You never " +
    "need to edit this.",
   wiz1Connected:"Connected to the local MotherShip: settings, vault, " +
    "and connector consent are real on this machine. Chat " +
    "transport is wired (dummy labelled until your SubQ " +
    "key is connected); real files, editor and terminal " +
    "are in the Workspace IDE (editor.html); artifacts are " +
    "a real registry.",
   wiz2Connected:"Connected: each row shows scopes offered and provider " +
    "hosts before Enable. Enable grants read-only by " +
    "default, stores keys in the encrypted vault, and " +
    "records consent; placeholder-host connectors are " +
    "seams only, with no Enable and no key stored.",
   wiz3Connected:"Connected: granted scopes below come from the server payload. Telegram starts OFF and needs an allowlist + bot token; WhatsApp/Slack not built.",
   chatHintConnected:"Chat transport is wired: Snap reflex, persona, and " +
    "memory recall run on this machine; Savant answers on " +
    "your own SubQ key when connected, otherwise replies " +
    "are labelled dummy and no model runs.",
   chatBadgeDummy:"Chat wired: dummy until SubQ key connected",
   chatBadgeLive:"Chat live: Savant on your key",
   chatBadgeDrone:"Drone running in background",
   connectStateConnected:"Connected to NeuGI MotherShip v{version} on this computer. Settings are saved here; keys in the locked store (vault): {keys}. Live state, events, blackboard, and approval cards update from the app on this computer; chat works (labelled dummy until your SubQ key is connected); real files, editor, and terminal are in the Workspace IDE (editor.html); Telegram channel starts OFF, WhatsApp/Slack not built; browser and keyless voice are experimental and start OFF.",
   keysNone:"none",
   wizDemo:"Not connected, preview mode.",
   demoBadgeDemo:"Preview: not connected, nothing here is stored, " +
    "connected, or sent.",
   demoDetailFile:"Opened as a file this page is a labelled preview.",
   demoDetailServer:"Not connected to the local server yet.",
   demoDetailDemo:"Launch MotherShip from its shortcut or run neugi-mothership desktop; it connects automatically. Manual token paste in Settings is only a fallback. Connected, settings, vault, connector consent, live state and events, blackboard evidence, and single-use approval cards real on this machine (loopback only). Chat is wired once connected (labelled dummy until your SubQ key is connected); real files, editor and terminal are in the Workspace IDE (editor.html); artifacts are a real registry once connected; Telegram channel starts OFF, WhatsApp/Slack not built.",
   settingsModeDemo:"Preview settings: changes are not saved and keys are not stored. Launch MotherShip from its shortcut, or run neugi-mothership desktop, to connect automatically. Telegram channel starts OFF once connected; WhatsApp/Slack not built.",
   connectorsHintDemo:"Preview connectors: nothing is turned on and no key " +
    "is stored.",
   channelsHintDemo:"Preview: Telegram is wired in the connected app and starts OFF (allowlist + bot token required). WhatsApp and Slack are not built yet.",
   rawHintDemo:"Preview only; this is not your saved configuration. " +
    "You never need to edit this.",
   wiz1Demo:"This wizard is a preview: opened as a file it " +
    "connects nothing. To connect for real, run MotherShip " +
    "from its shortcut or run neugi-mothership desktop; it " +
    "connects automatically.",
   wiz2Demo:"Preview: scopes and hosts are shown for review; " +
    "nothing is enabled and keys typed here are not stored " +
    "anywhere in preview mode.",
   wiz3Demo:"Preview: granted scopes, none. Telegram starts OFF once connected; WhatsApp/Slack not built; no live channel is connected by this page.",
   chatHintDemo:"Preview: replies here are local previews and nothing " +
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
  set("#chat-mode-badge",chatBadgeKey);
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
    const label=dict.nav[b.dataset.viewLink];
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
    .contains("sidebar-collapsed"));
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
        proof:dict.proof}}));}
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
  if(typeof renderProjects==="function")
    renderProjects(lastProjectView);
  if(typeof setProofBadge==="function")
    setProofBadge(proofBadgeCount);
}
/* Wizard follows the language switch too: progress line,
   step titles and its buttons re-render in place. The
   long honest copy stays owned by the connected/preview
   label pair; titles and controls are menu chrome. */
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
}
/* Settings wiring honesty, mirroring backend schema:
   wired (language menus, approval CLI fix, web search),
   gate-only (model safety gate, media generation), dead
   (channels/voice: backend refuses saves, render
   disabled). */
const SETTINGS=[
 {key:"language",label:"Language",badge:"Page menus only",
  help:"App menu language only.",
  wired:"Changes labels on this page only (menus, Settings "+
   "headings, labels and detail text, wizard steps, chips, "+
   "main chat/settings surfaces, common messages), "+
   "immediately, no reload. Proof/Editor iframe contents "+
   "and server text stay in English. It does not change "+
   "the language replies come in, or where live runs send "+
   "your workspace.",
  kind:"choice",choices:["English","Bahasa Indonesia"]},
 {key:"model_provider",label:"Brain (which AI model thinks)",
  help:"Where the thinking happens.",kind:"choice",
  badge:"Works as a safety switch",
  wired:"Default is SubQ Savant (reads text and images "+
   "itself). This choice works as a safety switch in CLI "+
   "fix/assist: Kilo is not wired yet as a live brain. "+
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
  disabledChoices:["WhatsApp","Slack"],
  badge:"Telegram wired, starts OFF; WhatsApp/Slack not built",
  wired:"Telegram is wired and starts OFF: ticking it starts "+
   "long-polling only with a bot token (locked key store "+
   "(vault), telegram connector, send permission, or the "+
   "MOTHERSHIP_TELEGRAM_BOT_TOKEN environment variable) and "+
   "a non-empty chat allowlist below. Other chat ids are "+
   "refused with no reply; replies are text only; risky "+
   "actions still need an approval card here. WhatsApp and "+
   "Slack are not built yet: their boxes are switched off "+
   "and saving them is refused.",
  help:"Talk to MotherShip through Telegram. WhatsApp and "+
   "Slack are not built yet."},
 {key:"telegram_chat_allowlist",
  label:"Telegram chat allowlist",kind:"text",
  badge:"Required: empty means nobody",
  wired:"Wired: Telegram messages from a chat id not in "+
   "this list are refused with no reply. The bot token "+
   "never goes here (locked key store or environment only).",
  help:"Numeric Telegram chat ids allowed to talk to "+
   "MotherShip, comma separated. Empty means nobody."},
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
  wired:"Your opt-in is recorded on this computer. No "+
   "computer-use provider is included, so it stays actually "+
   "OFF; the reason is in the status card below.",
  help:"Warning: agent could misread the screen or act on "+
   "the wrong element. Risky actions still ask."},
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
 {key:"proactive_daemon",label:"Background helper (proactive daemon)",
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
function renderSettings(){
  const savedFocus=captureFocus();
  const dict=I18N[state.settings.language]||I18N.English;
  $("#setting-list").innerHTML=SETTINGS.map(s=>`
   <div class="setting"><div><strong>${esc(dict.labels[s.key]||s.label)}</strong>
   <div class="hint">${esc(dict.help[s.key]||s.help)}</div>
   <div class="hint"><span class="demo-badge">${esc((dict.badges&&dict.badges[s.key])||s.badge||"")}</span>
   ${esc((dict.wired&&dict.wired[s.key])||s.wired||"")}</div></div>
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
          ?"checked":""}> ${esc(c)}${(s.disabledChoices||[]).includes(c)?" (not built yet)":""}</label>`).join("")}</div>`
     : s.kind==="text"
     ? `<input type="text" data-setting="${esc(s.key)}"
        value="${esc(state.settings[s.key]||"")}"
        placeholder="${s.key==="byok_base_url"?"api.example.com/v1 (https)":s.key==="telegram_chat_allowlist"?"123456789 (your numeric chat id)":s.key==="local_model_base_url"?"http://127.0.0.1:11434/v1":"model-name"}"
        aria-label="${esc(dict.labels[s.key]||s.label)}">`
     : `<select data-setting="${esc(s.key)}" ${s.disabled?"disabled aria-disabled=\"true\" data-tip=\"${esc(dict.notWired||'Not wired yet, cannot be saved')}\"":""} aria-label="${esc(dict.labels[s.key]||s.label)}">
        ${s.choices.map(c=>`<option value="${esc(c)}" ${c===state.settings[s.key]
          ?"selected":""}>${esc((dict.choices&&dict.choices[c])||c)}</option>`).join("")}</select>`}
   </div>`).join("")+
   `<div class="setting"><div><strong>${esc(uiText("localProbeTitle"))}</strong>
   <div class="hint">${esc(uiText("localProbeHint"))}</div>
   <div class="hint" id="local-probe-result" role="status"></div></div>
   <button type="button" id="local-probe">${esc(uiText("localProbeTitle"))}</button>
   </div>`;
  restoreFocus(savedFocus);
}
renderSettings();
document.addEventListener("click",async e=>{
  if(!e.target.closest||!e.target.closest("#local-probe"))return;
  const out=$("#local-probe-result");
  if(out)out.textContent="Checking the local model server...";
  try{
    const data=await api("/api/local-model/probe",{});
    if(out)out.textContent=data.label+
      (data.models&&data.models.length
        ?" Models listed: "+data.models.join(", "):"")+
      (data.error?" "+data.error:"");
  }catch(err){
    if(out)out.textContent="Connect to the local app first, "+
      "then check again. ("+err.message+")";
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
async function api(path,body,token,timeoutMs){
  const ctrl=new AbortController();
  const timer=setTimeout(()=>ctrl.abort(),timeoutMs||5000);
  try{
    const r=await fetch(path,{method:body?"POST":"GET",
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
        Math.round((timeoutMs||5000)/1000)+" seconds");
      timeoutError.timeout=true;
      throw timeoutError;}
    throw e;
  }finally{clearTimeout(timer);}}
function validatedSettings(health,data){
  if(!health||health.ok!==true||
     health.app!=="NeuGI MotherShip"||
     typeof health.version!=="string"||!health.version)
    throw new Error("local app health check is not ok");
  if(!data||!Array.isArray(data.cards)||
     !Array.isArray(data.vault_keys)||
     !data.vault_keys.every(k=>typeof k==="string")||
     new Set(data.vault_keys).size!==data.vault_keys.length)
    throw new Error("malformed settings response; nothing applied");
  const next={};const seen=new Set();
  for(const card of data.cards){
    if(!card||typeof card.key!=="string"||seen.has(card.key))
      throw new Error("malformed settings response; nothing applied");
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
    if(!ok)throw new Error(
      "settings value for "+card.key+" is not a valid choice; "+
      "nothing applied");
    next[card.key]=Array.isArray(v)?[...v]:v;}
  for(const spec of SETTINGS)
    if(!(spec.key in next))
      throw new Error("settings response is missing "+spec.key+
        "; nothing applied");
  const connectors={};
  if(data.connectors!==undefined){
    if(!Array.isArray(data.connectors))
      throw new Error("malformed connector response; nothing applied");
    for(const card of data.connectors){
      if(!card||typeof card.name!=="string"||
         typeof card.enabled!=="boolean"||
         card.name in connectors)
        throw new Error("malformed connector response; nothing applied");
      const strArr=v=>v===undefined?undefined:
        (Array.isArray(v)&&v.every(x=>typeof x==="string")
         ?[...v]:null);
      const scopes=strArr(card.scopes),hosts=strArr(card.hosts),
        setup=strArr(card.setup),
        grantedScopes=strArr(card.granted_scopes);
      if(scopes===null||hosts===null||setup===null||
         grantedScopes===null)
        throw new Error("malformed connector consent fields; "+
          "nothing applied");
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
        throw new Error("connector response is missing "+
          spec.name+"; nothing applied");}
  let channels=null;
  if(data.channels!==undefined){
    const tg=data.channels&&data.channels.telegram;
    if(!tg||typeof tg.enabled!=="boolean"||
       typeof tg.label!=="string")
      throw new Error("malformed channel response; "+
        "nothing applied");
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
  const chatBadge=$("#chat-mode-badge");
  if(chatBadge)chatBadge.textContent=uiText(chatBadgeKey);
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
  const chatBadge=$("#chat-mode-badge");
  if(chatBadge)chatBadge.textContent=uiText(chatBadgeKey);
  if(typeof setProofBadge==="function")setProofBadge(0);
  if(typeof renderMcpPreview==="function")
    renderMcpPreview();
  if(typeof renderEgressPreview==="function")
    renderEgressPreview();
  if(typeof renderSkillsPreview==="function")
    renderSkillsPreview();}
async function refreshConnectedState(){
  const health=await api("/api/health",null);
  const data=await api("/api/settings",null);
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
    const badge=$("#chat-mode-badge");
    if(badge&&health.chat){chatBadgeKey=
      health.chat.mode==="live"?"chatBadgeLive":"chatBadgeDummy";
      badge.textContent=uiText(chatBadgeKey);}}
  catch(err){/* persona display is cosmetic; chat still works */}
  loadComposerState().catch(()=>{});
  loadProjects().catch(err=>toast(
    "Projects unavailable: "+err.message));
  loadMcpServers().catch(()=>{});
  loadEgress().catch(()=>{});
  loadSkills().catch(()=>{});
  loadReview().catch(()=>{});
  loadApprovalRules().catch(()=>{});
  loadApprovalHistory().catch(()=>{});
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
    const health=await api("/api/health",null,candidate);
    const data=await api("/api/settings",null,candidate);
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
async function exchangeConnectCode(code){
  /* Trade the single-use code for the token, then connect.
     A refused code (replayed/expired) changes nothing: a
     token this tab already holds stays untouched. */
  try{
    const r=await fetch("/api/connect/exchange",{method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({code:code})});
    const data=await r.json().catch(()=>({}));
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
      throw new Error("server did not confirm the save");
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
const ROLE_INFO=[["Planner","Breaks goals into steps"],
 ["Reviewer","Checks every claim against proof"],
 ["Critic","Argues the other side"],
 ["Executor","Applies approved diffs only"]];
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
function relTime(sec){if(!sec)return", ";const d=Math.max(0,Math.floor(Date.now()/1000-sec));return d<5?"just now":d<60?d+"s ago":d<3600?Math.floor(d/60)+"m ago":new Date(sec*1000).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"});}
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
c[2].textContent="last activity "+(uiTrack.last?relTime(uiTrack.last):", ");
c[3].textContent=uiTrack.costN?"cost $"+(uiTrack.costSum<0.01?
uiTrack.costSum.toFixed(4):uiTrack.costSum.toFixed(2))+" · "+
uiTrack.costN+" of "+uiTrack.seen+" reported":"cost: not reported";
c[4].textContent=uiTrack.spanN?"span time "+uiTrack.spanSum.toFixed(1)+
"s · "+uiTrack.spanN+" of "+uiTrack.seen+" reported":"span time: not reported";}
function roleMetaText(name,mode){
if(mode!=="live")return"sample";
const n=uiTrack.counts[name]||0;
if(!n&&!uiTrack.lastAt[name])return"no recorded activity yet";
return n+" recorded event"+(n===1?"":"s")+" · last "+
relTime(uiTrack.lastAt[name]);}
document.addEventListener("visibilitychange",()=>document.body.classList.toggle("tab-hidden",document.hidden));
function renderWizardGranted(){
  const box=$("#wizard-granted");if(!box)return;
  if(!localConnected){
    box.innerHTML=`<p class="hint">Preview: granted scopes, none. `+
     `Nothing is enabled, stored, or granted in preview mode.</p>`;
    return;}
  const rows=Object.keys(connectorServer).sort().map(name=>{
    const srv=connectorServer[name];
    const granted=Array.isArray(srv.granted_scopes)
      ?srv.granted_scopes.join(", ")||"none"
      :"not reported by the server payload";
    return `<div class="setting"><div><strong>${esc(srv.label||name)}</strong>`+
     `<div class="hint">${srv.enabled?"Enabled":"Off"} · `+
     `Granted scopes: ${esc(granted)} · Provider hosts: `+
     `${esc((srv.hosts||[]).join(", ")||"none (local only)")}</div></div>`+
     `<span class="badge ${srv.enabled?"on":""}">${srv.enabled?"granted":"not granted"}</span></div>`;});
  box.innerHTML=rows.join("")||
    `<p class="hint">No connectors reported by the server.</p>`;}
function patchRoles(roles,mode){
uiTrack.mode=mode;
const grid=$("#role-cards");
for(const r of roles){
let card=grid.querySelector('[data-role="'+CSS.escape(r.name)+'"]');
if(!card){
card=mk("div","card role-card");card.style.margin="0";
card.dataset.role=r.name;
const info=ROLE_INFO.find(x=>x[0]===r.name)||[r.name,""];
card.innerHTML=`<h3><span class="role-dot" aria-hidden="true"></span>`+
`${esc(r.name)}</h3><p class="hint">${esc(info[1])}</p>`+
`<p class="role-meta"><span class="status-chip" data-chip></span>`+
`<span data-role-meta></span></p>`+
`<p class="hint" data-role-last></p>`;
grid.appendChild(card);}
const key=statusKey(r.status);
card.dataset.status=key;
const chip=card.querySelector("[data-chip]");
if(chip.textContent!==String(r.status))chip.textContent=r.status;
chip.dataset.status=key;
card.querySelector("[data-role-meta]").textContent=
roleMetaText(r.name,mode);
card.querySelector("[data-role-last]").textContent=mode==="live"
?"Last recorded activity: "+(r.last_summary||"none")
:"Sample data, connect for real role activity.";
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
const keys=entries.map(e=>e.key).join("\n");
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
`<button data-board="${esc(i)}">See proof</button></div>`).join("")
:`<p class="hint">No blackboard entries yet. Enable a `+
`connector or save a setting and it appears here with its `+
`verbatim evidence.</p>`;}
function showEvidence(entry,btn){
const panel=$("#evidence-panel");
$$("#blackboard .setting").forEach(r=>r.removeAttribute("aria-current"));
if(btn){const row=btn.closest(".setting");
if(row)row.setAttribute("aria-current","true");}
panel.textContent=entry.evidence+"\n, source: "+
(entry.source||"unknown")+
(localConnected?" (loopback-proven; live held)"
:" (sample, not live)");
if(!reducedMotion()&&panel.animate)panel.animate([{opacity:0},{opacity:1}],{duration:120});}
function evBodyText(e){
const bits=["Recorded action","kind: "+e.kind,
"attribution: "+e.role,"seq #"+e.seq];
if(e.tool&&typeof e.tool.name==="string")
bits.push("tool: "+e.tool.name+
(e.tool.scope?" · scope "+e.tool.scope:"")+
(e.tool.status?" · "+e.tool.status:""));
if(e.usage&&Number.isFinite(e.usage.cost_usd))
bits.push("cost: $"+e.usage.cost_usd);
if(Number.isFinite(e.started_at)&&Number.isFinite(e.ended_at))
bits.push("span time: "+
(e.ended_at-e.started_at).toFixed(1)+"s");
const hit=liveBoard.find(b=>e.summary&&
(e.summary.includes(b.key)||b.key.includes(e.kind)));
if(hit)bits.push("proof: "+hit.key+" (See proof)");
return bits.join(" · ");}
function renderEvents(events){
const list=$("#event-stream");
if(!events.length&&!list.querySelector("li.ev")){
if(!list.children.length)
list.innerHTML=`<li class="hint">No server events yet. `+
`Save a setting, enable a connector, or request an `+
`approval card and the real event appears here in order.</li>`;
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
:" · recorded attribution");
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
const gap=at-uiTrack.prevAt,g=mk("span","ev-gap","+"+(gap<60?gap+"s":gap<3600?Math.floor(gap/60)+"m":Math.floor(gap/3600)+"h")+" gap");
setLabel(g,gap+"s after previous event (gap, not work time)",
gap+"s gap, not work time");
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
if(chip&&wasIdle)chip.textContent="active, just recorded";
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
events.length+" new recorded events";
if(nearBottom){list.scrollTop=list.scrollHeight;
$("#new-events").hidden=true;}
else $("#new-events").hidden=false;
patchRollup();}
/* One diff renderer for every approval surface (decision
   card, Proof review list, approval history): +/- counts,
   truncation and BOM flags, escaped unified diff. */
function diffDetailsHtml(fw){
if(!fw||typeof fw.diff!=="string")return "";
return `<details open><summary>Diff: `+
`${esc(fw.is_new?"new file":"existing file")} `+
`+${esc(fw.additions)} -${esc(fw.deletions)} lines`+
(fw.unchanged?" (unchanged)":"")+
(fw.diff_truncated?", diff truncated for display":"")+
(fw.existing_bom?", existing file has a BOM the proposal does not":"")+
`</summary><pre class="diff">${esc(fw.diff||"(no line changes)")}</pre></details>`;}
/* MCP call summary on the approval card: tool name plus
   argument/descriptor hashes, never argument values. */
function mcpCallHtml(mc){
if(!mc)return "";
return `<p class="hint">MCP tool ${esc(mc.tool||"")} on `+
`${esc(mc.server_id||"")} (risk ${esc(mc.risk||"")}), `+
`arguments sha256 ${esc(String(mc.arguments_hash||"").slice(0,16))}..., `+
`descriptor sha256 ${esc(String(mc.descriptor_hash||"").slice(0,16))}...</p>`;}
/* One Proof summary: exact call, outcome state, evidenced
   requirements and the hash-chained ledger size. */
function proofSummaryHtml(d){
if(!d||!d.call_hash)return "";
const reqs=Array.isArray(d.requirements)?d.requirements:[];
const ledger=Array.isArray(d.proof_ledger)?d.proof_ledger:[];
return `Exact call ${esc(String(d.call_hash).slice(0,12))}`+
` · outcome <strong>${esc(d.outcome_state||"pending")}</strong>`+
(reqs.length?` · Proof ${reqs.filter(r=>r.satisfied).length}`+
`/${reqs.length} requirements evidenced`:"")+
(ledger.length?` · ledger ${ledger.length} entr`+
`${ledger.length===1?"y":"ies"} · head `+
`${esc(String(ledger[ledger.length-1].hash||"").slice(0,12))}`:"")+
(d.agent_result&&d.agent_result.error
?` · ${esc(d.agent_result.error)}`:"");}
function decisionCardHtml(d,mode){
const left=Math.max(0,(d.expires_at||0)-
Math.floor(Date.now()/1000));
return `<div class="card" style="margin:12px 0" `+
`data-decision="${esc(d.id)}" data-expires="${esc(d.expires_at||0)}" `+
`data-created="${esc(d.created_at||0)}"><h3>${esc(d.action)} `+
`<span class="badge">${esc(mode==="live"?"single-use":"sample simulation")}</span></h3>`+
`<p>Detail: ${esc(d.detail)}<br><span class="badge ${/send|spending|public|write|delete/i.test(d.scope||"")?"scope-risk":"scope-read"}">scope: ${esc(d.scope)}</span><br>`+
`Status: <strong>${esc(d.status)}</strong>`+
(d.status==="pending"
?` · <span data-ttl-text>expires in ${esc(Math.floor(left/60))}:`+
`${esc(String(left%60).padStart(2,"0"))}</span>`:"")+
`</p>`+(d.status==="pending"
?`<div class="ttl${left<60?" low":""}" aria-hidden="true">`+
`<i style="--ttl:${Math.max(0,Math.min(1,left/Math.max(1,(d.expires_at||0)-(d.created_at||(d.expires_at||0)-300)))).toFixed(3)}"></i></div>`:"")+
`<p class="hint">${esc(d.effect||"")}</p>`+
(d.call_hash?`<p class="hint">${proofSummaryHtml(d)}</p>`:"")+
diffDetailsHtml(d.file_write)+mcpCallHtml(d.mcp_call)+
(d.plan&&Array.isArray(d.plan.lines)
?`<div class="plan-lines"><p class="hint">Frozen plan `+
`v${esc(d.plan.version)} · hash `+
`${esc(String(d.plan.hash||"").slice(0,12))}`+
(d.plan.annotation_hash?` · annotations `+
`${esc(String(d.plan.annotation_hash).slice(0,12))}`:"")+
`</p>`+d.plan.lines.map((line,i)=>{
const note=(d.plan.annotations||[]).find(a=>a.line===i+1);
return `<div class="plan-line"><span>${i+1}. `+
`${esc(line)}</span>`+(d.status==="pending"
?`<textarea data-plan-line="${i+1}" rows="1" `+
`maxlength="500" aria-label="Comment on plan line ${i+1}" `+
`placeholder="Comment on this line">${esc(note?note.comment:"")}</textarea>`
:(note?`<span class="hint"> — ${esc(note.comment)}</span>`:""))+
`</div>`;}).join("")+(d.status==="pending"
?`<div class="row"><button type="button" class="icon-btn" `+
`data-plan-annotate="${esc(d.id)}" aria-label="Save plan comments" `+
`data-tip="Save per-line plan comments (card stays pending)">`+
`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>`+
`<span class="sr-only">Save plan comments</span></button></div>`:"")+
`</div>`:"")+
(d.status==="pending"
?`<div class="row"><button class="primary" `+
`data-decision-approve="${esc(d.id)}">Approve once</button>`+
(d.always_allowable?`<button data-decision-always="`+
`${esc(d.id)}">Always allow</button>`:"")+
`<button data-decision-reject="${esc(d.id)}">Reject</button></div>`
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
c.querySelector("[data-ttl-text]").textContent="expires in "+
Math.floor(left/60)+":"+String(left%60).padStart(2,"0");
const bar=c.querySelector(".ttl");
if(bar){bar.classList.toggle("low",left<60);
bar.firstElementChild.style.setProperty("--ttl",
Math.max(0,Math.min(1,left/Math.max(1,exp-cre))).toFixed(3));}}}
function renderDecisions(list,mode){
uiTrack.pending=list.filter(d=>d.status==="pending").length;
const box=$("#decision-list");
const ids=list.map(d=>[d.id,d.status,d.scope,
  d.always_allowable?"1":"0",
  d.plan?d.plan.version_hash:""].join(":")).join("\n");
if(box.dataset.ids===ids&&list.length){
for(const d of list){
const card=box.querySelector(
'[data-decision="'+CSS.escape(d.id)+'"]');
if(card){card.dataset.expires=d.expires_at||0;
card.dataset.created=d.created_at||0;}}
}else{
box.dataset.ids=ids;
box.innerHTML=list.length
?list.map(d=>decisionCardHtml(d,mode)).join("")
:`<p class="hint">No pending approval cards.</p>`;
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
    throw new Error("malformed live state; nothing applied");
  for(const r of data.roles)
    if(!ROLE_INFO.some(x=>x[0]===r.name)||
       typeof r.status!=="string")
      throw new Error("malformed role state; nothing applied");
  for(const e of data.blackboard)
    if(!e||typeof e.key!=="string"||typeof e.value!=="string"||
       typeof e.evidence!=="string")
      throw new Error("malformed blackboard; nothing applied");
  for(const d of data.decisions)
    if(!d||typeof d.id!=="string"||typeof d.action!=="string"||
       typeof d.scope!=="string"||d.status!=="pending")
      throw new Error("malformed approval card; nothing applied");
  return data;}
async function refreshLiveState(){
  const data=validatedLiveState(await api("/api/state",null));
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
  renderDecisions(data.decisions,"live");
  return data;}
async function pollLive(){
  if(!localConnected)return;
  try{
    const data=await api("/api/events?since="+liveSeq,null);
    if(!data||!Array.isArray(data.events)||
       !Number.isInteger(data.seq))
      throw new Error("malformed event stream");
    liveDelay=2000;
    if(data.events.length){
      liveSeq=data.seq;
      renderEvents(data.events);
      await refreshLiveState();
      // A settings/connector event may have changed cards too.
      await refreshConnectedState().catch(()=>{});
    }else{liveSeq=Math.max(liveSeq,data.seq);
      // Periodic state refresh so approval-card expiry and
      // countdowns never go stale between events.
      pollCount+=1;
      if(pollCount%5===0)await refreshApprovals();}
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
  if(e.target.closest("#float-open-approvals"))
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
    if(localConnected){
      try{
        const r=await api("/api/decisions/resolve",
          {id:id,verdict:verdict});
        toast("Approval card "+r.status+
          (verdict==="always"?" and remembered.": " once.")+
          " Outcome: "+(r.outcome_state||r.status)+
          (r.agent_result&&r.agent_result.error
            ?". "+r.agent_result.error:"."));
        await refreshApprovals();loadReview().catch(()=>{});
      }catch(err){toast(uiText("cardNotResolved",
        {error:err.message+" (cards work once and expire)"}));
        refreshApprovals().catch(()=>{});}
    }else{
      const d=demoDecisions.find(x=>x.id===id);
      if(d&&d.status==="pending"){
        d.status=verdict==="reject"?"rejected":"approved";
        toast("Sample simulation: card "+d.status+" once on "+
          "this page only. Nothing was sent or executed.");}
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
      effect:"Sample simulation: approving records nothing "+
        "outside this page; no live action exists here."});
    renderDecisions(demoDecisions.filter(
      d=>d.status==="pending"),"demo");
    toast(uiText("sampleCardCreated"));}});
$("#demo-run").addEventListener("click",()=>{
  if(simulationTimer)return;
  const order=["Planner","Reviewer","Critic","Executor"];
  let step=0;
  $("#run-state").textContent="Local simulation running "+
    "(sample only, not a real run, no server or model "+
    "involved).";
  const tick=()=>{
    renderRoles(ROLE_INFO.map(([name])=>({name:name,
      status:name===order[step]?"simulating (sample)":"idle",
      last_summary:""})),localConnected?"live":"demo");
    step+=1;
    if(step>order.length){
      clearInterval(simulationTimer);simulationTimer=null;
      $("#run-state").textContent="Local simulation finished "+
        "(sample only). Run: idle, no real run happened.";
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
  if(lane&&mode)lane.textContent=mode.value==="discuss"
    ?"DISKUSI":mode.value.toUpperCase();}
$("#composer-mode").addEventListener("change",syncComposerLane);
function renderAttachments(){
  const box=$("#composer-attachments");if(!box)return;
  box.innerHTML=composerAttachments.map((a,i)=>
    `<span class="badge">${esc(a.name)} (${a.text.length} chars) `+
    `<button type="button" data-attach-remove="${esc(i)}" `+
    `aria-label="Remove ${esc(a.name)}" `+
    `data-tip="Remove attachment">Remove</button></span>`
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
      toast("Attach refused: "+file.name+" is not a text file. "+
        "PDF/image attach is not wired yet.");continue;}
    const text=await file.text().catch(()=>"");
    if(!text.trim()){
      toast("Attach refused: "+file.name+" is empty or "+
        "unreadable as text.");continue;}
    if(text.length>16000){
      toast("Attach refused: "+file.name+" is "+text.length+
        " chars, over the 16000 char per-file cap.");continue;}
    const total=composerAttachments.reduce(
      (n,a)=>n+a.text.length,0)+text.length;
    if(total>32000){
      toast("Attach refused: attachments would total "+total+
        " chars, over the 32000 char cap.");continue;}
    composerAttachments.push({name:file.name,text:text});}
  renderAttachments();
  if(composerAttachments.length)toast(
    composerAttachments.length+" text attachment(s) ready; "+
    "they are sent as fenced data with the next message.");});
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
      `<div class="msg" data-still-demo>Noted. Connect the `+
      `local app to chat for real.<div class="proof">`+
      `Preview reply, local only, nothing sent.</div></div>`);
      renderFollowupChips();
      window.scrollTo(0,document.body.scrollHeight);},350);
    return false;}
  chatInFlight=true;syncVoicePill();refreshComposer();
  try{
    const ok=await streamChat(text,sentAttachments,mode);
    if(ok){
      composerAttachments=composerAttachments.filter(
        a=>!sentAttachments.includes(a));
      renderAttachments();}
    else if(!input.value.trim())input.value=text;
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
    refreshProofBadge()]);}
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
    `${esc(r.risk||"")} · ${esc(r.mode||"")}</span><div class="hint">rule `+
    `${esc(r.id)}${r.expires_at?" · expires "+
      esc(new Date(r.expires_at*1000).toLocaleString())
      :" · no expiry"}</div></div>`+
    `<button type="button" data-rule-revoke="${esc(r.id)}">`+
    `Revoke</button></div>`).join("");}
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
    `${esc(d.detail||"")} · card ${esc(d.id)} · `+
    `${esc(new Date(d.created_at*1000).toLocaleString())}`+
    (d.call_hash?` · ${proofSummaryHtml(d)}`:"")+
    `</div>`+diffDetailsHtml(d.file_write)+mcpCallHtml(d.mcp_call)+mcpCallHtml(d.mcp_call)+
    (d.outcome_state==="uncertain"
    ?`<div class="hint">Outcome uncertain: this card is `+
    `spent and cannot replay. Reconcile it with evidence `+
    `of what actually happened.</div><div class="row">`+
    `<button data-reconcile="succeeded" `+
    `data-card="${esc(d.id)}">Reconcile: it succeeded`+
    `</button><button data-reconcile="failed" `+
    `data-card="${esc(d.id)}">Reconcile: it failed`+
    `</button></div>`:"")+
    `</div></div>`).join("");}
$("#approval-history-refresh").addEventListener("click",()=>{
  if(!localConnected){toast(
    uiText("previewLoadHistory"));
    return;}
  loadApprovalHistory().then(()=>toast(uiText("historyRefreshed")))
    .catch(err=>toast(uiText("historyNotLoaded",{error:err.message})));});
document.addEventListener("click",async e=>{
  const rec=e.target.closest("[data-reconcile]");
  if(rec){
    const evidence=window.prompt(
      "Evidence of what actually happened (required):","");
    if(!evidence||!evidence.trim())return;
    rec.disabled=true;
    try{
      await api("/api/decisions/reconcile",
        {id:rec.dataset.card,outcome:rec.dataset.reconcile,
         evidence:evidence.trim()});
      toast("Uncertain outcome reconciled as "+
        rec.dataset.reconcile+".");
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
    span.textContent=ok?"Copied":"Copy failed";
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
    isProposal?"File proposal: "+path+" (not saved yet)"
      :(lang||"code")));
  head.appendChild(makeCopyButton("md-copy","Copy",
    isProposal?"Copy proposed file content":"Copy code",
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
  const title=mdEl("strong","",card.action||"Approval card");
  const detail=mdEl("div","hint",
    (card.detail||"")+" "+(card.effect||label||""));
  const status=mdEl("div","proof",
    "Approval card "+card.id+" · "+card.status+
    " · single-use"+
    (card.project_name
      ?" · project "+card.project_name:""));
  const row=mdEl("div","row");
  const isBrowser=card.scope==="browser:external"&&
    browserTool&&browserTool.action;
  const approve=mdEl("button","primary",
    isBrowser?"Approve browser action"
    :card.scope==="workspace:file-write"
      ?"Approve once and write"
    :card.scope==="mcp:tool-call"
      ?"Approve once and run":"Approve once");
  approve.type="button";
  const reject=mdEl("button","","Reject");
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
          ?"Browser action ran: "+browserTool.name+
            (result.url?" on "+result.url:"")+
            (result.title?" ("+result.title+")":"")+
            ". Ask in chat to continue from here."
          :"Approved, outcome "+r.outcome_state+": "+
            (result.error||"see Proof");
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
            ?"Still held for approval; nothing ran."
            :"Browser action ran: "+browserTool.name+
              (out.url?" on "+out.url:"")+
              (out.title?" ("+out.title+")":"")+
              ". Ask in chat to continue from here.";
        }catch(err2){
          status.textContent="Approved, but the browser "+
            "action failed: "+err2.message;}
        toast(status.textContent);
        if(typeof refreshApprovals==="function")
          refreshApprovals().catch(()=>{});
        if(typeof loadReview==="function")
          loadReview().catch(()=>{});
        return;}
      status.textContent=result.saved
        ?"Written: "+result.path+" ("+result.size+
          " bytes, sha256 "+
          String(result.sha256||"").slice(0,12)+
          "...) · recorded in Proof"
        :result.error
          ?"Not written: "+result.error
          :"Approval card "+r.status+"; nothing written";
      toast(status.textContent);
      if(typeof refreshApprovals==="function")
        refreshApprovals().catch(()=>{});
      if(typeof loadReview==="function")
        loadReview().catch(()=>{});
    }catch(err){
      approve.disabled=false;reject.disabled=false;
      toast("Card not resolved: "+err.message);}}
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
    det.appendChild(mdEl("summary","",
      "Diff: "+(fw.is_new?"new file":"existing file")+
      " +"+fw.additions+" -"+fw.deletions+" lines"+
      (fw.unchanged?" (unchanged)":"")+
      (fw.diff_truncated
        ?" (diff truncated for display; approval still "+
         "writes exactly the proposed content)":"")+
      (fw.existing_bom
        ?" (existing file has a BOM the proposal "+
         "does not)":"")));
    det.appendChild(mdEl("pre","diff",
      fw.diff||"(no line changes)"));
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
  box.appendChild(mdEl("strong","",
    "Write file "+(event.path||"proposed path")));
  box.appendChild(mdEl("div","hint",
    (event.reason||"No approval card could be created.")+
    " Nothing was written."));
  const row=mdEl("div","row");
  const approve=mdEl("button","primary",
    "Approve once and write");
  approve.type="button";approve.disabled=true;
  approve.setAttribute("aria-disabled","true");
  setLabel(approve,event.reason||"Unavailable",
    event.reason||"Unavailable");
  const reject=mdEl("button","","Reject");
  reject.type="button";reject.disabled=true;
  row.appendChild(approve);row.appendChild(reject);
  box.appendChild(row);
  box.appendChild(mdEl("div","proof",
    "No approval card · action unavailable · "+
    "nothing written"));
  log.appendChild(box);
  window.scrollTo(0,document.body.scrollHeight);}
async function streamChat(text,sentAttachments,mode){
  const log=$("#chat-log");
  const bubble=mdEl("div","msg msg-assistant streaming");
  /* Thoughts panel: only ever shown when the server really
     sends thought events; never fabricated. Open/closed
     preference persists across replies. */
  const thoughts=mdEl("details","thoughts");
  thoughts.hidden=true;
  const summary=mdEl("summary","thoughts-summary");
  summary.appendChild(mdEl("span","thoughts-label","Thoughts"));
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
  proof.textContent="Thinking…";
  const copyAnswer=makeCopyButton("msg-copy","Copy",
    "Copy whole answer",()=>answer);
  copyAnswer.hidden=true;
  foot.appendChild(proof);foot.appendChild(copyAnswer);
  bubble.appendChild(thoughts);bubble.appendChild(body);
  bubble.appendChild(foot);
  log.appendChild(bubble);
  requestAnimationFrame(()=>{thoughtsInit=false;});
  let answer="",thoughtText="",recalled=0;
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
    if(thoughtText){
      const end=thoughtEndAt||performance.now();
      thoughtsMeta.textContent="Thought for "+
        fmtElapsed(end-(thoughtStartAt||startedAt));}}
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
    proof.textContent=(firstTokenAt?"Streaming… ":"Thinking… ")+
      elapsed;
    if(thoughtText&&!firstTokenAt)
      thoughtsMeta.textContent="Thinking… "+elapsed;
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
        history:chatHistory.slice(-20),
        model:$("#composer-model").value,
        effort:$("#composer-effort").value,
        composer_mode:mode||$("#composer-mode").value,
        attachments:sentAttachments||[]})});
    if(!r.ok){const d=await r.json().catch(()=>({}));
      throw new Error(d.error||("Chat failed (HTTP "+
        r.status+"). Try again."));}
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
          if(!thoughtText){
            thoughtStartAt=performance.now();
            thoughts.hidden=false;}
          thoughtText+=String(event.text||"");
          thoughtsBody.textContent=thoughtText;
          if(thoughts.open)
            thoughtsBody.scrollTop=thoughtsBody.scrollHeight;
          if(!firstTokenAt)thoughtsMeta.textContent=
            "Thinking… "+
            fmtElapsed(performance.now()-startedAt);}
        else if(event.type==="token"){
          if(!firstTokenAt){
            firstTokenAt=performance.now();
            if(thoughtText&&!thoughtEndAt)
              thoughtEndAt=firstTokenAt;
            proof.textContent="Streaming… "+
              fmtElapsed(firstTokenAt-startedAt);}
          answer+=event.text;scheduleReveal();}
        else if(event.type==="retry"){
          proof.textContent="Empty reply from the model; "+
            "retrying once automatically with a bigger "+
            "output budget (max "+(event.max_tokens||"")+
            " tokens)…";}
        else if(event.type==="recall"){
          recalled=event.memories.length;}
        else if(event.type==="done"){
          doneReceived=true;
          if(thoughtText&&!thoughtEndAt)
            thoughtEndAt=performance.now();
          const comp=event.composer||{};
          const full=event.label+" · recalled "+
            recalled+" memories · first token "+
            Math.round(event.first_token_ms)+" ms · "+
            event.persona_name+" · model "+(comp.model||"")+
            " · effort "+(comp.effort||"")+" (max "+
            (comp.max_tokens||"")+" tokens) · mode "+
            (comp.composer_mode||"")+
            ((comp.attachments||[]).length
              ?" · attached "+comp.attachments.join(", "):"");
          proof.textContent=event.label+" · recalled "+
            recalled+" · first token "+
            Math.round(event.first_token_ms)+" ms"+
            (event.empty_reply_retries
              ?" · empty reply retried once automatically"
              :"")+
            (event.truncated
              ?" · reply truncated at the output limit":"")+
            (event.surfaced_reasoning
              ?" · no final answer; reasoning shown instead"
              :"");
          proof.setAttribute("aria-label",full);
          const badge=$("#chat-mode-badge");
          if(badge){chatBadgeKey=event.mode==="live"
            ?"chatBadgeLive":event.mode==="drone"
            ?"chatBadgeDrone":"chatBadgeDummy";
            badge.textContent=uiText(chatBadgeKey);}}
        else if(event.type==="tool"){
          proof.textContent="Browser tool "+event.tool+
            ": "+event.status+
            (event.error?" ("+event.error+")":"");}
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
        errorShown=true;body.textContent="(stopped)";}
      proof.textContent="Stopped by you.";
      proof.setAttribute("aria-label",
        "Stopped by you. The partial reply above is all "+
        "that arrived. A live call that already started "+
        "may still finish on your key.");
    }else{
      if(!answer){
        errorShown=true;
        body.replaceChildren();
        body.textContent=err.message||
          "Chat failed. Check the local app is running, then retry.";}
      proof.textContent="Nothing was charged.";}}
  finally{chatAbort=null;}
  streamEnded=true;
  if(thoughtText&&!thoughtEndAt)thoughtEndAt=performance.now();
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
  return doneReceived&&!errorShown;}
$("#composer").addEventListener("submit",e=>{
  e.preventDefault();submitComposer("send");});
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
  box.innerHTML=`<p class="hint">Provenance: source `+
   `${esc(memory.source||"user")} · v${esc(memory.version)}`+
   (memory.relation?` · ${esc(memory.relation)} `+
    `${esc(memory.related_id||"")}`:"")+
   ` <button type="button" class="icon-btn" `+
   `data-memory-why="${esc(memory.id)}" `+
   `aria-label="Why is this remembered" `+
   `data-tip="Why is this remembered (source, version, validity)">`+
   `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.4 2.3c-.6.3-.9.7-.9 1.7"/><path d="M12 17h.01"/></svg>`+
   `<span class="sr-only">Why</span></button></p>`+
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
        ?`Recorded from ${esc(m.source)}, version `+
         `${esc(m.version)}, valid from `+
         `${esc(m.valid_from?new Date(m.valid_from*1000).toLocaleString():"unknown")}`+
         (m.valid_until?` until `+
          `${esc(new Date(m.valid_until*1000).toLocaleString())}`:"")+
         (m.relation?`, ${esc(m.relation)} `+
          `${esc(m.related_id||"")}`:"")+
         `. Chain: `+(m.chain||[]).map(c=>
          `${esc(c.id)} v${esc(c.version==null?"?":c.version)}`).join(" → ")
        :`No provenance recorded for this memory `+
         `(saved while the experimental feature was off).`)+
       `</p>`;
    }catch(err){toast("Memory not explained: "+err.message);}
    return;}
  const ann=e.target.closest("[data-plan-annotate]");
  if(ann){
    const card=ann.closest("[data-decision]")||
      ann.closest("[data-review-item]");
    const notes=card?$$("[data-plan-line]",card)
      .filter(t=>t.value.trim())
      .map(t=>({line:Number(t.dataset.planLine),
        comment:t.value.trim()})):[];
    if(!notes.length){toast(
      "Write a comment on at least one plan line first.");
      return;}
    ann.disabled=true;
    try{
      const r=await api("/api/decisions/annotate",
        {id:ann.dataset.planAnnotate,annotations:notes});
      toast("Plan comments saved (plan v"+r.plan_version+
        "); the card is still pending your verdict.");
      await refreshApprovals();loadReview().catch(()=>{});
    }catch(err){ann.disabled=false;
      toast("Plan comments not saved: "+err.message);}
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
   `<strong>Review</strong><span class="hint">`+
   `${esc(data.pending_count||0)} pending · `+
   `${items.length} item(s)`+
   (data.workspace_diff_reason?` · diff: `+
    `${esc(data.workspace_diff_reason)}`:"")+`</span>`+
   `<button type="button" class="icon-btn" id="review-refresh" `+
   `aria-label="Refresh review" data-tip="Refresh review">`+
   `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5"/></svg>`+
   `<span class="sr-only">Refresh review</span></button></div>`;
  box.innerHTML=head+(items.length?items.map(item=>{
    const card=item.card||{};
    const plan=card.plan;
    return `<div class="setting" data-review-item="${esc(item.id)}">`+
     `<div><strong>${esc(item.title)}</strong> `+
     `<span class="badge">${esc(item.intent)} · `+
     `${esc(item.status)}</span>`+
     `<div class="hint">${esc(item.detail||"")}`+
     ((item.commands||[]).length?` · cmd: `+
      `${esc(item.commands.join("; "))}`:"")+
     (item.test_evidence?` · evidence: `+
      `${esc(typeof item.test_evidence==="string"
        ?item.test_evidence.slice(0,160)
        :JSON.stringify(item.test_evidence).slice(0,160))}`:"")+
     ` · snapshot ${esc(String(item.snapshot_hash||"").slice(0,12))}`+
     (card.call_hash?`<br>${proofSummaryHtml(card)}`:"")+
     (card.scope==="browser:external"&&
      item.status==="pending"
      ?(card.browser_runnable
        ?`<br>Approving here runs the exact browser `+
         `action once.`
        :`<br>Approving here only authorises; this card `+
         `carries no stored action, so approve it where `+
         `it was raised (chat or drawer) to run it.`):"")+
     `</div>`+diffDetailsHtml(card.file_write)+mcpCallHtml(card.mcp_call)+
     (plan?`<div class="plan-lines">`+plan.lines.map((line,i)=>{
       const note=(plan.annotations||[]).find(a=>a.line===i+1);
       return `<div class="plan-line"><span>${i+1}. `+
        `${esc(line)}</span>`+(item.status==="pending"
        ?`<textarea data-plan-line="${i+1}" rows="1" `+
         `maxlength="500" aria-label="Comment on plan line ${i+1}" `+
         `placeholder="Comment on this line">${esc(note?note.comment:"")}</textarea>`
        :(note?`<span class="hint"> — ${esc(note.comment)}</span>`:""))+
        `</div>`;}).join("")+`</div>`:"")+
     `</div>`+
     (item.kind==="approval"&&item.status==="pending"
      ?`<div class="row">`+
       `<button type="button" class="icon-btn primary" `+
       `data-review-approve="${esc(item.id)}" `+
       `aria-label="Approve once" data-tip="Approve once (single-use card)">`+
       `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12.5l5 5L20 6.5"/></svg>`+
       `<span class="sr-only">Approve once</span></button>`+
       (plan?`<button type="button" class="icon-btn" `+
        `data-plan-annotate="${esc(item.id)}" `+
        `aria-label="Revise plan" data-tip="Revise: save per-line comments, card stays pending">`+
        `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>`+
        `<span class="sr-only">Revise plan</span></button>`:"")+
       `<button type="button" class="icon-btn danger" `+
       `data-review-revise="${esc(item.id)}" `+
       `aria-label="Send back" data-tip="Send back (reject this card)">`+
       `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3"/></svg>`+
       `<span class="sr-only">Send back</span></button></div>`
      :"")+`</div>`;}).join("")
   :`<p class="hint">Nothing to review yet. Approval cards `+
    `and background handoffs will appear here.</p>`);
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
    toast("Approval card "+r.status+" once. Outcome: "+
      (r.outcome_state||r.status)+
      (r.agent_result&&r.agent_result.error
        ?". "+r.agent_result.error:"."));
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
  if(!localConnected){toast(
    "Preview: connect the local app and open a page in the "+
    "browser drawer first; nothing was sent.");return;}
  const url=browserState&&browserState.url;
  if(!browserState||!browserState.running||!url||
     url==="about:blank"){toast(
    "No page open in the browser drawer yet. Start the "+
    "browser, open a page, then ask about it.");return;}
  const view=browserEl("#drawer-view"),
        img=browserEl("#drawer-img");
  const shot=!!(view&&!view.hidden&&img&&
    img.getAttribute("src"));
  const context=chipText().browserAsk+"\n"+
    "[Browser page]\n"+
    "Title: "+(browserState.title||"(untitled)")+"\n"+
    "URL: "+url+"\n"+
    "Screenshot: "+(shot
      ?"captured in the drawer (not attached)"
      :"not captured yet")+"\n"+
    "[/Browser page]\n"+chipText().browserTail;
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
  toast("Page context is in the composer. Review it, then "+
    "Send; nothing was sent yet.");}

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
    list.appendChild(mcpEl("p","hint",
      "No extra tools reported by the app on this computer "+
      "yet (no MCP servers). Add your own below."));return;}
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
      String(s.name||s.id||"unnamed")));
    nameRow.appendChild(mcpEl("span","badge",
      builtin?"Built-in · read-only":"Custom"));
    main.appendChild(nameRow);
    const target=mcpTarget(s);
    const meta=mcpEl("div","mcp-meta",
      [String(s.transport||"stdio"),target,status,
       tools==null?"tools not listed yet"
         :tools+" tool"+(tools===1?"":"s")]
        .filter(Boolean).join(" · "));
    if(target)meta.title=target;
    main.appendChild(meta);
    for(const t of (Array.isArray(s.tools)?s.tools:[])){
      const hash=typeof t.descriptor_hash==="string"
        ?t.descriptor_hash.slice(0,12):"no-hash";
      const pin=String(t.pin_status||"unpinned");
      const line=mcpEl("div","mcp-meta",
        [String(t.name||"tool"),String(t.risk||"write"),
         "sha256:"+hash,pin,
         t.scope_enabled?"scope on":"scope off"]
          .join(" \u00b7 "));
      if(pin==="needs_reapprove")
        line.dataset.tip="Descriptor changed since its pin. "+
          "Review the hash, then re-approve; calls and "+
          "enabling stay blocked until then.";
      const scopeBtn=mcpEl("button","badge",
        t.scope_enabled?"Scope on":"Scope off");
      scopeBtn.type="button";
      scopeBtn.dataset.mcpScope="1";
      scopeBtn.dataset.mcpId=String(s.id);
      scopeBtn.dataset.mcpTool=String(t.name||"");
      scopeBtn.dataset.mcpScopeOn=t.scope_enabled?"1":"0";
      scopeBtn.setAttribute("aria-pressed",
        t.scope_enabled?"true":"false");
      scopeBtn.setAttribute("aria-label",
        (t.scope_enabled?"Disable scope for "
          :"Enable scope for ")+String(t.name||"tool"));
      scopeBtn.dataset.tip=pin!=="pinned"&&!t.scope_enabled
        ?"Pin the descriptor first (enable or re-approve)"
        :"Least-privilege scope for this one tool";
      line.appendChild(document.createTextNode(" "));
      line.appendChild(scopeBtn);
      main.appendChild(line);}
    row.appendChild(main);
    {const actions=mcpEl("div","mcp-actions");
      actions.appendChild(mcpIconButton("test",s,
        "Test "+(s.name||s.id),
        "Test: list tools only, never tools/call"));
      const toggleBtn=mcpIconButton("toggle",s,
        (enabled?"Disable ":"Enable ")+(s.name||s.id),
        enabled?"Disable this server":"Enable this server",
        enabled);
      toggleBtn.dataset.mcpEnabled=enabled?"1":"0";
      actions.appendChild(toggleBtn);
      if(/needs_reapprove/.test(status)||
          (Array.isArray(s.tools)&&s.tools.some(
            t=>t.pin_status==="needs_reapprove")))
        actions.appendChild(mcpIconButton("reapprove",s,
          "Re-approve changed descriptors for "+(s.name||s.id),
          "Re-approve: pin the reviewed descriptor hashes; "+
          "server stays disabled until you enable it"));
      if(!builtin)actions.appendChild(mcpIconButton("remove",s,
        "Remove "+(s.name||s.id),
        "Remove this custom server"));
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
  sel.value=activeId||"";
  const connected=localConnected===true;
  sel.disabled=!connected||!projectList.length;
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
  if(view&&view.error)
    toast(uiText("projectError",{error:view.error}));}
async function loadProjects(){
  if(!localConnected){renderProjects(null);return;}
  const view=await api("/api/projects",null);
  renderProjects(view);}
function reloadIdeFrame(){
  const frame=$("#ide-frame");
  if(frame&&frame.getAttribute("src"))
    frame.src=frame.getAttribute("src");}
async function switchProject(id){
  if(!id)return;
  const sel=$("#project-switcher");
  if(sel)sel.disabled=true;
  try{
    const view=await api("/api/projects/switch",{id:id});
    renderProjects(view);
    reloadIdeFrame();
    refreshLiveState().catch(()=>{});
    toast(uiText("projectSwitched",
      {name:view.active?view.active.name:id}));
  }catch(err){
    toast(uiText("projectSwitchFailed",{error:err.message}));
    loadProjects().catch(()=>{});}}
function setProjectPopover(open,focus){
  const pop=$("#project-popover");
  const btn=$("#project-add-open");
  if(!pop)return;
  pop.hidden=!open;
  if(btn)btn.setAttribute("aria-expanded",String(open));
  if(open){
    const err=$("#project-error");
    if(err)err.hidden=true;
    if(focus)$("#project-path").focus();}
  else if(focus&&btn)btn.focus();}
async function addProject(){
  const pathEl=$("#project-path");
  const nameEl=$("#project-name");
  const errEl=$("#project-error");
  const btn=$("#project-add");
  btn.disabled=true;
  try{
    const view=await api("/api/projects",{
      path:pathEl.value.trim(),
      name:nameEl.value.trim()||undefined});
    renderProjects(view);
    reloadIdeFrame();
    pathEl.value="";nameEl.value="";
    setProjectPopover(false,true);
    toast(uiText("projectAdded"));
  }catch(err){
    if(errEl){errEl.textContent=err.message;
      errEl.hidden=false;}
    toast(uiText("projectAddFailed",{error:err.message}));
  }finally{btn.disabled=false;}}
async function removeActiveProject(){
  const sel=$("#project-switcher");
  const id=sel?sel.value:"";
  const active=projectList.find(p=>p.id===id);
  if(!active)return;
  if(!window.confirm(uiText("projectRemoveConfirm",
      {name:active.name})))
    return;
  try{
    const view=await api("/api/projects/remove",{id:id});
    renderProjects(view);
    reloadIdeFrame();
    refreshLiveState().catch(()=>{});
    toast(uiText("projectRemoved"));
  }catch(err){
    toast(uiText("projectRemoveFailed",{error:err.message}));}}
const projectSwitcherEl=$("#project-switcher");
if(projectSwitcherEl)projectSwitcherEl.addEventListener(
  "change",e=>switchProject(e.target.value));
document.addEventListener("click",e=>{
  if(e.target.closest("#project-add-open")){
    setProjectPopover(
      $("#project-popover").hidden,true);return;}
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
        toast("Extra tool test failed (MCP): "+status+
          ". No tool was called.");
      else{
        const n=data?mcpToolCount(data):null;
        toast("Extra tool test ok (MCP)"+(n==null?""
          :": "+n+" tool"+(n===1?"":"s")+" listed")+
          ". Review, then enable. No tool was called.");}}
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
    toast("Extra tool "+action+" failed (MCP): "+err.message);}}
const mcpListEl=$("#mcp-list");
if(mcpListEl)mcpListEl.addEventListener("click",async e=>{
  const scopeBtn=e.target.closest("[data-mcp-scope]");
  if(scopeBtn){
    if(scopeBtn.disabled)return;
    if(!localConnected){toast(
      "Preview: open MotherShip on this computer first; nothing ran.");
      return;}
    scopeBtn.disabled=true;
    try{
      await api("/api/mcp/servers/"+
        encodeURIComponent(scopeBtn.dataset.mcpId)+
        "/tool-scope",
        {tool:scopeBtn.dataset.mcpTool,
         enabled:scopeBtn.dataset.mcpScopeOn!=="1"},
        null,15000);
      toast("Tool permission updated for "+
        scopeBtn.dataset.mcpTool+" (scope).");
      await loadMcpServers();
    }catch(err){
      scopeBtn.disabled=false;
      toast("Tool permission not changed (scope): "+err.message);}
    return;}
  const btn=e.target.closest("[data-mcp-action]");
  if(!btn||btn.disabled)return;
  if(!localConnected){toast(
    "Preview: open MotherShip on this computer first; nothing ran.");
    return;}
  mcpAction(btn.dataset.mcpAction,btn.dataset.mcpId,btn);});
const mcpFormEl=$("#mcp-form");
if(mcpFormEl)mcpFormEl.addEventListener("submit",async e=>{
  e.preventDefault();
  if(!localConnected){toast(
    "Preview: open MotherShip on this computer to add your "+
    "own extra tool (custom MCP server); nothing was stored.");return;}
  const name=$("#mcp-name").value.trim();
  const transport=$("#mcp-transport").value;
  const target=$("#mcp-target").value.trim();
  if(!name||!target){toast(
    "Name and "+(transport==="http"?"URL":"command")+
    " are both required.");return;}
  const body={name:name,transport:transport};
  const bearerEnv=$("#mcp-bearer-env").value.trim();
  if(transport==="http"){body.url=target;
    if(bearerEnv)body.bearer_env=bearerEnv;}
  else if(bearerEnv){toast(
    "Token variable name (bearer_env) is for http servers "+
    "only; clear it or pick http. Nothing was stored.");
    return;}
  else body.command=target;
  const add=$("#mcp-add");add.disabled=true;
  try{
    await api("/api/mcp/servers",body,null,15000);
    $("#mcp-name").value="";$("#mcp-target").value="";
    $("#mcp-bearer-env").value="";
    toast("Your extra tool was added and starts switched off "+
      "(custom MCP server, born disabled). Test it to list "+
      "what it can do, review, then enable; nothing was "+
      "called.");
    await loadMcpServers();
  }catch(err){toast("Extra tool not added (MCP server): "+err.message);}
  finally{add.disabled=!localConnected;}});
const mcpRefreshEl=$("#mcp-refresh");
if(mcpRefreshEl)mcpRefreshEl.addEventListener("click",()=>{
  if(!localConnected){renderMcpPreview();toast(
    "Preview: open MotherShip on this computer to list extra tools (MCP servers).");
    return;}
  loadMcpServers()
    .then(()=>toast("Extra tools list refreshed (MCP servers)."))
    .catch(err=>toast(
      "Extra tools list not loaded (MCP servers): "+err.message));});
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
  if(pageMode)pageMode.checked=
    view.page_egress==="deny_list";
  const status=$("#egress-status");
  if(status){
    const c=counters||{};
    status.textContent=view.page_egress==="deny_list"
      ?"Page-request checking is ON (page egress "+
       "interception): "+(c.intercepted_tabs||0)+"/"+
       (c.total_tabs||0)+" tabs checked (intercepted), "+
       (c.paused||0)+" paused, "+(c.continued||0)+
       " continued, "+(c.blocked||0)+" blocked this session."
      :"Page-request checking is OFF (page egress "+
       "interception): requests pages make on their own are "+
       "watched in the network list (buffer), not blocked.";}
  const list=$("#egress-list");
  if(list){
    list.replaceChildren();
    const rules=Array.isArray(view.rules)?view.rules:[];
    if(!rules.length)list.appendChild(mcpEl("p","hint",
      "No website rules yet (egress rules). Agent actions "+
      "follow the default above; add a deny rule to refuse a "+
      "website outright, or an allow rule to skip its "+
      "approval card."));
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
        "Remove website rule for "+rule.host+" (egress rule)",
        "Remove this website rule (egress rule)"));
      row.appendChild(actions);
      list.appendChild(row);}}
  const audit=$("#egress-audit");
  if(audit){
    audit.replaceChildren();
    const tail=Array.isArray(view.audit_tail)
      ?view.audit_tail.slice(-8).reverse():[];
    if(!tail.length)audit.appendChild(mcpEl("p","hint",
      "No egress decisions recorded yet."));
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
      "Preview: open MotherShip on this computer first; nothing ran.");
      return;}
    btn.disabled=true;
    try{
      await api("/api/browser/egress/rules/"+
        encodeURIComponent(btn.dataset.bpId)+"/remove",
        {},null,15000);
      toast("Website rule removed (egress rule).");
      await loadEgress();
    }catch(err){
      btn.disabled=false;
      toast("Website rule not removed (egress rule): "+err.message);}});
const egressFormEl=$("#egress-form");
if(egressFormEl)egressFormEl.addEventListener("submit",
  async e=>{
    e.preventDefault();
    if(!localConnected){toast(
      "Preview: open MotherShip on this computer to add a "+
      "website rule (egress rule); nothing was stored.");return;}
    const host=$("#egress-host").value.trim();
    const methods=[];
    if($("#egress-method-get").checked)methods.push("GET");
    if($("#egress-method-interact").checked)
      methods.push("INTERACT");
    if(!host||!methods.length){toast(
      "Website (host) and at least one action type (method) are required.");return;}
    const add=$("#egress-add");add.disabled=true;
    try{
      await api("/api/browser/egress/rules",
        {effect:$("#egress-effect").value,host:host,
         methods:methods},null,15000);
      $("#egress-host").value="";
      toast("Website rule added (egress rule).");
      await loadEgress();
    }catch(err){toast("Website rule not added (egress rule): "+
      err.message);}
    finally{add.disabled=!localConnected;}});
const egressDefaultEl=$("#egress-default");
if(egressDefaultEl)egressDefaultEl.addEventListener(
  "change",async ()=>{
    if(!localConnected){renderEgressPreview();return;}
    try{
      await api("/api/browser/egress/default",
        {default:egressDefaultEl.value},null,15000);
      toast("Egress default set to "+
        egressDefaultEl.value+".");
      await loadEgress();
    }catch(err){
      toast("Egress default not changed: "+err.message);
      loadEgress().catch(()=>{});}});
const egressPageModeEl=$("#egress-page-mode");
if(egressPageModeEl)egressPageModeEl.addEventListener(
  "change",async ()=>{
    if(!localConnected){renderEgressPreview();return;}
    const on=egressPageModeEl.checked;
    egressPageModeEl.disabled=true;
    try{
      const data=await api(
        "/api/browser/egress/page-mode",
        {mode:on?"deny_list":"off"},null,15000);
      const tabs=Array.isArray(data.tabs)?data.tabs:[];
      const failed=tabs.filter(t=>t.error);
      toast(on
        ?"Page-request checking ON (page egress interception: "+
         "deny rules plus private-address guard). Some traffic "+
         "types are not checked (WebSocket and service-worker "+
         "egress are not intercepted)."
         +(failed.length?" "+failed.length+" tab(s) "+
           "refused checking; see status.":"")
        :"Page-request checking OFF (page egress interception).");
      await loadEgress();
    }catch(err){
      toast("Page-request checking not changed (page egress mode): "+err.message);
      loadEgress().catch(()=>{});}
    finally{egressPageModeEl.disabled=!localConnected;}});
const egressRefreshEl=$("#egress-refresh");
if(egressRefreshEl)egressRefreshEl.addEventListener(
  "click",()=>{
    if(!localConnected){renderEgressPreview();toast(
      "Preview: open MotherShip on this computer to list "+
      "website rules (egress rules).");return;}
    loadEgress()
      .then(()=>toast("Website rules refreshed (egress policy)."))
      .catch(err=>toast(
        "Website rules not loaded (egress policy): "+err.message));});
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
    list.appendChild(mcpEl("p","hint",
      "No saved browser routines yet (browser skills). Add "+
      "one below; it starts switched off (born disabled) "+
      "until you review and enable it."));return;}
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
      String(skill.name||skill.id||"unnamed")));
    nameRow.appendChild(mcpEl("span","badge",
      enabled?"Enabled":"Disabled"));
    nameRow.appendChild(mcpEl("span","badge",pin));
    main.appendChild(nameRow);
    if(skill.description)main.appendChild(
      mcpEl("div","mcp-meta",String(skill.description)));
    const scope=skill.scope||{};
    const steps=Array.isArray(skill.steps)
      ?skill.steps.length:0;
    main.appendChild(mcpEl("div","mcp-meta",
      [steps+" step"+(steps===1?"":"s"),
       "tools: "+(Array.isArray(scope.tools)
         ?scope.tools.join(", "):""),
       "hosts: "+(Array.isArray(scope.hosts)
         &&scope.hosts.length
         ?scope.hosts.join(", "):"none"),
       "sha256:"+String(skill.descriptor_hash||"")
         .slice(0,12)].join(" · ")));
    row.appendChild(main);
    const actions=mcpEl("div","mcp-actions");
    const runBtn=bpIconButton("run",skill.id,
      "Run skill "+(skill.name||skill.id),
      enabled?"Run this skill step by step through "+
        "the same approval and egress gates"
        :"Enable the skill before running it");
    runBtn.disabled=!enabled;
    actions.appendChild(runBtn);
    const toggleBtn=bpIconButton("toggle",skill.id,
      (enabled?"Disable ":"Enable ")+
        (skill.name||skill.id),
      enabled?"Disable this skill"
        :"Enable: pin the reviewed descriptor hash",
      enabled);
    toggleBtn.dataset.bpEnabled=enabled?"1":"0";
    actions.appendChild(toggleBtn);
    if(pin==="needs_reapprove")
      actions.appendChild(bpIconButton("reapprove",
        skill.id,
        "Re-approve changed descriptor for "+
          (skill.name||skill.id),
        "Re-approve: pin the reviewed descriptor; the "+
        "skill stays disabled until you enable it"));
    actions.appendChild(bpIconButton("remove",skill.id,
      "Remove skill "+(skill.name||skill.id),
      "Remove this browser skill"));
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
        renderSkillRunStatus("Browser not started: open "+
          "the browser drawer, start the browser, then "+
          "run the skill. Nothing ran.");
        toast("Start the browser in the drawer first; "+
          "nothing ran.");
        if(btn)btn.disabled=false;
        return;}
    }catch(err){/* server run will report honestly */}}
  renderSkillRunStatus("Running skill…");
  try{
    const data=await api("/api/browser/skills/"+
      encodeURIComponent(skillId)+"/run",body,null,120000);
    const results=Array.isArray(data.results)
      ?data.results:[];
    const summary=results.map(r=>
      "step "+r.step+": "+r.status+
      (r.error?" ("+r.error+")":"")).join("; ");
    if(data.status==="needs_approval"){
      skillRunHeld={skillId:skillId,runId:data.run_id,
        approvalId:data.card&&data.card.id};
      renderSkillRunStatus(
        "Held for approval at step "+
        (results.length)+". Approve the card in Proof, "+
        "then press Run again to resume; earlier steps "+
        "will not re-run. "+summary);
      toast("Skill held for approval. Approve the card "+
        "in Proof, then resume from here.");
    }else{
      skillRunHeld=null;
      renderSkillRunStatus("Run "+data.status+
        (summary?": "+summary:"."));
      toast("Skill run "+data.status+".");}
    await loadSkills();
    loadEgress().catch(()=>{});
  }catch(err){
    renderSkillRunStatus("Run failed: "+err.message);
    toast("Skill run failed: "+err.message);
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
      toast(action==="remove"?"Browser skill removed."
        :action==="reapprove"
        ?"Descriptor re-approved and pinned; the skill "+
         "stays disabled until you enable it."
        :"Browser skill "+
         (body.enabled?"enabled":"disabled")+".");
      await loadSkills();
    }catch(err){
      btn.disabled=false;
      toast("Skill "+action+" failed: "+err.message);}});
const skillFormEl=$("#skill-form");
if(skillFormEl)skillFormEl.addEventListener("submit",
  async e=>{
    e.preventDefault();
    if(!localConnected){toast(
      "Preview: open MotherShip on this computer to add a "+
      "browser routine (browser skill); nothing was stored.");return;}
    const name=$("#skill-name").value.trim();
    const description=$("#skill-description").value.trim();
    const hosts=$("#skill-hosts").value.split(",")
      .map(h=>h.trim()).filter(Boolean);
    let steps;
    try{steps=JSON.parse($("#skill-steps").value);}
    catch(err){toast("Steps must be a JSON list: "+
      err.message);return;}
    if(!Array.isArray(steps)||!steps.length){
      toast("Steps must be a non-empty JSON list.");return;}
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
      toast("Browser routine added, starts switched off "+
        "(born disabled). Review what it may use (scope) and "+
        "its fingerprint (hash), then enable it.");
      await loadSkills();
    }catch(err){toast("Browser routine not added (browser skill): "+
      err.message);}
    finally{add.disabled=!localConnected;}});
const skillsRefreshEl=$("#skills-refresh");
if(skillsRefreshEl)skillsRefreshEl.addEventListener(
  "click",()=>{
    if(!localConnected){renderSkillsPreview();toast(
      "Preview: open MotherShip on this computer to list "+
      "browser routines (browser skills).");return;}
    loadSkills()
      .then(()=>toast("Browser routine list refreshed (browser skills)."))
      .catch(err=>toast(
        "Browser routines not loaded (browser skills): "+err.message));});
renderSkillsPreview();

let voiceStatusCache=null,voiceRecorder=null,voiceChunks=[];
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
  if(!voiceAecSettings)
    return "mic echo processing unknown";
  const a=voiceAecSettings.applied;
  const fmt=v=>v===true?"on":v===false?"off":"unknown";
  return "echo cancellation "+fmt(a.echoCancellation)+
    ", noise suppression "+fmt(a.noiseSuppression)+
    ", auto gain "+fmt(a.autoGainControl)+
    (voiceAecSettings.fallback_plain_audio?
      " (browser rejected AEC constraints, plain audio "+
      "fallback)":"");}
function setVoiceBtn(on){const b=$("#voice-btn");if(!b)return;
  b.setAttribute("aria-pressed",on?"true":"false");
  setLabel(b,on?"Stop voice note":"Voice note",
    on?"Stop voice note":"Voice note (tap to talk)");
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
  refreshComposer();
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
    toast("Voice control is experimental and OFF "+
      "(default). Read the warning and flip this "+
      "toggle, then tap the mic again; nothing was "+
      "recorded.");return;}
  if(voicePcmStop){voicePcmStop("manual");return;}
  if(voiceRecorder&&voiceRecorder.state==="recording"){
    voiceRecorder.stop();return;}
  if(voiceRec){voiceRec.stop();return;}
  if(voiceStarting)return; /* double-tap: one mic stream */
  voiceStarting=true;
  /* Instant feedback (reaudit P2-6): a click must never look
     dead while the browser permission prompt is pending. */
  setVoiceBtn(true);
  toast("Opening microphone… allow access if the browser "+
    "asks; nothing is recorded until it opens.");
  try{await startVoiceInput();}
  catch(err){toast("Voice input failed: "+
    (err&&err.message?err.message:err)+
    ". Nothing was sent.");}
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
  toast("Transcribing locally (keyless)…");
  try{
    const data=await api("/api/voice/stt",
      {audio_base64:bytesToB64(new Uint8Array(buf)),
       mime:blob.type,language:null},null,180000);
    if(!insertTranscript(data.text)){
      toast("No speech heard (silence gated "+
        "locally); draft unchanged, nothing sent.");
      return;}
    toast("Heard locally in "+
      Math.round(data.latency_ms/100)/10+
      "s ("+data.provider+"): "+data.text+
      (data.gate&&data.gate.human_confirmation_required
        ?" (command-like: review carefully; "+
         "nothing runs without your confirmation)"
        :" (review, then Send)"));
  }catch(err){toast("Local transcription failed: "+
    err.message+". Nothing was sent.");}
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
      toast("No speech heard in 15s (local VAD); "+
        "microphone released, nothing sent.");return;}
    if(reason==="off"){
      toast("Voice off; recording discarded, "+
        "nothing sent.");return;}
    if(total<1600){
      toast("Recording too short; nothing sent.");return;}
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
  toast("Recording for local keyless transcription; "+
    "pause to finish (local VAD) or tap the mic to "+
    "stop. Audio stays on this machine. Mic: "+
    aecStatusText()+".");
  return true;}
async function startVoiceInput(){
  if(voiceAudio||("speechSynthesis" in window&&
     speechSynthesis.speaking))await bargeInVoice();
  const status=await loadVoiceStatus();
  /* Server gate wins over a stale client setting: never
     open the mic or SpeechRecognition while voice is OFF
     server-side (recording first, 403 after, is a lie). */
  if(status&&status.experimental_on===false){
    toast("Voice control is OFF on this machine; "+
      "nothing was recorded. Flip the experimental "+
      "voice toggle in Settings first.");return;}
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
        toast("Recording failed; microphone released. "+
          "Nothing was sent.");};
      voiceRecorder.onstop=()=>{
        stream.getTracks().forEach(t=>t.stop());
        const mimeType=voiceRecorder.mimeType||"audio/webm";
        voiceRecorder=null;setVoiceBtn(false);
        /* Voice toggled OFF mid-recording discards the
           audio, same as the PCM path; never transcribe
           after OFF. */
        if(voiceDiscardRecording){
          voiceDiscardRecording=false;voiceChunks=[];
          toast("Voice turned off; recording discarded, "+
            "nothing was transcribed or sent.");return;}
        transcribeLocalAudio(
          new Blob(voiceChunks,{type:mimeType}));};
      voiceRecorder.start();
      toast("Recording for local keyless transcription; "+
        "tap the mic again to stop. Audio stays on this "+
        "machine. Mic: "+aecStatusText()+".");
      return;
    }catch(err){
      /* Permission/hardware errors get the next step, not
         a SpeechRecognition fallback that fails the same
         way with no guidance. */
      if(err&&(err.name==="NotAllowedError"||
         err.name==="SecurityError")){
        toast("Microphone permission denied; nothing "+
          "was recorded. Allow the microphone in this "+
          "site's browser settings, then tap the mic "+
          "again.");return;}
      if(err&&(err.name==="NotFoundError"||
         err.name==="OverconstrainedError")){
        toast("No microphone found; nothing was "+
          "recorded. Plug in or enable a microphone, "+
          "then tap the mic again.");return;}
      toast("Microphone unavailable ("+err.message+
        "); trying browser speech fallback.");}}
  const Rec=window.SpeechRecognition||
    window.webkitSpeechRecognition;
  if(!Rec){toast("No local transcription provider and "+
    "this browser offers no SpeechRecognition; voice "+
    "input disabled here."+
    (status&&status.stt&&status.stt.install_command
      ?" Install the local voice pack: "+
       status.stt.install_command
      :" See Settings voice status."));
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
    if(final)toast("Heard via browser speech fallback: "+
      text+" (review, then Send; nothing auto-sent)");};
  rec.onerror=e=>{voiceRec=null;setVoiceBtn(false);
    toast("Voice input failed: "+e.error+
    ". Nothing was sent.");};
  rec.onend=()=>{if(voiceRec===rec){voiceRec=null;setVoiceBtn(false);}};
  toast("Listening via browser speech fallback; it may "+
    "send audio to the browser vendor.");
  try{rec.start();}
  catch(err){voiceRec=null;setVoiceBtn(false);
    toast("Voice input could not start: "+err.message+
      ". Nothing was sent.");}}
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
   <div class="proof">option ${esc(o.kind)} · source ${esc(o.source)}${o.preference?" · preference recorded":""}${o.consumed?" · gassed":""}</div>
   <div class="row" style="margin-top:8px">
    <button data-discuss-pref="${esc(o.option_id)}" ${o.consumed?"disabled":""}>Prefer this</button>
    <button class="primary" data-discuss-gas="${esc(o.option_id)}" ${o.consumed?"disabled":""}>Run in background (Gas)</button>
   </div></div>`;}
function renderDiscuss(data){
  discussScope=data.scope_hash;
  const box=$("#discuss-options");
  if(box)box.innerHTML=(data.options||[]).length
    ? `<p class="hint">Prefer this only records your choice. Run in background (Gas) starts that option; approval rules stay the same.</p>`
      +data.options.map(discussOptionHtml).join("") : "";
  const tasks=$("#discuss-tasks");
  if(tasks)tasks.innerHTML=(data.tasks||[]).map(t=>
    `<div class="msg" style="max-width:100%;margin:8px 0">
     <strong>Background: ${esc(t.label)}</strong>
     <div class="proof">status ${esc(t.status)} · stage ${esc(t.stage)} · progress ${esc(t.progress)}%${t.handoff_id?" · handoff "+esc(t.handoff_id):""}</div>
     ${t.status==="done"&&t.result?`<div>${esc(t.result.answer)}</div>
       <div class="proof">Handoff report (${esc(t.result.mode)}${t.result.model?", "+esc(t.result.model):""})</div>`:""}
     ${t.status==="failed"?`<div class="proof">Failed: ${esc(t.error||"")}</div>`:""}
     ${t.follow?`<p class="hint">${esc(t.follow.label)} ${(t.follow.suggestions||[]).map(x=>esc(x.prepare)).join(" ")}</p>`:""}
    </div>`).join("");
  for(const t of data.tasks||[]){
    if(t.status==="done"&&t.result&&!discussHandoffSeen.has(t.id)){
      discussHandoffSeen.add(t.id);
      $("#chat-log").insertAdjacentHTML("beforeend",
        `<div class="msg"><span></span><div class="proof"></div></div>`);
      const bubble=$("#chat-log").lastElementChild;
      bubble.querySelector("span").textContent=
        "Handoff: "+t.label+"\n"+t.result.answer;
      bubble.querySelector(".proof").textContent=
        "Background handoff report ("+t.result.mode+") · "+
        "follow-through options are in the Discuss card";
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
      request_id:discussRequestId};
    let data;
    try{data=await api("/api/discuss",discussBody,null,240000);}
    catch(err){
      if(!err||!err.timeout)throw err;
      toast("Discuss is taking long; still waiting on "+
        "the same request...");
      data=await api("/api/discuss",discussBody,null,240000);}
    input.value="";
    $("#chat-log").insertAdjacentHTML("beforeend",
      `<div class="msg me"></div>`);
    $("#chat-log").lastElementChild.textContent="Discuss: "+text;
    clearChips();
    const ans=$("#discuss-answer");
    ans.innerHTML=`<div class="msg" style="max-width:100%;margin:8px 0"><span></span>
      <div class="proof">${esc(data.label)} Mode ${esc(data.mode)}, options source ${esc(data.options_source)}.</div></div>`;
    ans.querySelector("span").textContent=data.answer;
    chatHistory.push({role:"user",content:text},
      {role:"assistant",content:data.answer.slice(0,4000)});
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
  }catch(err){toast("Choice refused: "+err.message);}});
setInterval(()=>{loadDiscuss().catch(()=>{});},2000);
/* Fleet: Wingman lanes + Drone tasks (/api/fleet). One line per
   lane, dispatch/kill per lane, global stop. Handoffs render
   in the fleet card; the captain chat stays the one door. */
let fleetHandoffSeen=new Set();
function renderFleet(data){
  const label=$("#fleet-label"); if(label&&data.label)label.textContent=data.label+
    (data.byok?" BYOK: "+data.byok.label:"")+
    (data.local?" Local: "+data.local.label:"")+
    (data.global_stopped?" GLOBAL STOP ON.":"");
  const list=$("#fleet-list");
  if(list)list.innerHTML=(data.wingmen||[]).map(w=>
   `<div class="msg" style="max-width:100%;margin:8px 0">
     <strong>${esc(w.name)}</strong> ${esc(w.role||"")}
     <div class="proof">status ${esc(w.status)} · pin ${esc(w.provider_pin)} · memory ${esc(w.memory_scope)} · handoffs ${(w.handoffs||[]).length}</div>
     ${(w.handoffs||[]).slice(-1).map(h=>`<div>${esc(h.answer)}</div><div class="proof">Handoff (${esc(h.mode||"")}${h.model?", "+esc(h.model):""})</div>`).join("")}
     ${w.status==="active"?`<div class="row" style="margin-top:8px">
       <button data-fleet-dispatch="${esc(w.id)}">Dispatch task above</button>
       <button data-fleet-kill="${esc(w.id)}">Kill switch</button></div>`:""}
    </div>`).join("")||'<p class="hint">No Wingmen. The captain flies solo until you create one.</p>';
  const tasks=$("#fleet-tasks");
  if(tasks)tasks.innerHTML=(data.tasks||[]).slice(0,5).map(t=>
   `<div class="msg" style="max-width:100%;margin:8px 0">
     <strong>${esc(t.kind)}${t.wingman_name?" "+esc(t.wingman_name):""}: ${esc(t.prompt)}</strong>
     <div class="proof">status ${esc(t.status)} · stage ${esc(t.stage)} · progress ${esc(t.progress)}% · pin ${esc(t.provider_pin)}</div>
     ${t.status==="done"&&t.result?`<div>${esc(t.result.answer)}</div><div class="proof">Handoff (${esc(t.result.mode||"")})</div>`:""}
     ${t.error?`<div class="proof">${esc(t.error)}</div>`:""}
    </div>`).join("");
  for(const t of data.tasks||[]){
    if(t.status==="done"&&t.result&&!fleetHandoffSeen.has(t.id)){
      fleetHandoffSeen.add(t.id);
      $("#chat-log").insertAdjacentHTML("beforeend",
        `<div class="msg"><span></span><div class="proof"></div></div>`);
      const bubble=$("#chat-log").lastElementChild;
      bubble.querySelector("span").textContent=
        (t.kind==="drone"?"Drone handoff: ":"Wingman handoff: ")+
        t.prompt+"\n"+t.result.answer;
      bubble.querySelector(".proof").textContent=
        "Fleet handoff report ("+t.result.mode+")";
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
    idempotency_key:"ui-"+Date.now()+"-"+Math.random().toString(36).slice(2,10)});
  if(data)$("#fleet-prompt").value="";});
$("#fleet-stop").addEventListener("click",()=>fleetAction({action:"global_stop"}));
$("#fleet-resume").addEventListener("click",()=>fleetAction({action:"resume"}));
document.addEventListener("click",async e=>{
  const kill=e.target.closest("[data-fleet-kill]");
  const disp=e.target.closest("[data-fleet-dispatch]");
  if(kill)return fleetAction({action:"kill_wingman",
    wingman_id:kill.dataset.fleetKill});
  if(disp){const prompt=$("#fleet-prompt").value.trim();
    if(!prompt){toast(uiText("fleetTypeFirst"));return;}
    const data=await fleetAction({action:"dispatch",prompt,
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
    return ["(too large to diff in this preview: "+
      before.length+" x "+after.length+" lines)"];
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
  if(editorDirty() && !window.confirm(
      "Discard unsaved sample edits to "+
      $("#editor-title").textContent+"?"))return;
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
  let statusLine="Sample terminal · NeuGI MotherShip · "+
    "nothing here runs";
  if(cmd==="status"&&localConnected){
    try{const st=validatedLiveState(
        await api("/api/state",null));
      statusLine="Connected (loopback-proven; live held) · "+
        "run "+st.run.status+" · event seq "+st.seq+
        " · pending approval cards "+st.decisions.length+
        " · blackboard entries "+st.blackboard.length;
    }catch(err){statusLine="Status failed: "+err.message;}}
  const answers={help:"Commands: help · status · roles · clear",
   status:statusLine,
   roles:"Planner · Reviewer · Critic · Executor",
   clear:""};
  out.innerHTML+=`<span class="prompt">mothership&gt;</span> `
    +esc(cmd)+"\n"
    +(Object.prototype.hasOwnProperty.call(answers,cmd)
      ?answers[cmd]+"\n"
      :"Unknown command. Try: help\n");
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
     ["Trip report","HTML · sample artifact"],["Budget sheet",
      "Spreadsheet · sample artifact"],["Proof bundle",
      "Preview only · no certificates in this page"]]
     .map(([t,d])=>`<div class="card" style="margin:0">`+
      `<h3>${esc(t)}</h3><p class="hint">${esc(d)}</p>`+
      `<button data-artifact="${esc(t)}">Open</button></div>`)
     .join("");return;}
  $("#artifacts-badge").textContent=uiText("artifactsBadgeReal");
  $("#artifacts-hint").textContent=uiText("artifactsHintReal");
  const rows=surfacesData.artifacts||[];
  box.innerHTML=rows.length?rows.map(a=>
   `<div class="card" style="margin:0"><h3>${esc(a.title)}</h3>`+
   `<p class="hint">${esc(a.path)}<br>sha256 `+
   `${esc(String(a.sha256).slice(0,16))}… · ${esc(a.size)} `+
   `bytes · ${a.verified?"verified":"NOT verified: "+
     esc(a.verify_reason||"changed")}</p>`+
   `<button data-artifact-verify="${esc(a.id)}">Verify`+
   `</button></div>`).join("")
   :`<p class="hint">No artifacts registered yet. Register `+
    `a file below; its hash is pinned, content never uploaded.</p>`;}
function renderSurfaces(){
  renderArtifacts();
  if(!surfacesData)return;
  const pro=surfacesData.proactive||{};
  $("#proactive-status").textContent=
    "Daemon "+(pro.daemon_running?"running":"not running")+
    ", setting "+(pro.enabled?"on":"off")+", ticks "+
    (pro.ticks||0)+", last signals "+(pro.last_signals||0)+
    (pro.last_tick_at?", last tick "+
      new Date(pro.last_tick_at*1000).toLocaleTimeString():"")+
    ". "+(pro.label||"")+
    (pro.last_error?" Last error: "+pro.last_error:"");
  const goals=(surfacesData.goals||{}).items||[];
  const signals=(surfacesData.goals||{}).signals||[];
  $("#goal-list").innerHTML=(goals.length?goals.map(g=>
   `<div class="setting"><div><strong>${esc(g.title)}</strong> `+
   `<span class="badge">${esc(g.kind)} · ${esc(g.status)}`+
   `</span><div class="hint">${esc(g.id)}`+
   `${g.due_at?" · due "+esc(new Date(g.due_at*1000)
     .toLocaleDateString()):""} · `+
   `${(g.progress||[]).length} progress note(s) with proof`+
   `</div></div>`+
   (g.status==="active"
     ?`<button data-goal-cancel="${esc(g.id)}">Cancel</button>`
     :"")+"</div>").join("")
   :`<p class="hint">No goals yet. Create one with evidence `+
    `below; completion will need evidence too.</p>`)+
   (signals.length?`<p class="hint">Signals: `+
     signals.map(x=>esc(x.kind)+": "+esc(x.title))
     .join("; ")+"</p>":"");
  const ideas=surfacesData.ideas||[];
  $("#idea-list").innerHTML=ideas.length?ideas.map(i=>
   `<div class="setting"><div><strong>${esc(i.title)}</strong> `+
   `<span class="badge">${esc(i.status)}</span>`+
   `<div class="hint">${esc(i.summary)} · source `+
   `${esc(i.source)}</div></div>`+
   (i.status==="saved"
     ?`<span><button data-idea-act="${esc(i.id)}">Act</button> `+
      `<button data-idea-dismiss="${esc(i.id)}">Dismiss`+
      `</button></span>`:"")+"</div>").join("")
   :`<p class="hint">No ideas saved yet.</p>`;
  const feed=surfacesData.feed||{};
  $("#feed-status").textContent=(feed.config
    ?"Prompt: "+feed.config.prompt+" · topics "+
     (feed.config.topics||[]).join(", ")
    :"No feed prompt set yet.")+" Edition due: "+
    ((feed.due||{}).due?"yes":"no")+" ("+
    ((feed.due||{}).reason||"")+
    "). Units need verbatim citations; nothing fabricated.";
  const units=feed.units||[];
  $("#feed-list").innerHTML=units.length?units.map(u=>
   `<div class="card" style="margin:0 0 10px"><h3>`+
   `${esc(u.title)}</h3><p>${esc(u.body)}</p>`+
   `<p class="hint">topics ${esc((u.topics||[]).join(", "))} · `+
   `citation: “${esc(((u.citations||[])[0]||{}).quote||"")}” `+
   `(${esc(((u.citations||[])[0]||{}).source_ref||"")})</p>`+
   `<button data-feed-archive="${esc(u.id)}">Archive`+
   `</button></div>`).join("")
   :`<p class="hint">No feed units published yet.</p>`;
  renderExperimental(surfacesData.experimental);}
function renderExperimental(exp){
  const box=$("#experimental-status");if(!box||!exp)return;
  const feats=exp.features||{};
  box.innerHTML=Object.keys(feats).map(name=>{
    const f=feats[name];
    return `<div class="setting"><div><strong>${esc(name)}`+
     `</strong> <span class="badge">${f.effective
       ?"effective ON":"effective OFF"}</span>`+
     `<div class="hint">opt-in ${f.opt_in?"ON":"OFF"} `+
     `(default OFF) · provider `+
     `${esc(f.provider||"none")}${f.reason?" · "+
       esc(f.reason):""}</div>`+
     `<div class="hint">${esc(f.warning||"")}</div></div></div>`;
  }).join("")+
   `<p class="hint">Voice replies setting: `+
   `${exp.voice_replies?"on":"off"}; browser speechSynthesis: `+
   `${"speechSynthesis" in window?"available":"not offered "+
     "by this browser"}; SpeechRecognition: `+
   `${(window.SpeechRecognition||window.webkitSpeechRecognition)
     ?"available":"not offered by this browser"}.</p>`+
   `<p class="hint" id="voice-pack-status"></p>`;
  loadVoiceStatus().then(status=>{
    const el=$("#voice-pack-status");
    if(!el||!status||!status.voice_pack_status)return;
    const pack=status.voice_pack_status;
    const model=pack.model||{},cli=pack.whisper_cli||{};
    el.textContent="SWARAI ASR Nano voice pack: "+
      (pack.ready?"ready":"not ready")+" · model "+
      (model.present
        ?(model.verified?"present, SHA256 verified"
          :"present, NOT verified against the pin")
        :"missing")+" · whisper-cli "+
      (cli.executable?"present, executable"
        :cli.present?"present, not executable":"missing")+
      ((pack.next_steps||[]).length
        ?" · next: "+pack.next_steps.join("; "):"")+
      " · speaker "+(status.speaker||"voice-1")+".";
  }).catch(()=>{});
  refreshBrowser().catch(()=>{});}
async function loadSurfaces(){
  if(!localConnected)return;
  surfacesData=await api("/api/surfaces",null);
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
    toast("Tick done: "+
      (data.report.goal_signals||[]).length+
      " goal signal(s), "+data.report.deltas+" delta(s).");
    await loadSurfaces();
  }catch(err){toast(uiText("tickFailed",{error:err.message}));}});
$("#artifact-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"artifact_register",
    title:$("#artifact-title").value.trim(),
    path:$("#artifact-path").value.trim()},
    "Artifact hash-pinned in the registry.");});
$("#goal-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"goal_create",kind:"goal",
    title:$("#goal-title").value.trim(),
    evidence_source:$("#goal-evidence-source").value.trim(),
    evidence_quote:$("#goal-evidence-quote").value.trim()},
    "Goal created with pinned evidence.");});
$("#idea-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"idea_save",
    title:$("#idea-title").value.trim(),
    summary:$("#idea-summary").value.trim()},
    "Idea saved. Nothing executed.");});
$("#feed-prompt-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"feed_prompt",
    prompt:$("#feed-prompt").value.trim(),
    topics:$("#feed-topics").value.trim(),
    interval_seconds:86400},"Feed prompt saved.");});
$("#feed-publish-form").addEventListener("submit",e=>{
  e.preventDefault();
  surfaceAction({action:"feed_publish",
    title:$("#feed-unit-title").value.trim(),
    body:$("#feed-unit-body").value.trim(),
    topics:$("#feed-topics").value.trim(),
    evidence_source:$("#feed-evidence-source").value.trim(),
    evidence_quote:$("#feed-evidence-quote").value.trim()},
    "Feed unit published with citation.");});
document.addEventListener("click",e=>{
  const verify=e.target.closest("[data-artifact-verify]");
  if(verify){surfaceAction({action:"artifact_verify",
    id:verify.dataset.artifactVerify},"Artifact re-verified.");
    return;}
  const act=e.target.closest("[data-idea-act]");
  if(act){surfaceAction({action:"idea_act",
    id:act.dataset.ideaAct},
    "Idea marked acted; next step recorded, nothing run.");
    return;}
  const dismiss=e.target.closest("[data-idea-dismiss]");
  if(dismiss){surfaceAction({action:"idea_dismiss",
    id:dismiss.dataset.ideaDismiss},"Idea dismissed.");return;}
  const cancel=e.target.closest("[data-goal-cancel]");
  if(cancel){surfaceAction({action:"goal_cancel",
    id:cancel.dataset.goalCancel,
    reason:"cancelled from app UI"},"Goal cancelled.");return;}
  const archive=e.target.closest("[data-feed-archive]");
  if(archive){surfaceAction({action:"feed_archive",
    id:archive.dataset.feedArchive},"Feed unit archived.");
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
  toast("Barge-in: reply stopped"+
    (total?" after about "+heard+" of "+total+
      " chars":"")+", listening.");}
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
            toast("Speaking with "+data.provider+
              " (keyless, chunked; tap mic to barge in).");}}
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
    toast("Speaking with browser speechSynthesis "+
      "fallback (keyless browser/OS voice).");}}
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
    enable.textContent=!localConnected
      ?"Connect the local app first"
      :!on?"Enable browser control (experimental)"
      :"Browser control ON: open Settings";
    setLabel(enable,enable.textContent,!localConnected
      ?"Connect first, then enable here"
      :!on?"Experimental; external actions ask approval"
      :"Already enabled; toggle in Settings");}
  badge.textContent=!localConnected
    ?"Preview: connect the local app"
    :!on?"Experimental, born OFF"
    :!running?"Experimental ON, browser not started"
    :takeover?"You have taken over, agent paused"
    :"Agent driving, external actions ask approval";
  const note=browserEl("#drawer-browser-note");
  if(note)note.textContent=!localConnected
    ?"Step 1: connect the local app (token in the wizard "+
     "or Settings). Step 2: enable browser control here. "+
     "Step 3: Start browser, take over, then Go. Controls "+
     "below unlock in that order."
    :!on?"Connected. Browser control is experimental and "+
     "OFF: use the Enable button above (same toggle as "+
     "Settings, saved on this machine). Start, Go, Click "+
     "and Type unlock after enabling; external actions "+
     "still ask your approval first."
    :!running?"Browser control is ON. Start browser, then "+
     "take over to drive it yourself; Go, Click and Type "+
     "unlock after takeover."
    :!takeover?"Browser is running and the agent may drive "+
     "it. Take over to click the screenshot and type into "+
     "the page yourself."
    :"You are driving this page. Click the screenshot to "+
     "click the page; type below to type into the focused "+
     "field. Your input is not logged. The agent is paused "+
     "until you resume, then continues on this same page.";
  const why=!localConnected?"Connect the local app first"
    :!on?"Enable browser control above first"
    :!running?"Start the browser first"
    :"Take over first";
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
    if(off)setLabel(el,
      (el.dataset.ariaBase||el.textContent.trim())+": "+why,
      why+" to unlock this control");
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
    if(!drive)setLabel(addrEl,
      "Browser address: you are driving, type a URL "+
      "and press Enter or Go",
      "You are driving: type a URL, Enter or Go "+
      "navigates; the agent stays paused (its actions "+
      "are refused) until you resume");}
  const take=browserEl("#drawer-takeover");
  if(take){take.textContent=takeover
      ?"Resume agent":"Take over";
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
    if(humanOn)setLabel(img,
      "Browser screenshot: click to click the page",
      "Click to click the page");
    else{img.removeAttribute("aria-label");
      delete img.dataset.tip;}}
  const status=browserEl("#drawer-status");
  if(status&&browserState)status.textContent=
    (browserState.title||"")+
    (browserState.url?" · "+browserState.url:"")+
    (browserState.ready==="loading"?" · loading":"")+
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
      (url==="about:blank"?"Blank page":url)||
      "Untitled tab";
    const label=(active?"Current tab: ":"Tab: ")+title+
      (url&&url!==title?", "+url:"");
    const tip=locked?why+" to unlock this control"
      :(active?"Current tab: "+title
        :"Switch to "+title)+
       ". Delete closes this tab.";
    return '<span class="drawer-tab'+
      (active?" is-active":"")+'">'+
      '<button type="button" role="tab"'+
      ' id="drawer-tab-'+esc(id)+'"'+
      ' data-tab-id="'+esc(id)+'"'+
      ' aria-selected="'+active+'"'+
      ' aria-keyshortcuts="Delete"'+
      ' tabindex="'+((active||activeIdx<0&&i===0)?0:-1)+'"'+
      ' aria-disabled="'+locked+'"'+
      ' aria-label="'+esc(locked?label+": "+why:label)+'"'+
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
      ' aria-label="'+esc("Close tab: "+title+
        (locked?": "+why:""))+'"'+
      ' data-tip="'+esc(locked
        ?why+" to unlock this control":"Close tab")+'">'+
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
  const sig=JSON.stringify([tabs.map(t=>[
    t.tab_id||t.tabId,t.title,t.url]),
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
    "Preview: connect the local app; no browser was driven.");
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
    toast("Browser: "+err.message);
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
    "Tab closed.");
  if(r){
    if(browserState&&
       browserState.active_tab_id!==r.prevActive)
      await browserShot();
    if(hadFocus)focusActiveBrowserTab();}}
async function openBrowserTab(){
  const r=await browserTabAction(
    {action:"tab_open",source:"manual"},
    "New tab open. Type an address and Go.");
  if(!r)return;
  await browserShot();
  const addr=browserEl("#drawer-address");
  if(addr){addr.value="";
    delete addr.dataset.mirroredUrl;
    addr.focus({preventScroll:true});}}
async function browserAction(body,okText){
  if(!localConnected){toast(
    "Preview: connect the local app; no browser was driven.");
    return null;}
  try{
    const data=await api("/api/browser",body,null,90000);
    if(data.browser)browserState=data.browser;
    if(data.needs_approval){
      pendingBrowserAction=body;
      const box=browserEl("#drawer-approval");
      if(box){box.hidden=false;box.innerHTML=
        "<p><strong>Approval needed.</strong> "+
        esc(data.card.action)+": "+esc(data.card.detail)+
        "<br>"+esc(data.card.effect)+"</p>"+
        '<div class="drawer-controls">'+
        '<button type="button" class="primary" '+
        'id="drawer-approve">Approve once</button>'+
        '<button type="button" id="drawer-reject">'+
        "Reject</button></div>";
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
                  "Approved external action done.");
              }else{
                toast(r.outcome_state==="succeeded"
                  ?"Approved external action done."
                  :"Approved, outcome "+
                   r.outcome_state+": "+
                   ((r.agent_result||{}).error||
                    "see Proof"));
                await refreshBrowser().catch(()=>{});
              }
              await refreshBrowserTabs().catch(()=>{});
              pendingBrowserAction=null;
            }catch(err){toast("Approval failed: "+
              err.message);}});
        browserEl("#drawer-reject").addEventListener(
          "click",async ()=>{
            try{await api("/api/decisions/resolve",
              {id:data.card.id,verdict:"reject"});}
            catch(err){}
            box.hidden=true;pendingBrowserAction=null;
            refreshApprovals().catch(()=>{});
            loadReview().catch(()=>{});
            toast("Rejected; nothing was navigated, "+
              "clicked or typed.");});}
      toast(data.label);renderBrowser();return data;}
    renderBrowser();
    if(okText)toast(okText);
    return data;
  }catch(err){toast("Browser: "+err.message);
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
    toast("Take over first: the agent is driving.");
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
          "This control is locked right now.");return;}
      fn(e);});};
  on("#drawer-enable",async ()=>{
    if(!localConnected){
      const close=browserEl("#drawer-close");
      if(close)close.click();
      show("welcome");
      const field=$("#wizard-token");
      if(field)field.focus({preventScroll:true});
      toast("Connect first: launch MotherShip from its shortcut, then "+
        "open the Browser drawer and enable control.");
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
      toast("Browser control enabled (experimental). "+
        "Start browser is unlocked; external actions "+
        "still ask approval.");
    }else{
      state.settings.experimental_browser_control=false;
      renderSettings();renderBrowser();
      if(r==="demo")toast("Preview: browser control was "+
        "not enabled. Connect the local app first.");
    }
    if(btn)btn.disabled=false;});
  on("#drawer-start",async ()=>{
    toast("Starting local Chromium (loopback CDP)…");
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
    if(!url){toast("Type an address first.");return;}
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
    if(!sel){toast("Type a selector or visible text.");
      return;}
    const body=sel.startsWith("#")||sel.startsWith(".")||
      sel.includes("[")||sel.includes(">")
      ?{action:"click",source:"manual",selector:sel}
      :{action:"click",source:"manual",text:sel};
    const data=await browserAction(body,"Clicked.");
    if(data&&!data.needs_approval)await browserShot();});
  on("#drawer-type",async ()=>{
    const text=browserEl("#drawer-type-text").value;
    if(!text){toast("Type some text first.");return;}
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
      toast("Take over first: the agent is driving.");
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
      toast("Type something first, or use Enter key.");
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
  if(a)toast("Preview: "+a.dataset.artifact+
    " does not open here; nothing was loaded.");});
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
if("serviceWorker" in navigator&&navigator.serviceWorker.controller){
  navigator.serviceWorker.addEventListener("controllerchange",()=>{
    if(sessionStorage.getItem("ms-sw-reloaded"))return;
    sessionStorage.setItem("ms-sw-reloaded","1");
    location.reload();});}
