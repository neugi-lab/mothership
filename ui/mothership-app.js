/* MotherShip app shell — delta4 visual rescue.
   Mengganti mothership-app.js yang hilang dari bundle delta3.
   Tugas sempit: navigasi view, status header jujur, api() untuk
   shipmon.js, refreshLiveState() dari endpoint organisme bila ada.
   Tanpa backend: label Preview jujur, bukan unknown di mana-mana. */
(function(){
"use strict";
var VIEW_ALIAS={files:"ide",workspace:"ide",welcome:"welcome"};
function showView(name){
  var id="view-"+(VIEW_ALIAS[name]||name);
  var target=document.getElementById(id);
  if(!target)return false;
  document.querySelectorAll(".view").forEach(function(v){
    v.classList.toggle("active",v===target);});
  document.querySelectorAll("[data-view-link]").forEach(function(b){
    var on=(VIEW_ALIAS[b.dataset.viewLink]||b.dataset.viewLink)===
           (VIEW_ALIAS[name]||name);
    if(b.closest("nav.thumb"))b.setAttribute("aria-pressed",String(on));});
  window.__msView=name;return true;
}
document.addEventListener("click",function(e){
  var b=e.target.closest("[data-view-link]");
  if(b&&showView(b.dataset.viewLink))e.preventDefault();
});
var toggle=document.getElementById("sidebar-toggle");
if(toggle)toggle.addEventListener("click",function(){
  var c=document.body.classList.toggle("sidebar-collapsed");
  toggle.setAttribute("aria-expanded",String(!c));});
var about=document.getElementById("about-open"),
    aboutPop=document.getElementById("about-popover"),
    aboutClose=document.getElementById("about-close");
if(about&&aboutPop)about.addEventListener("click",function(){
  aboutPop.hidden=!aboutPop.hidden;
  about.setAttribute("aria-expanded",String(!aboutPop.hidden));});
if(aboutClose&&aboutPop)aboutClose.addEventListener("click",function(){
  aboutPop.hidden=true;});
window.api=async function(path,body){
  var ok=false;try{var x=new URL(String(path),location.href);
   ok=x.origin===location.origin&&String(path).indexOf("\\")<0&&/^\/api\//.test(x.pathname);}catch(e){}
  if(!ok)throw new Error("fetch_not_allowlisted");
  var r=await fetch(path,{method:body===undefined?"GET":"POST",
    credentials:"same-origin",
    headers:body===undefined?{}:{"Content-Type":"application/json"},
    body:body===undefined?undefined:JSON.stringify(body)});
  if(!r.ok)throw new Error(path+" -> "+r.status);
  return r.json();};
window.refreshLiveState=async function(){
  var hdr=document.getElementById("hdr-state");
  try{
    var st=await window.api("/api/organism-state");
    if(hdr){hdr.textContent="";hdr.classList.add("ms-status-dot","is-on");hdr.classList.remove("is-off");hdr.title="MotherShip: seq "+(st.seq!=null?st.seq:"-");hdr.setAttribute("aria-label",hdr.title);}
    window.__msLiveState=st;return st;
  }catch(e){
    if(hdr){hdr.textContent="";hdr.classList.add("ms-status-dot","is-off");hdr.classList.remove("is-on");hdr.title="MotherShip: preview";hdr.setAttribute("aria-label",hdr.title);}
    window.__msLiveState=null;return null;}
};
document.addEventListener("DOMContentLoaded",function(){
  if(!document.querySelector(".view.active"))showView("welcome");
  window.refreshLiveState();
});
})();

/* Panel icon header rollup (Rangga 15:55): activity/approval/checkpoint/browser
   jadi icon header, klik rollup overlay turun, Esc/klik luar tutup, satu panel. */
document.addEventListener("DOMContentLoaded",function(){
 var rail=document.getElementById("chat-rail"),actions=document.querySelector(".header-actions");
 if(!rail||!actions)return;
 rail.classList.add("ms-rail-overlay");rail.hidden=true;
 var wrap=document.createElement("div");wrap.className="ms-header-panels";
 var icons={activity:"M3 12h4l3 8 4-16 3 8h4",approval:"M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z",
  checkpoint:"M4 5v5h5M4.5 10a8 8 0 1 1-.6 5M12 8v5l3 2",
  browser:"M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M3 12h18"};
 var open=null,busy=false,lastIcon=null;
 ["activity","approval","checkpoint","browser"].forEach(function(name){
  var b=document.createElement("button");b.type="button";b.className="hdr-icon-btn ms-panel-icon";
  b.id="ms-panel-icon-"+name;b.title=name;b.setAttribute("aria-label",name);
  b.setAttribute("aria-expanded","false");
  b.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+icons[name]+'"/></svg>';
  b.onclick=function(ev){ev.stopPropagation();if(busy)return;busy=true;
   setTimeout(function(){busy=false},240);
   if(open===name){rail.hidden=true;open=null;b.setAttribute("aria-expanded","false");return;}
   var tab=document.getElementById("rail-tab-"+name);if(tab)tab.click();
   rail.hidden=false;open=name;lastIcon=b;
   wrap.querySelectorAll("button").forEach(function(x){x.setAttribute("aria-expanded",x===b?"true":"false")});
   window.__msPanelOpen=name;};
  wrap.appendChild(b);});
 actions.insertBefore(wrap,actions.firstChild);
 document.addEventListener("click",function(ev){
  if(open&&!rail.contains(ev.target)){rail.hidden=true;open=null;window.__msPanelOpen=null;if(lastIcon)lastIcon.focus();}});
 document.addEventListener("keydown",function(ev){
  if(ev.key==="Escape"&&open){rail.hidden=true;open=null;window.__msPanelOpen=null;if(lastIcon)lastIcon.focus();}});
 window.__msPanelIcons=true;
});

/* Approval rollout + Always allow scope/revoke (Rangga 15:57).
   Klik luar/Esc/timeout TIDAK approve. Default tidak always allow.
   Berbahaya tetap konfirmasi explicit. Audit di localStorage. */
document.addEventListener("DOMContentLoaded",function(){
 var pop=document.createElement("section");pop.className="ms-approval";pop.id="ms-approval";
 pop.hidden=true;pop.setAttribute("role","alertdialog");pop.setAttribute("aria-label","Approval menunggu");
 pop.innerHTML='<h3>MotherShip butuh approval</h3><p id="ms-approval-text">Jalankan build lokal?</p>'
  +'<div class="row"><button type="button" class="primary" id="ms-ap-approve" title="Approve sekali" aria-label="Approve sekali">✓</button>'
  +'<button type="button" id="ms-ap-reject" title="Tolak" aria-label="Tolak">✕</button>'
  +'<button type="button" id="ms-ap-always" title="Always allow" aria-label="Always allow">∞</button></div>'
  +'<div class="scope" id="ms-ap-scope" hidden><label>Scope <select id="ms-ap-scope-sel">'
  +'<option value="build:workspace">Build di workspace ini</option>'
  +'<option value="build:project">Build project ini</option></select></label>'
  +' <button type="button" id="ms-ap-revoke" title="Cabut Always allow" aria-label="Cabut Always allow">↩</button>'
  +'<div id="ms-ap-audit"></div></div>';
 document.body.appendChild(pop);
 var timer=null,lastFocus=null;
 function audit(msg){var a=JSON.parse(localStorage.getItem("ms-approval-audit")||"[]");
  a.push({t:Date.now(),msg:msg});localStorage.setItem("ms-approval-audit",JSON.stringify(a));
  pop.querySelector("#ms-ap-audit").textContent=msg;window.__msApprovalAudit=a;}
 function close(reason){pop.hidden=true;clearTimeout(timer);
  window.__msApprovalState=reason;var bi=document.getElementById("ms-panel-icon-approval");if(bi)bi.classList.remove("has-badge");if(lastFocus)lastFocus.focus();}
 window.__msApprovalDemo=function(dangerous){
  lastFocus=document.activeElement;pop.hidden=false;
  pop.querySelector("#ms-approval-text").textContent=dangerous?
   "Aksi berbahaya: tetap konfirmasi explicit, Always allow tidak berlaku.":
   "Jalankan build lokal di workspace ini?";
  pop.querySelector("#ms-ap-always").disabled=!!dangerous;
  window.__msApprovalState="waiting";var bi=document.getElementById("ms-panel-icon-approval");if(bi)bi.classList.add("has-badge");
  clearTimeout(timer);timer=setTimeout(function(){close("timeout-no-approve")},30000);};
 pop.querySelector("#ms-ap-approve").onclick=function(){audit("approve sekali");close("approved-once")};
 pop.querySelector("#ms-ap-reject").onclick=function(){audit("ditolak");close("rejected")};
 pop.querySelector("#ms-ap-always").onclick=function(){
  var scope=pop.querySelector("#ms-ap-scope-sel").value;
  localStorage.setItem("ms-always-allow",scope);
  pop.querySelector("#ms-ap-scope").hidden=false;
  audit("Always allow aktif: "+scope);window.__msAlwaysAllow=scope;};
 pop.querySelector("#ms-ap-revoke").onclick=function(){
  localStorage.removeItem("ms-always-allow");window.__msAlwaysAllow=null;
  audit("Always allow dicabut");};
 document.addEventListener("click",function(ev){
  if(!pop.hidden&&!pop.contains(ev.target))close("outside-no-approve");});
 document.addEventListener("keydown",function(ev){
  if(ev.key==="Escape"&&!pop.hidden)close("esc-no-approve");});
});
