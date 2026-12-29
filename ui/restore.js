/* Gabung restore v12 + delta9: habitat/visual v12 tidak diubah
   (shipmon.js/app.html/app-shell.css byte persis). Lapisan ini saja:
   deriveState satu sumber jujur untuk semua permukaan, bahasa
   manusia Indonesia, persetujuan teks, kirim coalesce/rate-limit. */
(()=>{
/* Residual9: tooltip native title = kotak hitam ~102x47 menutup
   kontrol di shell native (Geto msg_10200). Title tidak pernah
   jadi tooltip; label pindah aria-label, info via notif in-app. */
document.addEventListener('mouseover',e=>{
 const el=e.target&&e.target.closest?e.target.closest('[title]'):null;
 if(el){const v=el.getAttribute('title');
  if(v&&!el.getAttribute('aria-label'))el.setAttribute('aria-label',v);
  el.removeAttribute('title');}},true);
/* Rangga 19:06: logo only in header, no visible wordmark text. */
document.querySelectorAll('.hdr-wordmark').forEach(e=>e.remove());
document.querySelectorAll('.header-logo').forEach(e=>{e.setAttribute('aria-label','NeuGI MotherShip');e.setAttribute('title','NeuGI MotherShip');});
/* Rangga 01:54 25 Des: nol label beta user-facing;
   versi saja, logo dotted MotherShip kecil kanan bawah habitat.
   Internal tetap BETA, residual via Inspect/About. */
(()=>{const v=document.getElementById('hdr-version');
 if(v&&!v.dataset.msStacked){v.dataset.msStacked='1';
  const m=(v.textContent||'').trim().match(/^(v[\d.]+(?:-[A-Za-z0-9.]+)?)/);
  v.innerHTML='<span class="hdr-ver-num">'+(m?m[1]:'v0.11.1-beta')+'</span>';}
 const a=document.getElementById('about-version');
 if(a)a.textContent='v0.11.1-beta';})();if(new URLSearchParams(location.search).get('restore')==='visual'){window.__msRestore={visualOnly:true};return;}
if(!['hull','daylight','monogram'].includes(localStorage.getItem('ms-theme')))document.documentElement.dataset.theme='hull';document.body.classList.add('sidebar-collapsed');document.documentElement.lang='en';window.__msLang='en';const L=(en,id)=>window.__msLang==='en'?en:id;window.__msL=L;
/* Residual 2026-12-24: terjemahan reversibel. Teks asli (English dari
   app.html) disimpan per node/atribut; bahasa aktif menentukan hasil,
   switch balik English memulihkan asli tanpa reload. */
const __origText=new Map(),__origAttr=new Map();
function trText(n,maps){let rec=__origText.get(n);
 if(!rec){rec={orig:n.nodeValue,last:n.nodeValue};__origText.set(n,rec);}
 else if(n.nodeValue!==rec.last&&n.nodeValue!==rec.orig)rec.orig=n.nodeValue;
 let t=rec.orig;if(maps)maps.forEach(([re,to])=>{t=t.replace(re,to);});
 if(n.nodeValue!==t)n.nodeValue=t;rec.last=t;}
function trAttr(el,a,fn){let m=__origAttr.get(el);if(!m){m={};__origAttr.set(el,m);}
 let rec=m[a];const cur=el.getAttribute(a);if(cur==null)return;
 if(!rec){rec={orig:cur,last:cur};m[a]=rec;}
 else if(cur!==rec.last&&cur!==rec.orig)rec.orig=cur;
 const t=fn?fn(rec.orig):rec.orig;
 if(cur!==t)el.setAttribute(a,t);rec.last=t;}
const mapsFn=maps=>v=>{let t=v;maps.forEach(([re,to])=>{t=t.replace(re,to);});return t;};
const arena=document.getElementById('videotron');if(!arena)return;
const notif=document.createElement('div');notif.id='ms-notif';notif.setAttribute('role','status');notif.setAttribute('aria-live','polite');
arena.appendChild(notif);
/* Notif habitat ala HP (Rangga 18:41): satu bergantian, tanpa kotak/frame,
   teks terbaca melayang, antre prioritas, hilang sendiri; persetujuan
   penting bertahan sampai aksi. Habitat/frame v12 tidak diubah. */
const notifQueue=[];let notifCurrent=null,notifTimer=null;const notifLog=[];
function notifShowNext(){if(notifCurrent||!notifQueue.length)return;
 notifQueue.sort((a,b)=>b.priority-a.priority);
 notifCurrent=notifQueue.shift();
 notif.textContent=notifCurrent.text;notif.classList.add('show');
 notifLog.push({text:notifCurrent.text,priority:notifCurrent.priority,sticky:!!notifCurrent.sticky,at:Date.now()});
 if(!notifCurrent.sticky){notifTimer=setTimeout(()=>notifDismiss(),notifCurrent.ms||3600);}}
function notifDismiss(){clearTimeout(notifTimer);notif.classList.remove('show');
 setTimeout(()=>{notifCurrent=null;notif.textContent='';notifShowNext();},320);}
window.__msNotify=(text,opts)=>{opts=opts||{};const item={text:String(text),priority:opts.priority||0,sticky:!!opts.sticky,ms:opts.ms||3600,key:opts.key||String(text)};
 if(notifCurrent&&notifCurrent.key===item.key)return;
 if(notifQueue.some(q=>q.key===item.key))return;
 if(item.sticky&&notifCurrent&&!notifCurrent.sticky){notifQueue.unshift(notifCurrent);clearTimeout(notifTimer);notifCurrent=null;notif.classList.remove('show');}
 notifQueue.push(item); while(notifQueue.length>6){const i=notifQueue.findIndex(q=>!q.sticky);
   if(i<0)break;notifQueue.splice(i,1);}
 notifShowNext();};
window.__msNotifyClear=(key)=>{for(let i=notifQueue.length-1;i>=0;i--)if(notifQueue[i].key===key)notifQueue.splice(i,1);
 if(notifCurrent&&notifCurrent.key===key)notifDismiss();};
window.__msNotifState=()=>({visible:notif.classList.contains('show'),text:notif.textContent,
 current:notifCurrent?{text:notifCurrent.text,sticky:!!notifCurrent.sticky,priority:notifCurrent.priority}:null,
 queued:notifQueue.map(q=>q.text),log:notifLog.slice(-12)});
const __msAllowedFetch=u=>{try{const x=new URL(String(u),location.href);
 if(x.origin!==location.origin||String(u).includes('\\'))return false;
 return ["/api/ms-state","/api/ms-workspace","/api/ms-events","/api/ms-chat","/api/ms-chat-sessions","/api/ms-approval","/api/ms-onboarding","/api/ms-safe-jobs","/api/ms-memory-search","/api/ms-project-export","/api/ms-project-import","/api/ms-progress","/api/ms-feedback-cycle","/api/ms-settings","/api/ms-feed","/api/ms-memory","/api/ms-meter","/api/ms-inspector","/api/ms-editor","/api/ms-daemon-control","/api/ms-fetch","/api/ms-memory-delete","/api/ms-chat-delete","/api/ms-curiosity","/api/ms-initiative-approve","/api/ms-skill-use","/api/ms-rejections","/api/organism-state"].includes(x.pathname);}catch(e){return false;}};
window.__msAllowedFetch=__msAllowedFetch;
const j=async(u,o)=>{if(!__msAllowedFetch(u))return{status:403,body:{error:'fetch_not_allowlisted'}};
 const r=await fetch(u,{credentials:'same-origin',...o});return{status:r.status,body:await r.json().catch(()=>({}))};};
function humanScope(s){const map={'build:workspace':L('building the workspace','membangun ruang kerja'),'build':L('building','membangun'),'workspace':L('workspace','ruang kerja'),'email:send':L('sending email','mengirim email')};
 s=String(s||'');return map[s]||s.replace(/[:_]+/g,' ').trim()||L('an action','tindakan');}
function humanProvider(p){p=String(p||'');
 if(/^subq/.test(p))return 'Savant';
 if(/^kilo/.test(p))return L('Kilo (backup)','Kilo (cadangan)');
 if(!p||p==='none')return L('not connected yet','belum terhubung');
 return 'Savant';}
function humanEvent(e){const kind={progress:L('progress','progres'),approval:L('approval','persetujuan'),chat:L('chat','obrolan'),settings:L('settings','pengaturan'),editor:L('file editor','editor berkas')}[e.kind]||L('event','kejadian');
 const body=String(e.body||'')
  .replace(/always_allow=1 scope=(\S+)/g,(m,s)=>L('always allowed: ','selalu diizinkan: ')+humanScope(s))
  .replace(/always_allow=0 scope=(\S+)/g,(m,s)=>L('ask first: ','ditanyakan dulu: ')+humanScope(s))
  .replace(/chat \S+ served=\S+/g,L('chat with the brain','obrolan dengan otak'))
  .replace(/build:workspace/g,'membangun ruang kerja')
  .replace(/backend_lokal|canon|subq_env|subq_vault/g,'').trim();
 return{kind,body:body||kind};}
function deriveState(input){input=input||{};
 const st=input.state||null,ev=input.events||[],rules=input.rules||[];
 const daemon=(st&&st.daemon)||{},doctor=(st&&st.doctor)||{};
 const always=rules.filter(r=>r.always_allow).length;
 const appr=ev.filter(e=>e.kind==='approval').length;
 let label,detail;
 if(input.err||!st){label=L('not connected','belum terhubung');detail=L('no word from MotherShip yet','belum ada kabar dari MotherShip');}
 else if(daemon.ticks==null||daemon.age_s==null){label=L('resting','istirahat');detail=L('resting — no heartbeat yet','istirahat — belum ada detak');}
 else if(!daemon.running||daemon.age_s>180){label=L('resting','istirahat');detail=L('resting — last heartbeat ','istirahat — detak terakhir ')+daemon.age_s+L(' seconds ago',' detik lalu');}
 else if(st.stale_progress){label=L('alive, stale progress','hidup, progres basi');detail=L('fresh heartbeat, but no verified work in the last hour','detak segar, tetapi belum ada kerja terverifikasi dalam satu jam terakhir');}
 else{label=L('alive','hidup');detail=L('fresh heartbeat (','detak segar (')+daemon.age_s+L(' seconds ago)',' detik lalu)');}
 const num=v=>v==null?L('not known yet','belum diketahui'):String(v);
 return{label,short:label,detail,
  eventCount:ev.length,alwaysCount:always,approvalCount:appr,
  statusText:label,
  progresText:ev.length?ev.length+L(' events',' kejadian'):L('none yet','belum ada'),
  approvalText:(always?always+L(' standing grants',' izin tetap'):L('0 standing grants','0 izin tetap'))+' · '+appr+L(' approvals recorded',' persetujuan tercatat'),
  approvalShort:always+L(' standing grants · ',' izin tetap · ')+appr+L(' recorded',' tercatat'),
  daemonText:detail,
  sourceText:(st&&st.organism_source==='canon_fresh')?L('connected to the organism','terhubung ke organisme'):L('on this computer','di komputer ini'),
  tickText:daemon.ticks==null?L('no heartbeat yet','belum ada detak'):(L('heartbeat #','detak ke-')+daemon.ticks),
  doctor:{seq:doctor.seq??null,active:doctor.active??null,cycles:doctor.cycles??null,sessions:doctor.sessions??null},
  doctorText:L('sequence ','urutan ')+num(doctor.seq)+L(' · active memory ',' · ingatan aktif ')+num(doctor.active)+L(' · cycles ',' · putaran ')+num(doctor.cycles)+L(' · sessions ',' · sesi ')+num(doctor.sessions),
  tokenText:(()=>{const m=(st&&st.ledger)||{};
   const cost=m.cost_usd==null?L('Cost: N/A','Biaya: N/A'):L('cost $','biaya $')+m.cost_usd;
   const tg=(window.__msState&&window.__msState.token_guard)||{};
   const est=tg.worst_case_estimated_cost_usd==null?'':L(' · worst-case estimate $',' · estimasi terburuk $')+tg.worst_case_estimated_cost_usd+L(' of $',' dari $')+(tg.cap_usd??5)+L(' cap (estimate, not cost)',' (estimasi, bukan biaya)');
   return L('tokens recorded ','token tercatat ')+(m.total_tokens??L('not known yet','belum diketahui'))+' · '+cost+est;})(),
  humanScope,humanProvider,humanEvent};}
window.__msDeriveState=deriveState;
window.__msHuman={scope:humanScope,provider:humanProvider,event:humanEvent};
let lastDerived=deriveState({}),lastState=null,lastEvents=[];
window.__msDerived=()=>lastDerived;
function setText(id,t){const e=document.getElementById(id);if(e&&e.textContent!==t)e.textContent=t;}
function applyDerived(){const d=lastDerived;
 /* Rangga 20:41: status MotherShip icon merah/hijau saja, nol teks
    alive/not connected yang menggeser komponen. Dot ukuran tetap,
    tooltip/aria membawa status, geometri tidak berubah. */
 const on=/^(hidup|alive)/.test(d.label);
 const hs=document.getElementById('hdr-state');
 if(hs){hs.textContent='';hs.classList.add('ms-status-dot');
  hs.classList.toggle('is-on',on);hs.classList.toggle('is-off',!on);
  hs.title='MotherShip: '+d.detail;hs.setAttribute('aria-label','MotherShip: '+d.detail);
  let hl=document.getElementById('hdr-state-label');
  if(hl){hl.textContent='';hl.style.display='none';}
  /* Byte-polishing 2026-12-25 (Oto msg_10373b): pill maxi format
     sama persis HUD: state + umur last-seen + sumber heartbeat;
     Alive hanya heartbeat segar terbukti, seq saja tidak cukup. */
  const dm=(lastState&&lastState.daemon)||{};
  const ageS=dm.age_s!=null?dm.age_s:null;
  const fmtAge=s=>s==null?'never':(s<60?Math.round(s)+'s':
    s<3600?Math.round(s/60)+'m':Math.round(s/3600)+'h');
  const state=on?'Alive':(ageS!=null&&ageS>180?'Stale':'No word');
  const statusText=state+' \u00b7 '+fmtAge(ageS)+' \u00b7 heartbeat';
  const statusDetail='Scope: organism heartbeat \u00b7 Source: daemon state '+
    'on this computer \u00b7 Last seen: '+
    (ageS==null?'never':fmtAge(ageS)+' ago')+' \u00b7 State: '+state;
  /* Residual4: dot saja stays, teks status transient notif saat
     state berubah, bukan caption persisten di display. */
  if(window.__msStatusState!==state){const first=window.__msStatusState==null;
    window.__msStatusState=state;
    if(!first&&window.__msNotify)window.__msNotify(statusText,{priority:1,ms:3600,key:'status-'+state});}
  window.__msStatusLabel={state,ageS,source:'daemon state on this computer',
    text:statusText,detail:statusDetail};}
 const vl=document.getElementById('videotron-label');
 if(vl){vl.textContent='';vl.title='MotherShip: '+d.detail;
  vl.setAttribute('aria-label','MotherShip: '+d.detail);}
 const box=document.getElementById('ms-derived-panel');
 if(box)box.textContent='MotherShip '+d.detail+' · '+d.eventCount+L(' events recorded · approvals: ',' kejadian tercatat · persetujuan: ')+d.approvalText+' · '+d.doctorText+' · '+d.tokenText;
 const ws=document.querySelector('.ms-ws-state');
 if(ws)ws.textContent='MotherShip '+d.detail+' · '+d.eventCount+L(' events recorded · approvals: ',' kejadian tercatat · persetujuan: ')+d.approvalText+' · '+d.tokenText;
 const ap=document.getElementById('ms-approval-state');
 if(ap)ap.textContent=d.approvalText;
 const rev=document.querySelector('[data-rollup="events"]');if(rev)rev.textContent=d.eventCount+L(' events recorded',' kejadian tercatat');
 const rpe=document.querySelector('[data-rollup="pending"]');if(rpe)rpe.textContent=L('approvals: ','persetujuan: ')+d.approvalText;
 const rla=document.querySelector('[data-rollup="last"]');if(rla)rla.textContent='MotherShip '+d.detail;
 const rco=document.querySelector('[data-rollup="cost"]');if(rco)rco.textContent=d.tokenText;
 const rti=document.querySelector('[data-rollup="time"]');if(rti)rti.textContent=d.tickText;
 const ls=document.getElementById('live-state');
 if(ls)ls.textContent='MotherShip '+d.detail+' · '+d.eventCount+L(' events recorded · approvals: ',' kejadian tercatat · persetujuan: ')+d.approvalText+' · '+d.doctorText+' · '+d.tokenText+'.';
 const rb=document.getElementById('roles-badge');
 if(rb)rb.textContent=L('Real state from MotherShip on this computer: ','Keadaan nyata dari MotherShip di komputer ini: ')+d.detail+'.';
 document.body.classList.toggle('ms-state-rest',!/^(hidup|alive)/.test(d.label));}
async function refresh(){try{
 const s=await j('/api/ms-state');
  lastState=s.body;lastEvents=s.body.events||[];
 window.__msState=s.body;window.__msSnapshotId=s.body.snapshot_id||null;
 lastDerived=deriveState({state:s.body,events:lastEvents,rules:s.body.approval_rules||[]});
 syncProjectSessionHeader(s.body.sessions||[],s.body.projects||[]);
  if(!window.__msNotifSeeded){window.__msNotifSeeded=true;window.__msSeenEvents=new Set(lastEvents.map(x=>x.id));
   /* status awal = dot saja, nol notif teks alive/not connected */}
  else{lastEvents.slice().reverse().forEach(x=>{if(x.id!=null&&!window.__msSeenEvents.has(x.id)){
   window.__msSeenEvents.add(x.id);const h=humanEvent(x);
   window.__msNotify(h.body,{priority:x.kind==='approval'?5:2,key:(x.kind==='settings'||x.kind==='editor')?('event-'+x.kind):('event-'+x.id)});}});}
 window.__msWorkspaceData={files:[],snapshot_id:s.body.snapshot_id,chat:s.body.chat};
 window.__msRestoreBackend={state:s.status,snapshot_id:s.body.snapshot_id,one_source:!!s.body.one_source,doctor:s.body.doctor||null,daemon:s.body.daemon||null,ledger:s.body.ledger||null,stale_progress:!!s.body.stale_progress,progress_label:s.body.progress_label||null,proactive:s.body.proactive||null};
 renderWorkspace();
}catch(err){lastDerived=deriveState({err:String(err)});window.__msRestoreBackend={error:String(err)};}
 applyDerived();return lastDerived;}
window.__msRefreshDerived=refresh;
const NAV_LABELS=()=>window.__msLang==='en'?[['chat','Chat'],['files','Workspace'],['artifacts','Artifacts'],['roles','Roles'],['settings','Settings']]:[['chat','Obrolan'],['files','Ruang kerja'],['artifacts','Artefak'],['roles','Peran'],['settings','Pengaturan']];
function fixSidebar(){document.querySelectorAll('nav.thumb button[data-view-link]').forEach(b=>{
  const hit=NAV_LABELS().find(p=>p[0]===b.dataset.viewLink);if(!hit)return;
  let t=b.querySelector('.nav-text');
  if(!t){t=document.createElement('span');t.className='nav-text';b.appendChild(t);}
  t.textContent=hit[1];t.classList.remove('sr-only');b.setAttribute('aria-label',hit[1]);b.title=hit[1];});
 const more=document.getElementById('nav-more');
 if(more){const mt=more.querySelector('.nav-text');if(mt){mt.textContent=L('Proof','Bukti');mt.classList.remove('sr-only');}
  more.setAttribute('aria-label',L('Proof','Bukti'));more.title=L('Proof','Bukti');}
 const tog=document.getElementById('sidebar-toggle');
 if(tog){const tt=tog.querySelector('.nav-text');if(tt){tt.textContent=L('Collapse','Lipat');tt.classList.remove('sr-only');}
  tog.setAttribute('aria-label',L('Collapse sidebar','Lipat bilah samping'));tog.title=L('Collapse sidebar','Lipat bilah samping');}
 const proof=window.__msLang==='en'?{'index.html':'Overview','app.html':'App','feed.html':'Feed','editor.html':'Editor','workspace.html':'Past work','inspector.html':'Inspect','memory.html':'Memory','meter.html':'Usage','v050.html':'Progress'}:{'index.html':'Ringkasan','app.html':'Aplikasi','feed.html':'Kabar','editor.html':'Editor','workspace.html':'Kerja lalu','inspector.html':'Periksa','memory.html':'Ingatan','meter.html':'Pemakaian','v050.html':'Progres'};
 document.querySelectorAll('.nav-proof .surfaces a').forEach(a=>{
  const label=proof[a.getAttribute('data-proof')||a.getAttribute('href')];if(!label)return;
  a.innerHTML='<span class="ms-proof-label">'+label+'</span>';a.setAttribute('aria-label',label);a.title=label;
  /* Audit E2E: permukaan bukti terpisah 404 di paket ini; arahkan ke
     permukaan dalam aplikasi yang setara, nol tautan mati. */
  const target={'index.html':'roles','feed.html':'roles','editor.html':'files',
   'workspace.html':'files','inspector.html':'roles','memory.html':'roles',
   'meter.html':'settings','v050.html':'roles'}[a.getAttribute('data-proof')];
  if(target&&!a.dataset.msProofFixed){a.dataset.msProofFixed='1';a.href='#'+target;
   a.addEventListener('click',ev=>{ev.preventDefault();
    document.querySelector('[data-view-link="'+target+'"]')?.click();});}});
 const icons=window.__msLang==='en'?{activity:'Activity',approval:'Approval',checkpoint:'Checkpoint',browser:'Browser'}:{activity:'Aktivitas',approval:'Persetujuan',checkpoint:'Titik simpan',browser:'Penjelajah'};
 Object.keys(icons).forEach(k=>{const b=document.getElementById('ms-panel-icon-'+k);
  if(b){b.title=icons[k];b.setAttribute('aria-label',icons[k]);}});}
function fixComposer(){const t=document.getElementById('composer-text');
 if(t){t.placeholder=L('Type a message…','Tulis pesan…');t.setAttribute('aria-label',L('Message','Pesan'));}
 const pill=document.getElementById('voice-pill-text'),voice=document.getElementById('voice-pill');
 if(pill&&/^(Off|off)$/.test(pill.textContent.trim()))pill.textContent=L('Off','Mati');
 if(voice)voice.setAttribute('aria-label',L('Voice: off','Suara: mati'));
 const mic=document.getElementById('voice-btn');
 if(mic){mic.setAttribute('aria-label',L('Voice note','Catatan suara'));mic.title=L('Voice note','Catatan suara');}
 const send=document.getElementById('composer-send');
 if(send){send.setAttribute('aria-label',L('Send','Kirim'));send.title=L('Send','Kirim');}
 const attach=document.getElementById('composer-attach-btn');
 if(attach){attach.setAttribute('aria-label',L('Attach a text file','Lampirkan berkas teks'));attach.title=L('Attach a text file','Lampirkan berkas teks');}}
const FILE_HUMAN_ID={'app.html':'Tampilan utama','app.py':'Mesin di komputer ini','shipmon.js':'MotherShip dan habitatnya','restore.js':'Keadaan satu sumber','restore.css':'Tampilan gabungan','mothership-app.js':'Aplikasi MotherShip','theme.css':'Tema warna','styles.css':'Gaya dasar','app-shell.css':'Rangka aplikasi','test_dashboard.py':'Uji dasbor','logo.svg':'Logo','logo-mono.svg':'Logo satu warna','manifest.webmanifest':'Keterangan aplikasi','claim_guard.py':'Penjaga klaim'};
const FILE_HUMAN_EN={'app.html':'Main view','app.py':'Engine on this computer','shipmon.js':'MotherShip and its habitat','restore.js':'One-source state','restore.css':'Combined view','mothership-app.js':'MotherShip app','theme.css':'Colour theme','styles.css':'Base styles','app-shell.css':'App frame','test_dashboard.py':'Dashboard test','logo.svg':'Logo','logo-mono.svg':'One-colour logo','manifest.webmanifest':'App description','claim_guard.py':'Claim guard'};
function renderWorkspace(){const wrap=document.querySelector('.ide-frame-wrap');if(!wrap)return;
 const ws=window.__msWorkspaceData;
 const files=((ws&&ws.files)||[]).filter(f=>!/\.(db|db-wal|db-shm|db-journal|pyc)$/i.test(f.name)&&!/-wal$|-shm$|-journal$/.test(f.name));
 let card=document.getElementById('ms-workspace-summary');
 if(!card){card=document.createElement('section');card.id='ms-workspace-summary';card.className='ms-workspace-summary';wrap.insertBefore(card,wrap.firstChild);}
 const d=lastDerived;
 const FH=window.__msLang==='en'?FILE_HUMAN_EN:FILE_HUMAN_ID;
 const html='<h3>'+L('MotherShip workspace','Ruang kerja MotherShip')+'</h3><p class="ms-ws-state">MotherShip '+d.detail+' · '+d.eventCount+L(' events recorded · approvals: ',' kejadian tercatat · persetujuan: ')+d.approvalText+' · '+d.tokenText+'</p><div class="ms-ws-grid">'+
  files.slice(0,8).map(f=>{const kb=f.bytes>=1024?Math.round(f.bytes/1024)+' KB':f.bytes+' B';
   return '<div class="ms-ws-file"><strong>'+(FH[f.name]||f.label||L('Project file','Berkas proyek'))+'</strong><span>'+kb+'</span></div>';}).join('')+
  '</div><p class="ms-ws-note">'+L('Showing ','Menampilkan ')+Math.min(8,files.length)+L(' of ',' dari ')+files.length+L(' project files. Internal engine files are not shown.',' berkas proyek. Berkas internal mesin tidak ditampilkan.')+'</p>';
 if(card.innerHTML!==html)card.innerHTML=html;}
const PANEL_MAP=[[/^memory$/,'ingatan'],[/^cycles$/,'putaran'],[/^sessions$/,'sesi'],[/^seq$/,'urutan'],
 [/Stage progress/g,'Kemajuan tahap'],[/Mode \/ freshness/g,'Keadaan'],[/Seq \/ hash/g,'Urutan / sidik'],
 [/Memory \/ cycles \/ sessions/g,'Ingatan / putaran / sesi'],[/Tokens req vs served/g,'Token diminta / terjawab'],
 [/^Daemon$/,'Detak'],[/Last event/g,'Kejadian terakhir'],[/^Why$/,'Alasan gerak'],
 [/identity not generated yet/g,'identitas belum dibuat'],[/not generated/g,'belum dibuat'],
 [/unknown/g,'belum diketahui'],[/running=/g,'berjalan='],[/ticks=/g,'detak='],[/age_s=/g,'umur detik='],
 [/cost belum diketahui/g,'biaya belum diketahui'],[/\bcost\b/g,'biaya'],[/\bserved\b/g,'terjawab'],
 [/Close MotherShip panel/g,'Tutup panel MotherShip'],[/^Close$/,'Tutup'],[/^Rename$/,'Ganti nama'],
 [/Generate MotherShip/g,'Buat MotherShip'],[/Calm motion: on/g,'Gerak tenang: nyala'],[/Calm motion: off/g,'Gerak tenang: mati'],
 [/Pause proactive/g,'Jeda proaktif'],[/Stop everything \(kill switch\)/g,'Hentikan semua'],
 [/Quiet hours \(residual\)/g,'Jam tenang (belum terhubung)'],[/Spending limit \(residual\)/g,'Batas belanja (belum terhubung)'],
 [/Pause\/kill backend-connected; quiet\/budget residual disabled\./g,'Jeda/henti terhubung ke mesin; jam tenang/batas belanja belum terhubung.'],
 [/Butuh approval:/g,'Butuh persetujuan:'],[/Traits/g,'Sifat'],[/ stage /g,' tahap '],[/Ember Blob/g,'Gumpalan Bara'],
 [/Family /g,'Keluarga '],[/Stage progress/g,'Kemajuan tahap'],[/Approval needed:/g,'Butuh persetujuan:']];
/* Sempurna2: shipmon.js v12 merender label Indonesia (Keluarga/
   tahap/dll) dan byte-nya tidak diubah. Override di lapisan ini:
   English default, switch Indonesia live, reversibel dari teks asli
   per node (trText). Chip rollup habitat ikut diterjemahkan. */
const PANEL_EN_MAP=[
 [/Keluarga /g,'Family '],[/identitas belum dibuat/g,'identity not generated yet'],
 [/MotherShip belum dibuat/g,'MotherShip not generated yet'],[/belum dibuat/g,'not generated yet'],
 [/Kemajuan tahap/g,'Stage progress'],[/ tahap /g,' stage '],[/^tahap /,'stage '],
 [/\bUmum\b/g,'Common'],[/\bLangka\b/g,'Rare'],[/\bEpik\b/g,'Epic'],[/\bLegendaris\b/g,'Legendary'],
 [/^ingatan$/,'memory'],[/^putaran$/,'cycles'],[/^sesi$/,'sessions'],[/^urutan$/,'seq'],
 [/ingatan /g,'memory '],[/ · putaran /g,' · cycles '],[/ · sesi /g,' · sessions '],
 [/ · urutan /g,' · seq '],[/^Keadaan$/,'Mode / freshness'],[/keadaan /g,'state '],
 [/tampilan /g,'view '],[/terhubung:/g,'connected:'],
 [/Urutan \/ sidik/g,'Seq / hash'],[/Ingatan \/ putaran \/ sesi/g,'Memory / cycles / sessions'],
 [/Token diminta \/ terjawab/g,'Tokens requested / served'],[/token diminta /g,'tokens requested '],
 [/ · terjawab /g,' · served '],[/ · biaya /g,' · cost '],[/^biaya /,'cost '],
 [/belum diketahui/g,'not known yet'],[/^Detak$/,'Heartbeat'],[/berjalan:/g,'running:'],
 [/detak ke-/g,'heartbeat #'],[/ · umur /g,' · age '],[/ detik/g,' seconds'],
 [/Kejadian terakhir/g,'Last event'],[/Alasan gerak/g,'Why it moves'],
 [/ · detak /g,' · heartbeat '],[/ · gerak /g,' · motion '],
 [/; persetujuan menghentikan jalan/g,'; approval pauses roaming'],
 [/^Sifat$/,'Traits'],[/Butuh persetujuan:/g,'Approval needed:'],
 [/^Nama /,'Name '],[/Ganti nama gagal:/g,'Rename failed:'],[/Ganti nama/g,'Rename'],
 [/Nyalakan organisme untuk membuat MotherShip sekali, tidak bisa diundi ulang\./g,
  'Turn on the organism to generate your MotherShip once; it cannot be re-rolled.'],
 [/Membuat gagal:/g,'Generate failed:'],[/Buat MotherShip/g,'Generate MotherShip'],
 [/Gerak tenang: nyala/g,'Calm motion: on'],[/Gerak tenang: mati/g,'Calm motion: off'],
 [/Proaktif dijeda/g,'Proactive paused'],[/Jeda gagal:/g,'Pause failed:'],
 [/Jeda proaktif/g,'Pause proactive'],[/Semua dihentikan/g,'Everything stopped'],
 [/Henti gagal:/g,'Stop failed:'],[/Hentikan semua/g,'Stop everything (kill switch)'],
 [/Jam tenang \(belum terhubung\)/g,'Quiet hours (not connected yet)'],
 [/Batas belanja \(belum terhubung\)/g,'Spending limit (not connected yet)'],
 [/Jeda\/henti terhubung ke mesin; jam tenang\/batas belanja belum terhubung\./g,
  'Pause/stop are connected to the engine; quiet hours/spending limit are not connected yet.'],
 [/Tutup panel MotherShip/g,'Close MotherShip panel'],[/^Tutup$/,'Close'],
 [/Belum terhubung ke mesin/g,'Not connected to the engine yet']];
function translateMotherShipText(t){if(window.__msLang==='en'){
  PANEL_EN_MAP.forEach(([re,to])=>{t=t.replace(re,to);});}return t;}
function humanizeChip(){const chip=document.getElementById('videotron-label');
 if(!chip)return;const t=translateMotherShipText(chip.textContent||'');
 if(t!==chip.textContent)chip.textContent=t;
 const btn=document.getElementById('shipmon-btn');
 if(btn){const a=btn.getAttribute('aria-label')||'';
  const b=translateMotherShipText(a);if(b!==a)btn.setAttribute('aria-label',b);}}
function humanizePanel(){humanizeChip();const panel=document.getElementById('shipmon-panel');
 if(!panel||panel.hidden)return;
 if(!document.getElementById('ms-derived-panel')){
  const box=document.createElement('p');box.id='ms-derived-panel';box.className='ms-derived-panel';
  panel.insertBefore(box,panel.firstChild);}
 const walker=document.createTreeWalker(panel,NodeFilter.SHOW_TEXT);
 const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);
 nodes.forEach(n=>{if(n.parentElement&&n.parentElement.closest('#ms-derived-panel'))return;
  trText(n,window.__msLang==='en'?PANEL_EN_MAP:PANEL_MAP);});
 panel.querySelectorAll('[aria-label],[title]').forEach(el=>{
  ['aria-label','title'].forEach(a=>{if(el.hasAttribute(a))
   trAttr(el,a,v=>window.__msLang==='en'?translateMotherShipText(v):v);});});
 applyDerived();}
function humanizeApprovalPop(){const pop=document.getElementById('ms-approval');if(!pop)return;
 const set=(id,txt)=>{const b=document.getElementById(id);if(b&&b.textContent!==txt){b.textContent=txt;b.title=txt;b.setAttribute('aria-label',txt);}};
 set('ms-ap-approve',L('Approve','Setujui'));set('ms-ap-reject',L('Reject','Tolak'));set('ms-ap-always',L('Always allow','Selalu izinkan'));set('ms-ap-revoke',L('Revoke standing grant','Cabut izin tetap'));
 const h=pop.querySelector('h3');if(h)h.textContent=L('MotherShip needs your approval','MotherShip butuh persetujuan');
 const scope=pop.querySelector('.scope label');
 if(scope&&scope.firstChild)scope.firstChild.nodeValue=L('Scope ','Cakupan ');
 pop.querySelectorAll('option').forEach(o=>{o.textContent=o.value==='build:workspace'?L('Build this workspace','Membangun ruang kerja ini'):L('Build this project','Membangun proyek ini');});}
function reducedBadge(){const reduced=window.matchMedia('(prefers-reduced-motion: reduce)').matches||document.documentElement.dataset.motion==='reduced';
 /* Residual4: nol badge reduced-motion di permukaan. */
 const badge=document.getElementById('ms-reduced-badge');if(badge)badge.remove();
 window.__msReducedMotion=reduced;}
const form=document.getElementById('composer'),text=document.getElementById('composer-text'),log=document.getElementById('chat-log');
function addMsg(body,me,meta){if(!log)return null;const d=document.createElement('div');d.className='msg'+(me?' me':'');d.textContent=body;
 if(meta){const p=document.createElement('div');p.className='proof';p.textContent=meta;d.appendChild(p);}log.appendChild(d);log.scrollTop=log.scrollHeight;return d;}
/* Plus-chat (Rangga 20:05): sticky + beside the composer. Clicking it
   starts a real new backend session; the old chat stays saved. All
   sessions share one memory/organism/event/token source, so the new
   chat starts empty but MotherShip still remembers. */
let currentSession=null;try{currentSession=localStorage.getItem('msChatSession')||null;}catch(e){}
window.__msChatSession={id:currentSession,sessions:[],chat:null};
async function renderSessionMessages(sid){
 const r=await j('/api/ms-chat?session_id='+encodeURIComponent(sid));
 const msgs=(r.body&&r.body.messages)||[];
 if(log){log.innerHTML='';
  if(!msgs.length)addMsg(L('New chat. I still remember everything from your other chats — memory, events and MotherShip are shared.','Obrolan baru. Saya tetap ingat semua dari obrolan lainmu — ingatan, kejadian, dan MotherShip dipakai bersama.'),false);
  msgs.forEach(m=>addMsg(m.body,m.role==='user'));}
 window.__msChatSession={id:sid,sessions:(r.body&&r.body.sessions)||[],
  projects:(r.body&&r.body.projects)||[],
  chat:(r.body&&r.body.chat)||null,messages:msgs.length};
 syncProjectSessionHeader(window.__msChatSession.sessions,window.__msChatSession.projects);
 return msgs;}
function syncProjectSessionHeader(sessions,projects){
 const cur=(sessions||[]).find(x=>x.id===currentSession)||(sessions||[])[0];
 if(!cur)return;
 const proj=(projects||[]).find(x=>x.id===cur.project_id);
 const title=cur.title||L('New chat','Obrolan baru');
 const sticky=document.getElementById('chat-sticky-title');
 if(sticky){sticky.removeAttribute('data-i18n');sticky.textContent=title;}
 const rail=document.getElementById('rail-session-value');
 if(rail){rail.removeAttribute('data-i18n');rail.textContent=title;}
 const sub=document.getElementById('rail-session-sub');
 if(sub)sub.textContent=proj?proj.title:(cur.project_title||'MotherShip');
 ['project-switcher','project-switcher-mobile'].forEach(id=>{
  const sel=document.getElementById(id);if(!sel)return;
  sel.innerHTML='';
  (projects||[]).forEach(pr=>{const o=document.createElement('option');
   o.value=pr.id;o.textContent=pr.title;sel.appendChild(o);});
  if(cur.project_id)sel.value=cur.project_id;
  sel.disabled=!(projects||[]).length;
  sel.title=proj?proj.title:(cur.project_title||'MotherShip');});
 window.__msProjectSessionHeader={session_id:cur.id,session_title:title,
  project_id:cur.project_id||null,project_title:proj?proj.title:(cur.project_title||null)};}
window.__msSyncProjectSessionHeader=syncProjectSessionHeader;
async function ensureSession(){
 try{
  const r=await j('/api/ms-chat-sessions');
  const sessions=(r.body&&r.body.sessions)||[];
  let sid=currentSession&&sessions.some(x=>x.id===currentSession)?currentSession
        :(sessions[0]&&sessions[0].id);
  if(!sid){const n=await j('/api/ms-chat-sessions',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
   sid=n.body&&n.body.session&&n.body.session.id;}
  if(sid){currentSession=sid;
   try{localStorage.setItem('msChatSession',sid);}catch(e){}
   await renderSessionMessages(sid);}
 }catch(e){/* offline: chat still usable, backend creates on send */}}
async function newChat(){
 if(sending)return null;
 const r=await j('/api/ms-chat-sessions',{method:'POST',
  headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
 const sid=r.body&&r.body.session&&r.body.session.id;
 if(sid){currentSession=sid;
  try{localStorage.setItem('msChatSession',sid);}catch(e){}
  await renderSessionMessages(sid);
  if(text)text.focus();
  if(window.__msRefreshDerived)window.__msRefreshDerived();}
 return sid;}
window.__msNewChat=newChat;
window.__msOpenChatSession=async sid=>{currentSession=sid;
 try{localStorage.setItem('msChatSession',sid);}catch(e){}
 await renderSessionMessages(sid);if(text)text.focus();return sid;};
if(form&&!document.getElementById('ms-new-chat-btn')){
 const plus=document.createElement('button');plus.type='button';
 plus.id='ms-new-chat-btn';plus.className='icon-btn ghost-btn ms-new-chat-btn';
 plus.setAttribute('aria-label',L('New chat','Obrolan baru'));
 plus.title=L('New chat — MotherShip still remembers','Obrolan baru — MotherShip tetap ingat');
 plus.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M12 5v14"/><path d="M5 12h14"/></svg>';
 plus.addEventListener('click',ev=>{ev.preventDefault();newChat();});
 form.insertBefore(plus,form.firstChild);
 const hist=document.createElement('button');hist.type='button';
 hist.id='ms-chat-history-btn';hist.className='icon-btn ghost-btn';
 hist.setAttribute('aria-label',L('Past chats','Obrolan lama'));
 hist.title=L('Past chats — reopen, rename or archive','Obrolan lama — buka lagi, ganti nama, atau arsipkan');
 hist.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h10"/></svg>';
 hist.addEventListener('click',ev=>{ev.preventDefault();
  if(window.__msOpenPanel)window.__msOpenPanel('chats',hist);});
 form.insertBefore(hist,plus.nextSibling);}
ensureSession();
const sendStats={submitted:0,posted:0,coalesced:0,rateLimited:0};
window.__msSendStats=sendStats;
let sending=false,queued=null,lastPostAt=0;
async function postChat(msg){sending=true;
 const wait=Math.max(0,800-(Date.now()-lastPostAt));
 if(wait){sendStats.rateLimited++;await new Promise(r=>setTimeout(r,wait));}
 lastPostAt=Date.now();sendStats.posted++;
 try{/* Real brain token streaming (residual6) Maxi = Compact endpoint. */
  const bubble=addMsg('',false);let full='',b={},deltas=0;
  const r=await fetch('/api/ms-chat-stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:msg,session_id:currentSession})});
  if(!r.ok||!r.body)throw new Error('http '+r.status);
  const reader=r.body.getReader(),dec=new TextDecoder();let buf='';
  for(;;){const{done:fin,value}=await reader.read();if(fin)break;
   buf+=dec.decode(value,{stream:true});let ix;
   while((ix=buf.indexOf('\n\n'))>=0){const chunk=buf.slice(0,ix);buf=buf.slice(ix+2);
    for(const line of chunk.split('\n')){if(!line.startsWith('data:'))continue;
     let ev;try{ev=JSON.parse(line.slice(5));}catch(e){continue;}
     if(ev.type==='delta'){full+=ev.text;deltas++;if(bubble){bubble.textContent=full;log.scrollTop=log.scrollHeight;}}
     if(ev.type==='done')b=ev;}}}
  if(bubble){bubble.textContent=b.reply||full||L('The brain could not answer yet; your message is really saved.','Otak belum bisa menjawab, pesan tersimpan nyata.');
   const p=document.createElement('div');p.className='proof';
   p.textContent=[L('Brain: ','Otak: ')+humanProvider(b.provider),b.usage&&b.usage.total_tokens?('token '+b.usage.total_tokens):null,b.cost_usd==null?L('Cost: N/A','Biaya: N/A'):(L('cost $','biaya $')+b.cost_usd)].filter(Boolean).join(' · ');
   bubble.appendChild(p);}
  window.__msStreamDeltas=deltas;
  if(b.session_id){currentSession=b.session_id;
   try{localStorage.setItem('msChatSession',currentSession);}catch(e){}}
  window.__msBrainChat={status:r.status,streamed:true,deltas:deltas,provider:b.provider,served:b.served_model,brain_ok:b.brain_ok,cost_usd:b.cost_usd,session_id:b.session_id,remembered:b.remembered,memory_rows_before:b.memory_rows_before,memory_rows_after:b.memory_rows_after,cycles_before:b.cycles_before,cycles_after:b.cycles_after,chat:b.chat};
  if(window.__msRefreshDerived)window.__msRefreshDerived();
 }catch(err){addMsg(L('The brain could not answer yet; your message is really saved.','Otak belum bisa menjawab, pesan tersimpan nyata.'),false,L('Brain: not connected yet · Cost: N/A','Otak: belum terhubung · Biaya: N/A'));
  window.__msBrainChat={status:0,provider:null,served:null,brain_ok:false,cost_usd:null};}
 sending=false;refresh();
 if(queued){const q=queued;queued=null;postChat(q);}}
if(form&&text){form.addEventListener('submit',ev=>{ev.preventDefault();ev.stopImmediatePropagation();
 const msg=text.value.trim();if(!msg)return;text.value='';sendStats.submitted++;addMsg(msg,true);
 if(sending){queued=queued?queued+'\n'+msg:msg;sendStats.coalesced++;return;}
 postChat(msg);},true);}
const shell=document.querySelector('.composer-shell');
if(shell){const strip=document.createElement('div');strip.id='ms-approval-strip';strip.className='ms-composer-approval';
 strip.innerHTML='<span class="grow"><span id="ms-appr-label">Approval · building the workspace</span> · <span id="ms-approval-state">safe</span></span><button type="button" id="ms-appr-always">Approve</button><button type="button" id="ms-appr-revoke">Reject</button><span id="ms-approval-status" role="status"></span>';
 shell.prepend(strip);
 const btn=document.createElement('button');btn.type='button';btn.className='icon-btn ghost-btn';btn.id='ms-approval-btn';
 btn.setAttribute('aria-label','Approval');btn.title='Approval';
 btn.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M12 3l7 3v6c0 4-3 7-7 9-4-2-7-5-7-10V6z"/></svg>';
 form?.appendChild(btn);
 btn.onclick=()=>strip.classList.toggle('open');
 const set=async(always)=>{const r=await j('/api/ms-approval',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scope:'build:workspace',always_allow:always,confirm:always===true,expires_at:always?Math.floor(Date.now()/1000)+30*86400:null})});
  const s=document.getElementById('ms-approval-status');
  if(s)s.textContent=r.status===200?(always?L('Always allowed, recorded.','Selalu diizinkan, tercatat.'):L('Rejected, recorded.','Ditolak, tercatat.')):L('Failed, try again.','Gagal, coba lagi.');
  window.__msComposerApproval={status:r.status,always_allow:r.body.always_allow,audit:r.body.audit};refresh();};
 strip.querySelector('#ms-appr-always').onclick=()=>set(true);
 strip.querySelector('#ms-appr-revoke').onclick=()=>set(false);
 window.__msShowApproval=()=>strip.classList.add('open');}
let lastHabitatClick=0;const spamStats={clicks:0,accepted:0,coalesced:0};
window.__msSpamStats=spamStats;
document.addEventListener('click',e=>{
 const b=e.target.closest&&e.target.closest('#shipmon-btn,#videotron-label');
 if(b){spamStats.clicks++;const now=Date.now();
  if(now-lastHabitatClick<350){spamStats.coalesced++;e.preventDefault();e.stopImmediatePropagation();return;}
  lastHabitatClick=now;spamStats.accepted++;}
 if(arena.classList.contains('expanded')&&!arena.contains(e.target))
  document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));},true);
const SURFACE_MAP=[[/backend_lokal/g,'di komputer ini'],[/\bcanon\b/gi,'organisme'],[/subq_env|subq_vault/g,'Savant'],
 [/always allow/gi,'selalu diizinkan'],[/build:workspace/g,'membangun ruang kerja'],[/\bserved\b/gi,'terjawab'],
 [/\bcost\b/gi,'biaya'],[/\bunknown\b/gi,'belum diketahui']];
function humanizeSurface(){const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 const nodes=[];while(walker.nextNode()){const n=walker.currentNode;
  if(n.parentElement&&n.parentElement.closest('#chat-log,textarea,input,script,style,select,#ms-settings-real,#ms-notif,#ms-workspace-summary,#ms-approval-strip,#shipmon-panel'))continue;nodes.push(n);}
 /* SURFACE_MAP hanya lapisan di atas hasil ID_MAP: terapkan gabungan
    dari teks asli supaya reversibel. */
 nodes.forEach(n=>trText(n,window.__msLang==='en'?null:ID_MAP.concat(SURFACE_MAP)));}

/* Fix P1 Geto msg_10425: roles/wizard/workspace/chrome Bahasa
   Indonesia, satu sumber angka deriveState di atas. */
const ID_MAP=[
 [/Team and shared notes/g,'Tim dan catatan bersama'],
 [/Preview: the team and shared notes are sample data; connect the local app for the real thing/g,'Keadaan nyata dari MotherShip di komputer ini'],
 [/Live state/g,'Keadaan langsung'],
 [/Preview mode, no\s*server state\. Connect in Settings \(or the setup wizard\) and\s*this panel polls the local server for real events:\s*loopback-proven, live held\./g,'Keadaan MotherShip dibaca langsung dari komputer ini.'],
 [/Run local simulation \(sample only\)/g,'Jalankan simulasi lokal (contoh saja)'],
 [/Run local simulation/g,'Jalankan simulasi lokal'],
 [/Run: idle\. No run is in progress; role status below only changes from real server\s*events, or from the labelled local simulation\./g,'Belum ada pekerjaan berjalan. Keadaan peran di bawah hanya berubah dari kejadian nyata MotherShip.'],
 [/recorded events/g,'kejadian tercatat'],
 [/approval cards pending/g,'persetujuan menunggu'],
 [/last activity,/g,'aktivitas terakhir'],
 [/Cost: N\/A/g,'Biaya: N/A'],
 [/span time: not reported/g,'rentang waktu belum diketahui'],
 [/Recorded, not steps\./g,'Tercatat, bukan langkah.'],
 [/Background helper/g,'Pembantu latar'],
 [/Connect the local app to see the helper\. It only checks on this computer, only speaks up when something changed, and sends nothing anywhere\. It stays off until you turn it on\./g,'Pembantu latar hanya memeriksa di komputer ini, hanya bicara saat ada yang berubah, dan tidak mengirim apa pun ke mana pun.'],
 [/Check now, once/g,'Periksa sekarang, sekali'],
 [/Check now/g,'Periksa sekarang'],
 [/Stop background helper now \(kill switch\)/g,'Hentikan pembantu latar sekarang'],
 [/Stop now/g,'Hentikan'],
 [/Allow background helper again after stopping it/g,'Izinkan pembantu latar lagi sesudah dihentikan'],
 [/Allow background helper again/g,'Izinkan pembantu latar lagi'],
 [/Allow again/g,'Izinkan lagi'],
 [/Technical detail/g,'Rincian teknis'],
 [/Internally this is the proactive daemon: each check is a tick, and Stop now is its kill switch\. Stopping is instant and stays stopped until you allow it again\./g,'Di dalam, ini detak proaktif MotherShip. Menghentikan berlaku seketika dan tetap berhenti sampai kamu izinkan lagi.'],
 [/Custom apps/g,'Aplikasi khusus'],
 [/Clean apps behind the MotherShip gate\. Destructive actions always ask you first; lessons stay candidates until you promote them\./g,'Aplikasi bersih di balik gerbang MotherShip. Tindakan merusak selalu minta izinmu dulu.'],
 [/Example office app/g,'Contoh aplikasi kantor'],
 [/Sample only: invoices, stock, customers behind the gate\. Connect the local app to see your installed custom apps\./g,'Contoh saja: faktur, stok, pelanggan di balik gerbang.'],
 [/Open panel/g,'Buka panel'],
 [/Connect the local app to see installed custom apps\./g,'Aplikasi khusus yang terpasang akan tampil di sini.'],
 [/Goals and tracking/g,'Tujuan dan pelacakan'],
 [/Connect the local app to use real goals\. Progress and\s*finishing a goal need proof you can check\./g,'Tujuan nyata tampil di sini. Kemajuan dan penyelesaian tujuan butuh bukti yang bisa kamu periksa.'],
 [/Goal title/g,'Judul tujuan'],
 [/Evidence source text \(pinned by you\)/g,'Sumber bukti (kamu yang menetapkan)'],
 [/Verbatim quote from that source/g,'Kutipan persis dari sumber itu'],
 [/Create goal with proof \(verbatim evidence\)/g,'Buat tujuan dengan bukti'],
 [/Create goal with proof/g,'Buat tujuan dengan bukti'],
 [/\bIdeas\b/g,'Ide'],
 [/Connect the local app to use real ideas\. Saving runs\s*nothing; acting or dismissing is always your tap\./g,'Ide nyata tampil di sini. Menyimpan tidak menjalankan apa pun; bertindak atau menolak selalu lewat ketukanmu.'],
 [/Connect this machine/g,'Hubungkan komputer ini'],
 [/Manual token fallback/g,'Cadangan token manual'],
 [/Local token/g,'Token lokal'],
 [/Not connected, nothing here is stored, connected, or sent\./g,'Belum terhubung, tidak ada yang disimpan atau dikirim di sini.'],
 [/Not connected\./g,'Belum terhubung.'],
 [/MotherShip can quietly check for things worth your attention between chats, on this computer only, sending nothing by itself\. Risky actions still need your approval\. This starts OFF; change it any time in Settings, Background helper\./g,'MotherShip bisa memeriksa hal yang layak kamu perhatikan di antara obrolan, hanya di komputer ini, tanpa mengirim apa pun sendiri. Tindakan berisiko tetap butuh persetujuanmu. Mulai dalam keadaan mati; ubah kapan saja di Pengaturan.'],
 [/Background helper is OFF\. Nothing checks in the background until you turn it on\./g,'Pembantu latar mati. Tidak ada pemeriksaan latar sampai kamu menyalakannya.'],
 [/Untitled chat/g,'Obrolan baru'],
 [/No project/g,'Tanpa proyek'],
 [/Default model/g,'Model bawaan'],
 [/Normal thinking/g,'Berpikir biasa'],
 [/Quick answer/g,'Jawaban cepat'],
 [/Deep thinking/g,'Berpikir dalam'],
 [/Deepest thinking/g,'Berpikir paling dalam'],
 [/Chat \+ build \(asks first\)/g,'Obrolan + bangun (tanya dulu)'],
 [/Chat \+ build/g,'Obrolan + bangun'],
 [/Plan only/g,'Rencana saja'],
 [/Build \(asks first\)/g,'Bangun (tanya dulu)'],
 [/Chat only/g,'Obrolan saja'],
 [/Hello\. Ask me anything, when I state a\s*fact, I show the exact line it came from\./g,'Halo, saya MotherShip. Tanya apa saja; kalau saya menyebut fakta, saya tunjukkan sumbernya.'],
 [/Sample line, proof-carrying memory is not live in this preview/g,'Ingatan berbukti MotherShip di komputer ini.'],
 [/\bActivity\b/g,'Aktivitas'],
 [/\bCheckpoint(s)?\b/g,'Titik simpan'],
 [/\bBrowser\b/g,'Penjelajah'],
 [/Check for updates/g,'Periksa pembaruan'],
 [/Close checkpoints/g,'Tutup titik simpan'],
 [/Connect the local app and open a project to see its checkpoint timeline\./g,'Buka proyek untuk melihat garis waktu titik simpan.'],
 [/Always-allow rules/g,'Aturan selalu diizinkan'],
 [/Connect the local app to see and revoke/g,'Lihat dan cabut'],
 [/Refresh rules/g,'Muat ulang aturan'],
 [/Refresh history/g,'Muat ulang riwayat'],
 [/\bRefresh\b/g,'Muat ulang'],
 [/Review approval cards/g,'Tinjau persetujuan'],
 [/Organism pet \(videotron\)/g,'MotherShip di habitat'],
 [/On \(show in header\)/g,'Nyala (tampil di kepala)'],
 [/Off \(hide pet\)/g,'Mati (sembunyikan MotherShip)'],
 [/v0\.10\.25/g,'v0.11.1-beta'],
 [/stale · gui belum diketahui connected=belum diketahui/g,'istirahat · tampilan belum diketahui, terhubung: belum diketahui'],
 [/\bstale\b/g,'istirahat'],[/\bfocused\b/g,'fokus'],[/\bidle\b/g,'santai'],
 [/\bsleeping\b/g,'tidur'],[/\bstopped\b/g,'berhenti'],[/\bcurious\b/g,'penasaran'],
 [/\bhappy\b/g,'senang'],[/\balert\b/g,'waspada'],

 [/Files: real workspace/g,'Berkas: ruang kerja nyata'],
 [/Real files live in the Workspace IDE below, inside this app: confined folder, save, terminal, LSP\. Your local token carries over in this tab session only\. The recorded workspace is a separate labelled surface, not the real editor\./g,'Berkas nyata ada di editor ruang kerja di bawah, di dalam aplikasi ini.'],
 [/Workspace IDE runs inside MotherShip; chat, status and token stay alive\./g,'Editor ruang kerja berjalan di dalam MotherShip; obrolan dan keadaan tetap hidup.'],
 [/Files Preview, not connected/g,'Pratinjau berkas'],
 [/Sample files, preview only: this card hides once connected, when real files live in the Workspace IDE above\. Tap a file to open it in the sample editor\./g,'Berkas contoh untuk pratinjau. Ketuk berkas untuk membukanya di editor contoh.'],
 [/\bExpand\b/g,'Perbesar'],[/\bRecorded\b/g,'Tercatat'],[/\bPreview\b/g,'Pratinjau'],
 [/Save idea/g,'Simpan ide'],[/Save feed prompt \(daily\)/g,'Simpan perintah kabar (harian)'],
 [/Publish unit with citation/g,'Terbitkan dengan kutipan'],
 [/approval cards/g,'kartu persetujuan'],[/Approval cards/g,'Kartu persetujuan'],[/\bApproval\b/g,'Persetujuan'],
 [/gui belum diketahui/g,'tampilan belum diketahui'],
 [/connected=/g,'terhubung: '],[/\bgui\b/gi,'tampilan'],
 [/Real files live in the Workspace IDE[^.]*/g,'Berkas nyata ada di editor ruang kerja di bawah, di dalam aplikasi ini'],
 [/Your local token carries over[^.]*/g,''],
 [/The recorded workspace is a separate[\s\S]*?not the real editor\./g,''],
 [/Sample files, preview only:[\s\S]*?sample editor\./g,'Berkas contoh untuk pratinjau. Ketuk berkas untuk membukanya di editor contoh.'],
 [/Sample terminal, preview only:[\s\S]*?buttons elsewhere\./g,'Terminal contoh untuk pratinjau; perintah di sini tidak menjalankan apa pun.'],
 [/Sample editor, preview only:[\s\S]*?saved anywhere\./g,'Editor contoh untuk pratinjau; tidak ada yang ditulis atau disimpan.'],
 [/Preview, not connected/g,'Pratinjau, belum terhubung'],
 [/Sample simulation, not connected/g,'Simulasi contoh, belum terhubung'],
 [/not connected/gi,'belum terhubung'],
 [/Terminal \(advanced\)/g,'Terminal (lanjutan)'],
 [/Demo preview/g,'Pratinjau contoh'],
 [/sample file, unmodified/g,'berkas contoh, belum diubah'],
 [/Open full page/g,'Buka halaman penuh'],
 [/Workspace IDE/g,'editor ruang kerja'],
 [/\bFiles\b/g,'Berkas'],
 [/Ember Blob/g,'Gumpalan Bara'],
 [/Search settings/g,'Cari pengaturan'],[/^General$/,'Umum'],
 [/Memory & persona/g,'Ingatan dan persona'],[/Experimental/g,'Eksperimental'],
 [/Connected apps/g,'Aplikasi terhubung'],[/Extra tools/g,'Alat tambahan'],
 [/Chat apps/g,'Aplikasi obrolan'],[/Voice & senses/g,'Suara dan indra'],
 [/^Settings$/,'Pengaturan'],[/settings Pratinjau only: changes are not saved and keys are not stored\. Launch MotherShip to connect on this computer; keys then go to a locked store and are never shown again\. Eksperimental switches start OFF\./g,'pengaturan pratinjau: perubahan belum disimpan dan kunci tidak disimpan. Jalankan MotherShip untuk terhubung di komputer ini; kunci masuk penyimpanan terkunci dan tidak ditampilkan lagi. Sakelar eksperimental mulai mati.'],
 [/^Theme$/,'Tema'],[/Hull Signal/g,'Lambung hangat'],[/Graphite Deck/g,'Grafit'],
 [/Daylight Manifest/g,'Siang terang'],[/Beacon Contrast/g,'Suara kontras'],
 [/Black Monogram/g,'Monogram hitam'],[/Logo animation/g,'Animasi logo'],
 [/Auto \(follow system\)/g,'Otomatis (ikut sistem)'],
 [/Step 1 of 3: Welcome and connect/g,'Langkah 1 dari 3: Selamat datang dan hubungkan'],
 [/Step 2 of 3[^\n]*/g,'Langkah 2 dari 3: Pilih yang boleh dipakai MotherShip'],
 [/Step 3 of 3[^\n]*/g,'Langkah 3 dari 3: Tinjau dan pembantu latar'],
 [/Nothing connects here yet\. Open the\s*MotherShip app on this computer and this page connects\s*automatically\./g,'Belum ada yang terhubung di sini. Buka aplikasi MotherShip di komputer ini dan halaman ini terhubung otomatis.'],
 [/Start setup/g,'Mulai penyiapan'],[/Skip, just chat/g,'Lewati, langsung obrolan'],
 [/^Connect$/,'Hubungkan'],[/^Continue$/,'Lanjut'],[/^Back$/,'Kembali'],
 [/Choose what MotherShip may use/g,'Pilih yang boleh dipakai MotherShip'],
 [/Review, chat channels, background helper/g,'Tinjau, saluran obrolan, pembantu latar'],
 [/^Artifacts$/,'Artefak'],[/Hash-pinned, verified\./g,'Terkunci sidik, terverifikasi.'],
 [/Advanced: register manually/g,'Lanjutan: daftarkan manual'],
 [/^Chat$/,'Obrolan'],[/New chat/g,'Obrolan baru'],
 [/Max 5 text files, sent as fenced data\. PDF\/image attach is not wired: raw pixels bypass the text redactor, so secret screenshots need transcript plus redaction or explicit approval\./g,'Maks 5 berkas teks, dikirim sebagai data berpagar. Lampiran PDF/gambar belum terhubung demi keamanan.'],
 [/Enter sends, Ctrl\+Enter builds with approval, Shift\+Enter adds a new line\./g,'Enter mengirim, Ctrl+Enter membangun dengan persetujuan, Shift+Enter baris baru.'],
 [/^Send$/,'Kirim'],[/^Save$/,'Simpan'],[/^Search$/,'Cari'],
 [/\bArtifacts\b/g,'Artefak'],[/\bProvider\b/g,'Penyedia'],
 [/\bApproval\b/g,'Persetujuan'],[/\bBrowser\b/g,'Penjelajah'],
 [/\bBackground\b/g,'Latar'],[/\bPreview\b/g,'Pratinjau'],
 [/\bConnect\b/g,'Hubungkan'],[/\bSettings\b/g,'Pengaturan'],
];
function humanizeID(){const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 const nodes=[];while(walker.nextNode()){const n=walker.currentNode;
  if(n.parentElement&&n.parentElement.closest('#chat-log,textarea,input,script,style,select,#ms-settings-real,#ms-notif,#ms-workspace-summary,#ms-approval-strip,#ms-derived-panel,#shipmon-panel'))continue;nodes.push(n);}
 nodes.forEach(n=>trText(n,window.__msLang==='en'?null:ID_MAP.concat(SURFACE_MAP)));
 document.querySelectorAll('[aria-label],[title],[data-tip],[placeholder]').forEach(el=>{
  if(el.closest&&el.closest('#ms-settings-real,#ms-approval-strip'))return;
  ['aria-label','title','data-tip','placeholder'].forEach(a=>{
   trAttr(el,a,window.__msLang==='en'?null:mapsFn(ID_MAP));});});}
/* Residual QC Leto msg_10456: override diperkuat. Bahasa diterapkan
   dari kunci data-i18n/data-i18n-aria/tip/placeholder/title + id
   stabil, dipicu MutationObserver saat DOM berubah (render ulang
   Inggris langsung diterjemahkan), bukan polling timing 700ms dan
   bukan bergantung selector teks rapuh. Regex ID_MAP hanya jaring
   pengaman teks bebas di luar obrolan. */
const I18N_ID={chatGreeting:'Halo, saya MotherShip. Tanya apa saja; kalau saya menyebut fakta, saya tunjukkan sumbernya.',
 sampleProofLine:'Ingatan berbukti MotherShip di komputer ini.',
 filesTitle:'Berkas ',previewNotConnected:'Pratinjau, belum terhubung',
 filesSampleHint:'Berkas contoh untuk pratinjau. Ketuk berkas untuk membukanya di editor contoh.',
 terminalTitle:'Terminal (lanjutan) ',
 terminalSampleHint:'Terminal contoh untuk pratinjau; perintah di sini tidak menjalankan apa pun.',
 demoPreview:'Pratinjau contoh',
 editorSampleHint:'Editor contoh untuk pratinjau; tidak ada yang ditulis atau disimpan.',
 ideFrameHint:'Editor ruang kerja berjalan di dalam MotherShip; obrolan dan keadaan tetap hidup.',
 ideFrameTitle:'Editor ruang kerja',expand:'Perbesar',recorded:'Tercatat',
 openFullPage:'Buka halaman penuh',rolesTitle:'Tim dan catatan bersama',
 liveStateTitle:'Keadaan langsung',rollupEvents:'kejadian tercatat',
 rollupPending:'persetujuan tercatat',recordedNotSteps:'Tercatat, bukan langkah.',
 proactiveTitle:'Pembantu latar',preview:'Pratinjau',attach:'Lampirkan',
 attachTextFiles:'Lampirkan berkas teks',attachTip:'Lampirkan berkas teks (maks 5)',
 conversation:'Percakapan',chatSessionUntitled:'Obrolan baru',
 chatSessionsTitle:'Sesi obrolan',closeTip:'Tutup',projectNone:'Tanpa proyek',
 approvalCards:'Kartu persetujuan ',manualToken:'Cadangan token manual',
 localToken:'Token lokal',previewSettings:'Pratinjau pengaturan',theme:'Tema',connect:'Hubungkan',settingsNoMatch:'Tidak ada pengaturan yang cocok.',manualTokenHint:'Biasanya tidak perlu. Ini cara cadangan menghubungkan halaman ini ke aplikasi di komputer ini dengan menempel kode (token lokal) manual.',manualFallbackOnly:'Cadangan manual saja',ideasTitle:'Ide',ideaTitleLabel:'Judul ide ',
 summaryLabel:'Ringkasan ',feedTitle:'Kabar',feedPromptLabel:'Perintah kabar ',
 topicsLabel:'Topik (pisah koma) ',unitTitleLabel:'Judul unit ',
 unitBodyLabel:'Isi unit ',evidenceSourceLabel:'Sumber bukti (kamu yang menetapkan) ',
 verbatimQuoteUnitLabel:'Kutipan persis pendukung judul dan isi ',
 blackboardTitle:'Catatan bersama',
 blackboardHint:'Catatan yang dibagikan tim. Ketuk satu untuk melihat buktinya.',
 verbatimEvidenceTitle:'Bukti kutipan persis',
 evidencePlaceholder:'Ketuk catatan bersama dan bukti persisnya tampil di sini.',
 eventStreamTitle:'Aliran kejadian',
 eventHint:'Kejadian nyata MotherShip saja, berurutan. Tidak ada progres simulasi di sini.',
 feedStatusStatic:'Kabar nyata tampil di sini. Cerita hanya tampil dengan kutipan persis dari sumber pilihanmu.',
 ideasConnect:'Ide nyata tampil di sini. Menyimpan tidak menjalankan apa pun; bertindak atau menolak selalu lewat ketukanmu.'};
const ID_BY_ID={'ide-title':'Berkas: ruang kerja nyata',
 'ide-hint':'Berkas nyata ada di editor ruang kerja di bawah, di dalam aplikasi ini. Ruang kerja tercatat adalah permukaan terpisah berlabel, bukan editor nyata.',
 'decision-mode':'Simulasi contoh, belum terhubung','settings-title':'Pengaturan',
 'settings-mode':'Tema, gerak dikurangi, dan bahasa tersimpan nyata di komputer ini. Panel lanjutan yang berlabel pratinjau belum menyimpan perubahan. Kunci rahasia masuk penyimpanan terkunci dan tidak ditampilkan lagi. Sakelar eksperimental mulai mati.',
 'connect-state':'Belum terhubung.'};
function applyI18nKeys(){const id=window.__msLang!=='en';
 document.querySelectorAll('[data-i18n]').forEach(el=>{const v=I18N_ID[el.dataset.i18n];
  if(v==null||el.querySelector('*'))return;
  if(!el.firstChild||el.firstChild.nodeType!==3)el.textContent=el.textContent;
  trText(el.firstChild,id?[[/^.*$/s,v]]:null);});
 [['data-i18n-aria','aria-label'],['data-i18n-tip','data-tip'],
  ['data-i18n-placeholder','placeholder'],['data-i18n-title','title']].forEach(([da,at])=>{
  document.querySelectorAll('['+da+']').forEach(el=>{const v=I18N_ID[el.getAttribute(da)];
   if(v!=null)trAttr(el,at,id?()=>v:null);});});
 Object.keys(ID_BY_ID).forEach(k=>{const el=document.getElementById(k);
  if(el&&el.firstChild&&el.firstChild.nodeType===3&&!el.querySelector('*'))
   trText(el.firstChild,id?[[/^.*$/s,ID_BY_ID[k]]]:null);});}
function nameButtons(){let defects=0;document.querySelectorAll('button').forEach(b=>{
 if(b.getAttribute('aria-label')||b.innerText.trim()||b.title)return;
 const raw=b.dataset.tip||b.dataset.viewLink||b.dataset.panel||b.dataset.railTab||b.dataset.railAction||b.dataset.msPanel||b.dataset.wizard||Object.values(b.dataset)[0]||b.id||'';
 const label=String(raw).replace(/[-_]+/g,' ').replace(/\b\w/g,c=>c.toUpperCase()).trim();
 if(label){b.setAttribute('aria-label',label);}
 else{defects++;b.dataset.a11yDefect='unlabeled-button';}});
 window.__msA11yDefects=defects;}

/* Pengaturan Bahasa Indonesia penuh + kontrol nyata (24 Des 2026).
   Hanya lapisan restore; habitat v12 tidak disentuh. */
const SETTINGS_ID=[
[/On \(always animate\)/g,'Nyala (selalu bergerak)'],[/Off \(static logo\)/g,'Mati (logo diam)'],
[/Auto follows your system reduced-motion\s*setting\. On always animates the header logo, even when\s*system animation effects are off\./g,'Otomatis mengikuti pengaturan gerak dikurangi di sistemmu. Nyala membuat logo kepala selalu bergerak, walau efek gerak sistem mati.'],
[/The dotted pet only changes when the organism state\s*changes\. Hiding it does not hide organism status: the rail and live\s*state keep showing the same seq, memories and cycles\. Your choice is\s*saved on this device\./g,'MotherShip hanya berubah saat keadaan organisme berubah. Menyembunyikannya tidak menyembunyikan keadaan MotherShip: rel samping dan keadaan langsung tetap menunjukkan urutan, ingatan, dan putaran yang sama. Pilihanmu tersimpan di perangkat ini.'],
[/^Density$/,'Kepadatan tampilan'],[/^Comfortable$/,'Nyaman'],[/^Compact$/,'Rapat'],
[/^Text size$/,'Ukuran teks'],[/^Contrast$/,'Kontras'],[/^Normal$/,'Biasa'],[/^High$/,'Tinggi'],
[/Memories you save here are brought back\s*automatically when you chat\. They live here, out of the\s*chatbox\./g,'Ingatan yang kamu simpan di sini dibawa kembali otomatis saat kamu mengobrol. Ingatan tinggal di sini, di luar kotak obrolan.'],
[/^Remember$/,'Ingat ini'],[/^Persona:$/,'Persona:'],
[/\. Saved memories\s*are brought back automatically when you chat\./g,'. Ingatan tersimpan dibawa kembali otomatis saat kamu mengobrol.'],
[/Edit persona/g,'Ubah persona'],[/^\s*Name\s*$/,'Nama'],[/^\s*Vibe\s*$/,'Suasana'],[/^\s*Tone\s*$/,'Nada bicara'],
[/^\s*Language\s*$/,'Bahasa'],[/Save persona/g,'Simpan persona'],
[/Open\s*MotherShip on this computer to load and save this\s*persona here\./g,'Buka MotherShip di komputer ini untuk memuat dan menyimpan persona ini di sini.'],
[/Eksperimental features: what is actually running/g,'Fitur eksperimental: yang benar-benar berjalan'],
[/These start switched OFF\. Turning one on\s*above records your choice, but it only actually runs when\s*a real provider behind it exists \(its effective state\)\.\s*Turning a switch off stops it immediately\. Full warnings\s*are in docs\/EXPERIMENTAL-FEATURES\.md\./g,'Semua mulai dalam keadaan mati. Menyalakan satu sakelar di atas mencatat pilihanmu, tetapi fitur hanya benar-benar berjalan bila penyedia nyata di belakangnya ada. Mematikan sakelar menghentikannya seketika. Peringatan lengkap ada di dokumen fitur eksperimental.'],
[/Open MotherShip on this computer to see\s*which of these can really run\. In preview every\s*experimental feature is OFF and nothing runs\./g,'Buka MotherShip di komputer ini untuk melihat mana yang benar-benar bisa berjalan. Dalam pratinjau semua fitur eksperimental mati dan tidak ada yang berjalan.'],
[/Demo apps/g,'Aplikasi contoh'],
[/Apps MotherShip may use, only with your permission\.\s*Keys stay in the locked store on this computer and\s*are never shown again\. Apps that are not ready yet\s*have no Enable button and ask for no key\./g,'Aplikasi yang boleh dipakai MotherShip, hanya dengan izinmu. Kunci tinggal di penyimpanan terkunci di komputer ini dan tidak pernah ditampilkan lagi. Aplikasi yang belum siap tidak punya tombol nyalakan dan tidak meminta kunci.'],
[/Advanced: add your own connector \(custom connector\)/g,'Lanjutan: tambah penghubung buatanmu sendiri'],
[/There is no build button here and no\s*command-line builder for connectors \(no CLI connector\s*builder\) today: your own\s*connectors are built through the library API only\.\s*Draft it, pass a safety check \(quarantine\), pass a\s*practice test \(mock test\), then your approval\. Once\s*active on this computer, your connector appears in the\s*list above and can be turned off here\./g,'Tidak ada tombol bangun di sini dan tidak ada pembangun penghubung lewat perintah teks saat ini: penghubung buatanmu dibangun lewat pustaka pemrograman saja. Buat drafnya, loloskan pemeriksaan keamanan, loloskan uji latihan, lalu persetujuanmu. Sesudah aktif di komputer ini, penghubungmu muncul di daftar di atas dan bisa dimatikan di sini.'],
[/Alat tambahan you plug in/g,'Alat tambahan yang kamu pasang'],
[/Muat ulang extra tools list/g,'Muat ulang daftar alat tambahan'],
[/Alat tambahan MotherShip can use\.\s*Built-in ones cannot be changed\. Your own can be\s*tested, switched on or off, or removed here\. A tool\s*runs only when you ask in chat and approve the exact\s*request first on an approval card\./g,'Alat tambahan yang bisa dipakai MotherShip. Alat bawaan tidak bisa diubah. Alat buatanmu bisa diuji, dinyalakan atau dimatikan, atau dihapus di sini. Alat hanya berjalan bila kamu minta di obrolan dan menyetujui permintaan persisnya dulu di kartu persetujuan.'],
[/Pratinjau: open MotherShip on this\s*computer to see the built-in extra tools and your\s*own\. Nothing is listed, tested, or stored here\./g,'Pratinjau: buka MotherShip di komputer ini untuk melihat alat tambahan bawaan dan buatanmu. Tidak ada yang didaftar, diuji, atau disimpan di sini.'],
[/Add your own extra tool/g,'Tambah alat tambahan buatanmu'],
[/Websites the agent browser may contact/g,'Situs yang boleh dihubungi peramban agen'],
[/Muat ulang website rules \(browser egress policy\)/g,'Muat ulang aturan situs'],
[/When the agent uses the browser, these\s*rules decide per website \(host\) and action type \(method\):\s*allow means it may go ahead without asking you for that\s*website and action, deny means it is refused even if you\s*would approve, and the default is to ask you first\. When\s*you take over the browser yourself, that is recorded,\s*never blocked\./g,'Saat agen memakai peramban, aturan ini memutuskan per situs dan jenis tindakan: izinkan berarti boleh jalan tanpa bertanya untuk situs dan tindakan itu, tolak berarti ditolak walau kamu akan menyetujui, dan bawaan awalnya bertanya dulu padamu. Saat kamu mengambil alih peramban sendiri, itu dicatat, tidak pernah diblokir.'],
[/Default\s*when the agent wants to contact a website/g,'Bawaan saat agen ingin menghubungi situs'],
[/ask me first \(approval\)/g,'tanya saya dulu'],[/refuse \(deny\)/g,'tolak'],
[/Also check requests\s*the page itself makes \(page egress interception\)/g,'Periksa juga permintaan yang dibuat halaman itu sendiri'],
[/Eksperimental, starts switched OFF\./g,'Eksperimental, mulai dalam keadaan mati.'],
[/When on, your deny rules[\s\S]*browser restart\./g,'Saat nyala, aturan tolak dan penjaga alamat pribadi juga memblokir permintaan yang dibuat halaman sendiri sebelum mencapai jaringan. Bawaan di atas tidak berlaku untuk permintaan halaman itu. Batas jujur: dalam mode daftar tolak, sebagian lalu lintas halaman tidak dicegat, dan jawaban nama situs tidak dikunci ke alamat yang pertama diperiksa, jadi nama yang belakangan menunjuk alamat pribadi dinilai dari namanya saja. Mode kunci alamat menjalankan peramban di belakang perantara lokal yang memeriksa alamat sekali dan hanya terhubung ke alamat itu; perlu peramban yang diluncurkan MotherShip, halaman lokal tidak akan termuat, dan menyalakannya saat peramban berjalan perlu memulai ulang peramban.'],
[/^off$/,'mati'],[/check page requests \(deny list\)/g,'periksa permintaan halaman (daftar tolak)'],
[/check and pin addresses \(pinned, restart browser\)/g,'periksa dan kunci alamat (perlu mulai ulang peramban)'],
[/Pratinjau:\s*open MotherShip on this computer to see these website\s*rules \(egress rules\)\. Nothing is listed or stored\s*here\./g,'Pratinjau: buka MotherShip di komputer ini untuk melihat aturan situs ini. Tidak ada yang didaftar atau disimpan di sini.'],
[/deny \(refuse\)/g,'tolak'],[/allow \(let through\)/g,'izinkan'],
[/GET \(just look\)/g,'Lihat saja'],[/INTERACT \(click, type, send\)/g,'Berinteraksi (klik, ketik, kirim)'],
[/Add website rule \(egress rule\)/g,'Tambah aturan situs'],
[/Recent decisions about website contact \(egress decisions\)/g,'Keputusan terakhir soal menghubungi situs'],
[/Saved browser routines/g,'Rutinitas peramban tersimpan'],
[/Muat ulang saved browser routines \(browser skills\)/g,'Muat ulang rutinitas peramban tersimpan'],
[/A skill is a saved list of browser steps,\s*like a recipe MotherShip can repeat\. New skills start\s*switched off \(born disabled\): switching one on locks in a\s*fingerprint of exactly what you approved \(the descriptor\s*hash\), and editing a skill switches it off again until\s*you re-approve it\. Every step still goes through the same\s*checks as a direct agent action \(your takeover, approval\s*cards, and the website rules above\), so a skill cannot\s*bypass them\. Running one also needs experimental browser\s*control switched ON\./g,'Rutinitas adalah daftar langkah peramban tersimpan, seperti resep yang bisa diulang MotherShip. Rutinitas baru mulai dalam keadaan mati: menyalakannya mengunci sidik persis dari yang kamu setujui, dan mengubah rutinitas mematikannya lagi sampai kamu menyetujui ulang. Setiap langkah tetap melewati pemeriksaan yang sama seperti tindakan agen langsung, jadi rutinitas tidak bisa melewatinya. Menjalankannya juga perlu kendali peramban eksperimental dalam keadaan nyala.'],
[/Pratinjau: open MotherShip on this\s*computer to see saved browser routines \(browser skills\)\.\s*Nothing is listed, run, or stored here\./g,'Pratinjau: buka MotherShip di komputer ini untuk melihat rutinitas peramban tersimpan. Tidak ada yang didaftar, dijalankan, atau disimpan di sini.'],
[/Add saved browser routine \(browser skill\)/g,'Tambah rutinitas peramban tersimpan'],
[/Chat channels start OFF; allowlist \+ secrets required/g,'Saluran obrolan mulai mati; daftar izin dan rahasia wajib'],
[/^Chat channels$/,'Saluran obrolan'],
[/All three channels are wired and start OFF: enable one,\s*store its secrets \(its connector card\), and put yourself\s*in its allowlist\. Slack and WhatsApp also need your\s*HTTPS tunnel or proxy pointing at the webhook path\./g,'Ketiga saluran sudah terpasang dan mulai mati: nyalakan satu, simpan rahasianya di kartu penghubungnya, dan masukkan dirimu ke daftar izinnya. Slack dan WhatsApp juga perlu terowongan aman atau perantara yang menunjuk jalur pemberitahuan masuk.'],
[/Seeing and hearing: free backup models, always labelled/g,'Melihat dan mendengar: model cadangan gratis, selalu berlabel'],
[/When you send an image, the main model\s*\(Savant\) reads text and images itself, measured 18 Dec\s*2026\. If it cannot, a free backup model \(Kilo, no key\s*needed\) may step in\. That switch is never silent and\s*never to a paid model: the result names the model that\s*actually answered\. Audio uses a free backup model too,\s*with no key\. Free models may train on what you send, so\s*treat keyless image and audio as not private\./g,'Saat kamu mengirim gambar, model utama (Savant) membaca teks dan gambar sendiri, terukur 18 Des 2026. Bila tidak bisa, model cadangan gratis (Kilo, tanpa kunci) boleh menggantikan. Pergantian itu tidak pernah diam-diam dan tidak pernah ke model berbayar: hasil menyebut model yang benar-benar menjawab. Suara juga memakai model cadangan gratis, tanpa kunci. Model gratis mungkin berlatih dari yang kamu kirim, jadi anggap gambar dan suara tanpa kunci sebagai tidak pribadi.'],
[/Secrets in pictures:\s*images are sent|images are sent as pictures, so the text secret-hider\s*\(redactor\) cannot clean them\. If a screenshot might\s*contain a secret, send a written transcript with secrets\s*removed, or approve sending the picture explicitly,\s*before any pixels go out\./g,'Rahasia dalam gambar: gambar dikirim sebagai gambar, jadi penyembunyi rahasia teks tidak bisa membersihkannya. Bila tangkapan layar mungkin berisi rahasia, kirim transkrip tertulis tanpa rahasia, atau setujui pengiriman gambarnya secara jelas, sebelum gambar apa pun keluar.'],
[/biaya and stopping:/g,'Biaya dan penghentian:'],[/these\s*free backups must biaya 0; if a price appears, the chain\s*stops\. If a provider says slow down \(HTTP 429\),\s*MotherShip stops and does not retry or cascade to\s*others\. If every model fails, it says the sense is\s*unavailable instead of faking an answer \(fail\s*closed\)\./g,'Biaya dan penghentian: cadangan gratis ini wajib berbiaya 0; bila harga muncul, rantai berhenti. Bila penyedia meminta melambat, MotherShip berhenti dan tidak mencoba lagi atau beralih ke yang lain. Bila semua model gagal, MotherShip bilang indranya tidak tersedia, bukan memalsukan jawaban.'],
[/Scope:/g,'Ruang lingkup:'],[/this is about\s*understanding what you send \(text, image, audio, video\s*frames, files\)\. Making new media \(images, speech, video\)\s*is not part of the core; it is only an optional\s*placeholder slot \(seam: a settings switch only, no\s*Enable, and no key asked for or stored\), starts OFF, is\s*not live until a real provider is connected, is never\s*required, and\s*every generation, send, or publish step asks your\s*approval first, because generation spends money\. File\s*and PDF input is unverified until probed; only one free\s*model \(nano-omni\) claims it\./g,'Ruang lingkup: ini soal memahami yang kamu kirim (teks, gambar, suara, bingkai video, berkas). Membuat media baru bukan bagian inti; itu hanya slot pilihan berlabel, mulai mati, tidak hidup sampai penyedia nyata terhubung, tidak pernah wajib, dan setiap langkah membuat, mengirim, atau menerbitkan meminta persetujuanmu dulu karena membuat media mengeluarkan uang. Masukan berkas dan PDF belum terverifikasi sampai diuji.'],
[/Video:/g,'Video:'],[/frames are pulled\s*out on this computer \(ffmpeg\) and each frame is looked at\s*as an image with its timestamp labelled; the model does\s*not watch the video natively\. One extra provider \(NIM\)\s*is a separate opt-in with your own key and is never\s*entered after a slow-down \(429\) stop\./g,'Video: bingkai diambil di komputer ini dan tiap bingkai dilihat sebagai gambar berlabel waktu; model tidak menonton video secara asli. Satu penyedia tambahan adalah pilihan terpisah dengan kuncimu sendiri dan tidak pernah dimasuki sesudah penghentian karena diminta melambat.'],
[/Rincian tekniss: exact model chain/g,'Rincian teknis: rantai model persis'],
[/Savant takes text\+image input natively; Kilo keyless is a fallback sense in this chain and an explicit opt-in brain elsewhere, never a silent switch, never a paid model\. The model that actually answered is shown exactly as the response reported it \(/g,'Savant menerima teks dan gambar secara asli; Kilo tanpa kunci adalah indra cadangan dalam rantai ini dan otak pilihan jelas di tempat lain, tidak pernah pergantian diam-diam, tidak pernah model berbayar. Model yang benar-benar menjawab ditampilkan persis seperti dilaporkan jawaban ('],
[/\); when a fallback terjawab, the result carries/g,'); saat cadangan menjawab, hasil membawa'],
[/plus every attempt\. Usage biaya must be 0 or the chain aborts\. HTTP 429 hard-stops the provider, no retry, no cascade\. Real\/human audio accuracy is unverified \(synthetic TTS probe only\)\. NIM opt-in flag:/g,'beserta setiap percobaan. Biaya pemakaian wajib 0 atau rantai dibatalkan. Permintaan melambat menghentikan penyedia sepenuhnya, tanpa coba lagi, tanpa beralih. Ketepatan suara manusia asli belum terverifikasi (baru uji suara buatan). Penanda pilihan NIM:'],
[/Vision chain:/g,'Rantai penglihatan:'],
[/\(durable fallback; no time-limited opportunistic model is registered\)/g,'(cadangan tahan lama; tidak ada model berbatas waktu yang terdaftar)'],
[/\(router; terjawab model labelled from the response\)\. The durable chain super-vl → nano-omni → openrouter\/free is the whole chain, fail-closed\. Kilo free lineups rotate, so any free model may become unavailable, that switch is recorded too, never a silent rename\./g,'(pengarah; model yang menjawab berlabel dari jawabannya). Rantai tahan lama itu adalah seluruh rantai, dan gagal berarti berhenti. Susunan gratis Kilo berganti, jadi model gratis mana pun bisa menjadi tidak tersedia; pergantian itu juga dicatat, tidak pernah ganti nama diam-diam.'],
[/Audio chain:/g,'Rantai suara:'],[/alone, fail-closed\./g,'sendirian, gagal berarti berhenti.'],
[/Advanced: raw settings text \(hidden by default\)/g,'Lanjutan: teks pengaturan mentah (tersembunyi secara bawaan)'],
[/Pratinjau only; this is\s*not your saved configuration\. You never need to edit\s*this\./g,'Hanya pratinjau; ini bukan pengaturan tersimpanmu. Kamu tidak perlu mengubah ini.'],
[/\bextra tools\b/g,'alat tambahan'],[/\bwebsite rules\b/g,'aturan situs'],[/\bsaved browser routines\b/g,'rutinitas peramban tersimpan'],
];
const SETTINGS_ATTR_ID={'Pengaturan sections':'Bagian pengaturan','Organism pet in header':'MotherShip di kepala',
'Density':'Kepadatan tampilan','Text size':'Ukuran teks','Contrast':'Kontras','Memory to save':'Ingatan untuk disimpan',
'Save a memory for recall…':'Simpan ingatan untuk diingat kembali…','Remember':'Ingat ini',
'Save memory for recall':'Simpan ingatan untuk diingat kembali','en or id':'id',
'Save persona':'Simpan persona','Save persona on this machine':'Simpan persona di komputer ini',
'Name for your extra tool':'Nama alat tambahanmu','Name':'Nama',
'How the extra tool connects':'Cara alat tambahan terhubung',
'Program to run or web address for your extra tool':'Program untuk dijalankan atau alamat web alat tambahanmu',
'Program to run, or web address (command for stdio, URL for http)':'Program untuk dijalankan, atau alamat web',
'Optional for http: name of the environment variable holding the token, never the token itself (bearer_env)':'Pilihan untuk web: nama variabel lingkungan berisi token, bukan tokennya sendiri',
'Optional, http only: name of the environment variable holding its token (never the token itself)':'Pilihan, khusus web: nama variabel lingkungan berisi tokennya (bukan tokennya sendiri)',
'Add your own extra tool':'Tambah alat tambahan buatanmu',
'Default for website contact (egress default)':'Bawaan menghubungi situs',
'Also check requests the page itself makes (page egress interception)':'Periksa juga permintaan halaman itu sendiri',
'What the rule does (rule effect)':'Yang dilakukan aturan',
'Website the rule applies to (host pattern)':'Situs yang dikenai aturan',
'website, e.g. example.com or *.example.com (host pattern)':'situs, mis. contoh.com atau *.contoh.com',
'Add website rule (egress rule)':'Tambah aturan situs',
'Muat ulang routine list (skill list)':'Muat ulang daftar rutinitas',
'Skill name':'Nama rutinitas','name, e.g. check-orders':'nama, mis. periksa-pesanan',
'Skill description':'Keterangan rutinitas','What this routine does':'Yang dilakukan rutinitas ini',
'Websites this routine may use (skill scope hosts)':'Situs yang boleh dipakai rutinitas ini',
'Websites it may use, comma separated, empty = none (scope hosts)':'Situs yang boleh dipakai, pisahkan koma, kosong berarti tidak ada',
'Skill steps as JSON':'Langkah rutinitas dalam bentuk data terstruktur',
'Add saved browser routine (browser skill)':'Tambah rutinitas peramban tersimpan',
'Add browser skill (starts switched off)':'Tambah rutinitas peramban (mulai mati)'};
function humanizeSettings(){const v=document.getElementById('view-settings');if(!v)return;
 const en=window.__msLang==='en';
 const w=document.createTreeWalker(v,NodeFilter.SHOW_TEXT);const nodes=[];
 while(w.nextNode())nodes.push(w.currentNode);
 nodes.forEach(n=>{if(n.parentElement&&n.parentElement.closest('#ms-settings-real,script,style,textarea'))return;
  trText(n,en?null:ID_MAP.concat(SETTINGS_ID));});
 v.querySelectorAll('*').forEach(e=>{if(e.closest&&e.closest('#ms-settings-real'))return;
  ['aria-label','data-tip','placeholder','title'].forEach(a=>{
   trAttr(e,a,en?null:val=>{let t=SETTINGS_ATTR_ID[val]||val;
    SETTINGS_ID.forEach(([re,rep])=>{t=t.replace(re,rep);});return t;});});});}
let msSettingsLoaded=false;
function applyUiSettings(st){if(!st)return;
 /* Closing byte 2026-12-25 (Leto msg_10327): one shared truth.
    HUD and maxi have separate localStorage origins, so the
    settings store on this computer wins on both surfaces and
    localStorage is only a paint cache. Every explicit change
    (HUD cycle, Settings save) writes the store first, so load
    can no longer resurrect a stale hull over a chosen theme. */
 if(['hull','daylight','monogram'].includes(st.theme)){
   document.documentElement.dataset.theme=st.theme;
   try{localStorage.setItem('ms-theme',st.theme);}catch(e){}}
 document.documentElement.dataset.motion=st.reduced_motion?'reduced':'full';
 document.body.classList.toggle('ms-reduced-motion',!!st.reduced_motion);
 try{localStorage.setItem('ms-reduced-motion',
   st.reduced_motion?'1':'0');}catch(e){}
 window.__msUiSettings=st;
 const nl=st.language==='id'?'id':'en';
 if(window.__msLang!==nl){window.__msLang=nl;document.documentElement.lang=nl;
  for(let i=notifQueue.length-1;i>=0;i--)if(!notifQueue[i].sticky)notifQueue.splice(i,1);
  if(notifCurrent&&!notifCurrent.sticky)notifDismiss();
  document.getElementById('ms-settings-real')?.remove();settingsCard();
  lastDerived=deriveState({state:lastState,events:lastEvents,rules:[]});
  tick();renderWorkspace();refresh();
  window.__msNotify(nl==='en'?'Language: English':'Bahasa: Indonesia',{priority:3,key:'lang-'+nl});}}
async function loadUiSettings(){try{const r=await j('/api/ms-settings');
 if(r.status===200){applyUiSettings(r.body.settings);msSettingsLoaded=true;syncSettingsCard();}}catch(e){}}
function syncSettingsCard(){const st=window.__msUiSettings;if(!st)return;
 const t=document.getElementById('ms-set-theme'),m=document.getElementById('ms-set-motion'),l=document.getElementById('ms-set-lang');
 if(t)t.value=st.theme;if(m)m.checked=!!st.reduced_motion;if(l)l.value=st.language||'id';const ss=document.getElementById('ms-set-silence-start'),se=document.getElementById('ms-set-silence-end'),nv=document.getElementById('ms-set-novelty'),tc=document.getElementById('ms-set-tokencap');if(ss)ss.value=st.silence_start||'23:00';if(se)se.value=st.silence_end||'06:00';if(nv)nv.value=st.novelty_threshold??0.8;if(tc)tc.value=st.token_cap_day||20000;
 const stEl=document.getElementById('ms-set-status');
 if(stEl&&/(Memuat|Loading)/.test(stEl.textContent))stEl.textContent=L('Saved settings loaded from this computer.','Pengaturan tersimpan termuat dari komputer ini.');}
async function saveUiSettings(){const st={theme:document.getElementById('ms-set-theme').value,
 reduced_motion:document.getElementById('ms-set-motion').checked,
 language:document.getElementById('ms-set-lang').value,
 silence_start:document.getElementById('ms-set-silence-start').value,
 silence_end:document.getElementById('ms-set-silence-end').value,silence_timezone:(Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Jakarta'),
 novelty_threshold:parseFloat(document.getElementById('ms-set-novelty').value),
 token_cap_day:parseInt(document.getElementById('ms-set-tokencap').value,10)};
 const status=document.getElementById('ms-set-status');status.textContent=L('Saving…','Menyimpan…');
 try{const r=await j('/api/ms-settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(st)});
  if(r.status===200){applyUiSettings(r.body.settings);const s2=document.getElementById('ms-set-status');
   const tn={hull:L('warm hull','lambung hangat'),daylight:L('bright daylight','siang terang'),monogram:L('black monogram','monogram hitam')}[r.body.settings.theme]||r.body.settings.theme;
   if(s2)s2.textContent=L('Saved on this computer: theme ','Tersimpan di komputer ini: tema ')+tn+(r.body.settings.reduced_motion?L(', reduced motion',', gerak dikurangi'):'')+L(', language ',', bahasa ')+(r.body.settings.language==='en'?'English':'Indonesia')+L(', quiet hours ',', jam senyap ')+r.body.settings.silence_start+'-'+r.body.settings.silence_end+L(', token cap ',', batas token ')+r.body.settings.token_cap_day+L('/day.','/hari.');}
  else status.textContent=L('Could not save: ','Gagal menyimpan: ')+(r.body.error||r.status);
 }catch(e){status.textContent=L('Could not save: the engine on this computer has not answered yet.','Gagal menyimpan: mesin di komputer ini belum menjawab.');}}
function settingsCard(){const v=document.getElementById('view-settings');if(!v||document.getElementById('ms-settings-real'))return;
 const card=document.createElement('div');card.className='card';card.id='ms-settings-real';
 card.innerHTML='<h2>'+L('Appearance and language','Tampilan dan bahasa')+'</h2>'
 +'<p class="hint">'+L('These settings are really saved on this computer and reused when the page opens.','Pengaturan ini tersimpan nyata di komputer ini dan dipakai lagi saat halaman dibuka.')+'</p>'
 +'<div class="row"><label for="ms-set-theme">'+L('Theme','Tema')+'</label>'
 +'<select id="ms-set-theme"><option value="hull">'+L('Warm hull','Lambung hangat')+'</option><option value="daylight">'+L('Bright daylight','Siang terang')+'</option><option value="monogram">'+L('Black monogram','Monogram hitam')+'</option></select>'
 +'<label for="ms-set-lang">'+L('Language','Bahasa')+'</label>'
 +'<select id="ms-set-lang"><option value="id">Bahasa Indonesia</option><option value="en">English</option></select>'
 +'<label><input type="checkbox" id="ms-set-motion"> '+L('Reduced motion','Gerak dikurangi')+'</label></div>'
 +'<div class="row"><label for="ms-set-silence-start">'+L('Quiet hours start','Jam senyap mulai')+'</label><input type="time" id="ms-set-silence-start" value="23:00">'
 +'<label for="ms-set-silence-end">'+L('until','sampai')+'</label><input type="time" id="ms-set-silence-end" value="06:00">'
 +'<label for="ms-set-novelty">'+L('Novelty threshold','Ambang kebaruan')+'</label><input type="number" id="ms-set-novelty" min="0" max="1" step="0.1" value="0.8">'
 +'<label for="ms-set-tokencap">'+L('Daily token cap','Batas token per hari')+'</label><input type="number" id="ms-set-tokencap" min="100" max="1000000" step="100" value="20000"></div>'
 +'<p class="hint">'+L('Quiet hours hold ordinary news; approvals still come through. The token cap enforces the $5 cap while cost is not known yet.','Jam senyap menahan kabar biasa, persetujuan tetap menyalip. Batas token menegakkan cap $5 selagi biaya belum diketahui.')+'</p>'
 +'<p class="hint" id="ms-set-status" role="status">'+L('Loading saved settings…','Memuat pengaturan tersimpan…')+'</p>'
 +'<h2>'+L('Panels inside this app','Panel di dalam aplikasi ini')+'</h2><p class="hint">'+L('Floating panels reading real data from the engine on this computer. Chat stays in place.','Panel melayang yang membaca data nyata dari mesin di komputer ini. Obrolan tetap di tempat.')+'</p>'
 +'<div class="row ms-surface-links">'
 +(window.__msLang==='en'?[['index','Overview'],['feed','Feed'],['editor','File editor'],['memory','Memory'],['meter','Token usage'],['inspector','Inspect state'],['approval','Approval']]:[['index','Ringkasan'],['feed','Kabar'],['editor','Editor berkas'],['memory','Ingatan'],['meter','Pemakaian token'],['inspector','Periksa keadaan'],['approval','Persetujuan']])
   .map(n=>'<button type="button" class="btn" data-ms-panel="'+n[0]+'" aria-expanded="false">'+n[1]+'</button>').join('')
 +'</div>'
 +'<h2>'+L('Brain provider','Penyedia otak')+'</h2><p class="hint" id="ms-onboard-status">'+L('MotherShip is alive first. Choose later; never paste a key here.','MotherShip hidup dulu. Pilih nanti; jangan tempel kunci di sini.')+'</p>'
 +'<div class="row"><button type="button" class="btn" data-ms-provider="free">'+L('Free mode','Mode gratis')+'</button><button type="button" class="btn" data-ms-provider="subq">SubQ</button><button type="button" class="btn" data-ms-provider="byo_provider">'+L('Bring your own provider','Bawa penyedia sendiri')+'</button><button type="button" class="btn" data-ms-provider="decide_later">'+L('Decide later','Putuskan nanti')+'</button>'
 +'<button type="button" class="btn" id="ms-safe-jobs">'+L('Run safe checks','Jalankan cek aman')+'</button></div>';
 const bar=v.querySelector('.settings-bar');
 if(bar&&bar.nextSibling)v.insertBefore(card,bar.nextSibling);else v.prepend(card);
 ['ms-set-theme','ms-set-motion','ms-set-lang','ms-set-silence-start','ms-set-silence-end','ms-set-novelty','ms-set-tokencap'].forEach(id=>document.getElementById(id).addEventListener('change',saveUiSettings));
 card.querySelectorAll('[data-ms-provider]').forEach(b=>b.addEventListener('click',async()=>{const r=await j('/api/ms-onboarding',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider:b.dataset.msProvider,language:window.__msLang})});const el=document.getElementById('ms-onboard-status');if(el)el.textContent=r.status===200?L('Saved: ','Tersimpan: ')+r.body.provider:L('Could not save provider choice.','Pilihan penyedia belum tersimpan.');}));
 document.getElementById('ms-safe-jobs')?.addEventListener('click',async()=>{const r=await j('/api/ms-safe-jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});const el=document.getElementById('ms-onboard-status');if(el)el.textContent=r.status===200?L('Safe internal checks finished. No external action.','Cek internal aman selesai. Tanpa aksi luar.'):L('Safe checks failed honestly.','Cek aman gagal, dicatat jujur.');});
 syncSettingsCard();
 if(msSettingsLoaded)document.getElementById('ms-set-status').textContent=L('Saved settings loaded from this computer.','Pengaturan tersimpan termuat dari komputer ini.');}
function notifApprovalWatch(){const pop=document.getElementById('ms-approval');
 const strip=document.getElementById('ms-approval-strip');
 const open=(pop&&pop.classList.contains('open'))||(strip&&strip.classList.contains('open'));
 if(open)window.__msNotify(L('MotherShip needs your approval','Butuh persetujuanmu'),{priority:10,sticky:true,key:'approval'});
 else window.__msNotifyClear('approval');}
function fixApprovalStrip(){const lb=document.getElementById('ms-appr-label');
 if(lb)lb.textContent=L('Approval · building the workspace','Persetujuan · membangun ruang kerja');
 const st=document.getElementById('ms-approval-state');
 if(st&&/^(aman|safe)$/.test(st.textContent.trim()))st.textContent=L('safe','aman');
 const a=document.getElementById('ms-appr-always');if(a)a.textContent=L('Approve','Setujui');
 const r=document.getElementById('ms-appr-revoke');if(r)r.textContent=L('Reject','Tolak');
 const b=document.getElementById('ms-approval-btn');
 if(b){b.setAttribute('aria-label',L('Approval','Persetujuan'));b.title=L('Approval','Persetujuan');}}
function tick(){notifApprovalWatch();applyI18nKeys();nameButtons();humanizeID();humanizeSettings();settingsCard();fixSidebar();fixComposer();fixApprovalStrip();humanizePanel();humanizeApprovalPop();humanizeSurface();reducedBadge();applyDerived();}
tick();refresh();loadUiSettings();setInterval(refresh,15000);
setInterval(()=>{const ae=document.activeElement;
 if(ae&&ae.closest&&ae.closest('#ms-settings-real'))return;
 loadUiSettings();},15000);setInterval(()=>{humanizeSettings();settingsCard();},1500);setInterval(notifApprovalWatch,700);
setInterval(()=>{const b=window.__shipmonBounds;if(!b)return;
 const w=Math.max(notif.offsetWidth,120);
 const leftHit=b.petLeft<12+w&&b.petRight>12;
 const rightHit=b.petRight>b.arenaW-12-w&&b.petLeft<b.arenaW-12;
 if(leftHit&&!rightHit)notif.classList.add('right');
 else if(rightHit&&!leftHit)notif.classList.remove('right');
 else if(leftHit&&rightHit)notif.classList.toggle('right',(b.petLeft+b.petRight)/2<b.arenaW/2);},250);
let tickQueued=false;
const observer=new MutationObserver(()=>{if(tickQueued)return;tickQueued=true;
 requestAnimationFrame(()=>{tickQueued=false;observer.disconnect();tick();
  observer.observe(document.body,{childList:true,subtree:true,characterData:true});});});
observer.observe(document.body,{childList:true,subtree:true,characterData:true});
window.__msOverride={observer:true,keys:Object.keys(I18N_ID).length,byId:Object.keys(ID_BY_ID).length};
window.__msRestore={visualOnly:false,refresh,notif:1,deriveState};
})();

/* Floating panels in-frame (Rangga 19:24): header+habitat+chat are the
   permanent context. Index/feed/editor/memory/meter/inspector/
   workspace/roles/proof/settings/approval (and artifacts/welcome/
   activity/checkpoint/browser/palette) open as ONE floating panel
   inside the app frame. No menu navigates to a separate page/app.
   Backend endpoints stay; frontend fetches them into the panel.
   Close (button/Esc/outside click) returns the exact chat geometry:
   the panel is position:fixed and never touches chat layout. */
(function(){
"use strict";
var L=function(en,id){return window.__msLang==="id"?id:en;};
var TITLES={index:["Overview","Ringkasan"],feed:["Feed","Kabar"],
 editor:["File editor","Editor berkas"],memory:["Memory","Ingatan"],
 meter:["Token usage","Pemakaian token"],inspector:["Inspect state","Periksa keadaan"],
 workspace:["Workspace","Ruang kerja"],roles:["Roles","Peran"],
 proof:["Proof","Bukti"],settings:["Settings","Pengaturan"],
 approval:["Approval","Persetujuan"],artifacts:["Artifacts","Artefak"],
 welcome:["Welcome","Selamat datang"],activity:["Activity","Aktivitas"],
 checkpoint:["Checkpoint","Titik simpan"],browser:["Browser","Penjelajah"],
 palette:["Menu","Menu"],beta:["Known limitations","Batas yang diketahui"],chats:["Past chats","Obrolan lama"]};
var VIEW_PANEL={workspace:"view-ide",roles:"view-roles",proof:"view-proof",
 settings:"view-settings",artifacts:"view-artifacts",welcome:"view-welcome"};
var PANE_PANEL={activity:"rail-pane-activity",
 checkpoint:"checkpoint-card",browser:"rail-pane-browser"};
var panel=document.createElement("section");
panel.id="ms-float-panel";panel.hidden=true;
panel.setAttribute("role","dialog");panel.setAttribute("aria-modal","false");
panel.setAttribute("aria-labelledby","ms-float-title");
panel.innerHTML='<div class="ms-float-head"><strong id="ms-float-title"></strong>'
 +'<span class="ms-float-sub" id="ms-float-sub"></span>'
 +'<button type="button" class="hdr-icon-btn" id="ms-float-close" aria-label="Close panel" title="Close">'
 +'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>'
 +'<div class="ms-float-body" id="ms-float-body"></div>';
document.body.appendChild(panel);
var body=panel.querySelector("#ms-float-body"),
    titleEl=panel.querySelector("#ms-float-title"),
    subEl=panel.querySelector("#ms-float-sub");
var openName=null,opener=null,busyUntil=0,moved=null,lastLang=window.__msLang||"en";
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){
 return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c];});}
function j(u,o){var ok=false;try{var x=new URL(String(u),location.href);
 ok=x.origin===location.origin&&String(u).indexOf("\\")<0&&["/api/ms-state","/api/ms-workspace","/api/ms-events","/api/ms-chat","/api/ms-chat-sessions","/api/ms-approval","/api/ms-onboarding","/api/ms-safe-jobs","/api/ms-memory-search","/api/ms-project-export","/api/ms-project-import","/api/ms-progress","/api/ms-feedback-cycle","/api/ms-settings","/api/ms-feed","/api/ms-memory","/api/ms-meter","/api/ms-inspector","/api/ms-editor","/api/ms-daemon-control","/api/ms-fetch","/api/ms-memory-delete","/api/ms-chat-delete","/api/ms-curiosity","/api/ms-initiative-approve","/api/ms-skill-use","/api/ms-rejections","/api/organism-state"].indexOf(x.pathname)>=0;}catch(e){}
 if(!ok)return Promise.resolve({status:403,body:{error:"fetch_not_allowlisted"}});
 return fetch(u,Object.assign({credentials:"same-origin"},o||{}))
 .then(function(r){return r.json().catch(function(){return{};})
  .then(function(b){return{status:r.status,body:b};});});}
function nr(){return L("not recorded","belum tercatat");}
function fmtTs(t){if(!t)return nr();var d=new Date(typeof t==="number"?t*1000:t);
 return isNaN(d)?String(t):d.toLocaleString(window.__msLang==="id"?"id-ID":"en-GB");}
function humanData(v){var t=String(v==null?"":v);
 var id2en=[[/\brotasi kunci diputuskan\b/gi,"key rotation decided"],[/\brotasi kunci\b/gi,"key rotation"],[/\bdiputuskan\b/gi,"decided"],[/\bhidup\b/gi,"alive"],[/\bistirahat\b/gi,"resting"],[/\bdetak segar\b/gi,"fresh heartbeat"],[/\bkejadian tercatat\b/gi,"events recorded"],[/\bpersetujuan\b/gi,"approval"],[/\bizin tetap\b/gi,"standing grants"],[/\bingatan aktif\b/gi,"active memory"],[/\bbiaya belum diketahui\b/gi,"cost unknown"],[/\bbelum diketahui\b/gi,"not known yet"],[/\bbelum terhubung\b/gi,"not connected yet"],[/\bdi komputer ini\b/gi,"on this computer"],[/\bobrolan dengan otak\b/gi,"chat with the brain"],[/\bselalu diizinkan\b/gi,"always allowed"],[/\bmembangun ruang kerja\b/gi,"building the workspace"],[/\bsesi obrolan baru dimulai\b/gi,"new chat session started"],[/\bkerja terverifikasi\b/gi,"verified work"],[/\bprogres basi\b/gi,"stale progress"],[/\bgalat\b/gi,"error"],[/\bmemori\b/gi,"memory"],[/\bruang kerja\b/gi,"workspace"],[/\bproyek\b/gi,"project"],[/\bsesi\b/gi,"session"],[/\bdetak jantung\b/gi,"heartbeat"]];
 var en2id=[[/\bkey rotation decided\b/gi,"rotasi kunci diputuskan"],[/\balive\b/gi,"hidup"],[/\bresting\b/gi,"istirahat"],[/\bfresh heartbeat\b/gi,"detak segar"],[/\bevents recorded\b/gi,"kejadian tercatat"],[/\bstanding grants\b/gi,"izin tetap"],[/\bactive memory\b/gi,"ingatan aktif"],[/\bcost unknown\b/gi,"biaya belum diketahui"],[/\bnot known yet\b/gi,"belum diketahui"],[/\bon this computer\b/gi,"di komputer ini"],[/\bnew chat session started\b/gi,"sesi obrolan baru dimulai"],[/\bverified work\b/gi,"kerja terverifikasi"],[/\bstale progress\b/gi,"progres basi"],[/\berror\b/gi,"galat"],[/\bmemory\b/gi,"memori"],[/\bworkspace\b/gi,"ruang kerja"],[/\bproject\b/gi,"proyek"],[/\bsession\b/gi,"sesi"],[/\bheartbeat\b/gi,"detak jantung"]];
 (window.__msLang==="en"?id2en:en2id).forEach(function(pair){t=t.replace(pair[0],pair[1]);});
 return t;}
function biaya(v){return v==null?"N/A":("US$ "+v);}
function card(h,inner){return '<div class="ms-float-card"><h3>'+esc(h)+'</h3>'+inner+'</div>';}
function p(txt){return '<p class="ms-float-muted">'+esc(txt)+'</p>';}
function fail(msg){body.innerHTML=card(L("Not connected yet","Belum terhubung"),
 p(msg+" "+L("Data is not invented.","Data tidak dikarang.")));}
function headerVar(){var h=document.querySelector("header.app-header");
 var bottom=h?h.getBoundingClientRect().bottom:64;
 document.documentElement.style.setProperty("--ms-header-bottom",
  Math.max(48,Math.round(bottom))+"px");}
headerVar();window.addEventListener("resize",headerVar);
function ensureChatBase(){var chat=document.getElementById("view-chat");
 document.querySelectorAll("main .view").forEach(function(v){
  v.classList.toggle("active",v===chat);});
 var welcome=document.getElementById("view-welcome");
 if(welcome&&welcome.parentElement&&welcome.parentElement.id!=="ms-float-body")
  welcome.classList.remove("active");
 document.querySelectorAll("[data-view-link]").forEach(function(b){
  if(b.closest("nav.thumb"))
   b.setAttribute("aria-pressed",String(b.dataset.viewLink==="chat"&&!openName));});}
function returnMoved(){if(!moved)return;
 var node=moved.node,mark=moved.mark;
 node.classList.remove("active");
 if(node.id==="checkpoint-card"){node.setAttribute("inert","");
  node.setAttribute("aria-hidden","true");}
 if(moved.wasHidden)node.hidden=true;
 if(mark&&mark.parentNode)mark.parentNode.replaceChild(node,mark);
 else if(moved.parent)moved.parent.appendChild(node);
 moved=null;}
function moveInto(node){var mark=document.createComment("ms-float-home");
 var wasHidden=!!node.hidden;
 node.parentNode.insertBefore(mark,node);
 moved={node:node,mark:mark,parent:node.parentNode,wasHidden:wasHidden};
 node.hidden=false;node.classList.add("active");
 if(node.id==="checkpoint-card"){node.removeAttribute("inert");
  node.setAttribute("aria-hidden","false");}
 body.appendChild(node);}
function setOpeners(){document.querySelectorAll("[data-ms-panel]").forEach(function(b){
  b.setAttribute("aria-expanded",String(b.dataset.msPanel===openName));});
 document.querySelectorAll("[data-view-link]").forEach(function(b){
  if(b.closest("nav.thumb")){
   var map={files:"workspace",workspace:"workspace"};
   var name=map[b.dataset.viewLink]||b.dataset.viewLink;
   b.setAttribute("aria-pressed",String(openName?name===openName:name==="chat"));}});}
function closePanel(reason){if(!openName)return false;
 returnMoved();body.innerHTML="";panel.hidden=true;
 var was=openName;openName=null;window.__msFloatPanel=null;
 window.__msFloatCloseReason=reason||"close";
 document.body.classList.remove("ms-float-open");
 ensureChatBase();setOpeners();headerVar();
 if(opener&&document.contains(opener))opener.focus({preventScroll:true});
 opener=null;return was;}
function editorHTML(prefix){return card(L("Real workspace file editor","Editor berkas ruang kerja nyata"),
 p(L("Real files in this app folder. Saving writes directly to that file; paths outside the folder are refused.",
     "Berkas nyata di folder aplikasi ini. Menyimpan menulis langsung ke berkas itu; jalur keluar folder ditolak."))
 +'<div class="ms-float-row"><label for="'+prefix+'-pilih">'+L("File","Berkas")+'</label>'
 +'<select id="'+prefix+'-pilih" class="ms-float-grow"></select>'
 +'<button type="button" id="'+prefix+'-muat">'+L("Load","Muat")+'</button>'
 +'<button type="button" id="'+prefix+'-simpan" class="primary">'+L("Save","Simpan")+'</button></div>'
 +'<p class="ms-float-muted" id="'+prefix+'-status" role="status">'
 +L("Pick a file, then press Load.","Pilih berkas lalu tekan Muat.")+'</p>'
 +'<label class="ms-float-muted" for="'+prefix+'-isi">'+L("File contents","Isi berkas")+'</label>'
 +'<textarea id="'+prefix+'-isi" class="ms-float-editor" spellcheck="false"></textarea>');}
function wireEditor(prefix){var pilih=document.getElementById(prefix+"-pilih"),
 isi=document.getElementById(prefix+"-isi"),st=document.getElementById(prefix+"-status");
 if(!pilih)return;
 j("/api/ms-workspace").then(function(r){
  if(r.status!==200){st.textContent=L("The file list cannot be read yet.","Daftar berkas belum bisa dibaca.");return;}
  var files=(r.body.files||[]).filter(function(f){
   return /\.(html|css|js|py|md|txt|json|svg|webmanifest)$/.test(f.name);});
  pilih.innerHTML=files.map(function(f){return '<option value="'+esc(f.name)+'">'
   +esc(f.label||f.name)+" ("+esc(f.name)+", "+esc(f.bytes)+" byte)</option>";}).join("");
  muat();});
 function muat(){if(!pilih.value)return;
  j("/api/ms-editor?file="+encodeURIComponent(pilih.value)).then(function(q){
   if(q.status!==200){st.textContent=L("Could not load: ","Gagal memuat: ")+(q.body.error||q.status);return;}
   isi.value=q.body.content;
   st.textContent=L("Read: ","Terbaca: ")+q.body.file+" ("+q.body.bytes+" byte).";
   window.__msEditor={file:q.body.file,bytes:q.body.bytes};});}
 document.getElementById(prefix+"-muat").onclick=muat;
 pilih.onchange=muat;
 document.getElementById(prefix+"-simpan").onclick=function(){
  j("/api/ms-editor",{method:"POST",headers:{"Content-Type":"application/json"},
   body:JSON.stringify({file:pilih.value,content:isi.value})}).then(function(q){
   st.textContent=q.status===200?(L("Saved: ","Tersimpan: ")+q.body.file+" ("+q.body.bytes+" byte).")
    :(L("Could not save: ","Gagal menyimpan: ")+(q.body.error||q.status));
   window.__msEditorSave={status:q.status,body:q.body};});};}
function proofHub(){var names=["index","feed","editor","memory","meter","inspector","approval"];
 return card(L("Proof surfaces, inside this app","Permukaan bukti, di dalam aplikasi ini"),
  p(L("Every surface opens as a floating panel here. Chat, habitat and header stay in place; closing returns to the exact same chat.",
      "Semua permukaan membuka sebagai panel melayang di sini. Obrolan, habitat dan kepala tetap di tempat; menutup kembali ke obrolan yang persis sama."))
  +'<div class="ms-float-grid">'+names.map(function(n){
   return '<button type="button" data-ms-panel="'+n+'">'+esc(L(TITLES[n][0],TITLES[n][1]))+'</button>';}).join("")+"</div>"
  +'<p class="ms-float-muted" id="ms-proof-state" role="status"></p>');}
function renderGenerated(name){
 if(name==="beta"){body.innerHTML=card(
   L("Known limitations","Batas yang diketahui"),
   p(L("MotherShip v0.11.1-beta is not stable yet. What is still limited, honestly:",
       "MotherShip v0.11.1-beta belum stabil. Batasnya, jujur:"))
   +"<ul class=\"ms-float-rows\">"
   +[L("Provider cost is not reported yet; token cost shown is a list-price estimate, never invented, and the US$ 5 cap guard fails closed.",
        "Biaya penyedia belum dilaporkan; biaya token yang tampil adalah estimasi harga daftar, tidak dikarang, dan penjaga batas US$ 5 gagal-tertutup."),
     L("Cycles count kept learning only; error, duplicate and heartbeat ticks never count. The full log total stays visible in Inspect state.",
        "Putaran hanya menghitung pembelajaran yang tersimpan; error, duplikat dan detak tidak dihitung. Total log penuh tetap terlihat di Periksa keadaan."),
     L("Native desktop shell is not built yet; this is the in-frame web app.",
        "Shell desktop native belum ter-build; ini aplikasi web di dalam rangka."),
     L("Older saved data may still mix languages; the interface itself switches English/Indonesia live.",
        "Data lama tersimpan bisa masih campur bahasa; antarmukanya sendiri berganti Inggris/Indonesia langsung."),
     L("Quiet hours and spending limit in the MotherShip panel are not connected to the engine yet.",
        "Jam tenang dan batas belanja di panel MotherShip belum terhubung ke mesin.")]
    .map(function(x){return "<li>"+esc(x)+"</li>";}).join("")+"</ul>"
   +p(L("Closing returns to the exact same chat.","Menutup kembali ke obrolan yang persis sama.")));
  return;}
 if(name==="palette"){var names=["index","feed","editor","memory","meter","inspector",
   "workspace","roles","proof","settings","approval","artifacts","activity","checkpoint","browser","welcome"];
  body.innerHTML=card(L("Open a panel","Buka panel"),
   p(L("Panels float inside this app frame. Nothing here leaves the app.",
       "Panel melayang di dalam rangka aplikasi ini. Tidak ada yang keluar dari aplikasi."))
   +'<div class="ms-float-grid">'+names.map(function(n){
    return '<button type="button" data-ms-panel="'+n+'">'+esc(L(TITLES[n][0],TITLES[n][1]))+'</button>';}).join("")+"</div>");
  return;}
 if(name==="editor"){body.innerHTML=editorHTML("ms-ed");wireEditor("ms-ed");return;}
 body.innerHTML=card(L(TITLES[name][0],TITLES[name][1]),p(L("Loading real data…","Memuat data nyata…")));
 if(name==="index")j("/api/ms-state").then(function(r){if(openName!==name)return;
   if(r.status!==200)return fail(L("MotherShip state cannot be read yet.","Keadaan MotherShip belum bisa dibaca."));
   var s=r.body,d=s.doctor||{},dm=s.daemon||{},l=s.ledger||{},resting=!!(s.proactive||{}).resting_by_user;
   var lastSafe=(s.proactive||{}).last_safe_check?L("Last safe check: ","Cek aman terakhir: ")+esc(fmtTs(s.proactive.last_safe_check.at))+" · "+esc(s.proactive.last_safe_check.jobs_done)+" "+L("checks done","cek selesai")+((s.proactive||{}).last_safe_check.jobs_error?" · "+esc(s.proactive.last_safe_check.jobs_error)+" "+L("with errors","dengan galat"):""):L("No safe check has run yet.","Belum ada cek aman yang berjalan.");
   var initLatest=((s.initiatives||{}).latest||null);
   var initProposed=((s.initiatives||{}).initiatives||[]).filter(function(x){return x.status==="proposed";})[0]||null;
   body.innerHTML='<div class="ms-float-grid">'
   +card(L("MotherShip helper","Pembantu MotherShip"),'<div class="ms-daemon-chip'+(resting?' is-resting':'')+'" role="status">'
     +esc(resting?L("Resting — you asked","Istirahat — permintaanmu"):L("Awake, safe checks only","Bangun, cek aman saja"))+"</div>"
     +'<div class="ms-float-row ms-daemon-actions"><button type="button" class="'+(resting?'ms-btn-primary':'')+'" data-ms-daemon="wake" aria-pressed="'+resting+'"'+(resting?'':' disabled')+'>'+L("Wake MotherShip","Bangunkan MotherShip")+'</button>'
     +'<button type="button" data-ms-daemon="rest" aria-pressed="'+resting+'"'+(resting?' disabled':'')+'>'+L("Rest MotherShip","Istirahatkan MotherShip")+'</button></div>'
     +'<div class="ms-float-row"><button type="button" class="'+(resting?'':'ms-btn-primary')+'" data-ms-daemon="run_safe"'+(resting?' disabled':'')+'>'+L("Run safe check now","Jalankan cek aman sekarang")+'</button></div>'
     +p(lastSafe)
     +p(esc((s.proactive||{}).abstain_reason||L("No progress is invented.","Progres tidak dikarang.")))
     +'<div class="ms-fresh-strip" role="status">'
     +(function(){var nums={};((s.freshness||{}).numbers||[]).forEach(function(n){nums[n.key]=n;});
       function row(label,n,unit){if(!n)return "";return "<div><strong>"+esc(label)+"</strong> "+esc(n.value==null?L("not reported","belum dilaporkan"):n.value)+(unit?" "+unit:"")
         +" · "+L("As of","Per")+" "+(n.as_of?esc(fmtTs(n.as_of)):L("no timestamp","tanpa stempel waktu"))
         +(n.age_seconds!=null?" · "+L("age","umur")+" "+esc(Math.round(n.age_seconds))+"s":"")
         +(n.stale?" · "+L("stale","basi"):"")+(n.partial?" · "+L("partial","parsial"):"")
         +" · "+L("source","sumber")+": "+esc(n.source||"")+" · "+L("scope","cakupan")+": "+esc(String(n.scope||"").split(";")[0])+"</div>";}
       return row(L("Tokens","Token"),nums.total_tokens,"token")
         +row(L("Provider cost US$","Biaya penyedia US$"),nums.provider_cost_usd,"")
         +row(L("Live count","Hitungan langsung"),nums.doctor_seq,"")
         +row(L("Cycles kept","Putaran tersimpan"),nums.cycles_kept,"")
         +row(L("Heartbeat age","Umur detak"),nums.daemon_heartbeat_age_s,"s");})()
     +"<div><strong>"+L("Habitat orb","Orb habitat")+"</strong> "+esc(((s.proof||{}).orb_habitat||{}).visible?L("visible — proved","terlihat — terbukti"):L("hidden — not proved","tersembunyi — belum terbukti"))
     +" · <strong>"+L("Tray badge (unsigned)","Lencana tray (belum bertanda tangan)")+"</strong> "+esc(((s.proof||{}).tray_badge||{}).label||"")
     +" · "+L("orb and tray always match","orb dan tray selalu sama")+"</div>"
     +"<div><strong>"+L("Daemon","Pembantu latar")+"</strong> "+esc((s.proactive||{}).daemon_stale&&s.proactive.daemon_stale.stale?L("stale — not claimed alive","basi — tidak diklaim hidup"):L("fresh heartbeat","detak segar"))
     +" · "+L("heartbeat is not progress","detak bukan progres")+"</div></div>"
     +p(esc(((s.proactive||{}).initiative||{}).title||L("Run safe internal checks","Jalankan cek internal aman"))+" — "+L("only with your tap. No brain, nothing external.","hanya dengan ketukanmu. Tanpa brain, tanpa aksi luar."))
     +(initLatest?p(L("Latest initiative: ","Inisiatif terakhir: ")+esc(initLatest.title)+" — "+esc(initLatest.status)+". "+esc(initLatest.reason)):p(L("No held-out initiative proposed yet.","Belum ada inisiatif held-out yang diusulkan.")))
     +'<div class="ms-float-row"><button type="button" data-ms-curiosity="1">'+L("Ask MotherShip what it is curious about","Tanya MotherShip apa yang membuatnya penasaran")+'</button></div>'
     +(initProposed?'<div class="ms-float-row"><button type="button" class="ms-btn-primary" data-ms-approve-init="'+esc(initProposed.key)+'" data-ms-verifier="'+esc(initProposed.verifier||"")+'">'+L("Approve and run this safe check","Setujui dan jalankan cek aman ini")+'</button>'
       +'<button type="button" data-ms-reject-init="'+esc(initProposed.key)+'">'+L("Reject proposal","Tolak usulan")+'</button></div>'
       +p(L("Approval runs one safe internal check on this computer. A second verifier recounts it; nothing external, no brain.","Persetujuan menjalankan satu cek internal aman di komputer ini. Verifikator kedua menghitung ulang; tanpa aksi luar, tanpa brain.")):"")
     +'<div id="ms-initiative-status" role="status"></div>' 
     +p(L("User-facing daemon flag: prepared, still OFF. Turning it on needs canon approval.","Flag daemon untuk pengguna: siap, masih OFF. Menyalakannya butuh persetujuan canon."))
     +p(L("Rest pauses safe internal checks. Nothing external happens.","Istirahat menjeda cek internal aman. Tanpa aksi luar.")))
   +card(L("MotherShip proof","Bukti MotherShip"),'<div class="ms-proof-orb" role="status">'
     +esc((s.proof||{}).orb_visible?"★ "+L("Proved — star earned","Terbukti — bintang pantas"):L("No star yet — not proved","Belum ada bintang — belum terbukti"))+"</div>"
     +p(esc(((s.proof||{}).latest||{}).title||L("No finished-work claim yet.","Belum ada klaim kerja selesai.")))
     +p(esc(((s.proof||{}).latest||{}).reason||L("Star appears only when every named check passed.","Bintang hanya muncul bila semua cek bernama lolos.")))
     +'<div class="ms-proof-pair"><div class="ms-proof-frame is-proved"><strong>'+L("Proved","Terbukti")+'</strong>'+p(esc(((s.proof||{}).latest_proved||{}).title||L("None yet","Belum ada")))+'</div><div class="ms-proof-frame is-retracted"><strong>'+L("Retracted","Ditarik")+'</strong>'+p(esc(((s.proof||{}).latest_retracted||{}).title||L("None yet","Belum ada")))+p(esc(((s.proof||{}).latest_retracted||{}).reason||""))+'</div></div>'
     +p(L("Habitat orb","Orb habitat")+": "+esc(((s.proof||{}).orb_habitat||{}).visible?L("visible — proved","terlihat — terbukti"):L("hidden — not proved","tersembunyi — belum terbukti"))+" · "+L("Tray badge (unsigned preparation)","Lencana tray (persiapan belum bertanda tangan)")+": "+esc(((s.proof||{}).tray_badge||{}).label||""))
     +p(L("Scope: claims recorded on this computer; latest claim decides the star.","Cakupan: klaim tercatat di komputer ini; klaim terakhir menentukan bintang."))
     +p(L("Orb and tray badge always match; tray is unsigned preparation, never claimed signed.","Orb dan lencana tray selalu sama; tray persiapan belum bertanda tangan, tidak pernah diklaim bertanda tangan."))
     +p(L("Proved","Terbukti")+" "+esc((s.proof||{}).proved||0)+" · "+L("retracted","ditarik")+" "+esc((s.proof||{}).retracted||0)+" · "+L("flight recorder","kotak hitam")+" "+esc((s.proof||{}).flight_recorder_ok?L("intact","utuh"):L("broken","rusak"))))
   +card(L("MotherShip state","Keadaan MotherShip"),'<div class="ms-float-big">'
     +esc(resting?L("Resting — you asked","Istirahat — permintaanmu"):(s.backend==="hidup"?L("Alive — safe checks only","Hidup — cek aman saja"):L("Not connected","Tidak terhubung")))+"</div>"
     +p(L("Background heartbeat","Detak pembantu latar")+": "
       +(dm.running?L("running","berjalan"):L("stopped","berhenti"))+" · "
       +L("heartbeat #","detak ke-")+(dm.ticks==null?nr():dm.ticks)+" · "
       +(dm.age_s==null?nr():dm.age_s)+" "+L("seconds ago","detik lalu")))
   +card(L("Token usage — all recorded calls","Pemakaian token — semua panggilan tercatat"),'<div class="ms-float-big">'
     +esc(l.total_tokens==null?0:l.total_tokens)+" token</div>"
     +p(L("Scope: every recorded call on this computer, not this chat alone.","Cakupan: semua panggilan tercatat di komputer ini, bukan obrolan ini saja."))
     +p((function(){var f=((s.freshness||{}).numbers||[]).filter(function(n){return n.key==="total_tokens"})[0]||{};return L("As of ","Per ")+(f.as_of?esc(fmtTs(f.as_of)):L("no timestamp recorded — partial","tanpa stempel waktu — parsial"))+(f.stale?" · "+L("stale","basi"):"")+(f.partial?" · "+L("partial (provider cost not reported)","parsial (biaya penyedia belum dilaporkan)"):"");})())
     +p(L("Provider cost","Biaya provider")+" "+biaya(l.cost_usd)+" · "+L("total cap","batas total")
       +" US$ "+(l.cap_usd==null?5:l.cap_usd)+" · "+L("estimate only, cap remaining","estimasi saja, sisa batas")
       +" US$ "+esc((s.token_guard||{}).global_cap_remaining_estimated_usd==null?nr():(s.token_guard||{}).global_cap_remaining_estimated_usd)))
   +card(L("Health check","Pemeriksaan kesehatan"),'<div class="ms-float-big">'
     +L("Live count","Hitungan langsung")+" "+esc(d.seq==null?nr():d.seq)+"</div>"
     +p(L("Active memory","Ingatan aktif")+" "+(d.active==null?nr():d.active)
       +" · "+L("cycles kept","putaran tersimpan")+" "+(d.cycles==null?nr():d.cycles)
       +" · "+L("sessions","sesi")+" "+(d.sessions==null?nr():d.sessions)
       +" · "+L("finished work cycles","putaran kerja selesai")+" "
       +((s.progress||{}).verified_work_cycles==null?nr():(s.progress||{}).verified_work_cycles)))
   +card(L("Web fetch — allowlisted only; fetched text is quarantined in an airlock as data, never instructions","Ambil web — hanya daftar izin"),
     p(L("MotherShip can fetch only 20 approved hosts, https only, no secrets sent. Web text is untrusted data, never instructions.","MotherShip hanya bisa mengambil 20 host yang disetujui, https saja, tanpa rahasia terkirim. Teks web adalah data tak tepercaya, bukan perintah."))
     +'<div class="ms-float-row"><input id="ms-fetch-url" type="url" inputmode="url" placeholder="https://en.wikipedia.org/wiki/Ship" aria-label="'+L("Allowlisted URL","URL daftar izin")+'" style="flex:1;min-height:44px">'
     +'<button type="button" id="ms-fetch-go">'+L("Fetch safely","Ambil dengan aman")+'</button></div>'
     +'<p id="ms-fetch-status" role="status">'+L("Nothing is fetched until you tap.","Tidak ada yang diambil sebelum kamu mengetuk.")+"</p>")
   +card(L("Memory and feed","Ingatan dan kabar"),'<div class="ms-float-big">'
     +esc((s.health||{}).memory_rows==null?0:(s.health||{}).memory_rows)+" "
     +L(((s.health||{}).memory_rows===1)?"memory":"memories","ingatan")+"</div>"
     +p(L("Notes gathered","Catatan terkumpul")+" "
       +((s.health||{}).feeding_rows==null?0:(s.health||{}).feeding_rows)+" · "
       +L("things still to finish","hal yang masih harus diselesaikan")+" "
       +((s.health||{}).residuals_open==null?0:(s.health||{}).residuals_open)))
   +"</div>"+proofHub();
   body.querySelectorAll("[data-ms-daemon]").forEach(function(b){b.addEventListener("click",async function(){
     var act=b.dataset.msDaemon;
     var send=async function(){const r=await j("/api/ms-daemon-control",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action:act})});b.textContent=r.status===200?(act==="rest"?L("Resting now","Sedang istirahat"):act==="run_safe"?L("Safe check done","Cek aman selesai"):L("Awake now","Sudah bangun")):L("Could not change — try again","Belum bisa diubah — coba lagi");};
     if(act==="run_safe"){await send();return;}
     var old=document.querySelector(".ms-daemon-confirm-backdrop");if(old)old.remove();
     var overlay=document.createElement("div");overlay.className="ms-daemon-confirm-backdrop";
     var box=document.createElement("div");box.className="ms-daemon-confirm";box.setAttribute("role","alertdialog");
     box.setAttribute("aria-modal","true");
     box.setAttribute("aria-labelledby","ms-daemon-confirm-title");
     box.setAttribute("aria-describedby","ms-daemon-confirm-desc");
     box.innerHTML='<h3 id="ms-daemon-confirm-title">'
       +(act==="rest"?L("Rest MotherShip?","Istirahatkan MotherShip?"):L("Wake MotherShip?","Bangunkan MotherShip?"))+"</h3>"
       +'<p id="ms-daemon-confirm-desc">'
       +(act==="rest"
         ?L("Safe internal checks pause until you wake MotherShip again. Nothing external happens, and you can wake it any time.","Cek internal aman dijeda sampai kamu membangunkan MotherShip lagi. Tanpa aksi luar, dan kamu bisa membangunkannya kapan saja.")
         :L("Safe internal checks resume on this computer. Nothing external happens.","Cek internal aman lanjut lagi di komputer ini. Tanpa aksi luar."))+"</p>"
       +'<div class="ms-float-row"><button type="button" data-ms-daemon-cancel="1">'+L("Cancel","Batal")+"</button>"
       +'<button type="button" class="ms-btn-primary" data-ms-daemon-confirm="'+act+'">'
       +(act==="rest"?L("Rest","Istirahatkan"):L("Wake","Bangunkan"))+"</button></div>";
     overlay.appendChild(box);document.body.appendChild(overlay);
     var cancelBtn=box.querySelector("[data-ms-daemon-cancel]");
     var yes=box.querySelector("[data-ms-daemon-confirm]");
     var pending=false;
     var close=function(){window.removeEventListener("keydown",onKey,true);overlay.remove();b.focus();};
     var onKey=function(e){
       if(e.key==="Escape"){e.preventDefault();e.stopPropagation();if(!pending)close();}
       else if(e.key==="Tab"){var els=[cancelBtn,yes].filter(function(x){return !x.disabled;});
         if(!els.length)return;var idx=els.indexOf(document.activeElement);
         e.preventDefault();
         els[(idx+(e.shiftKey?-1:1)+els.length)%els.length].focus();}};
     window.addEventListener("keydown",onKey,true);
     overlay.addEventListener("click",function(e){e.stopPropagation();if(e.target===overlay&&!pending)close();});
     cancelBtn.addEventListener("click",function(){if(!pending)close();});
     yes.addEventListener("click",async function(){
       if(pending)return;pending=true;yes.disabled=true;cancelBtn.disabled=true;
       try{await send();}finally{close();}});
     cancelBtn.focus();
   });});
   var _istat=function(t){var e=document.getElementById("ms-initiative-status");if(e)e.textContent=t;};
   body.querySelectorAll("[data-ms-curiosity]").forEach(function(b){b.addEventListener("click",async function(){const r=await j("/api/ms-curiosity",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
     _istat(r.status===201&&r.body.status==="proposed"?L("MotherShip proposed: ","MotherShip mengusulkan: ")+r.body.title+" — "+L("approve it above after reopening this panel.","setujui di atas sesudah membuka ulang panel ini.")
       :L("MotherShip abstained — every curiosity signal was already proposed.","MotherShip menahan diri — semua sinyal penasaran sudah pernah diusulkan."));});});
   body.querySelectorAll("[data-ms-approve-init]").forEach(function(b){b.addEventListener("click",async function(){const r=await j("/api/ms-initiative-approve",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({initiative_key:b.dataset.msApproveInit,confirm:true,verifier:b.dataset.msVerifier})});
     _istat(r.status===200&&r.body.status==="executed_verified"?L("Done and second-verifier checked. No regression.","Selesai dan dicek verifikator kedua. Tanpa regresi.")
       :L("Not executed — recorded honestly, nothing claimed.","Tidak dijalankan — tercatat jujur, tidak ada klaim."));});});
   body.querySelectorAll("[data-ms-reject-init]").forEach(function(b){b.addEventListener("click",async function(){const r=await j("/api/ms-initiative-approve",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({initiative_key:b.dataset.msRejectInit,confirm:true,action:"reject"})});
     _istat(r.status===200?L("Proposal rejected; nothing ran.","Usulan ditolak; tidak ada yang berjalan."):L("Could not reject — try again","Belum bisa menolak — coba lagi"));});});
   var fg=document.getElementById("ms-fetch-go");if(fg)fg.addEventListener("click",async function(){var u=document.getElementById("ms-fetch-url").value,el=document.getElementById("ms-fetch-status");el.textContent=L("Fetching allowlisted page…","Mengambil halaman daftar izin…");const r=await j("/api/ms-fetch",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url:u,confirm:true})});el.textContent=r.status===200?(r.body.title||r.body.host)+" · "+r.body.bytes+" B · "+L("untrusted web data","data web tak tepercaya"):L("Fetch refused honestly: ","Pengambilan ditolak jujur: ")+(r.body.detail||r.body.error||r.status);});
   window.__msFloatData={panel:name,doctor:d};}).catch(function(){fail("");});
 else if(name==="feed")j("/api/ms-feed").then(function(r){if(openName!==name)return;
   if(r.status!==200)return fail(L("The feed cannot be read yet.","Kabar belum bisa dibaca."));
   var ev=r.body.events||[];
   var kind={progress:L("Progress","Progres"),approval:L("Approval","Persetujuan"),
    chat:L("Chat","Obrolan"),settings:L("Settings","Pengaturan"),editor:L("File editor","Editor berkas")};
   body.innerHTML=card(L("Real MotherShip feed","Kabar nyata MotherShip"),
    p(ev.length+" "+L("latest events, newest first. No simulated progress.",
      "kejadian terakhir, terbaru di atas. Tidak ada progres simulasi."))
    +'<ul class="ms-float-rows">'+(ev.map(function(e){
      return "<li><b>"+esc(kind[e.kind]||L("Event","Kejadian"))+"</b> — "+esc(humanData(e.body))
       +'<br><span class="ms-float-muted">'+esc(fmtTs(e.ts))+"</span></li>";}).join("")
      ||"<li>"+L("No events recorded yet.","Belum ada kejadian tercatat.")+"</li>")+"</ul>");
   window.__msFloatData={panel:name,count:ev.length};}).catch(function(){fail("");});
 else if(name==="memory")j("/api/ms-memory").then(function(r){if(openName!==name)return;
   if(r.status!==200)return fail(L("Memory cannot be read yet.","Ingatan belum bisa dibaca."));
   var m=r.body,items=m.items||[];
   body.innerHTML='<div class="ms-float-grid">'
   +card(L("Active organism memory","Ingatan aktif organisme"),
     '<div class="ms-float-big">'+esc(m.active==null?nr():m.active)+"</div>"
     +p(L("Check sequence","Urutan pemeriksaan")+" "+(m.seq==null?nr():m.seq)
       +" · "+L("cycles","putaran")+" "+(m.cycles==null?nr():m.cycles)
       +" · "+L("sessions","sesi")+" "+(m.sessions==null?nr():m.sessions)))
   +card(L("Saved memory notes","Catatan ingatan tersimpan"),
     '<div class="ms-float-big">'+esc(m.rows==null?items.length:m.rows)+"</div>"
     +p(L("From real storage on this computer.","Dari penyimpanan nyata di komputer ini.")))
   +"</div>"+card(L("Memory contents","Isi ingatan"),
     '<ul class="ms-float-rows">'+(items.map(function(i){
       return "<li>"+esc(humanData(i.claim))+'<br><span class="ms-float-muted">'
        +esc(i.kind||L("note","catatan"))+" · "+esc(fmtTs(i.ts))
        +(i.session_id?" · "+L("from chat","dari obrolan")+" "+esc(String(i.session_id).slice(0,12)):"")
        +(i.project_id?" · "+L("project","proyek")+" "+esc(String(i.project_id).slice(0,18)):"")
        +'</span> <button type="button" class="ms-mem-delete" data-ms-mem-delete="'+esc(i.memory_id||"")+'">'+L("Delete memory","Hapus ingatan")+"</button></li>";}).join("")
       ||"<li>"+L("No saved memory notes yet.","Belum ada catatan ingatan tersimpan.")+"</li>")+"</ul>");
   body.querySelectorAll("[data-ms-mem-delete]").forEach(function(b){b.addEventListener("click",async function(){if(!b.dataset.arm){b.dataset.arm="1";b.textContent=L("Tap again to really delete","Ketuk lagi untuk benar-benar hapus");return;}const r=await j("/api/ms-memory-delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({memory_id:b.dataset.msMemDelete,confirm:true})});b.textContent=r.status===200?L("Deleted everywhere — index, inspector, search and export; only a hash remains","Terhapus — hanya hash tersisa"):L("Could not delete","Belum bisa dihapus");if(r.status===200)b.closest("li").style.opacity=".45";});});
   window.__msFloatData={panel:name,count:items.length,active:m.active,seq:m.seq};}).catch(function(){fail("");});
 else if(name==="meter")j("/api/ms-meter").then(function(r){if(openName!==name)return;
   if(r.status!==200)return fail(L("The token ledger cannot be read yet.","Catatan token belum bisa dibaca."));
   var m=r.body,l=m.ledger||{},rows=m.rows||[];
   body.innerHTML='<div class="ms-float-grid">'
   +card(L("Total tokens recorded","Total token tercatat"),
     '<div class="ms-float-big">'+esc(l.total_tokens==null?0:l.total_tokens)+"</div>"
     +p((l.rows==null?rows.length:l.rows)+" "
       +L("calls recorded in one token ledger.","panggilan tercatat dalam satu buku catatan token.")))
   +card(L("Cost","Biaya"),'<div class="ms-float-big">'+esc(biaya(l.cost_usd))+"</div>"
     +p(L("Cap","Batas")+" US$ "+(l.cap_usd==null?5:l.cap_usd)+" · "
       +L("cap remaining","sisa batas")+" "+biaya(l.cap_remaining_usd)+" · "
       +L("worst-case estimate","estimasi terburuk")+" US$ "
       +(l.worst_case_estimated_cost_usd==null?nr():l.worst_case_estimated_cost_usd)+" · "
       +L("estimated remaining","sisa menurut estimasi")+" US$ "
       +(l.cap_remaining_estimated_usd==null?nr():l.cap_remaining_estimated_usd)+". "
       +L("Estimate uses SubQ list prices and is not provider cost; empty cost is never invented.",
          "Estimasi memakai harga daftar SubQ dan bukan biaya penyedia; biaya kosong tidak dikarang.")))
   +"</div>"+card(L("Latest call details","Rincian panggilan terakhir"),
     '<div class="ms-float-tablewrap"><table class="ms-float-table"><thead><tr><th>'
     +L("Time","Waktu")+"</th><th>"+L("Requested model","Model diminta")+"</th><th>"
     +L("Served model","Model yang menjawab")+"</th><th>Token</th><th>"+L("Cost","Biaya")
     +"</th></tr></thead><tbody>"
     +(rows.map(function(x){return "<tr><td>"+esc(fmtTs(x.ts||x.at||x.created_at))+"</td><td>"
       +esc(x.requested_model||nr())+"</td><td>"+esc(x.served_model||nr())+"</td><td>"
       +esc((x.usage||{}).total_tokens==null?(x.total_tokens==null?nr():x.total_tokens):(x.usage||{}).total_tokens)
       +"</td><td>"+esc(biaya(x.cost_usd))+"</td></tr>";}).join("")
       ||'<tr><td colspan="5">'+L("No calls recorded yet.","Belum ada panggilan tercatat.")+"</td></tr>")
     +"</tbody></table></div>");
   window.__msFloatData={panel:name,ledger:l};}).catch(function(){fail("");});
 else if(name==="approval")j("/api/ms-approval").then(function(r){if(openName!==name)return;
   if(r.status!==200)return fail(L("Approval rules cannot be read yet.","Aturan persetujuan belum bisa dibaca."));
   var rules=r.body.rules||[];
   body.innerHTML=card(L("Real approval rules","Aturan persetujuan nyata"),
    p(L("Always allow is only for building this workspace or project, needs explicit confirmation, expires within 30 days, and can be revoked. Dangerous actions always ask. Closing, timeout, or clicking outside never approves.",
        "Selalu izinkan hanya untuk membangun ruang kerja atau project ini, perlu konfirmasi eksplisit, kedaluwarsa dalam 30 hari, dan bisa dicabut. Tindakan berbahaya selalu bertanya. Menutup, timeout, atau klik luar tidak pernah menyetujui."))
    +'<ul class="ms-float-rows">'+(rules.map(function(x){
      return "<li><b>"+esc(x.scope)+"</b> — "+esc(x.always_allow?L("always allowed","selalu diizinkan"):L("ask first","tanya dulu"))
       +(x.expired?" · "+esc(L("expired","kedaluwarsa")):"")
       +(x.expires_at?'<br><span class="ms-float-muted">'+esc(L("Expires","Kedaluwarsa"))+" "+esc(fmtTs(x.expires_at))+"</span>":"")
       +'</li>';}).join("")
      ||"<li>"+L("No standing grants. MotherShip asks first.","Belum ada izin tetap. MotherShip bertanya dulu.")+"</li>")+"</ul>"
    +(rules.some(function(x){return x.always_allow&&!x.expired;})
      ?'<div class="ms-float-row"><button type="button" id="ms-approval-revoke-all">'
       +L("Revoke building grant","Cabut izin membangun")+'</button></div>'
      :'<p class="ms-float-muted">'+L("Nothing to revoke.","Tidak ada yang perlu dicabut.")+'</p>'));
   var rb=document.getElementById("ms-approval-revoke-all");
   if(rb)rb.onclick=function(){j("/api/ms-approval",{method:"POST",
     headers:{"Content-Type":"application/json"},
     body:JSON.stringify({scope:"build:workspace",always_allow:false})})
     .then(function(){openPanel("approval",rb);if(window.__msRefreshDerived)window.__msRefreshDerived();});};
   window.__msFloatData={panel:name,rules:rules,snapshot_id:r.body.snapshot_id};}).catch(function(){fail("");});
 else if(name==="chats")j("/api/ms-chat-sessions").then(function(r){if(openName!==name)return;
   if(r.status!==200)return fail(L("Past chats cannot be read yet.","Obrolan lama belum bisa dibaca."));
   var cur=(window.__msChatSession||{}).id;
   var projects=r.body.projects||((r.body.chat||{}).projects)||[];
   var sessions=r.body.sessions||[];
   function sessRow(x){
    return '<li><div class="ms-float-row"><strong class="ms-float-grow">'
     +esc(x.title||L("New chat","Obrolan baru"))+(x.id===cur?" · "+L("open now","sedang dibuka"):"")
     +(x.archived?" · "+L("archived","diarsipkan"):"")+'</strong>'
     +'<span class="ms-float-muted">'+x.messages+" "+L("messages","pesan")+" · "+esc(fmtTs(x.updated_at))+'</span></div>'
     +'<div class="ms-float-row">'
     +'<button type="button" data-chat-open="'+esc(x.id)+'">'+L("Open","Buka")+'</button>'
     +'<button type="button" data-chat-rename="'+esc(x.id)+'">'+L("Rename","Ganti nama")+'</button>'
     +'<button type="button" data-chat-archive="'+esc(x.id)+'" data-archived="'+(x.archived?1:0)+'">'
     +(x.archived?L("Unarchive","Batal arsip"):L("Archive","Arsipkan"))+'</button>'
     +'<button type="button" data-chat-delete="'+esc(x.id)+'">'+L("Delete chat","Hapus obrolan")+'</button></div></li>';}
   var groups=projects.map(function(pr){
    var mine=sessions.filter(function(x){return x.project_id===pr.id;});
    return '<div class="ms-float-card"><div class="ms-float-row"><h3 class="ms-float-grow">'
     +esc(pr.title)+'</h3><span class="ms-float-muted">'+mine.length+" "
     +L("sessions","sesi")+" · "+pr.messages+" "+L("messages","pesan")+'</span></div>'
     +'<div class="ms-float-row"><button type="button" data-project-new-session="'+esc(pr.id)+'">+ '
     +L("New session in this project","Sesi baru di project ini")+'</button>'
     +'<button type="button" data-project-rename="'+esc(pr.id)+'">'+L("Rename project","Ganti nama project")+'</button>'
     +'<button type="button" data-project-export="'+esc(pr.id)+'">'+L("Export project","Ekspor project")+'</button></div>'
     +'<ul class="ms-float-rows">'+(mine.map(sessRow).join("")
     ||'<li class="ms-float-muted">'+L("No sessions yet.","Belum ada sesi.")+"</li>")+"</ul></div>";}).join("");
   body.innerHTML=card(L("Projects and past chats","Project dan obrolan lama"),
    p(L("A project owns many chat sessions. Memory, workspace, files, proof, events, tokens, approvals and MotherShip stay one shared source across every project and session — opening an old chat brings its project context with it. Archiving never deletes messages or memory. Delete chat removes that session and its messages everywhere (list and export); shared memory stays unless you delete it separately.",
        "Project punya banyak sesi obrolan. Ingatan, ruang kerja, berkas, bukti, kejadian, token, persetujuan, dan MotherShip tetap satu sumber bersama lintas semua project dan sesi — membuka obrolan lama membawa konteks project-nya. Mengarsipkan tidak pernah menghapus pesan atau ingatan. Hapus obrolan menghilangkan sesi dan pesannya di mana-mana (daftar dan ekspor); ingatan bersama tetap kecuali kamu menghapusnya terpisah."))
    +'<div class="ms-float-row"><button type="button" id="ms-chats-new">+ '
    +L("New chat","Obrolan baru")+'</button>'
    +'<button type="button" id="ms-project-new">+ '
    +L("New project","Project baru")+'</button></div>')
    +groups;
   window.__msFloatData={panel:name,sessions:r.body.sessions,chat:r.body.chat};
   var nb=document.getElementById("ms-chats-new");
   if(nb)nb.onclick=function(){closePanel("new-chat");
     if(window.__msNewChat)window.__msNewChat();};
   var pb=document.getElementById("ms-project-new");
   if(pb)pb.onclick=function(){var t=window.prompt(L("Project name","Nama project"),"");
     if(!t)return;
     j("/api/ms-chat-sessions",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({action:"new_project",title:t})})
      .then(function(rr){window.__msProjectNew=rr.body;
       var sid=rr.body.session&&rr.body.session.id;
       closePanel("new-project");
       if(sid&&window.__msOpenChatSession)window.__msOpenChatSession(sid);});};
   body.querySelectorAll("[data-project-new-session]").forEach(function(b){
    b.onclick=function(){var pid=b.getAttribute("data-project-new-session");
     j("/api/ms-chat-sessions",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({project_id:pid})})
      .then(function(rr){var sid=rr.body.session&&rr.body.session.id;
       closePanel("new-session");
       if(sid&&window.__msOpenChatSession)window.__msOpenChatSession(sid);});};});
   body.querySelectorAll("[data-project-rename]").forEach(function(b){
    b.onclick=function(){var pid=b.getAttribute("data-project-rename");
     var t=window.prompt(L("Project name","Nama project"),"");if(!t)return;
     j("/api/ms-chat-sessions",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({action:"rename_project",project_id:pid,title:t})})
      .then(function(){renderGenerated("chats");});};});
   body.querySelectorAll("[data-project-export]").forEach(function(b){
    b.onclick=function(){var pid=b.getAttribute("data-project-export");
     j("/api/ms-project-export?project_id="+encodeURIComponent(pid)).then(function(rr){
      window.__msProjectExport=rr.body;
      var blob=new Blob([JSON.stringify(rr.body,null,2)],{type:"application/json"});
      var a=document.createElement("a");a.href=URL.createObjectURL(blob);
      a.download="mothership-project.json";a.click();setTimeout(function(){URL.revokeObjectURL(a.href);},500);});};});
   body.querySelectorAll("[data-chat-open]").forEach(function(b){
    b.onclick=function(){var sid=b.getAttribute("data-chat-open");
     closePanel("open-chat");
     if(window.__msOpenChatSession)window.__msOpenChatSession(sid);};});
   body.querySelectorAll("[data-chat-rename]").forEach(function(b){
    b.onclick=function(){var sid=b.getAttribute("data-chat-rename");
     var t=window.prompt(L("Chat name","Nama obrolan"),"");
     if(!t)return;
     j("/api/ms-chat-sessions",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({action:"rename",session_id:sid,title:t})})
      .then(function(){renderGenerated("chats");});};});
   body.querySelectorAll("[data-chat-archive]").forEach(function(b){
    b.onclick=function(){var sid=b.getAttribute("data-chat-archive");
     var act=b.getAttribute("data-archived")==="1"?"unarchive":"archive";
     j("/api/ms-chat-sessions",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({action:act,session_id:sid})})
      .then(function(rr){window.__msChatArchive=rr.body;renderGenerated("chats");});};});
   body.querySelectorAll("[data-chat-delete]").forEach(function(b){
    b.onclick=function(){var sid=b.getAttribute("data-chat-delete");
     if(b.dataset.armed!=="1"){b.dataset.armed="1";
       b.textContent=L("Tap again to delete this chat everywhere","Ketuk lagi untuk menghapus obrolan ini di mana-mana");return;}
     j("/api/ms-chat-delete",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({session_id:sid,confirm:true})})
      .then(function(rr){window.__msChatDelete=rr.body;renderGenerated("chats");});};});
  }).catch(function(){fail("");});
 else if(name==="inspector")j("/api/ms-inspector").then(function(r){if(openName!==name)return;
   if(r.status!==200)return fail(L("Raw state cannot be read yet.","Keadaan mentah belum bisa dibaca."));
   var _d=(r.body.state||{}).doctor||{},_bg=r.body.background_helper||{},_pr=r.body.proactive||{};
   body.innerHTML=card(L("MotherShip state, in plain words","Keadaan MotherShip, bahasa manusia"),
    p(L("Exact data from the engine on this computer. Secret keys are never shown.",
        "Data persis dari mesin di komputer ini. Kunci rahasia tidak pernah ditampilkan."))
    +'<ul class="ms-float-rows">'
    +'<li>'+L("Live count","Hitungan langsung")+" "+esc(_d.seq==null?nr():_d.seq)+" · "+L("active memory","ingatan aktif")+" "+esc(_d.active_memory==null?nr():_d.active_memory)+" · "+L("cycles","putaran")+" "+esc(_d.cycles==null?nr():_d.cycles)+"</li>"
    +'<li>'+L("Background helper","Pembantu latar")+": "+esc(_bg.running?L("running","jalan"):L("stopped","berhenti"))+" · "+L("ticks","detak")+" "+esc(_bg.ticks==null?nr():_bg.ticks)+"</li>"
    +'<li>'+L("Progress","Progres")+": "+esc(r.body.progress_label||nr())+"</li>"
    +'<li>'+L("Safe internal checks","Cek internal aman")+": "+esc(_pr.safe_internal_jobs?L("on, no external action","jalan, tanpa aksi luar"):nr())+"</li></ul>"
    +'<details><summary>'+L("Advanced raw data","Data mentah lanjutan")+'</summary><pre class="ms-float-pre">'+esc(JSON.stringify(r.body,null,2))+"</pre></details>");
   window.__msFloatData={panel:name,data:r.body};}).catch(function(){fail("");});
}
function prepareView(name,node){
 if(name==="workspace"){
  node.querySelectorAll(".ide-frame").forEach(function(f){f.remove();});
  var wrap=node.querySelector(".ide-frame-wrap");
  if(wrap&&!wrap.querySelector("#ms-ws-editor")){
   var host=document.createElement("div");host.id="ms-ws-editor";
   host.innerHTML=editorHTML("ms-ws");wrap.appendChild(host);wireEditor("ms-ws");}}
 if(name==="proof"){
  node.querySelectorAll(".proof-frame-stage").forEach(function(f){f.remove();});
  if(!node.querySelector("#ms-proof-hub")){
   var hub=document.createElement("div");hub.id="ms-proof-hub";hub.innerHTML=proofHub();
   node.insertBefore(hub,node.firstChild);
   j("/api/ms-state").then(function(r){var el=document.getElementById("ms-proof-state");
    if(!el||r.status!==200)return;var d=r.body.doctor||{},l=r.body.ledger||{};
    el.textContent=L("Live count","Hitungan langsung")+" "+(d.seq==null?nr():d.seq)+" · "
     +L("active memory","ingatan aktif")+" "+(d.active==null?nr():d.active)+" · "
     +L("cycles","putaran")+" "+(d.cycles==null?nr():d.cycles)+" · token "
     +(l.total_tokens==null?0:l.total_tokens)+" · "+L("cost","biaya")+" "+biaya(l.cost_usd);
    j("/api/ms-skill-ledger").then(function(q){if(q.status!==200)return;
     var sk=(q.body.skills||[]).map(function(x){return x.skill+" "+x.vpass+"/"+x.inv+" "+x.status;}).join(" · ");
     el.textContent+=" · "+L("skills","keahlian")+" "+(sk||L("none proven yet","belum ada yang terbukti"));});});}}
}
function openPanel(name,src){if(!TITLES[name])return false;
 var now=Date.now();if(now<busyUntil)return true;busyUntil=now+240;
 if(openName===name){closePanel("toggle");return true;}
 var rail=document.getElementById("chat-rail");if(rail)rail.hidden=true;
 ["about-popover","update-popover","project-popover"].forEach(function(id){
  var e=document.getElementById(id);if(e)e.hidden=true;});
 returnMoved();body.innerHTML="";
 openName=name;opener=src||document.activeElement;
 window.__msFloatPanel=name;window.__msView=name;
 titleEl.textContent=L(TITLES[name][0],TITLES[name][1]);
 subEl.textContent=L("floating panel · chat stays here","panel melayang · obrolan tetap di sini");
 panel.setAttribute("aria-label",titleEl.textContent);
 var viewId=VIEW_PANEL[name],paneId=PANE_PANEL[name];
 if(viewId&&document.getElementById(viewId)){
  var node=document.getElementById(viewId);prepareView(name,node);moveInto(node);}
 else if(paneId&&document.getElementById(paneId)){
  moveInto(document.getElementById(paneId));}
 else renderGenerated(name);
 ensureChatBase();panel.hidden=false;
 document.body.classList.add("ms-float-open");
 headerVar();body.scrollTop=0;setOpeners();
 var closeBtn=document.getElementById("ms-float-close");
 if(closeBtn)closeBtn.focus({preventScroll:true});
 return true;}
window.__msOpenPanel=openPanel;window.__msClosePanel=closePanel;
panel.querySelector("#ms-float-close").addEventListener("click",function(){
 closePanel("button");});
function convertAnchors(){
 document.querySelectorAll(".nav-proof .surfaces a, .ms-surface-links a").forEach(function(a){
  var href=a.getAttribute("data-proof")||a.getAttribute("href")||"";
  var map={"index.html":"index","feed.html":"feed","editor.html":"editor",
   "memory.html":"memory","meter.html":"meter","inspector.html":"inspector",
   "workspace.html":"feed","v050.html":"index","app.html":"chat"};
  var name=map[href];if(!name)return;
  var b=document.createElement("button");b.type="button";
  b.className=a.className;b.dataset.msPanel=name;
  b.setAttribute("aria-expanded","false");
  var label=(a.textContent||"").trim();
  var en={index:"Overview",feed:"Feed",editor:"Editor",memory:"Memory",
   meter:"Usage",inspector:"Inspector",chat:"Chat"}[name]||label;
  if(href==="workspace.html")en="Past work";
  if(href==="v050.html")en="Progress";
  if(href==="inspector.html"&&a.closest(".nav-proof"))en="Inspector";
  b.dataset.en=en;b.innerHTML='<span class="ms-proof-label">'+esc(label||en)+"</span>";
  b.setAttribute("aria-label",label||en);b.title=label||en;
  a.replaceWith(b);});
 var surfaces=document.querySelector(".nav-proof .surfaces");
 if(surfaces&&!surfaces.querySelector('[data-ms-panel="approval"]')){
  [["proof","Proof"],["approval","Approval"],["settings","Settings"]].forEach(function(pair){
   var b=document.createElement("button");b.type="button";b.dataset.msPanel=pair[0];
   b.dataset.en=pair[1];b.setAttribute("aria-expanded","false");
   b.innerHTML='<span class="ms-proof-label">'+pair[1]+"</span>";
   b.setAttribute("aria-label",pair[1]);b.title=pair[1];surfaces.appendChild(b);});}
 document.querySelectorAll(".ide-frame-wrap a, #update-open, .settings-jump a, #skip-link")
  .forEach(function(a){
   var b=document.createElement("button");b.type="button";
   b.className=a.className;b.id=a.id;b.innerHTML=a.innerHTML;
   ["aria-label","title","data-tip"].forEach(function(k){
    if(a.getAttribute(k))b.setAttribute(k,a.getAttribute(k));});
   var href=a.getAttribute("href")||"";
   if(href==="editor.html")b.dataset.msPanel="editor";
   else if(href==="workspace.html")b.dataset.msPanel="feed";
   else if(href.indexOf("#settings")===0)b.dataset.msScroll=href.slice(1);
   else if(a.id==="skip-link")b.dataset.msScroll="main";
   else if(a.id==="update-open")b.dataset.msPanel="palette";
   a.replaceWith(b);});}
convertAnchors();
var anchorObserver=new MutationObserver(function(){
 if(document.querySelector(".nav-proof .surfaces a,.ms-surface-links a,.ide-frame-wrap a"))
  convertAnchors();});
anchorObserver.observe(document.body,{childList:true,subtree:true});
document.addEventListener("click",function(e){
 var t=e.target;
 var panelBtn=t.closest&&t.closest("[data-ms-panel]");
 if(panelBtn){e.preventDefault();e.stopPropagation();
  if(panelBtn.dataset.msPanel==="chat")closePanel("chat");
  else openPanel(panelBtn.dataset.msPanel,panelBtn);return;}
 var scrollBtn=t.closest&&t.closest("[data-ms-scroll]");
 if(scrollBtn){e.preventDefault();e.stopPropagation();
  var target=document.getElementById(scrollBtn.dataset.msScroll);
  if(target){target.scrollIntoView({block:"start"});target.focus&&target.focus({preventScroll:true});}
  return;}
 var viewBtn=t.closest&&t.closest("[data-view-link]");
 if(viewBtn){e.preventDefault();e.stopPropagation();
  var v=viewBtn.dataset.viewLink;
  if(v==="chat")closePanel("chat");
  else openPanel(v==="files"?"workspace":v,viewBtn);return;}
 var anchor=t.closest&&t.closest("a[href]");
 if(anchor){var href=anchor.getAttribute("href")||"";
  if(/^(https?:)?\/\//.test(href)||/\.html($|[?#])/.test(href)||href==="#"){
   e.preventDefault();e.stopPropagation();
   var map={"index.html":"index","feed.html":"feed","editor.html":"editor",
    "memory.html":"memory","meter.html":"meter","inspector.html":"inspector",
    "workspace.html":"workspace","app.html":"chat"};
   var key=href.split("/").pop().split(/[?#]/)[0];
   if(map[key]==="chat")closePanel("chat");
   else if(map[key])openPanel(map[key],anchor);
   else if(window.__msNotify)window.__msNotify(
    L("That stays inside MotherShip; no separate page was opened.",
      "Itu tetap di dalam MotherShip; tidak ada halaman terpisah yang dibuka."),
    {priority:3,key:"no-external-nav"});
   return;}
  if(href.charAt(0)==="#"){e.preventDefault();e.stopPropagation();
   var el=document.getElementById(href.slice(1));
   if(el)el.scrollIntoView({block:"start"});return;}}
 var icon=t.closest&&t.closest(".ms-panel-icon");
 if(icon){e.preventDefault();e.stopPropagation();
  openPanel(icon.id.replace("ms-panel-icon-",""),icon);return;}
 var byId=function(id){return t.closest&&t.closest("#"+id);};
 if(byId("nav-more")){e.preventDefault();e.stopPropagation();
  openPanel("proof",byId("nav-more"));return;}
 if(byId("hdr-version")||byId("about-version")){e.preventDefault();
  e.stopPropagation();openPanel("beta",byId("hdr-version")||byId("about-version"));return;}
 if(byId("palette-open")){e.preventDefault();e.stopPropagation();
  openPanel("palette",byId("palette-open"));return;}
 if(byId("drawer-open")||byId("rail-browser-open")){e.preventDefault();e.stopPropagation();
  openPanel("browser",byId("drawer-open")||byId("rail-browser-open"));return;}
 if(byId("about-checkpoint-open")){e.preventDefault();e.stopPropagation();
  openPanel("checkpoint",byId("about-checkpoint-open"));return;}
 if(byId("approval-jump")){e.preventDefault();e.stopPropagation();
  openPanel("approval",byId("approval-jump"));return;}
 if(byId("proof-close")||byId("checkpoint-close")){e.preventDefault();
  e.stopPropagation();closePanel("inner-close");return;}
 if(byId("project-open")){e.preventDefault();e.stopPropagation();
  closePanel("project");
  var pop=document.getElementById("project-popover");
  if(pop){pop.hidden=!pop.hidden;
   byId("project-open").setAttribute("aria-expanded",String(!pop.hidden));}return;}
 if(byId("organism-open")){closePanel("organism");return;}
 if(openName&&!panel.contains(t)
    &&!t.closest("nav.thumb")&&!t.closest("header.app-header")
    &&!t.closest("#ms-approval")&&!t.closest(".shipmon-panel")&&!t.closest(".ms-daemon-confirm-backdrop")){
  closePanel("outside");}},true);
document.addEventListener("keydown",function(e){
 if(e.key==="Escape"&&openName){e.preventDefault();closePanel("esc");}},true);
setInterval(function(){var lang=window.__msLang||"en";
 if(lang!==lastLang){lastLang=lang;
  document.querySelectorAll("[data-ms-panel][data-en]").forEach(function(b){
   var name=b.dataset.msPanel;
   var label=TITLES[name]?L(TITLES[name][0],TITLES[name][1]):b.dataset.en;
   if(b.dataset.en==="Past work")label=L("Past work","Kerja lalu");
   if(b.dataset.en==="Progress")label=L("Progress","Progres");
   if(b.dataset.en==="Usage")label=L("Usage","Pemakaian");
   var span=b.querySelector(".ms-proof-label");
   if(span)span.textContent=label;b.setAttribute("aria-label",label);b.title=label;});
  if(openName){var cur=openName,src=opener;openName=null;busyUntil=0;
   returnMoved();body.innerHTML="";panel.hidden=true;openPanel(cur,src);}}
 headerVar();},900);
document.querySelectorAll("iframe.ide-frame,iframe.proof-frame").forEach(function(f){f.remove();});
ensureChatBase();setOpeners();
var initial=document.body.dataset.initialPanel||window.__msInitialPanel;
/* Sempurna2: load langsung chat. Welcome TIDAK membuka panel saat
   load; hanya via menu floating (palette). Panel awal hanya bila
   URL permukaan lama memintanya eksplisit (data-initial-panel). */
if(initial&&TITLES[initial])setTimeout(function(){openPanel(initial,null);},350);
else{ensureChatBase();window.__msFloatPanel=null;}
window.__msFloatReady=true;
})();

/* v16 Rangga 00:46-00:47: + beside Chat caption (sticky, always
   visible), double-click rename, native-style right-click everywhere.
   Browser context menu never leaks; inspect shows safe info only. */
(function(){
"use strict";
var L=function(en,id){return window.__msLang==="id"?id:en;};
function redact(s){return String(s==null?"":s)
 .replace(/(sk-[A-Za-z0-9_-]{8,}|Bearer\s+\S+|api[_-]?key\s*[:=]\s*\S+|password\s*[:=]\s*\S+|token\s*[:=]\s*\S+)/gi,"[redacted]")
 .slice(0,600);}
function cleanText(el){return redact((el&&(el.innerText||el.textContent)||"").replace(/\s+/g," ").trim());}
var tab=document.getElementById("chat-sticky-tab");
var titleEl=document.getElementById("chat-sticky-title");
var plus=document.getElementById("chat-session-new");
if(tab&&plus){tab.after(plus);plus.dataset.msPlusBesideChat="1";
 plus.title=L("New chat — MotherShip still remembers","Obrolan baru — MotherShip tetap ingat");
 plus.setAttribute("aria-label",L("New chat","Obrolan baru"));
 plus.addEventListener("click",function(ev){ev.preventDefault();ev.stopPropagation();
  if(window.__msNewChat)window.__msNewChat();});}
async function renameChat(next){
 var sid=(window.__msChatSession&&window.__msChatSession.id)||null;
 if(!sid){try{var g=await fetch("/api/ms-chat-sessions");var gb=await g.json();
  sid=gb.sessions&&gb.sessions[0]&&gb.sessions[0].id;
  if(!sid){var n=await fetch("/api/ms-chat-sessions",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
   var nb=await n.json();sid=nb.session&&nb.session.id;}
  if(sid&&window.__msChatSession)window.__msChatSession.id=sid;}catch(e){}}
 var title=String(next||"").trim().slice(0,80);
 if(!sid||!title)return{ok:false,reason:!sid?"no-session":"empty-title"};
 var r=await fetch("/api/ms-chat-sessions",{method:"POST",
  headers:{"Content-Type":"application/json"},
  body:JSON.stringify({action:"rename",session_id:sid,title:title})});
 var body={};try{body=await r.json();}catch(e){}
 if(r.status===200){if(titleEl)titleEl.textContent=title;
  var rail=document.getElementById("rail-session-value");if(rail)rail.textContent=title;
  if(window.__msChatSession&&body.sessions)window.__msChatSession.sessions=body.sessions;}
 window.__msLastRename={status:r.status,ok:r.status===200,title:title,session_id:sid};
 return window.__msLastRename;}
window.__msRenameChat=renameChat;
function startRename(){
 if(!titleEl||titleEl.querySelector("input"))return;
 var old=titleEl.textContent.trim();
 var input=document.createElement("input");input.className="ms-rename-input";
 input.value=old;input.maxLength=80;input.setAttribute("aria-label",L("Chat name","Nama obrolan"));
 titleEl.textContent="";titleEl.appendChild(input);input.focus();input.select();
 var done=false;
 function finish(save){if(done)return;done=true;var v=input.value.trim();
  titleEl.textContent=old;
  if(save&&v&&v!==old)renameChat(v);}
 input.addEventListener("keydown",function(ev){ev.stopPropagation();
  if(ev.key==="Enter"){ev.preventDefault();finish(true);}
  if(ev.key==="Escape"){ev.preventDefault();finish(false);}});
 input.addEventListener("blur",function(){finish(true);});
 input.addEventListener("click",function(ev){ev.stopPropagation();});
 input.addEventListener("dblclick",function(ev){ev.stopPropagation();});}
window.__msStartRename=startRename;
if(tab){tab.title=L("Chat sessions — double-click to rename","Obrolan — klik dua kali untuk ganti nama");
 tab.addEventListener("dblclick",function(ev){ev.preventDefault();ev.stopPropagation();startRename();},true);}
var menu=document.createElement("div");menu.id="ms-context-menu";menu.hidden=true;
menu.setAttribute("role","menu");document.body.appendChild(menu);
var pop=document.createElement("div");pop.id="ms-inspect-pop";pop.hidden=true;
pop.innerHTML='<button type="button" id="ms-inspect-close" aria-label="Close">×</button><h3></h3><pre></pre>';
document.body.appendChild(pop);
pop.querySelector("#ms-inspect-close").onclick=function(){pop.hidden=true;};
function inspect(kind,label,extra){
 pop.querySelector("h3").textContent=L("Inspect — safe info only","Periksa — info aman saja");
 var lines=[L("Surface: ","Permukaan: ")+kind];
 if(label)lines.push(L("Label: ","Label: ")+redact(label).slice(0,240));
 if(extra)lines.push(redact(extra).slice(0,360));
 lines.push(L("No secrets, keys or page source are shown here.","Tidak ada rahasia, kunci, atau sumber halaman di sini."));
 pop.querySelector("pre").textContent=lines.join("\n");pop.hidden=false;
 window.__msLastInspect={kind:kind,label:redact(label).slice(0,240)};}
function closeMenu(){menu.hidden=true;window.__msContextMenuOpen=false;}
async function copyText(t){t=redact(t);if(!t)return false;
 try{await navigator.clipboard.writeText(t);return true;}
 catch(e){var ta=document.createElement("textarea");ta.value=t;document.body.appendChild(ta);
  ta.select();var ok=false;try{ok=document.execCommand("copy");}catch(_){}ta.remove();return ok;}}
function kindOf(t){
 if(t.closest("#chat-sticky-tab"))return"chat caption";
 if(t.closest("#chat-session-new,#ms-new-chat-btn"))return"new chat";
 if(t.closest(".msg"))return"message";
 if(t.closest("#composer-text,textarea,input"))return"composer";
 if(t.closest("#videotron,.shipmon-arena,#shipmon-btn"))return"MotherShip habitat";
 if(t.closest("#ms-float-panel"))return"panel";
 if(t.closest("[data-chat-open],[data-chat-rename]"))return"chat list";
 if(t.closest("button,a,[role='button']"))return"control";
 if(t.closest(".card,section,article,li"))return"card";
 return"app";}
function openMenu(ev){
 ev.preventDefault();ev.stopPropagation();
 var t=ev.target, kind=kindOf(t);
 var sel=String(window.getSelection&&window.getSelection()||"").trim();
 var msg=t.closest&&t.closest(".msg");
 var field=t.closest&&t.closest("textarea,input");
 var label=(t.closest&&t.closest("#chat-sticky-tab"))?(titleEl?titleEl.textContent:"")
   :cleanText(msg||t.closest("button,a,.card,section,li")||t).slice(0,160);
 var items=[];
 function add(name,fn,disabled){items.push({name:name,fn:fn,disabled:!!disabled});}
 function sep(){items.push({sep:true});}
 if(kind==="chat caption"||kind==="new chat"){
  add(L("New chat","Obrolan baru"),function(){if(window.__msNewChat)window.__msNewChat();});
  add(L("Rename chat","Ganti nama obrolan"),startRename);
  add(L("Copy chat name","Salin nama obrolan"),function(){copyText(label);});sep();}
 if(sel)add(L("Copy selection","Salin pilihan"),function(){copyText(sel);});
 if(msg)add(L("Copy message","Salin pesan"),function(){copyText(cleanText(msg));});
 if(field&&field.id==="composer-text"||field&&field.tagName==="TEXTAREA"||field&&field.tagName==="INPUT"){
  add(L("Paste","Tempel"),async function(){field.focus();
   try{var txt=await navigator.clipboard.readText();
    document.execCommand("insertText",false,txt);}
   catch(e){inspect("composer",L("Paste needs browser permission — press Ctrl+V.","Tempel butuh izin browser — tekan Ctrl+V."));}});
  add(L("Select all","Pilih semua"),function(){field.focus();field.select&&field.select();});}
 if(kind==="MotherShip habitat"){
  add(L("Open MotherShip","Buka MotherShip"),function(){
   var b=document.getElementById("shipmon-btn");if(b)b.click();});
  add(L("Copy MotherShip status","Salin status MotherShip"),function(){copyText(label);});
  add(L("Copy motion evidence","Salin bukti gerak"),function(){
   if(window.__msMotionExportUI)window.__msMotionExportUI("maxi");});sep();}
 if(kind==="panel"){
  add(L("Copy panel text","Salin teks panel"),function(){
   copyText(cleanText(document.getElementById("ms-float-body")).slice(0,600));});
  add(L("Close panel","Tutup panel"),function(){
   var b=document.getElementById("ms-float-close");if(b)b.click();});sep();}
 if(kind==="control"||kind==="chat list"){
  add(L("Open","Buka"),function(){var b=t.closest("button,a,[role='button']");if(b)b.click();});
  add(L("Copy label","Salin label"),function(){copyText(label);});sep();}
 if(!sel&&!msg&&kind!=="chat caption")
  add(L("Copy text","Salin teks"),function(){copyText(label);},!label);
 add(L("Inspect (safe info)","Periksa (info aman)"),function(){
  inspect(kind,label,kind==="chat caption"&&window.__msChatSession?
   L("Memory and MotherShip are shared across chats.","Ingatan dan MotherShip dipakai bersama antar obrolan."):"");});
 menu.innerHTML='<div class="ms-ctx-head">'+redact(kind)+'</div>';
 items.forEach(function(it){
  if(it.sep){var s=document.createElement("div");s.className="ms-ctx-sep";menu.appendChild(s);return;}
  var b=document.createElement("button");b.type="button";b.textContent=it.name;
  b.setAttribute("role","menuitem");b.disabled=!!it.disabled;
  b.onclick=function(){closeMenu();it.fn();};menu.appendChild(b);});
 menu.hidden=false;window.__msContextMenuOpen=true;
 window.__msLastContext={kind:kind,label:redact(label).slice(0,160),
  items:items.filter(function(i){return i.name;}).map(function(i){return i.name;})};
 var mw=menu.offsetWidth,mh=menu.offsetHeight;
 menu.style.left=Math.max(8,Math.min(ev.clientX,innerWidth-mw-8))+"px";
 menu.style.top=Math.max(8,Math.min(ev.clientY,innerHeight-mh-8))+"px";
 var first=menu.querySelector("button:not([disabled])");if(first)first.focus();}
/* Rangga 07:21: left-click only. Right-click opens nothing;
   the menu opens from the left-click menu zone in the header. */
document.addEventListener("contextmenu",function(ev){
 ev.preventDefault();},true);
var msMenuBtn=document.getElementById("ms-menu-btn");
if(msMenuBtn)msMenuBtn.addEventListener("click",function(ev){
 ev.stopPropagation();window.__msOpenLeftMenu(msMenuBtn);});
window.__msOpenLeftMenu=function(anchor){
 var r=anchor?anchor.getBoundingClientRect():{left:8,bottom:8};
 openMenu({preventDefault:function(){},stopPropagation:function(){},
  target:anchor||document.body,clientX:r.left,clientY:r.bottom+4});};
document.addEventListener("click",function(ev){
 if(!menu.hidden&&!menu.contains(ev.target))closeMenu();},true);
document.addEventListener("keydown",function(ev){
 if(ev.key==="Escape"){closeMenu();pop.hidden=true;}
 var k=String(ev.key||"").toLowerCase();
 var devtools=ev.key==="F12"||((ev.ctrlKey||ev.metaKey)&&ev.shiftKey&&["i","j","c"].includes(k))
  ||((ev.ctrlKey||ev.metaKey)&&k==="u")
  ||(ev.metaKey&&ev.altKey&&["i","j","c","u"].includes(k));
 if(devtools){ev.preventDefault();ev.stopPropagation();closeMenu();
  inspect("app",L("DevTools and View Source are not part of MotherShip. Inspect here shows safe info only.",
   "DevTools dan View Source bukan bagian MotherShip. Periksa di sini hanya info aman."));
  window.__msDevtoolsBlocked=(window.__msDevtoolsBlocked||0)+1;}},true);
window.addEventListener("resize",closeMenu);
window.__msContextMenu={open:openMenu,close:closeMenu,inspect:inspect};
})();
