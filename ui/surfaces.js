/* Permukaan terpisah MotherShip — bilingual penuh (residual 2026-12-24).
   Default English; bahasa tersimpan backend menentukan tampilan.
   Semua label UI ikut bahasa aktif, isi data nyata apa adanya. */
(()=>{
let surface=document.body.dataset.surface;
window.__msLang='en';
const L=(en,id)=>window.__msLang==='en'?en:id;
const NAV=()=>[["index",L("Overview","Ringkasan")],["feed",L("Feed","Kabar")],["editor",L("File editor","Editor berkas")],["memory",L("Memory","Ingatan")],["meter",L("Token usage","Pemakaian token")],["inspector",L("Inspect state","Periksa keadaan")]];
const TITLES=()=>({index:L("MotherShip overview","Ringkasan MotherShip"),feed:L("MotherShip feed","Kabar MotherShip"),editor:L("File editor","Editor berkas"),memory:L("MotherShip memory","Ingatan MotherShip"),meter:L("Token usage","Pemakaian token"),inspector:L("Inspect state","Periksa keadaan")});
const ico='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="8"/></svg>';
function renderNav(){document.getElementById("nav").innerHTML=NAV().map(n=>`<button type="button" data-surface="${n[0]}" ${n[0]===surface?'aria-current="page"':""}>${ico}${n[1]}</button>`).join("");
 document.getElementById("nav").setAttribute("aria-label",L("MotherShip surfaces","Permukaan MotherShip"));
 const t=TITLES()[surface];if(t){document.querySelector("h1").textContent=t;document.title=t+" — NeuGI MotherShip";}}
const humanData=v=>{let t=String(v??"");
 const id2en=[[/\bhidup\b/gi,"alive"],[/\bistirahat\b/gi,"resting"],[/\bdetak segar\b/gi,"fresh heartbeat"],[/\bkejadian tercatat\b/gi,"events recorded"],[/\bpersetujuan\b/gi,"approval"],[/\bizin tetap\b/gi,"standing grants"],[/\btercatat\b/gi,"recorded"],[/\bingatan aktif\b/gi,"active memory"],[/\bputaran\b/gi,"cycles"],[/\bsesi\b/gi,"sessions"],[/\burutan\b/gi,"sequence"],[/\bbiaya belum diketahui\b/gi,"cost unknown"],[/\bbelum diketahui\b/gi,"not known yet"],[/\bbelum terhubung\b/gi,"not connected yet"],[/\bdi komputer ini\b/gi,"on this computer"],[/\bkeadaan nyata\b/gi,"real state"],[/\bobrolan dengan otak\b/gi,"chat with the brain"],[/\bselalu diizinkan\b/gi,"always allowed"],[/\bmembangun ruang kerja\b/gi,"building the workspace"],[/\bruang kerja\b/gi,"workspace"],[/\btampil: penting menyalip senyap\b/gi,"shown: important, overrides quiet hours"],[/\bsenyap: disimpan, tidak mengganggu\b/gi,"quiet: saved, not disturbing"],[/\bduplikat: kebaruan di bawah ambang, tidak diulang\b/gi,"duplicate: novelty below threshold, not repeated"]];
 const en2id=[[/\balive\b/gi,"hidup"],[/\bresting\b/gi,"istirahat"],[/\bfresh heartbeat\b/gi,"detak segar"],[/\bevents recorded\b/gi,"kejadian tercatat"],[/\bstanding grants\b/gi,"izin tetap"],[/\bactive memory\b/gi,"ingatan aktif"],[/\bcost unknown\b/gi,"biaya belum diketahui"],[/\bnot known yet\b/gi,"belum diketahui"],[/\bon this computer\b/gi,"di komputer ini"],[/\breal state\b/gi,"keadaan nyata"]];
 (window.__msLang==="en"?id2en:en2id).forEach(([re,to])=>{t=t.replace(re,to);});return t;};
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const __allowed=u=>{try{const x=new URL(String(u),location.href);return x.origin===location.origin&&!String(u).includes('\\')&&/^\/api\/(ms-[a-z-]+|organism-state)$/.test(x.pathname);}catch(e){return false;}};
const j=async(u,o)=>{if(!__allowed(u))return{status:403,body:{error:'fetch_not_allowlisted'}};const r=await fetch(u,{credentials:"same-origin",...o});const b=await r.json().catch(()=>({}));return{status:r.status,body:b};};
const el=document.getElementById("isi");
const nr=()=>L("not recorded","belum tercatat");
const fmtTs=t=>{if(!t)return nr();const d=new Date(typeof t==="number"?t*1000:t);return isNaN(d)?String(t):d.toLocaleString(window.__msLang==="en"?"en-GB":"id-ID");};
const biaya=v=>v==null?"N/A":("US$ "+v);
async function tema(){try{const r=await j("/api/ms-settings");const s=r.body.settings||{};
 document.documentElement.dataset.theme=s.theme||localStorage.getItem("ms-theme")||"hull";
 if(s.reduced_motion)document.documentElement.dataset.motion="reduced";
 document.getElementById("logo").src=document.documentElement.dataset.theme==="monogram"?"logo-mono.svg":"logo.svg";
 window.__msSettings=s;window.__msLang=s.language==="id"?"id":"en";document.documentElement.lang=window.__msLang;}catch(e){document.documentElement.dataset.theme=localStorage.getItem("ms-theme")||"hull";}
 renderNav();}
function gagal(pesan){el.innerHTML=`<div class="card"><h2>${L("Not connected yet","Belum terhubung")}</h2><p class="muted">${esc(pesan)} ${L("Data is not invented.","Data tidak dikarang.")}</p></div>`;}
async function ringkasan(){const r=await j("/api/ms-state");if(r.status!==200)return gagal(L("MotherShip state cannot be read yet.","Keadaan MotherShip belum bisa dibaca."));
 const s=r.body,d=s.doctor||{},dm=s.daemon||{},l=s.ledger||{};
 el.innerHTML=`<div class="grid">
 <div class="card"><h2>${L("MotherShip state","Keadaan MotherShip")}</h2><div class="big"><span class="ms-status-dot ${s.backend==="hidup"?"is-on":"is-off"}" role="status" title="MotherShip: ${esc(s.backend==="hidup"?L("fresh heartbeat","detak segar"):L("resting","istirahat"))}" aria-label="MotherShip: ${esc(s.backend==="hidup"?L("fresh heartbeat","detak segar"):L("resting","istirahat"))}"></span></div><p class="muted small">${L("Background heartbeat","Detak pembantu latar")}: ${dm.running?L("running","berjalan"):L("stopped","berhenti")} · ${L("heartbeat #","detak ke-")}${esc(dm.ticks??nr())} · ${esc(dm.age_s??nr())} ${L("seconds ago","detik lalu")}</p></div>
 <div class="card"><h2>${L("Health check","Pemeriksaan kesehatan")}</h2><div class="big">${L("Sequence","Urutan")} ${esc(d.seq??nr())}</div><p class="muted small">${L("Active memory","Ingatan aktif")} ${esc(d.active??nr())} · ${L("cycles","putaran")} ${esc(d.cycles??nr())} · ${L("sessions","sesi")} ${esc(d.sessions??nr())} · ${L("verified work","kerja terverifikasi")} ${esc((s.progress||{}).verified_work_cycles??nr())} · ${L("state","keadaan")} ${esc(d.status==="ok"?L("ok","baik"):(d.status||nr()))}</p></div>
 <div class="card"><h2>${L("Token usage","Pemakaian token")}</h2><div class="big">${esc(l.total_tokens??0)} token</div><p class="muted small">${L("Cost","Biaya")} ${biaya(l.cost_usd)} · ${L("cap","batas")} US$ ${esc(l.cap_usd??5)} · ${L("cap remaining","sisa batas")} ${biaya(l.cap_remaining_usd)}</p></div>
 <div class="card"><h2>${L("Memory and feed","Ingatan dan kabar")}</h2><div class="big">${esc((s.health||{}).memory_rows??0)} ${L("memories","ingatan")}</div><p class="muted small">${L("Notes gathered","Catatan terkumpul")} ${esc((s.health||{}).feeding_rows??0)} · ${L("things still to finish","hal yang masih harus diselesaikan")} ${esc((s.health||{}).residuals_open??0)}</p></div></div>
 <div class="card"><h2>${L("Panels inside this app","Panel di dalam aplikasi ini")}</h2><p class="muted">${L("These panels read real data from the engine on this computer, not samples.","Semua panel ini membaca data nyata dari mesin di komputer ini, bukan contoh.")}</p><div class="row">${NAV().slice(1,6).map(n=>`<button type="button" class="btn" data-surface="${n[0]}">${ico}${n[1]}</button>`).join("")}</div></div>`;
 window.__msSurface={surface,data:s};}
async function kabar(){const r=await j("/api/ms-feed");if(r.status!==200)return gagal(L("The feed cannot be read yet.","Kabar belum bisa dibaca."));
 const ev=r.body.events||[];const kind={progress:L("Progress","Progres"),approval:L("Approval","Persetujuan"),chat:L("Chat","Obrolan"),settings:L("Settings","Pengaturan"),editor:L("File editor","Editor berkas")};
 el.innerHTML=`<div class="card"><h2>${L("Real MotherShip feed","Kabar nyata MotherShip")}</h2><p class="muted small">${ev.length} ${L("latest events, newest first. No simulated progress.","kejadian terakhir, terbaru di atas. Tidak ada progres simulasi.")}</p>
 <ul class="rows">${ev.map(e=>`<li><b>${esc(kind[e.kind]||L("Event","Kejadian"))}</b> — ${esc(humanData(e.body))}<br><span class="muted small">${esc(fmtTs(e.ts))}</span></li>`).join("")||`<li class="muted">${L("No events recorded yet.","Belum ada kejadian tercatat.")}</li>`}</ul></div>`;
 window.__msSurface={surface,count:ev.length,data:r.body};}
async function ingatan(){const r=await j("/api/ms-memory");if(r.status!==200)return gagal(L("Memory cannot be read yet.","Ingatan belum bisa dibaca."));
 const m=r.body;const items=m.items||[];
 el.innerHTML=`<div class="grid"><div class="card"><h2>${L("Active organism memory","Ingatan aktif organisme")}</h2><div class="big">${esc(m.active??nr())}</div><p class="muted small">${L("Check sequence","Urutan pemeriksaan")} ${esc(m.seq??nr())} · ${L("cycles","putaran")} ${esc(m.cycles??nr())} · ${L("sessions","sesi")} ${esc(m.sessions??nr())}</p></div>
 <div class="card"><h2>${L("Saved memory notes","Catatan ingatan tersimpan")}</h2><div class="big">${esc(m.rows??items.length)}</div><p class="muted small">${L("From real storage on this computer.","Dari penyimpanan nyata di komputer ini.")}</p></div></div>
 <div class="card"><h2>${L("Memory contents","Isi ingatan")}</h2><ul class="rows">${items.map(i=>`<li>${esc(humanData(i.claim))}<br><span class="muted small">${esc(i.kind||L("note","catatan"))} · ${esc(fmtTs(i.ts))}</span></li>`).join("")||`<li class="muted">${L("No saved memory notes yet.","Belum ada catatan ingatan tersimpan.")}</li>`}</ul></div>`;
 window.__msSurface={surface,count:items.length,data:m};}
async function meter(){const r=await j("/api/ms-meter");if(r.status!==200)return gagal(L("The token ledger cannot be read yet.","Catatan token belum bisa dibaca."));
 const m=r.body,l=m.ledger||{},rows=m.rows||[];
 el.innerHTML=`<div class="grid"><div class="card"><h2>${L("Total tokens recorded","Total token tercatat")}</h2><div class="big">${esc(l.total_tokens??0)}</div><p class="muted small">${esc(l.rows??rows.length)} ${L("calls recorded in one token ledger.","panggilan tercatat dalam satu buku catatan token.")}</p></div>
 <div class="card"><h2>${L("Cost","Biaya")}</h2><div class="big">${biaya(l.cost_usd)}</div><p class="muted small">${L("Cap","Batas")} US$ ${esc(l.cap_usd??5)} · ${L("cap remaining","sisa batas")} ${biaya(l.cap_remaining_usd)} · ${L("worst-case estimate","estimasi terburuk")} US$ ${esc(l.worst_case_estimated_cost_usd??nr())} · ${L("estimated remaining","sisa menurut estimasi")} US$ ${esc(l.cap_remaining_estimated_usd??nr())}. ${L("Estimate uses SubQ list prices and is not provider cost; empty cost is never invented.","Estimasi memakai harga daftar SubQ dan bukan biaya penyedia; biaya kosong tidak dikarang.")}</p></div></div>
 <div class="card"><h2>${L("Latest call details","Rincian panggilan terakhir")}</h2><table><thead><tr><th>${L("Time","Waktu")}</th><th>${L("Requested model","Model diminta")}</th><th>${L("Served model","Model yang menjawab")}</th><th>Token</th><th>${L("Cost","Biaya")}</th></tr></thead><tbody>
 ${rows.map(x=>`<tr><td>${esc(fmtTs(x.ts||x.at||x.created_at))}</td><td>${esc(x.requested_model||nr())}</td><td>${esc(x.served_model||nr())}</td><td>${esc((x.usage||{}).total_tokens??x.total_tokens??nr())}</td><td>${biaya(x.cost_usd)}</td></tr>`).join("")||`<tr><td colspan="5" class="muted">${L("No calls recorded yet.","Belum ada panggilan tercatat.")}</td></tr>`}
 </tbody></table></div>`;
 window.__msSurface={surface,count:rows.length,data:m};}
async function periksa(){const r=await j("/api/ms-inspector");if(r.status!==200)return gagal(L("Raw state cannot be read yet.","Keadaan mentah belum bisa dibaca."));
 const m=r.body;
 el.innerHTML=`<div class="card"><h2>${L("Structured raw state","Keadaan mentah terstruktur")}</h2><p class="muted small">${L("Exact data from the engine on this computer: organism state, background heartbeat, events, and standing grants. Secret keys are never shown.","Data persis dari mesin di komputer ini: keadaan organisme, pembantu latar, kejadian, dan izin tetap. Kunci rahasia tidak pernah ditampilkan.")}</p>
 <pre id="mentah">${esc(JSON.stringify(m,null,2))}</pre></div>`;
 window.__msSurface={surface,data:m};}
async function editor(){const r=await j("/api/ms-workspace");if(r.status!==200)return gagal(L("The file list cannot be read yet.","Daftar berkas belum bisa dibaca."));
 const files=(r.body.files||[]).filter(f=>/\.(html|css|js|py|md|txt|json|svg|webmanifest)$/.test(f.name));
 el.innerHTML=`<div class="card"><h2>${L("Real workspace file editor","Editor berkas ruang kerja nyata")}</h2>
 <p class="muted small">${L("Real files in this app folder. Saving writes directly to that file; paths outside the folder are refused.","Berkas nyata di folder aplikasi ini. Menyimpan menulis langsung ke berkas itu; jalur keluar folder ditolak.")}</p>
 <div class="row"><label for="pilih">${L("File","Berkas")}</label><select id="pilih" class="grow">${files.map(f=>`<option value="${esc(f.name)}">${esc(f.label||f.name)} (${esc(f.name)}, ${esc(f.bytes)} byte)</option>`).join("")}</select>
 <button type="button" id="muat">${ico}${L("Load","Muat")}</button><button type="button" id="simpan" class="primary">${ico}${L("Save","Simpan")}</button></div>
 <p class="small" id="status" role="status">${L("Pick a file, then press Load.","Pilih berkas lalu tekan Muat.")}</p>
 <label class="small" for="isi-berkas">${L("File contents","Isi berkas")}</label><textarea id="isi-berkas" spellcheck="false"></textarea></div>`;
 const pilih=document.getElementById("pilih"),isi=document.getElementById("isi-berkas"),st=document.getElementById("status");
 async function muat(){const q=await j("/api/ms-editor?file="+encodeURIComponent(pilih.value));
  if(q.status!==200){st.textContent=L("Could not load: ","Gagal memuat: ")+(q.body.error||q.status);return;}
  isi.value=q.body.content;st.textContent=L("Read: ","Terbaca: ")+q.body.file+" ("+q.body.bytes+" byte).";window.__msEditor={file:q.body.file,bytes:q.body.bytes};}
 document.getElementById("muat").onclick=muat;pilih.onchange=muat;
 document.getElementById("simpan").onclick=async()=>{const q=await j("/api/ms-editor",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({file:pilih.value,content:isi.value})});
  st.textContent=q.status===200?(L("Saved: ","Tersimpan: ")+q.body.file+" ("+q.body.bytes+" byte)."):(L("Could not save: ","Gagal menyimpan: ")+(q.body.error||q.status));
  window.__msEditorSave={status:q.status,body:q.body};};
 await muat();window.__msSurface={surface,count:files.length};}

async function main(){renderNav();await tema();
 const fn={index:ringkasan,feed:kabar,editor:editor,memory:ingatan,meter:meter,inspector:periksa}[surface];
 try{await fn();}catch(e){gagal(L("The engine on this computer has not answered yet.","Mesin di komputer ini belum menjawab."));}
 document.body.dataset.siap="1";document.body.dataset.lang=window.__msLang||"en";document.querySelectorAll("[data-surface]").forEach(b=>b.onclick=()=>{surface=b.dataset.surface;document.body.dataset.surface=surface;main();});}main();
})();
