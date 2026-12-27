"use strict";
/* MotherShip integrated header (test-vm integrasi total 24 Dec 2026).
   Core seed/traits/render: Geto v5 side design (board
   msg_20261223_10747, file_20261223_6047), bugs fixed:
   comment-swallowed const es + eye fillStyle, MotherShip naming.
   Integration layer: real organism state only, no demo cycle. */
function xmur3(str){let h=1779033703^str.length;for(let i=0;i<str.length;i++){h=Math.imul(h^str.charCodeAt(i),3432918353);h=h<<13|h>>>19}return()=>{h=Math.imul(h^(h>>>16),2246822507);h=Math.imul(h^(h>>>13),3266489909);return(h^=h>>>16)>>>0}}
function mulberry32(a){return()=>{a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
// [name, weight, rarity points] — weight = relative chance inside the slot
const SLOTS_V1={
 body:[["Round",26,0],["Pear",20,0],["Wide Squat",18,1],["Short Egg",16,1],["Jelly Dome",12,2],["Round Square",8,3]],
 ear:[["Round Nub",30,0],["Short Point",26,0],["Small Leaf",20,1],["Horn Nub",14,2],["Ember Antenna",10,3]],
 eye:[["Big Round",28,0],["Oval",24,0],["Small Star",16,2],["Crescent",14,2],["Focus Dot",12,1],["Soft Spiral",6,4]],
 emblem:[["Ember Drop",24,0],["Crescent Moon",18,1],["Leaf",16,1],["Diamond",14,2],["Wave",12,2],["Star",8,3],["Spiral",5,4],["Golden Seed",3,6]],
 palette:[["Ember",30,0],["Turmeric",24,0],["Amber",20,1],["Copper",14,2],["Peach Ember",8,3],["Dusk Ember",4,5]],
 belly:[["Bright Plain",34,0],["Dot Speckle",28,1],["Curved Lines",22,1],["Star Pattern",16,3]],
 cheek:[["Faint",40,0],["Pink",34,1],["Triple Lines",26,2]],
 arm:[["Round Stub",44,0],["Pointed Stub",32,1],["Small Fin",24,2]],
 accessory:[["None",46,0],["Leaf Sprout",18,1],["Mini Scarf",14,2],["Small Bell",10,3],["Bandana",7,4],["Ember Crystal",5,6]],
 temperament:[["Relaxed",30,0],["Cheerful",28,0],["Curious",22,1],["Calm Focus",14,2],["Explosive",6,4]]
};
const SLOTS_V2={
 body:[["Round",18,0],["Pear",14,0],["Wide Squat",12,1],["Short Egg",11,1],["Jelly Dome",8,2],["Round Square",6,3],["Acorn",8,1],["Pebble",7,1],["Bun",6,2],["Droplet",5,2],["Cloud",3,4],["Hex Round",2,5]],
 ear:[["Round Nub",20,0],["Short Point",18,0],["Small Leaf",14,1],["Horn Nub",10,2],["Ember Antenna",7,3],["Fin Ear",9,1],["Petal Ear",8,2],["Star Nub",5,4],["Feather Tuft",5,3],["Crown Nub",4,5]],
 eye:[["Big Round",20,0],["Oval",17,0],["Small Star",11,2],["Crescent",10,2],["Focus Dot",9,1],["Soft Spiral",4,4],["Heart Eye",8,2],["Diamond Eye",7,3],["Ring Eye",6,3],["Wide Oval",8,1]],
 emblem:[["Ember Drop",16,0],["Crescent Moon",12,1],["Leaf",11,1],["Diamond",10,2],["Wave",8,2],["Star",6,3],["Spiral",4,4],["Golden Seed",2,6],["Sun",9,1],["Bolt",7,3],["Crown",5,4],["Comet",6,3],["Eclipse",4,5]],
 palette:[["Ember",20,0],["Turmeric",16,0],["Amber",14,1],["Copper",10,2],["Peach Ember",6,3],["Dusk Ember",3,5],["Marigold",11,1],["Tangerine",9,1],["Apricot",6,2],["Honey",3,4],["Rust Ember",2,5]],
 belly:[["Bright Plain",24,0],["Dot Speckle",20,1],["Curved Lines",16,1],["Star Pattern",11,3],["Rings",12,2],["Diamond Patch",9,2],["Wave Bands",8,2]],
 cheek:[["Faint",28,0],["Pink",24,1],["Triple Lines",18,2],["Star Cheek",14,2],["Dot Trio",16,1]],
 arm:[["Round Stub",30,0],["Pointed Stub",22,1],["Small Fin",17,2],["Paw Stub",16,1],["Mitten Stub",15,2]],
 accessory:[["None",32,0],["Leaf Sprout",13,1],["Mini Scarf",10,2],["Small Bell",8,3],["Bandana",6,4],["Ember Crystal",4,6],["Tiny Crown",5,5],["Earmuffs",8,2],["Center Bow",7,3],["Gem Headband",7,4]],
 temperament:[["Relaxed",21,0],["Cheerful",20,0],["Curious",16,1],["Calm Focus",10,2],["Explosive",4,4],["Brave",11,1],["Sleepy",8,1],["Mischievous",10,2]]
};
// v4: NO accessories. Differentiation is anatomy only: crest, muzzle, brow,
// ridge, chin tuft, side fins, foot style join body/ear/eye/emblem/palette.
const SLOTS_V4=Object.assign({},SLOTS_V2,{
 crest:[["None",26,0],["Leaf Sprout",16,1],["Triple Spike",14,1],["Flame Tuft",12,2],["Fin Crest",11,2],["Curl Tuft",9,2],["Crystal Horn",5,5],["Star Crest",7,3]],
 muzzle:[["None",30,0],["Button Nose",24,0],["Round Muzzle",20,1],["Wide Muzzle",12,2],["Pointed Nose",9,2],["Fang Muzzle",5,4]],
 brow:[["Soft Brow",28,0],["Thick Brow",22,0],["Angled Brow",18,1],["Round Brow",14,1],["Leaf Brow",10,2],["Dot Brow",8,2]],
 ridge:[["None",34,0],["Top Spikes",22,1],["Side Spikes",18,1],["Full Ridge",12,3],["Fin Ridge",9,3],["Crystal Ridge",5,5]],
 chin:[["None",40,0],["Small Tuft",28,0],["Pointed Beard",16,1],["Round Beard",11,2],["Forked Tuft",5,3]],
 sidefin:[["None",42,0],["Small Fin",26,0],["Wing Fin",16,1],["Leaf Fin",11,2],["Grand Fin",5,4]],
 foot:[["Round Foot",34,0],["Paw Foot",26,0],["Pointed Foot",18,1],["Fin Foot",12,2],["Stub Foot",10,1]]
});
delete SLOTS_V4.accessory;
// v5: species families. Seed picks family first; anatomy/genes/rarity follow.
// Evolution never changes family. Rare families carry rarity points.
const SLOTS_V5=Object.assign({family:[
 ["Ember Blob",20,0],["Frog Pond",13,0],["Mushroom Cap",12,1],["Jelly Dome",11,1],
 ["Owl Perch",10,1],["Crab Claw",9,2],["Shell Guardian",8,2],["Coral Reef",7,3],
 ["Moon Moth",6,4],["Crystal Golem",4,6]]},SLOTS_V4);
const PALETTES={
 "Ember":{hi:"#ffb066",base:"#ff8a2a",lo:"#e85d04",belly:"#ffe3c2",edge:"#b54402",glow:"#ffd166"},
 "Turmeric":{hi:"#ffd166",base:"#f4a259",lo:"#dd7e1f",belly:"#fff0d6",edge:"#a85b12",glow:"#ffe29a"},
 "Amber":{hi:"#ffc46b",base:"#f59e0b",lo:"#d97706",belly:"#ffedc9",edge:"#92400e",glow:"#fde68a"},
 "Copper":{hi:"#f2a65a",base:"#e07a3f",lo:"#c2541f",belly:"#ffe0c7",edge:"#8a3a14",glow:"#ffb066"},
 "Peach Ember":{hi:"#ffd9c2",base:"#ffa87d",lo:"#f2762e",belly:"#fff1e6",edge:"#c2541f",glow:"#ffd9b8"},
 "Dusk Ember":{hi:"#ff8a4a",base:"#e04e12",lo:"#a82e06",belly:"#ffd9b8",edge:"#8a2a06",glow:"#ffcf87"},
 "Marigold":{hi:"#ffcf5c",base:"#f6a609",lo:"#d97706",belly:"#fff3d6",edge:"#9a5b06",glow:"#ffe29a"},
 "Tangerine":{hi:"#ffb27a",base:"#fb8500",lo:"#e36414",belly:"#ffe8d6",edge:"#9a3d0a",glow:"#ffd166"},
 "Apricot":{hi:"#ffe3cc",base:"#ffb98a",lo:"#e07a3f",belly:"#fff4ea",edge:"#b3541e",glow:"#ffe0c7"},
 "Honey":{hi:"#ffecb3",base:"#f7c948",lo:"#d98e04",belly:"#fff7dd",edge:"#8a5a00",glow:"#fff0b3"},
 "Rust Ember":{hi:"#e88a54",base:"#c44a1a",lo:"#8a2e0c",belly:"#ffd9c2",edge:"#6e2408",glow:"#ffb066"}
};
function smTheme(){return document.documentElement.dataset.theme||"hull";}
function smPalette(pal){
  const th=smTheme();
  if(th==="monogram")return {hi:"#ffffff",base:"#d9d9d9",lo:"#9a9a9a",
    belly:"#ffffff",edge:"#000000",glow:"#ffffff"};
  if(th==="daylight")return {hi:"#f59e0b",base:"#c25400",lo:"#8a3400",belly:"#ffe0b8",edge:"#5f2400",glow:"#ffb35c"};
  if(th==="beacon")return {...pal,hi:"#ffd9a8",glow:"#ffd400"};
  return pal;}
function smGray(hex){
  if(smTheme()!=="monogram"||typeof hex!=="string"||hex[0]!=="#")return hex;
  const n=parseInt(hex.slice(1),16);
  const lum=Math.round(.299*(n>>16&255)+.587*(n>>8&255)+.114*(n&255));
  return "rgb("+lum+","+lum+","+lum+")";}
const SM_DOT_R0=1.5,SM_DOT_STEP0=2.75; // v8 padat: coverage ~93%
let SM_DOT_R=SM_DOT_R0,SM_DOT_STEP=SM_DOT_STEP0;
window.__shipmonDot={r:SM_DOT_R,step:SM_DOT_STEP,uniform:true};
/* v23 POV 2D anti-gepeng (Rangga 25 Des 03:23-03:24 WIB): dunia
   habitat virtual tetap 560x176 (acuan v12/rollup). Container apa
   pun hanya mengubah kamera: zoom UNIFORM cover + crop/pan,
   pet scale uniform, dot layar tetap bulat r1.5/step2.75 CSS px.
   Layer 2.5D parallax: far .25, scenery mid .55, front .85, pet 1.
   DoF alpha saja, volume tetap; bukan 3D, habitat v12 utuh. */
const SM_WORLD={w:560,h:176};
const SM_LAYER={far:.25,mid:.55,front:.85,pet:1};
function smPOV(arena){
  const w=Math.max(1,arena.clientWidth),h=Math.max(1,arena.clientHeight);
  const zoom=Math.max(w/SM_WORLD.w,h/SM_WORLD.h);
  const viewW=w/zoom,viewH=h/zoom;
  const reg=SM_SCENE_REGISTRY[SM.sceneCur]||{};
  const ground=SM.groundBlend==null?(reg.kind==="indoor"?1:0):SM.groundBlend;
  const camX=Math.min(Math.max(0,SM_WORLD.w-viewW),
    Math.max(0,SM.roamX*SM_WORLD.w-viewW/2));
  const camYFree=Math.min(Math.max(0,SM_WORLD.h-viewH),
    Math.max(0,SM.roamY*SM_WORLD.h-viewH/2));
  const camYGround=Math.max(0,SM_WORLD.h-viewH);
  const camY=camYFree*(1-ground)+camYGround*ground;
  let cap=Math.min(h*.92,w*.62);
  /* Closing byte 2026-12-25 (Geto msg_10309): expanded petBox grew
     with arena height (cap h*.92) while the panel top stayed at
     ~118-132px, so the panel covered the lower half of the pet.
     Cap the pet to the habitat strip above the panel: whole pet
     visible, feet on the panel edge floor. */
  if(arena.classList.contains("expanded")){
    const pn=document.getElementById("shipmon-panel");
    const panelTop=pn&&!pn.hidden?pn.offsetTop:132;
    cap=Math.min(cap,Math.max(44,panelTop-46));}
  const petBox=Math.max(20,Math.round(Math.min(cap,Math.max(44,84*zoom)))); // lantai 44: target sentuh + kuantisasi dot kecil
  const pov={world:[SM_WORLD.w,SM_WORLD.h],arena:[w,h],zoom:+zoom.toFixed(4),
    view:[+viewW.toFixed(2),+viewH.toFixed(2)],
    cam:[+camX.toFixed(2),+camY.toFixed(2)],
    crop:{x:+(camX*SM_LAYER.mid).toFixed(2),y:+(camY*SM_LAYER.mid).toFixed(2),
      w:+viewW.toFixed(2),h:+viewH.toFixed(2)},
    layers:{far:SM_LAYER.far,mid:SM_LAYER.mid,front:SM_LAYER.front,pet:SM_LAYER.pet},
    offsets:{far:+(-camX*SM_LAYER.far*zoom).toFixed(2),
      mid:+(-camX*SM_LAYER.mid*zoom).toFixed(2),
      front:+(-camX*SM_LAYER.front*zoom).toFixed(2),
      pet:+(-camX*SM_LAYER.pet*zoom).toFixed(2)},
    petBox:petBox,petRatio:1,dot:{r:SM_DOT_R0,step:SM_DOT_STEP0,uniform:true},
    dpr:Math.min(3,window.devicePixelRatio||1),mode:"cover-crop-pan-uniform"};
  SM.pov=pov;window.__shipmonPOV=pov;return pov;}
let SM_THEME_CACHE={};
function smCssRgb(name,fallback){
  const th=smTheme();
  if(!SM_THEME_CACHE[th]){
    const cs=getComputedStyle(document.documentElement),o={};
    for(const n of ["--accent","--text","--muted","--faint","--panel","--panel3","--ok","--warn","--bg"])
      o[n]=(cs.getPropertyValue(n)||"").trim();
    SM_THEME_CACHE={[th]:o};}
  let v=SM_THEME_CACHE[th][name]||fallback;
  const m=/^#([0-9a-f]{6})$/i.exec(v);
  if(m){const n=parseInt(m[1],16);return (n>>16&255)+","+(n>>8&255)+","+(n&255);}
  const m3=/^#([0-9a-f]{3})$/i.exec(v);
  if(m3)return [...m3[1]].map(c=>parseInt(c+c,16)).join(",");
  return fallback;}
let SM_SCENE_COLOR_CACHE={};
function smSceneColor(col){
  const _ck=smTheme()+"|"+col;
  if(SM_SCENE_COLOR_CACHE[_ck])return SM_SCENE_COLOR_CACHE[_ck];
  const _out=smSceneColorRaw(col);SM_SCENE_COLOR_CACHE[_ck]=_out;return _out;}
function smSceneColorRaw(col){
  const T={accent:smCssRgb("--accent","249,112,2"),text:smCssRgb("--text","242,240,236"),
    muted:smCssRgb("--muted","201,198,192"),faint:smCssRgb("--faint","168,164,156"),
    panel:smCssRgb("--panel","28,26,23"),ok:smCssRgb("--ok","67,214,154"),
    warn:smCssRgb("--warn","255,180,84")};
  const cat={"186,230,253":T.text,"125,211,252":T.muted,"56,189,248":T.accent,
    "249,115,22":T.accent,"253,224,171":T.text,"168,85,247":T.warn,
    "244,114,182":T.warn,"52,211,153":T.ok,"148,163,184":T.muted,
    "224,242,254":T.text,"254,215,170":T.text,"100,116,139":T.faint,
    "15,23,42":T.panel};
  if(cat[col])return cat[col];
  const ladder=Object.values(smVolumePalette());
  if(ladder.includes(col))return col;
  return T.muted;}
function pick(rng,slot,table){const t=table[slot];let tot=0;for(const e of t)tot+=e[1];let r=rng()*tot;for(const e of t){if((r-=e[1])<0)return{name:e[0],points:e[2]}}return{name:t[0][0],points:t[0][2]}}
function generatePet(seed,version){
  version=version||5;
  const table=version===1?SLOTS_V1:version>=5?SLOTS_V5:version>=4?SLOTS_V4:SLOTS_V2;
  const rng=mulberry32(xmur3("mothership-pet-v"+version+":"+seed)());
  const traits={},slotPoints={};let score=0;
  for(const slot of Object.keys(table)){const p=pick(rng,slot,table);traits[slot]=p.name;slotPoints[slot]=p.points;score+=p.points}
  // animation temperament derived from seed (later stream, never changes visual traits)
  const tempo={Relaxed:.82,Cheerful:1.12,Curious:1.05,"Calm Focus":.9,"Explosive":1.28,Brave:1.0,Sleepy:.7,Mischievous:1.18}[traits.temperament];
  // proportion genes (seed_version 3 only): continuous individual differences so
  // organisms feel genuinely different, not one pet with swapped accessories.
  // v1/v2 keep neutral genes: their pets are frozen exactly as issued.
  const genes=version>=3?{
    bodyX:+(0.80+rng()*0.40).toFixed(3),      // narrow <-> wide
    bodyY:+(0.82+rng()*0.32).toFixed(3),      // squat <-> tall (still round, never elongated)
    earScale:+(0.65+rng()*0.85).toFixed(3),   // tiny nubs <-> big ears
    earSpread:+(0.40+rng()*0.20).toFixed(3),
    eyeSpacing:+(0.19+rng()*0.16).toFixed(3), // close-set <-> wide-set eyes
    eyeScale:+(0.72+rng()*0.68).toFixed(3),
    eyeHeight:+(0.06+rng()*0.16).toFixed(3),
    armScale:+(0.7+rng()*0.65).toFixed(3),
    bellyScale:+(0.75+rng()*0.55).toFixed(3),
    emblemScale:+(0.75+rng()*0.65).toFixed(3),
    cheekScale:+(0.7+rng()*0.7).toFixed(3),
    dotDensity:23+Math.floor(rng()*12),
    bobMul:+(0.6+rng()*1.1).toFixed(3)
  }:{bodyX:1,bodyY:1,earScale:1,earSpread:.50,eyeSpacing:.27,eyeScale:1,eyeHeight:.14,
     armScale:1,bellyScale:1,emblemScale:1,cheekScale:1,dotDensity:null,bobMul:1};
  const anim={breathPeriod:+(2.8+rng()*1.4).toFixed(2),blinkEvery:+(2.4+rng()*3.1).toFixed(2),
    tempo,phase:+(rng()*Math.PI*2).toFixed(3),dotDensity:genes.dotDensity||26+Math.floor(rng()*5)};
  // thresholds calibrated per table version by 100k-seed simulation:
  // v1: Common 50.8% Rare 34.7% Epic 12.3% Legendary 2.2% | v2: Common 55.2% Rare 31.5% Epic 11.2% Legendary 2.1%
  const th=version===1?[10,14,18]:version>=5?[19,24,29]:version>=4?[18,23,27]:[14,18,22]; // v4 calibrated 100k: see spec
  const tier=score>=th[2]?"Legendary":score>=th[1]?"Epic":score>=th[0]?"Rare":"Common";
  // Pilot naming: separate name stream, never changes traits/identity.
  const nrng=mulberry32(xmur3("mothership-pet-name:"+seed)());
  const NAMES=["Kaelith", "Bramble", "Sable", "Emberlyn", "Nova", "Pippin", "Thorn", "Luma", "Orin", "Vesper", "Cinder", "Moss", "Halo", "Rune", "Tide", "Ashen", "Briar", "Coralie", "Dune", "Echo", "Fern", "Garnet", "Haven", "Ivo", "Juniper", "Kestrel", "Lotus", "Mica", "Nimbus", "Onyx", "Poppy", "Quill", "Rowan", "Sorrel", "Tansy", "Umber", "Vale", "Wren", "Yarrow", "Zephyr", "Alder", "Basil", "Clover", "Dahlia", "Elowen", "Flint", "Ginger", "Hazel", "Indigo", "Jasper", "Koda", "Lark", "Maple", "Nettle", "Opal", "Pepper", "Quartz", "Rue", "Saffron", "Tobin", "Ula", "Violet", "Willow", "Xander", "Yara", "Zinnia", "Amber", "Birch", "Cedar", "Dew", "Elder", "Fable", "Gale", "Heather", "Iris", "Juno", "Kite", "Linden", "Marigold", "Nori", "Ochre", "Petal", "Quest", "Raven", "Pell", "Thistle", "Ursula", "Verbena", "Wicket", "Tova", "Zola", "Arlo", "Bodhi", "Caspian", "Delphi", "Emrys", "Freya", "Gideon", "Hollis", "Isolde", "Jorah", "Katya", "Leander", "Maia", "Nico", "Odette", "Pascal"];
  const name=NAMES[Math.floor(nrng()*NAMES.length)];
  const CALL={"Ember Blob":"EMB","Frog Pond":"FRG","Mushroom Cap":"MSH","Jelly Dome":"JEL","Owl Perch":"OWL","Crab Claw":"CRB","Shell Guardian":"SHL","Coral Reef":"CRL","Moon Moth":"LUN","Crystal Golem":"CRY"};
  const callsign=(CALL[traits.family]||"PLT")+"-"+String(1+Math.floor(nrng()*99)).padStart(2,"0");
  const pilot={name,birthName:name,callsign,
    title:(traits.family?name+" the "+traits.family+" MotherShip":name+" the MotherShip")};
  return{seed,tableVersion:version,traits,slotPoints,rarityScore:score,rarity:tier,anim,genes,pilot};
}
/* ===== DRAW: dotted chibi, procedural ===== */
const STATE={
 // symmetric body, free asymmetric expressions (wink/brow/fang/tongue/cheeks)
 idle:{tempo:1,eye:1,tilt:0,glow:.55,particles:6,mouth:"smile",brow:[0,0],wink:0,fang:0,tongue:false},
 curious:{tempo:1.15,eye:1.12,tilt:.10,glow:.7,particles:8,mouth:"o",brow:[.3,-1],wink:0,fang:1,tongue:false,eyeAsym:1.18},
 focused:{tempo:.85,eye:.72,tilt:-.03,glow:.85,particles:5,mouth:"flat",brow:[.8,.55],wink:0,fang:0,tongue:false},
 happy:{tempo:1.25,eye:.9,tilt:.04,glow:1,particles:12,mouth:"open",brow:[-.6,-.2],wink:-1,fang:1,tongue:true},
 alert:{tempo:1.3,eye:1.2,tilt:-.07,glow:.35,particles:3,mouth:"wobble",brow:[-1,-.4],wink:0,fang:-1,tongue:false,eyeAsym:.85},
 sleeping:{tempo:.45,eye:.16,tilt:.03,glow:.38,particles:2,mouth:"smile",brow:[.5,.5],wink:0,fang:0,tongue:false},
 stale:{tempo:.25,eye:.38,tilt:.05,glow:.18,particles:1,mouth:"sleepy",brow:[.4,.9],wink:1,fang:0,tongue:true},
 stopped:{tempo:0,eye:.12,tilt:.06,glow:.05,particles:0,mouth:"sleepy",brow:[.7,.7],wink:0,fang:0,tongue:false}
};
function bodyContains(nx,ny,body){
  let a=.80,b=.76,n=2.0;
  if(body==="Wide Squat"){a=.94;b=.56}
  if(body==="Short Egg"){a=.68;b=.84;a*=1-.20*Math.max(0,-ny)}
  if(body==="Pear"){a*=.78+.34*((ny+1)/2);b=.78}
  if(body==="Jelly Dome"){a=.88;b=.74;if(ny>.55)return false}
  if(body==="Round Square"){a=.78;b=.74;n=3.8}
  if(body==="Acorn"){a=.74;b=.80;a*=1-.30*Math.max(0,ny);if(ny<-.58)a*=.88}
  if(body==="Pebble"){a=.90;b=.62;n=2.8;if(ny>.55)return false}
  if(body==="Bun"){a=.86;b=.68;if(ny<-.42)a*=.74}
  if(body==="Droplet"){a=.72;b=.86;a*=1-.42*Math.max(0,-ny)}
  if(body==="Cloud"){a=.88;b=.68;const bump=.11*Math.abs(Math.sin(nx*6.5));if(ny<-.40&&ny>-b-bump)return Math.abs(nx)<.84}
  if(body==="Hex Round"){a=.84;b=.76;n=5.0}
  return Math.pow(Math.abs(nx/a),n)+Math.pow(Math.abs(ny/b),n)<=1;
}
function distSeg(px,py,x1,y1,x2,y2){const dx=x2-x1,dy=y2-y1;const t=Math.max(0,Math.min(1,((px-x1)*dx+(py-y1)*dy)/(dx*dx+dy*dy||1)));const x=x1+t*dx,y=y1+t*dy;return Math.hypot(px-x,py-y)}
function drawPet(ctx,cx,cy,size,pet,stage,stateName,t,waveStart,motion,facing){
  const st=STATE[stateName]||STATE.idle,tr=pet.traits,pal=smPalette(PALETTES[tr.palette]),g=pet.genes;
  const stageScale=[0,.84,1,1.1][stage],S=size*stageScale;
  const tempo=st.tempo*pet.anim.tempo*(typeof intensityScale!=="undefined"?intensityScale:1),ph=pet.anim.phase;
  const tt=tempo===0?0:t*tempo;
  const breath=Math.sin(tt*Math.PI*2/pet.anim.breathPeriod+ph);
  // locomotion: no back view/360, no near-far perspective; feet only alternate lift
  const MOTION=(typeof MOTION_BLEND!=="undefined"&&MOTION_BLEND)||
    {still:{freq:0,bob:0,arm:0,foot:0},walk:{freq:1.6,bob:.02,arm:.16,foot:.10},
    run:{freq:2.6,bob:.035,arm:.24,foot:.15},jump:{freq:1.1,bob:.11,arm:.3,foot:.12},
    dance:{freq:2,bob:.045,arm:.34,foot:.09}}[motion||"still"];
  const stepPh=tt*Math.PI*2*MOTION.freq+ph;
  const jump=motion==="jump"?Math.abs(Math.sin(stepPh))*.11:0;
  const sway=motion==="dance"?Math.sin(stepPh)*.05:0;
  const squash=1+breath*.03+(motion==="jump"?Math.sin(stepPh*2)*.02:0);
  const bob=(breath*S*.012-Math.abs(Math.sin(stepPh))*S*MOTION.bob)*g.bobMul-jump*S;
  // Side/3-4 profile pose while walking/running: face+muzzle lead toward movement,
  // body narrows and leans, limbs stride front-back. Idle returns to front view.
  // Anatomy stays symmetric; no back view.
  const side=facing||0,sideAmt=Math.min(1,Math.abs(side));
  const faceDX=side*S*.17;
  ctx.save();ctx.translate(cx+sway*S,cy+bob);ctx.rotate(st.tilt+sway*.7+Math.sin(tt*.9+ph)*.012+side*.065);
  ctx.scale((2-squash)*(1-.15*sideAmt),squash);
  // ground shadow follows lean
  // ember particles (behind body)
  const nP=size<62?0:Math.round(st.particles*[0,.5,.8,1.15][stage]);
  for(let i=0;i<nP;i++){const seedI=(i*37+Math.floor(ph*10))%17;const cyc=((tt*.14)+(seedI/17))%1;
    const px=Math.sin(seedI*2.3+cyc*4)*S*.42,py=S*.34-cyc*S*.85;
    ctx.globalAlpha=(1-cyc)*.55*st.glow+.05;ctx.fillStyle=pal.glow;
    ctx.beginPath();ctx.arc(px,py,SM_DOT_R,0,7);ctx.fill()}
  ctx.globalAlpha=1;
  const rarityFx=pet.rarity; // sparkle/halo drawn dotted below, on the shared grid
  // hand geometry: both hands wave symmetrically on burst
  let wave=0;
  if(waveStart!=null){const w=(t-waveStart)/.9;if(w>=0&&w<=1)wave=Math.sin(w*Math.PI)*Math.abs(Math.sin(w*Math.PI*3))}
  const armSwing=Math.sin(stepPh)*MOTION.arm;
  const stride=sideAmt*Math.sin(stepPh)*.30; // front/back stride along travel direction
  const armL=[-.68*g.bodyX*(1-.3*sideAmt),.12,-.88*g.bodyX*g.armScale*(1-.25*sideAmt)+stride,.30-wave*.62-armSwing],
        armR=[.68*g.bodyX*(1-.3*sideAmt),.12,.88*g.bodyX*g.armScale*(1-.25*sideAmt)-stride,.30-wave*.62+armSwing];
  const footLiftL=motion==="jump"?.12:Math.max(0,Math.sin(stepPh))*MOTION.foot;
  const footLiftR=motion==="jump"?.12:Math.max(0,-Math.sin(stepPh))*MOTION.foot;
  const footStride=sideAmt*Math.sin(stepPh)*.22;
  // v9 cute feet: round horizontal pads peeking under the body, scalloped
  // toe bumps on the front edge. No leg segments, no splayed A/triangle.
  // Trait only tunes pad proportions; every variant stays round and dense.
  const footRx=(tr.foot==="Fin Foot"?.215:tr.foot==="Stub Foot"?.135:
    tr.foot==="Pointed Foot"?.15:.175)*g.bodyX;
  const footRy=(tr.foot==="Fin Foot"?.085:.115)*g.bodyY;
  const toeR=(tr.foot==="Paw Foot"?.058:.05)*g.bodyX;
  const footPad=(sd,lift,strideOff)=>({
    cx:sd*.30*g.bodyX*(1-.22*sideAmt)+strideOff,
    cy:(.80-lift)*g.bodyY,
    rx:footRx*(lift>.02?.93:1),ry:footRy*(lift>.02?1.06:1),lift});
  const feet=[footPad(-1,footLiftL,footStride),footPad(1,footLiftR,-footStride)];
  const footCol=(nx,ny)=>{
    for(const f of feet){
      // v10 hip/ankle blob: kaki menyatu overlap badan, tidak misah
      const hip=Math.pow((nx-f.cx)/(f.rx*.66),2)+
        Math.pow((ny-(f.cy-.14*g.bodyY))/(f.ry*1.55),2)<=1;
      if(hip)return nx<f.cx?pal.base:pal.lo;
      const toe=[-.62,0,.62].some(o=>
        Math.hypot(nx-(f.cx+o*f.rx),ny-(f.cy+f.ry*.62))<toeR);
      const pad=Math.pow((nx-f.cx)/f.rx,2)+Math.pow((ny-f.cy)/f.ry,2)<=1;
      if(pad||toe){
        const light=-(nx-f.cx)*1.4-(ny-f.cy)*3.2; // volume: light left-up
        // v9 sole/tapak: clear light sole band under the oval upper,
        // scalloped toe bumps form the front of the sole. Dense, not A.
        if(ny>=f.cy+f.ry*.15)return ny>f.cy+f.ry*.82?pal.lo:pal.belly;
        return light>.28?pal.hi:light>-.25?pal.base:pal.lo;
      }
    }
    return null;
  };
  if(typeof window!=="undefined")window.__shipmonFeet={
    style:"oval-stubby-sole-merged-body",legSegment:false,sole:true,merged:true,trait:tr.foot,
    centers:feet.map(f=>[+f.cx.toFixed(3),+f.cy.toFixed(3)]),
    lifts:feet.map(f=>+f.lift.toFixed(3)),stride:+footStride.toFixed(3),
    rx:+footRx.toFixed(3),ry:+footRy.toFixed(3),toeR:+toeR.toFixed(3)};
  const earFlick=Math.max(0,Math.sin(tt*1.7+ph*3)-.965)*8+Math.abs(Math.sin(stepPh))*MOTION.arm*1.2; // both ears together, symmetric
  // shared dot grid: ears + hands + body in one visual language
  const step=SM_DOT_STEP,dotR=SM_DOT_R; // one uniform dot size everywhere
  const buckets={};
  const push=(c,x,y,r)=>{(buckets[c]||(buckets[c]=[])).push([x,y,r])};
  for(let gy=-S;gy<=S;gy+=step)for(let gx=-S;gx<=S;gx+=step){
    const nx=gx/S,ny=gy/S;let col=null;
    // short ears (max ~0.18 body height), no drone/rotor/tail
    for(const side of[-1,1]){
      const ex=side*g.earSpread*g.bodyX*(1-.25*sideAmt)-(facing||0)*.07,ey=-.70*g.bodyY-earFlick*.03+sideAmt*.02; // ears lag behind travel
  const es=g.earScale;
      let inEar=false;
      if(tr.ear==="Round Nub")inEar=Math.hypot(nx-ex,ny-ey)<.19*es;
      else if(tr.ear==="Short Point")inEar=ny<ey+.14*es&&ny>ey-.2*es&&Math.abs(nx-ex)<.15*es*(1-(ey+.14*es-ny)/(.34*es));
      else if(tr.ear==="Small Leaf")inEar=Math.hypot((nx-ex)*1.5,(ny-ey)*.8)<.16*es;
      else if(tr.ear==="Horn Nub")inEar=Math.hypot(nx-ex,ny-ey)<.12*es;
      else if(tr.ear==="Fin Ear")inEar=Math.hypot((nx-ex)*.8,(ny-ey)*1.6)<.17*es;
      else if(tr.ear==="Petal Ear")inEar=Math.hypot((nx-ex)*1.7,(ny-ey)*.75)<.17*es;
      else if(tr.ear==="Star Nub")inEar=Math.hypot(nx-ex,ny-ey)<.13*es||Math.abs(nx-ex)<.05*es&&Math.abs(ny-ey)<.19*es||Math.abs(ny-ey)<.05*es&&Math.abs(nx-ex)<.19*es*es;
      else if(tr.ear==="Feather Tuft")inEar=distSeg(nx,ny,ex,ey+.12*es,ex+side*.14*es,ey-.16*es)<.055*es||distSeg(nx,ny,ex,ey+.12*es,ex-side*.02*es,ey-.18*es)<.05*es;
      else if(tr.ear==="Crown Nub")inEar=Math.hypot(nx-ex,ny-ey)<.12||Math.hypot(nx-(ex-.09),ny-(ey-.07))<.08||Math.hypot(nx-(ex+.09),ny-(ey-.07))<.08;
      else inEar=distSeg(nx,ny,ex,ey+.12*es,ex+side*.05*es,ey-.16*es)<.045*es||Math.hypot(nx-(ex+side*.05*es),ny-(ey-.18*es))<.09*es;
      if(inEar)col=ny<ey?pal.base:pal.lo;
    }
    if(distSeg(nx,ny,...armL)<.115||distSeg(nx,ny,...armR)<.115)col=nx<0?pal.base:pal.lo;
    const fc=footCol(nx,ny);if(fc)col=fc;
    if(stage===3){for(const sd of[-1,1]){ // stage-3 cheek tufts, symmetric
      if(Math.abs(ny-.02)<.20&&Math.abs(nx)> .74&&Math.abs(nx)<.94-Math.abs(ny-.02)*.7)col=pal.lo}}
    if(bodyContains(nx/g.bodyX,ny/g.bodyY,tr.body)){
      const edge=!bodyContains(nx/g.bodyX*.90,ny/g.bodyY*.90,tr.body); // thicker dot outline, strong silhouette
      const belly=Math.pow(nx/(.40*g.bellyScale*g.bodyX),2)+Math.pow((ny-.42*g.bodyY)/(.34*g.bellyScale),2)<=1;
      const light=-nx*.72-ny*.78; // v8 volume bola: cahaya kiri-atas
      col=edge?(light>.25?pal.hi:pal.edge):belly?pal.belly:
        light>.85?pal.glow:light>.42?pal.hi:light>-.18?pal.base:light>-.72?pal.lo:pal.edge;
      if(belly&&tr.belly==="Dot Speckle"&&((Math.round(gx/step)+Math.round(gy/step))%3===0))col=pal.hi;
      if(belly&&tr.belly==="Curved Lines"&&Math.abs(ny-.42-Math.abs(nx)*.25)<.045)col=pal.hi;
      if(belly&&tr.belly==="Star Pattern"&&Math.hypot(nx,ny-.42)<.09)col=pal.glow;
      if(belly&&tr.belly==="Rings"&&Math.abs(Math.hypot(nx,ny-.42)-.16)<.035)col=pal.hi;
      if(belly&&tr.belly==="Diamond Patch"&&Math.abs(nx)+Math.abs(ny-.42)<.17)col=pal.hi;
      if(belly&&tr.belly==="Wave Bands"&&Math.abs(ny-.42-Math.sin(nx*9)*.05)<.04)col=pal.hi;
    }
    if(col)push(col,gx,gy,dotR);
  }
  // orange depth: soft glow halo behind, rim light arc on top-left
  for(const c in buckets){ctx.fillStyle=c;ctx.beginPath();for(const[x,y,r]of buckets[c]){ctx.moveTo(x+r,y);ctx.arc(x,y,r,0,7)}ctx.fill()}
  ctx.fillStyle=pal.hi;ctx.beginPath();
  for(let i=0;i<14;i++){const a=Math.PI*(1.05+i/13*.55);
    const rx=Math.cos(a)*S*.86,ry=Math.sin(a)*S*.86;
    ctx.moveTo(rx+dotR,ry);ctx.arc(rx,ry,dotR,0,7);}
  ctx.fill();
  // FULL DOTTED: every element below is sampled on the SAME dot grid as the body.
  // Only eyes/brows/mouth stay thin solid, a header-readability exception (see spec).
  const inPoly=(x,y,pts)=>{let inside=false;for(let i=0,j=pts.length-1;i<pts.length;j=i++){
    const[xi,yi]=pts[i],[xj,yj]=pts[j];
    if(((yi>y)!==(yj>y))&&(x<(xj-xi)*(y-yi)/(yj-yi)+xi))inside=!inside}return inside};
  const dotFill=(color,test,alpha)=>{
    ctx.globalAlpha=alpha==null?1:alpha;ctx.fillStyle=smGray(color);ctx.beginPath();
    for(let gy=-S*1.18;gy<=S*1.18;gy+=step)for(let gx=-S*1.18;gx<=S*1.18;gx+=step){
      if(test(gx/S,gy/S,gx,gy)){ctx.moveTo(gx+dotR,gy);ctx.arc(gx,gy,dotR,0,7)}}
    ctx.fill();ctx.globalAlpha=1};
  dotFill("#7c2d12",(nx,ny)=>Math.pow((nx-side*.20)/.55,2)+Math.pow((ny-.98)/.07,2)<=1,.16);
  const arcBand=(cx0,cy0,r0,half,a0,a1)=>(nx,ny)=>{
    const d=Math.hypot(nx-cx0,ny-cy0);if(Math.abs(d-r0)>half)return false;
    let a=Math.atan2(ny-cy0,nx-cx0);if(a<0)a+=Math.PI*2;
    return a>=a0&&a<=a1};
  // rarity sparkle + halo, dotted
  if(rarityFx==="Epic"||rarityFx==="Legendary"){
    dotFill(pal.glow,(nx,ny)=>{
      for(const sd of[-1,1])for(let i=0;i<3;i++){
        const sx=sd*(.95+i*.07),sy=-(.45-i*.34);
        if(Math.abs(nx-sx)+Math.abs(ny-sy)<.045)return true}
      return false});
    if(rarityFx==="Legendary")
      dotFill(pal.glow,(nx,ny)=>Math.abs(Math.hypot(nx,ny+.30)-.62)<.032&&ny<-.52);
  }
  // cheeks, dotted
  for(const side of[-1,1]){const ca=stateName==="curious"&&side<0?1.35:stateName==="happy"?1.2:1;
    const ccx=faceDX/S+side*.47*g.bodyX*(1-.38*sideAmt);
    dotFill(smGray(tr.cheek==="Faint"?"#ffb08a":"#ff7d6b"),
      (nx,ny)=>Math.pow((nx-ccx)/(.11*ca*g.cheekScale),2)+Math.pow((ny-.1)/(.06*ca*g.cheekScale),2)<=1,.8)}
  // eyes + blink
  const blinkCyc=tempo===0?1:((tt+ph)%pet.anim.blinkEvery);
  const blink=blinkCyc<.13?Math.sin(blinkCyc/.13*Math.PI):0;
  const eyeOpenBase=Math.max(.06,st.eye*(1-blink*.92));
  const eyeR=S*.145*[0,1.15,1,.92][stage]*g.eyeScale; // v10 mata gede ekspresi
  for(const side of[-1,1]){
    const ex=faceDX+side*S*Math.max(.205,g.eyeSpacing*(1-.30*sideAmt)),ey=-S*g.eyeHeight; // 3-4 profile eye compression
    ctx.fillStyle=smGray("#2b1608");
    let eyeOpen=eyeOpenBase;
    if(st.wink===side)eyeOpen=.07; // one-sided wink
    if(st.eyeAsym&&side<0)eyeOpen*=st.eyeAsym;
    // free asymmetric brows (stage 1 baby: no brows)
    if(stage>1){
    ctx.strokeStyle=smGray("#2b1608");ctx.lineWidth=S*(tr.brow==="Thick Brow"?.055:tr.brow==="Dot Brow"?.02:stage===3?.038:.028);ctx.lineCap="round";ctx.beginPath();
    const browY=ey-S*.26+(st.brow[side<0?0:1])*S*.035;
    ctx.moveTo(ex-S*.09,browY+(stateName==="focused"?side*S*.02:0));
    ctx.quadraticCurveTo(ex,browY-S*.035,ex+S*.09,browY-(stateName==="focused"?side*S*.02:0));ctx.stroke()}
    ctx.save();ctx.translate(ex,ey);ctx.scale(1,eyeOpen);
    if(false&&tr.eye==="Small Star"){ctx.beginPath();for(let i=0;i<10;i++){const a=-Math.PI/2+i*Math.PI/5,r=i%2?eyeR*.45:eyeR;ctx[i?"lineTo":"moveTo"](Math.cos(a)*r,Math.sin(a)*r)}ctx.closePath();ctx.fill()}
    else if(tr.eye==="Crescent"){ctx.strokeStyle=smGray("#2b1608");ctx.lineWidth=S*.034;ctx.lineCap="round";ctx.beginPath();ctx.arc(0,eyeR*.45,eyeR*.92,Math.PI*1.12,Math.PI*1.88);ctx.stroke()}
    else if(false&&tr.eye==="Heart Eye"){ctx.beginPath();ctx.moveTo(0,eyeR*.85);ctx.bezierCurveTo(-eyeR*1.15,0,-eyeR*.55,-eyeR,0,-eyeR*.35);ctx.bezierCurveTo(eyeR*.55,-eyeR,eyeR*1.15,0,0,eyeR*.85);ctx.fill()}
    else if(false&&tr.eye==="Diamond Eye"){ctx.beginPath();ctx.moveTo(0,-eyeR);ctx.lineTo(eyeR*.72,0);ctx.lineTo(0,eyeR);ctx.lineTo(-eyeR*.72,0);ctx.closePath();ctx.fill();
      ctx.fillStyle="#fff";ctx.beginPath();ctx.arc(0,0,eyeR*.26,0,7);ctx.fill()}
    else if(false&&tr.eye==="Ring Eye"){ctx.strokeStyle=smGray("#2b1608");ctx.lineWidth=S*.034;ctx.beginPath();ctx.arc(0,0,eyeR*.82,0,7);ctx.stroke();
      ctx.beginPath();ctx.arc((facing||0)*eyeR*.3,0,eyeR*.3,0,7);ctx.fill()}
    else if(false&&tr.eye==="Soft Spiral"){ctx.strokeStyle=smGray("#2b1608");ctx.lineWidth=S*.022;ctx.beginPath();for(let a=0;a<Math.PI*4;a+=.3){const r=eyeR*a/(Math.PI*4);const x=Math.cos(a)*r,y=Math.sin(a)*r;a?ctx.lineTo(x,y):ctx.moveTo(x,y)}ctx.stroke()}
    else{ // v10 mata anime original: oval tinggi, iris gradasi, lash atas
      const erx=tr.eye==="Focus Dot"?eyeR*.5:eyeR*.74,ery=eyeR*1.28;
      const grad=ctx.createLinearGradient(0,-ery,0,ery);
      grad.addColorStop(0,smGray("#1d0d04"));grad.addColorStop(.55,smGray("#4a2408"));
      grad.addColorStop(1,smGray("#b45a12"));ctx.fillStyle=grad;
      ctx.beginPath();ctx.ellipse(0,0,erx,ery,0,0,7);ctx.fill();
      ctx.fillStyle=smGray("#140802");ctx.beginPath();
      ctx.ellipse((facing||0)*eyeR*.28,ery*.08,erx*.52,ery*.62,0,0,7);ctx.fill(); // pupil
      ctx.strokeStyle=smGray("#140802");ctx.lineWidth=eyeR*.30;ctx.lineCap="round";
      ctx.beginPath();ctx.ellipse(0,0,erx,ery,0,Math.PI*1.08,Math.PI*1.92);ctx.stroke(); // lash atas tebal
      ctx.fillStyle="#fff";ctx.beginPath();ctx.arc(-erx*.34+(facing||0)*eyeR*.4,-ery*.42,eyeR*.36,0,7);ctx.fill();
      ctx.globalAlpha=.9;ctx.beginPath();ctx.arc(erx*.36+(facing||0)*eyeR*.4,ery*.42,eyeR*.17,0,7);ctx.fill();
      ctx.globalAlpha=.75;ctx.beginPath();ctx.arc(erx*.10+(facing||0)*eyeR*.4,ery*.72,eyeR*.10,0,7);ctx.fill();ctx.globalAlpha=1}
    ctx.restore();
  }
  // temperament default expression bias (idle only): organisms feel different at rest
  const tempMouth={Cheerful:"open",Sleepy:"sleepy",Mischievous:"smile",Brave:"flat","Calm Focus":"flat",Curious:"o"}[tr.temperament];
  const mouthKind=stateName==="idle"&&tempMouth?tempMouth:st.mouth;
  // mouth per state expression
  ctx.strokeStyle=smGray("#2b1608");ctx.lineWidth=S*.026;ctx.lineCap="round";ctx.beginPath();
  const my=S*.10;
  if(mouthKind==="smile")ctx.arc(faceDX,my-S*.03,S*.11,Math.PI*.15,Math.PI*.85);
  else if(mouthKind==="open"){ctx.fillStyle=smGray("#7a2d08");ctx.ellipse(faceDX,my+S*.02,S*.09,S*.11,0,0,7);ctx.fill()}
  else if(mouthKind==="o")ctx.arc(faceDX,my,S*.045,0,7);
  else if(mouthKind==="flat"){ctx.moveTo(faceDX-S*.07,my);ctx.lineTo(faceDX+S*.07,my)}
  else if(mouthKind==="wobble"){for(let x=-.1;x<=.1;x+=.02){const y=my+Math.sin(x*60)*S*.018;x===-.1?ctx.moveTo(faceDX+x*S,y):ctx.lineTo(faceDX+x*S,y)}}
  else ctx.arc(faceDX,my+S*.05,S*.07,Math.PI*1.15,Math.PI*1.85);
  ctx.stroke();
  if(st.fang){const fx=faceDX/S+st.fang*.07;
    dotFill("#fff",(nx,ny)=>inPoly(nx,ny,[[fx-.028,.115],[fx+.028,.115],[fx,.185]]))}
  if(st.tongue)dotFill("#ffb08a",(nx,ny)=>Math.pow((nx-faceDX/S-.03)/.045,2)+Math.pow((ny-.185)/.06,2)<=1);
  // belly emblem + evolution rings, FULL DOTTED on the shared grid
  const er=.105*g.emblemScale*(pet.rarity==="Legendary"?1.25:pet.rarity==="Epic"?1.12:1),eyy=.44*g.bodyY;
  dotFill(pal.glow,(nx,ny)=>Math.hypot(nx,ny-eyy)<er*1.45,.16+.34*st.glow);
  for(let ring=0;ring<stage-1;ring++){
    const rr=er*(1.35+ring*.32);
    dotFill(pal.lo,(nx,ny)=>Math.abs(Math.hypot(nx,ny-eyy)-rr)<.02)}
  if(typeof stageProgress==="number"&&stage<3){
    const rr=er*(1.35+(stage-1)*.32);
    dotFill(pal.glow,(nx,ny)=>{
      if(Math.abs(Math.hypot(nx,ny-eyy)-rr)>=.024)return false;
      let a=Math.atan2(ny-eyy,nx)+Math.PI/2;if(a<0)a+=Math.PI*2;
      return a<=stageProgress*Math.PI*2})}
  const E=tr.emblem;
  const emblemTest=(u,v)=>{
    if(E==="Crescent Moon")return Math.hypot(u,v)<1&&Math.hypot(u-.5,v)>.8;
    if(E==="Diamond")return Math.abs(u)/.7+Math.abs(v)<1;
    if(E==="Star"||E==="Golden Seed"){
      const pts=[];for(let i=0;i<10;i++){const a=-Math.PI/2+i*Math.PI/5,r=i%2?.48:1;pts.push([Math.cos(a)*r,Math.sin(a)*r])}
      return inPoly(u,v,pts)}
    if(E==="Wave")return Math.abs(u)<1&&(Math.abs(v+.4-Math.sin(u*4)*.18)<.16||Math.abs(v-.25-Math.sin(u*4)*.18)<.16);
    if(E==="Spiral"){const d=Math.hypot(u,v);if(d>1)return false;
      let a=Math.atan2(v,u);if(a<0)a+=Math.PI*2;
      return Math.abs(((a/(Math.PI*2)+d*1.125)%1)-.5)>.32}
    if(E==="Leaf")return Math.pow(u/.55,2)+Math.pow(v,2)<=1;
    if(E==="Sun"){if(Math.hypot(u,v)<.55)return true;
      const a=Math.atan2(v,u),seg=Math.abs(((a/(Math.PI/4))%1)-.5);
      return Math.hypot(u,v)<1&&seg>.38}
    if(E==="Bolt")return inPoly(u,v,[[.25,-1],[-.45,.15],[-.02,.15],[-.25,1],[.5,-.2],[.05,-.2]]);
    if(E==="Crown")return inPoly(u,v,[[-.85,.6],[-.85,-.35],[-.3,.05],[0,-.75],[.3,.05],[.85,-.35],[.85,.6]]);
    if(E==="Comet")return Math.hypot(u-.35,v+.35)<.45||
      [-.25,0,.25].some(o=>distSeg(u,v,.1,-.1+o,-.9,.7+o)<.13);
    if(E==="Eclipse")return Math.hypot(u,v)<.8&&Math.hypot(u-.38,v+.2)>.68;
    return Math.abs(u)<.75*(1-Math.abs(v)*.55)&&v>-1&&v<1; // Ember Drop
  };
  dotFill(E==="Golden Seed"?"#d97706":pal.lo,(nx,ny)=>emblemTest(nx/er,(ny-eyy)/er));
  // accessory, FULL DOTTED on the shared grid (integrated, symmetric)
  const A=tr.accessory,k=[0,.7,1,1.3][stage];
  if(A==="Leaf Sprout")
    dotFill("#f59e0b",(nx,ny)=>[-1,1].some(sd=>Math.pow((nx-sd*.08*k)/(.1*k),2)+Math.pow((ny+.78*k)/(.05*k),2)<=1));
  else if(A==="Ember Crystal")
    dotFill("#f59e0b",(nx,ny)=>Math.abs(nx)/(.07*k)+Math.abs(ny+.72)/(.16*k)<1);
  else if(A==="Tiny Crown")
    dotFill("#f6c453",(nx,ny)=>inPoly(nx,ny,[[-.2*k,-.68],[-.2*k,-.82*k],[-.07*k,-.74],[0,-.88*k],[.07*k,-.74],[.2*k,-.82*k],[.2*k,-.68]]));
  else if(A==="Earmuffs"){
    dotFill("#b54402",arcBand(0,-.12,.62,.045,Math.PI*1.15,Math.PI*1.85));
    dotFill("#b54402",(nx,ny)=>[-1,1].some(sd=>Math.pow((nx-sd*.58)/.13,2)+Math.pow((ny+.42)/.17,2)<=1));
  }else if(A==="Center Bow"){
    dotFill("#e85d04",(nx,ny)=>[-1,1].some(sd=>Math.pow((nx-sd*.13)/.14,2)+Math.pow((ny+.74)/.09,2)<=1)||Math.hypot(nx,ny+.74)<.055);
  }else if(A==="Gem Headband"){
    dotFill("#d97706",arcBand(0,-.16,.6,.05,Math.PI*1.2,Math.PI*1.8));
    dotFill("#ffd166",(nx,ny)=>Math.abs(nx)/.07+Math.abs(ny+.72)/.1<1);
  }else if(A==="Bandana"){
    dotFill("#d97706",arcBand(0,-.18,.58,.075,Math.PI*1.18,Math.PI*1.82));
    dotFill("#d97706",(nx,ny)=>Math.hypot(nx,ny+.72)<.055);
  }else if(A==="Mini Scarf"){
    dotFill("#b54402",arcBand(0,-.26,.52,.06,Math.PI*.30,Math.PI*.70));
    dotFill("#8a3400",arcBand(0,-.26,.52,.025,Math.PI*.34,Math.PI*.66));
    dotFill("#b54402",(nx,ny)=>[-1,1].some(sd=>Math.abs(nx-sd*.34)<.06&&ny>.34&&ny<.34+.26*k));
  }else if(A==="Small Bell"){
    dotFill("#8a3a14",arcBand(0,-.24,.5,.05,Math.PI*.32,Math.PI*.68));
    dotFill("#f6c453",(nx,ny)=>Math.hypot(nx,ny-.26)<.07);
    dotFill("#8a5a00",(nx,ny)=>Math.hypot(nx,ny-.30)<.025);
  }
  // secondary motion: crest/ridge/fins/family lag behind body bob
  const partSway=Math.sin(stepPh-.7)*MOTION.bob*S*1.4+breath*S*.006;
  ctx.save();ctx.translate(-side*S*.035,partSway); // crest/fin lag
  // v4 BODY PARTS (anatomy, full dotted, symmetric). No accessories.
  if(tr.crest&&tr.crest!=="None"){
    const cy0=-.72*g.bodyY;
    if(tr.crest==="Leaf Sprout")dotFill("#f59e0b",(nx,ny)=>[-1,1].some(sd=>Math.pow((nx-sd*.08*k)/(.1*k),2)+Math.pow((ny-cy0+.06*k)/(.05*k),2)<=1));
    else if(tr.crest==="Crystal Horn")dotFill("#f59e0b",(nx,ny)=>Math.abs(nx)/(.07*k)+Math.abs(ny-cy0)/(.18*k)<1);
    else if(tr.crest==="Triple Spike")dotFill(pal.lo,(nx,ny)=>[-.14,0,.14].some(o=>inPoly(nx,ny,[[o-.06,cy0+.06],[o,cy0-.16*k],[o+.06,cy0+.06]])));
    else if(tr.crest==="Flame Tuft")dotFill(pal.glow,(nx,ny)=>Math.abs(nx)<.13*k*(1-Math.abs(ny-cy0+.02)/(.22*k))&&ny<cy0+.08&&ny>cy0-.22*k);
    else if(tr.crest==="Fin Crest")dotFill(pal.lo,(nx,ny)=>Math.pow(nx/(.05*k),2)+Math.pow((ny-cy0+.04)/(.17*k),2)<=1);
    else if(tr.crest==="Curl Tuft")dotFill(pal.lo,(nx,ny)=>Math.abs(Math.hypot(nx,ny-cy0+.08)-.09*k)<.035);
    else if(tr.crest==="Star Crest")dotFill(pal.glow,(nx,ny)=>Math.abs(nx)+Math.abs(ny-cy0+.06)<.13*k);
  }
  if(tr.ridge&&tr.ridge!=="None"){
    const ridgeCol=tr.ridge==="Crystal Ridge"?"#f59e0b":pal.edge;
    dotFill(ridgeCol,(nx,ny)=>{
      const top=tr.ridge!=="Side Spikes",side=tr.ridge!=="Top Spikes";
      if(top){for(const o of[-.45,-.22,0,.22,.45]){
        const bx=o*g.bodyX,by=(-.68+Math.abs(o)*.35)*g.bodyY;
        if(inPoly(nx,ny,[[bx-.07,by],[bx,by-.15],[bx+.07,by]]))return true}}
      if(side){for(const sd of[-1,1])for(const oy of[-.35,-.05,.25]){
        const bx=sd*.82*g.bodyX,by=oy*g.bodyY;
        if(inPoly(nx,ny,[[bx,by-.08],[bx+sd*.15,by],[bx,by+.08]]))return true}}
      return false});
  }
  if(tr.sidefin&&tr.sidefin!=="None"){
    const fs=tr.sidefin==="Grand Fin"?1.5:tr.sidefin==="Wing Fin"?1.15:tr.sidefin==="Leaf Fin"?.9:.65;
    dotFill(pal.lo,(nx,ny)=>[-1,1].some(sd=>
      Math.pow((nx-sd*.86*g.bodyX)/(.16*fs),2)+Math.pow((ny-.18)/(.26*fs),2)<=1&&Math.abs(nx)> .62*g.bodyX));
  }
  if(tr.chin&&tr.chin!=="None"){
    const by=.72*g.bodyY;
    if(tr.chin==="Small Tuft")dotFill(pal.lo,(nx,ny)=>Math.hypot(nx,ny-by)<.09);
    else if(tr.chin==="Pointed Beard")dotFill(pal.lo,(nx,ny)=>inPoly(nx,ny,[[-.13,by-.05],[.13,by-.05],[0,by+.24]]));
    else if(tr.chin==="Round Beard")dotFill(pal.lo,(nx,ny)=>Math.pow(nx/.17,2)+Math.pow((ny-by-.04)/.13,2)<=1);
    else if(tr.chin==="Forked Tuft")dotFill(pal.lo,(nx,ny)=>[-1,1].some(sd=>inPoly(nx,ny,[[sd*.02,by-.04],[sd*.14,by-.02],[sd*.08,by+.2]])));
  }
  if(tr.muzzle&&tr.muzzle!=="None"){
    const my2=.02+faceDX*0; // muzzle centered on face axis
    if(tr.muzzle==="Round Muzzle"||tr.muzzle==="Wide Muzzle"||tr.muzzle==="Fang Muzzle"){
      const mw=tr.muzzle==="Wide Muzzle"?.30:.22;
      dotFill(pal.belly,(nx,ny)=>Math.pow((nx-faceDX/S)/mw,2)+Math.pow((ny-.06)/.14,2)<=1,.9);
    }
    if(tr.muzzle==="Button Nose"||tr.muzzle==="Round Muzzle"||tr.muzzle==="Wide Muzzle")
      dotFill("#8a3a14",(nx,ny)=>Math.hypot(nx-faceDX/S,ny+.01)<.035);
    else if(tr.muzzle==="Pointed Nose")
      dotFill(pal.lo,(nx,ny)=>inPoly(nx,ny,[[faceDX/S-.05,-.05],[faceDX/S+.05,-.05],[faceDX/S,.06]]));
    if(tr.muzzle==="Fang Muzzle")
      dotFill("#fff",(nx,ny)=>[-1,1].some(sd=>inPoly(nx,ny,[[faceDX/S+sd*.09-.03,.12],[faceDX/S+sd*.09+.03,.12],[faceDX/S+sd*.09,.22]])));
  }
  // v9: Paw/Fin foot traits are folded into the round pad proportions in
  // footCol above (following stride/lift); no static overlay feet.
  // v5 SPECIES FAMILY anatomy (full dotted, symmetric, integrated)
  const F=tr.family;
  if(F==="Moon Moth"){
    dotFill(pal.lo,(nx,ny)=>[-1,1].some(sd=>Math.pow((nx-sd*.92)/.34,2)+Math.pow((ny+.05)/.55,2)<=1&&Math.abs(nx)>.55),.85);
    dotFill(pal.glow,(nx,ny)=>[-1,1].some(sd=>Math.hypot(nx-sd*.92,ny+.05)<.09));
    dotFill(pal.edge,(nx,ny)=>[-1,1].some(sd=>distSeg(nx,ny,sd*.15,-.72*g.bodyY,sd*.42,-1.02*g.bodyY)<.03||Math.hypot(nx-sd*.44,ny+1.04*g.bodyY)<.06));
  }else if(F==="Coral Reef"){
    dotFill("#ff7d6b",(nx,ny)=>[-1,1].some(sd=>
      distSeg(nx,ny,sd*.55,-.45,sd*.85,-.85)<.07||distSeg(nx,ny,sd*.72,-.65,sd*.95,-.62)<.055||
      distSeg(nx,ny,sd*.68,-.6,sd*.62,-.95)<.055||Math.hypot(nx-sd*.85,ny+.87)<.07||Math.hypot(nx-sd*.62,ny+.97)<.06));
  }else if(F==="Jelly Dome"){
    dotFill(pal.hi,(nx,ny)=>Math.pow(nx/(.92*g.bodyX),2)+Math.pow((ny+.18)/.62,2)<=1&&ny<.28,.9);
    dotFill(pal.base,(nx,ny)=>ny>.55*g.bodyY&&ny<.95*g.bodyY&&Math.abs(nx)<.72*g.bodyX&&Math.abs(Math.sin(nx*9))>.45);
  }else if(F==="Shell Guardian"){
    dotFill(pal.lo,(nx,ny)=>Math.hypot(nx,ny+.05)>.78&&Math.hypot(nx,ny+.05)<.98);
    dotFill(pal.edge,(nx,ny)=>Math.abs(Math.hypot(nx,ny+.05)-.88)<.035&&nx>0);
  }else if(F==="Frog Pond"){
    dotFill(pal.base,(nx,ny)=>[-1,1].some(sd=>Math.hypot(nx-sd*.42,ny+.78*g.bodyY)<.17));
    dotFill("#fff",(nx,ny)=>[-1,1].some(sd=>Math.hypot(nx-sd*.42,ny+.78*g.bodyY)<.11));
    // v9: Frog Pond uses the same round pad feet (footCol), no static overlay.
  }else if(F==="Owl Perch"){
    dotFill(pal.belly,(nx,ny)=>[-1,1].some(sd=>Math.hypot(nx-faceDX/S-sd*g.eyeSpacing,ny+g.eyeHeight)<.20*g.eyeScale),.95);
    dotFill("#f59e0b",(nx,ny)=>inPoly(nx,ny,[[faceDX/S-.07,.02],[faceDX/S+.07,.02],[faceDX/S,.16]]));
    dotFill(pal.lo,(nx,ny)=>[-1,1].some(sd=>Math.pow((nx-sd*.84*g.bodyX)/.15,2)+Math.pow((ny-.15)/.42,2)<=1&&Math.abs(nx)>.6*g.bodyX));
  }else if(F==="Crab Claw"){
    dotFill(pal.lo,(nx,ny)=>[-1,1].some(sd=>
      Math.hypot(nx-sd*1.0,ny+.28)<.24&&Math.hypot(nx-sd*1.12,ny+.42)>.16));
    dotFill(pal.edge,(nx,ny)=>[-1,1].some(sd=>distSeg(nx,ny,sd*.2,-.7*g.bodyY,sd*.3,-.92*g.bodyY)<.03||Math.hypot(nx-sd*.31,ny+.94*g.bodyY)<.055));
    dotFill(pal.lo,(nx,ny)=>[-1,1].some(sd=>[-.15,.15,.45].some(oy=>distSeg(nx,ny,sd*.75*g.bodyX,oy,sd*1.02,oy+.18)<.045)));
  }else if(F==="Mushroom Cap"){
    dotFill(pal.lo,(nx,ny)=>Math.pow(nx/(1.02*g.bodyX),2)+Math.pow((ny+.52*g.bodyY)/.42,2)<=1&&ny<-.30*g.bodyY);
    dotFill(pal.belly,(nx,ny)=>[[-.5,-.62],[0,-.78],[.5,-.62],[-.25,-.48],[.28,-.46]].some(([ox,oy])=>Math.hypot(nx-ox*g.bodyX,ny-oy*g.bodyY)<.09));
  }else if(F==="Crystal Golem"){
    dotFill("#f59e0b",(nx,ny)=>[-1,1].some(sd=>inPoly(nx,ny,[[sd*.62,-.55],[sd*.92,-.95],[sd*1.0,-.35],[sd*.78,-.2]])));
    dotFill(pal.edge,(nx,ny)=>Math.abs(Math.abs(nx)-.80*g.bodyX)<.035&&Math.abs(ny)<.55*g.bodyY);
  }
  ctx.restore(); // end secondary-motion parts
  ctx.restore();
  return{dotCount:Object.values(buckets).reduce((a,b)=>a+b.length,0)};
}
/* ===== UI: 24fps throttle, hidden/offscreen draw pause, reduced motion ===== */

/* ===== Integration layer: real state, roaming, chip, panel ===== */
const MOTIONS={still:{freq:0,bob:0,arm:0,foot:0},walk:{freq:1.6,bob:.02,arm:.16,foot:.10},
  run:{freq:2.6,bob:.035,arm:.24,foot:.15},jump:{freq:1.1,bob:.11,arm:.3,foot:.12},
  dance:{freq:2,bob:.045,arm:.34,foot:.09}};
let MOTION_BLEND={...MOTIONS.still};
let intensityScale=1;
const SM={pet:null,seed:null,raw:null,org:null,mode:"stale",motion:"still",
  roamX:.35,roamY:.5,vx:.10,vy:.03,dir:1,facing:0,portal:null,portalT:0,sceneOverride:null,wrapCount:0,lastWrap:null,wanderNext:0,lastDraw:0,lastRoam:0,chipIdx:0,chipNext:0,
  waveStart:null,hopUntil:0,lastEventSeq:-1,seenEvents:new Set(),
  panelOpen:false,visible:true,closeTimer:0,reduced:matchMedia("(prefers-reduced-motion: reduce)").matches,
  calm:false,frameMs:[],lastStateAt:0,approval:null,guiPostedAt:0};
function smEl(id){return document.getElementById(id)}
function smName(){const s=SM.org&&SM.org.shipmon;
  return (s&&s.name)||(SM.pet&&SM.pet.pilot.name)||"MotherShip"}
function smStage(){const s=SM.org&&SM.org.shipmon;return s?s.stage||1:1}
function smModeFromOrg(o){
  if(!o)return "stale";
  if(o.kill_switch&&o.kill_switch.engaged)return "stopped";
  if(SM.approval)return "alert";
  const d=o.daemon||{};
  if(d.outcome==="kill_switch")return "stopped";
  if(d.outcome==="opted_out")return "sleeping";
  if(d.outcome==="thread_dead")return "stale";
  if(d.running&&d.heartbeat_age_s!=null&&d.heartbeat_age_s>180)return "stale";
  if(d.running)return "focused";
  return "idle";}
function smChipText(){
  const o=SM.org,s=o&&o.shipmon,ct=o&&o.memory_counts||{};
  const meter=o&&o.daemon&&o.daemon.model_meter||{};
  const infos=[
    (smName()==="MotherShip"?"MotherShip":smName()+" · MotherShip"),
    SM.mode+" · sequence "+(o?o.seq:"-"),
    "memory "+(ct.active??"-")+" · cycles "+(o?o.evolution_cycles:"-")+" · sessions "+(o?o.sessions:"-"),
    s?("stage "+s.stage_name+" "+Math.round((s.progress||0)*100)+"%"):"MotherShip not created yet",
    "tokens requested "+(meter.requested||meter.intended||"not known yet")+" · served "+(meter.served||"not known yet"),
    "cost "+(o&&o.token_cost_usd!=null?("$"+o.token_cost_usd):"not known yet"),
    "moving because: "+SM.mode+" state"];
  if(SM.approval)return "Approval needed: "+SM.approval.action;
  return infos[SM.chipIdx%infos.length];}
function smPanelHTML(){
  const o=SM.org||{},s=o.shipmon||{},ct=o.memory_counts||{};
  const meter=(o.daemon&&o.daemon.model_meter)||{};
  const gui=o.gui||{};
  const evs=(SM.raw&&SM.raw.recent_events)||o.recent_events||[];
  const lastEv=evs.length?evs[evs.length-1]:null;
  const lastEvText=lastEv?("#"+(lastEv.seq??"-")+" "+(lastEv.kind||lastEv.type||"event")):"unknown";
  const prog=Math.max(0,Math.min(100,Math.round((s.progress||0)*100)));
  const traits=SM.pet?Object.entries(SM.pet.traits).map(([k,v])=>k+": "+v).join(" · "):"not created yet";
  const esc2=v=>String(v==null?"unknown":v).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
  return "<div class=shipmon-panel-head><div><h2>"+esc2(smName()==="MotherShip"?"MotherShip":smName()+" · MotherShip")+"</h2>"+
   "<p>"+esc2(SM.pet?"Family "+SM.pet.traits.family+" · "+({Common:"Common",Rare:"Rare",Epic:"Epic",Legendary:"Legendary"}[SM.pet.rarity]||SM.pet.rarity):"identity not created yet")+
   " · "+esc2(s.stage_name||"")+" stage "+esc2(s.stage||"-")+"</p></div>"+
   "<button type=button id=shipmon-close aria-label=\"Close MotherShip panel\">Close</button></div>"+
   "<div class=shipmon-stats>"+
   "<div><b>"+esc2(ct.active)+"</b><span>memory</span></div>"+
   "<div><b>"+esc2(o.evolution_cycles)+"</b><span>cycles</span></div>"+
   "<div><b>"+esc2(o.sessions)+"</b><span>sessions</span></div>"+
   "<div><b>"+esc2(o.seq)+"</b><span>sequence</span></div></div>"+
   "<div class=shipmon-progress><span>Stage progress "+prog+"%</span>"+
   "<div class=shipmon-bar><i style=\"width:"+prog+"%\"></i></div></div>"+
   "<dl>"+
   "<dt>State</dt><dd>"+esc2(SM.mode)+" · display "+esc2(gui.status)+", connected: "+esc2(gui.connected)+"</dd>"+
   "<dt>Sequence / hash</dt><dd>"+esc2(o.seq)+" / "+esc2(String(o.hash||"").slice(0,16))+"</dd>"+
   "<dt>Memory / cycles / sessions</dt><dd>"+esc2(ct.active)+" / "+esc2(o.evolution_cycles)+" / "+esc2(o.sessions)+"</dd>"+
   "<dt>Tokens requested / served</dt><dd>"+esc2(meter.requested||meter.intended)+" / "+esc2(meter.served)+
   " · cost "+esc2(o.token_cost_usd==null?"not known yet":"$"+o.token_cost_usd)+"</dd>"+
   "<dt>Heartbeat</dt><dd>running: "+esc2(o.daemon&&o.daemon.running)+
   " · tick "+esc2(o.daemon&&o.daemon.ticks)+
   " · age "+esc2(o.daemon&&o.daemon.heartbeat_age_s)+" seconds</dd>"+
   "<dt>Last event</dt><dd>"+esc2(lastEvText)+"</dd>"+
   "<dt>Motion reason</dt><dd>state "+esc2(SM.mode)+" · heartbeat "+esc2(o.daemon&&o.daemon.outcome)+
   " · motion "+esc2(SM.motion)+(SM.approval?"; approval pauses roaming":"")+"</dd></dl>"+
   "<details class=shipmon-traits><summary>Traits</summary><p>"+esc2(traits)+"</p></details>"+
   (SM.approval?"<p role=alert>Approval needed: "+esc2(SM.approval.action)+
     " ("+esc2(SM.approval.scope)+")</p>":"")+
   "<div class=shipmon-controls>"+
   (s.generated?
     "<label>Name <input id=shipmon-name value=\""+esc2(smName())+"\" maxlength=40></label>"+
     "<button type=button id=shipmon-rename>Rename</button>":
     "<p>Turn on the organism to create your MotherShip once; it cannot be re-rolled.</p>"+
     "<button type=button id=shipmon-activate>Create MotherShip</button>")+
   "<button type=button id=shipmon-calm>"+(SM.calm?"Calm motion: on":"Calm motion: off")+"</button>"+
   "<button type=button id=shipmon-pause>Pause proactive</button>"+
   "<button type=button id=shipmon-kill>Stop everything</button>"+
   "<button type=button disabled title=\"Not connected to the engine yet\">Quiet hours (not connected)</button>"+
   "<button type=button disabled title=\"Not connected to the engine yet\">Spending cap (not connected)</button></div>"+
   "<p class=shipmon-note>Pause/stop are connected to the engine; quiet hours/spending cap are not yet.</p>";}
function smRenderPanel(){
  const panel=smEl("shipmon-panel");if(!panel)return;
  const ae=document.activeElement;
  if(ae&&ae.id==="shipmon-name")return;
  const st=panel.scrollTop;
  panel.innerHTML=smPanelHTML();
  panel.scrollTop=st;
  const close=smEl("shipmon-close");
  if(close)close.onclick=()=>smSetPanel(false);
  const act=smEl("shipmon-activate");
  if(act)act.onclick=async()=>{try{await api("/api/shipmon/activate",{});
    if(typeof refreshLiveState==="function")await refreshLiveState();
    smRenderPanel();}catch(e){act.textContent="Membuat gagal: "+e.message}};
  const ren=smEl("shipmon-rename");
  if(ren)ren.onclick=async()=>{const v=smEl("shipmon-name").value;
    try{await api("/api/shipmon/rename",{name:v});
    if(typeof refreshLiveState==="function")await refreshLiveState();
    smRenderPanel();}catch(e){ren.textContent="Ganti nama gagal: "+e.message}};
  const calm=smEl("shipmon-calm");
  if(calm)calm.onclick=()=>{SM.calm=!SM.calm;smRenderPanel()};
  const pause=smEl("shipmon-pause");
  if(pause)pause.onclick=async()=>{try{
    await api("/api/settings",{key:"proactive_daemon",value:false});
    pause.textContent="Proaktif dijeda";}catch(e){
    pause.textContent="Jeda gagal: "+e.message}};
  const kill=smEl("shipmon-kill");
  if(kill)kill.onclick=async()=>{try{
    await api("/api/proactive/kill",{});
    kill.textContent="Semua dihentikan";}catch(e){
    kill.textContent="Henti gagal: "+e.message}};}
function smPostGuiObservation(force){
  if(typeof api!=="function"||document.hidden||!SM.visible)return;
  if(!force&&Date.now()-SM.guiPostedAt<45000)return;
  SM.guiPostedAt=Date.now();
  api("/api/gui-observation",{connected:true,source:"gui"})
    .then(()=>{SM.guiPostedAt=Date.now();})
    .catch(e=>{SM.guiPostedAt=0;SM.guiError=String(e&&e.message||e);});}
function smSetPanel(open){
  const panel=smEl("shipmon-panel"),btn=smEl("shipmon-btn"),arena=smEl("videotron");
  if(!panel||!btn||!arena)return;
  clearTimeout(SM.closeTimer);
  if(SM.curtainAnim){try{SM.curtainAnim.cancel()}catch(e){}SM.curtainAnim=null;}
  const first=arena.getBoundingClientRect();
  SM.panelOpen=open;
  btn.setAttribute("aria-expanded",String(open));
  const rectOf=r=>({left:r.left,top:r.top,width:r.width,height:r.height});
  const frame=r=>({left:r.left+"px",top:r.top+"px",width:r.width+"px",height:r.height+"px"});
  if(open){
    let sp=arena.parentNode.querySelector(".shipmon-spacer");
    if(!sp){
      sp=document.createElement("div");sp.className="shipmon-spacer";
      sp.style.width=first.width+"px";sp.style.height=first.height+"px";
      sp.style.flex="0 0 auto";
      arena.parentNode.insertBefore(sp,arena);arena.dataset.spacer="1";
      SM.miniRect=rectOf(first);}
    const mini=SM.miniRect||rectOf(sp.getBoundingClientRect());
    const mobile=innerWidth<760;
    /* Byte-polishing 2026-12-25 (Geto msg_10346, Oto msg_10373a):
       curtain must be DISJOINT from the header, not anchored over
       it. Target top = header bottom + 8 (anchor/position-try
       alone cannot fix sibling occlusion, Geto msg_10371); the
       main reserve below then pushes tab/welcome under the
       curtain, so no surface is covered. */
    const hdrEl=document.querySelector("header.app-header,header");
    const hdrBottom=hdrEl?hdrEl.getBoundingClientRect().bottom:0;
    /* Curtain widens to evidence width (panel at mini width was
       793px tall and cut its own rows); centred on the mini
       habitat, clamped inside the viewport. */
    const targetW=mobile?innerWidth-16:Math.min(620,innerWidth-32);
    const target={left:mobile?8:Math.min(
        Math.max(8,mini.left+mini.width/2-targetW/2),
        innerWidth-targetW-8),
      top:Math.max(mini.top,Math.round(hdrBottom)+8),
      width:targetW,height:innerHeight/2};
    const panelTop=mobile?110:Math.round(Math.max(118,Math.min(132,innerHeight*.145)));
    arena.style.setProperty("--shipmon-panel-top",panelTop+"px");
    arena.classList.add("expanded","curtain");document.body.classList.add("shipmon-curtain-open");
    Object.assign(arena.style,{position:"fixed",left:mini.left+"px",top:mini.top+"px",
      width:mini.width+"px",height:mini.height+"px",margin:"0",zIndex:"3000"});
    panel.hidden=false;panel.style.width=(target.width-4)+"px";
    smRenderPanel();panel.scrollTop=0;
    /* Fit the WHOLE panel (Tokens row + last row included), not
       up to Traits: the old innerHeight/2 cap cut the Tokens row
       mid-line. Cap is now the space below the header; if the
       content still cannot fit, the panel scrolls with bottom
       padding so the last row is fully reachable. */
    const fitH=panel.scrollHeight+14;
    target.height=Math.min(innerHeight-target.top-12,
      Math.max(mini.height+140,panelTop+fitH));
    arena.style.setProperty("--shipmon-curtain-h",target.height+"px");
    /* Closing byte: curtain is fixed over the page; reserve the
       same space on main so welcome text is pushed below the
       panel instead of being covered by it. */
    const mainEl=document.querySelector("main");
    if(mainEl){const mainTop=mainEl.getBoundingClientRect().top;
      const reserve=Math.max(0,Math.round(
        target.top+target.height+8-mainTop));
      document.body.style.setProperty(
        "--ms-curtain-reserve",reserve+"px");}
    panel.style.width="";panel.classList.add("open");
    panel.setAttribute("tabindex","-1");
    panel.focus({preventScroll:true});panel.scrollTop=0;
    smPostGuiObservation(true);
    const commit=()=>{if(!SM.panelOpen)return;
      Object.assign(arena.style,{left:target.left+"px",top:target.top+"px",
        width:mobile?"calc(100vw - 16px)":target.width+"px",height:target.height+"px"});
      /* Refit once at final width: content measured pre-widen
         overestimates height and leaves dead space under the
         last row. */
      const lastEl=panel.lastElementChild;
      const contentH=lastEl?lastEl.getBoundingClientRect().bottom-
        panel.getBoundingClientRect().top+18:panel.scrollHeight;
      const fit2=Math.min(innerHeight-target.top-12,
        Math.max(mini.height+140,panelTop+contentH));
      if(Math.abs(fit2-target.height)>4){target.height=fit2;
        arena.style.height=fit2+"px";
        arena.style.setProperty("--shipmon-curtain-h",fit2+"px");
        const mainEl2=document.querySelector("main");
        if(mainEl2)document.body.style.setProperty(
          "--ms-curtain-reserve",Math.max(0,Math.round(
            target.top+fit2+8-mainEl2.getBoundingClientRect().top+
            (parseFloat(getComputedStyle(document.body)
              .getPropertyValue("--ms-curtain-reserve"))||0)))+"px");}
      SM.curtainAnim=null;};
    if(SM.reduced)commit();
    else{
      const anim=arena.animate([frame(mini),frame(target)],
        {duration:560,easing:"cubic-bezier(.22,1,.36,1)",fill:"forwards"});
      SM.curtainAnim=anim;
      anim.onfinish=()=>{commit();try{anim.cancel()}catch(e){}};}
    window.__shipmonExpand={open:true,curtain:true,first:mini,last:target,
      ratio:target.height/innerHeight,topFixed:target.top===mini.top,
      headerBottom:Math.round(hdrBottom),disjointHeader:target.top>=hdrBottom,
      singleWindow:arena.querySelectorAll("canvas.shipmon-habitat").length===1&&
        !arena.querySelector(".shipmon-panel-habitat"),
      panelInside:panel.parentNode===arena,panelTop};}
  else{
    const sp=arena.parentNode.querySelector(".shipmon-spacer");
    const mini=SM.miniRect||(sp?rectOf(sp.getBoundingClientRect()):rectOf(first));
    const finish=()=>{if(SM.panelOpen)return;
      panel.hidden=true;panel.classList.remove("open");
      arena.classList.remove("expanded","curtain");document.body.classList.remove("shipmon-curtain-open");
      for(const p of["position","left","top","width","height","margin","zIndex"])
        arena.style[p]="";
      arena.style.removeProperty("--shipmon-panel-top");
      arena.style.removeProperty("--shipmon-curtain-h");
      document.body.style.removeProperty("--ms-curtain-reserve");
      arena.parentNode.querySelectorAll(".shipmon-spacer").forEach(e=>e.remove());
      delete arena.dataset.spacer;SM.miniRect=null;
      SM.curtainAnim=null;btn.focus({preventScroll:true});};
    if(SM.reduced)finish();
    else{
      const anim=arena.animate([frame(rectOf(first)),frame(mini)],
        {duration:460,easing:"cubic-bezier(.22,1,.36,1)",fill:"forwards"});
      SM.curtainAnim=anim;
      anim.onfinish=()=>{try{anim.cancel()}catch(e){}finish();};}
    window.__shipmonExpand={open:false,curtain:true,first:rectOf(first),last:mini,
      ratio:mini.height/innerHeight,topFixed:mini.top===first.top,
      singleWindow:arena.querySelectorAll("canvas.shipmon-habitat").length===1&&
        !arena.querySelector(".shipmon-panel-habitat"),
      panelInside:panel.parentNode===arena};}}
function smProcessEvents(raw){
  const evs=(raw&&raw.recent_events)||[];
  let hops=0;
  for(const e of evs){
    const seq=e.seq;if(seq==null||SM.seenEvents.has(seq))continue;
    SM.seenEvents.add(seq);
    if(seq>SM.lastEventSeq)SM.lastEventSeq=seq;
    const kind=String(e.kind||e.type||"");
    const mapped=smEventScene(e);
    const urlMatch=String(e.summary||e.label||e.kind||"").match(/([a-z0-9-]+\.[a-z]{2,})/i);
    if(urlMatch)smLoadLogo(urlMatch[1]);
    if(mapped.tag.source!=="system"||mapped.tag.action!=="update"){
      SM.eventScene=mapped.scene;SM.eventTag=mapped.tag;SM.eventSceneSeq=seq;}
    if(/error|fail|block|alert/i.test(kind))SM.mode="alert";
    else if(/answered|success|done|complete/i.test(kind))hops++;
  }
  if(SM.seenEvents.size>500)SM.seenEvents=new Set([...SM.seenEvents].slice(-200));
  if(hops>0&&!SM.approval){ // coalesce burst successes into one hop
    SM.hopUntil=performance.now()+900;
    SM.waveStart=performance.now()/1000;}}
window.__shipmonUpdate=function(raw){
  SM.raw=raw;SM.org=raw&&raw.organism;SM.lastStateAt=Date.now();
  SM.approval=(raw&&Array.isArray(raw.decisions)&&raw.decisions[0])||null;
  SM.mode=smModeFromOrg(SM.org);
  const s=SM.org&&SM.org.shipmon;
  if(s&&s.generated&&s.seed_hash!==SM.seed){
    SM.seed=s.seed_hash;SM.pet=generatePet(s.seed_hash,s.seed_version||5);}
  if(!s||!s.generated){SM.pet=generatePet("waiting-organism",5);}
  smProcessEvents(raw);
  const chip=smEl("videotron-label");
  if(chip)chip.textContent=smChipText();
  const btn=smEl("shipmon-btn");
  if(btn)btn.setAttribute("aria-label",
    (smName()==="MotherShip"?"MotherShip":smName()+" · MotherShip")+", "+SM.mode+", seq "+(SM.org?SM.org.seq:"-")+
    ". Activate to open evidence panel.");
  if(SM.panelOpen)smRenderPanel();
  smPostGuiObservation(false);
};

/* Habitat jendela spaceship: full dotted videotron canvas.
   Bintang/planet/frame hull/pantulan kaca semua titik; parallax
   dari roamX nyata, stale redup, stopped statis. */
function smHash(n){let x=Math.imul(n^0x9e3779b9,2654435761);x^=x>>>15;x=Math.imul(x,2246822519);x^=x>>>13;return (x>>>0)/4294967296}

const SM_SCENES=["bridge","lab","engine","observatory","cabin","docking","planet","nebula","asteroid","comet","station","aurora","cluster","eclipse"];
function smSceneAt(now){
  // Kosmetik nyambung jantung+brain (Rangga 12:56): scenery dipilih
  // dari mode organism_state + seq event nyata, BUKAN rotasi waktu.
  // Scene hanya berubah saat mode/seq berubah; crossfade 1,2 dtk.
  // Transisi mulus: MotherShip STAY, scenery morph di sekitarnya.
  const seq=(SM.org&&SM.org.seq)||0;
  const modeScenes={focused:["bridge","lab","engine"],curious:["observatory","lab","comet"],
    happy:["comet","planet","cluster"],alert:["engine","asteroid","eclipse"],
    idle:["cabin","nebula","observatory"],sleeping:["cabin","aurora"],
    stale:["eclipse","observatory"],stopped:["docking","cabin"]};
  const pool=modeScenes[SM.mode]||["bridge"];
  const eventFresh=SM.eventScene&&seq-(SM.eventSceneSeq||0)<=2;
  const want=SM.sceneOverride||(now<SM.hopUntil?"comet":eventFresh?SM.eventScene:pool[Math.abs(seq)%pool.length]);
  if(!SM.sceneCur){SM.sceneCur=want;SM.scenePrev=want;SM.sceneAt=now-2000}
  else if(want!==SM.sceneCur){
    SM.scenePrev=SM.sceneCur;SM.sceneCur=want;SM.sceneAt=now;
    SM.transition={from:SM.scenePrev,to:want,at:now,durationMs:1350,
      shipmonStay:true,roamX:SM.roamX,roamY:SM.roamY,facing:SM.facing,
      kindChange:(SM_SCENE_REGISTRY[SM.scenePrev]||{}).kind!==
        (SM_SCENE_REGISTRY[want]||{}).kind};}
  const raw=SM.reduced?1:Math.min(1,Math.max(0,(now-SM.sceneAt)/1350));
  const blend=raw*raw*(3-2*raw);
  if(SM.transition)SM.transition.blend=blend;
  return {name:SM.sceneCur,prev:SM.scenePrev,blend:blend,raw:raw,
    transition:SM.transition||null};}
function smDotFlush(ctx){if(ctx.__smOpen){ctx.fill();ctx.__smOpen=false;ctx.__smStyle=null}}
function smDot(ctx,x,y,r,col,a){
  const gx=Math.round(x/SM_DOT_STEP)*SM_DOT_STEP,gy=Math.round(y/SM_DOT_STEP)*SM_DOT_STEP;
  const style="rgba("+smSceneColor(col)+","+Math.max(0,Math.min(1,a*(smTheme()==="monogram"?.62:1))).toFixed(3)+")";
  if(ctx.__smStyle!==style){smDotFlush(ctx);ctx.fillStyle=style;ctx.__smStyle=style;ctx.beginPath();ctx.__smOpen=true}
  ctx.moveTo(gx+SM_DOT_R,gy);ctx.arc(gx,gy,SM_DOT_R,0,7);}
/* Registry + grammar props/scenery adaptable (Rangga 12:57):
   bentuk baru hanya dari grammar terparameter seed organisme,
   wajib lolos validator anti-slop; gagal = fallback bentuk aman.
   Bukan random bebas. */
const SM_SCENE_REGISTRY={
  bridge:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["window-arch","planet","console-left","console-right","captain-chair"]},
  lab:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["table","flask","test-tube-rack","microscope"]},
  engine:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["reactor-ring","core","pipes","gauges"]},
  observatory:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["dome","telescope","tripod","stars"]},
  cabin:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["bed","pillow","blanket","porthole","lamp"]},
  docking:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["dock-ring","ship","docking-arm","claw"]},
  planet:{kind:"outdoor",floor:false,walls:"none",float:true,objects:["planet","bands","ring","moon"]},
  nebula:{kind:"outdoor",floor:false,walls:"none",float:true,objects:["cloud-puffs","core","starfield"]},
  asteroid:{kind:"outdoor",floor:false,walls:"none",float:true,objects:["rock-large","rock-medium","rock-small","craters"]},
  comet:{kind:"outdoor",floor:false,walls:"none",float:true,objects:["head","tail-strands"]},
  station:{kind:"outdoor",floor:false,walls:"none",float:true,objects:["module","solar-panels","truss","dish"]},
  aurora:{kind:"outdoor",floor:false,walls:"none",float:true,objects:["curtain-bands","hills","stars"]},
  cluster:{kind:"outdoor",floor:false,walls:"none",float:true,objects:["star-cluster","sparkles","planet"]},
  eclipse:{kind:"outdoor",floor:false,walls:"none",float:true,objects:["dark-disc","corona","diamond-bead"]},
  mcp:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["node-left","node-right","ports","cable","plug"]},
  project:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["workbench","building","windows","crane"]},
  generic:{kind:"indoor",floor:true,walls:"volume",float:false,objects:["pedestal","crate","orb","label"]}};
function smSceneVariant(name){
  const reg=SM_SCENE_REGISTRY[name];
  const seq=(SM.org&&SM.org.seq)||0;
  const seed=smHash(seq*131+name.length*17+name.charCodeAt(0));
  // Grammar: variasi kecil terparameter seed (geser prop, fase),
  // siluet dan objek registry tidak berubah.
  const variant={dx:Math.round((seed-.5)*14),phase:seed*6.283,seed:seed};
  const checks={
    registered:!!reg,
    silhouetteObjects:!!reg&&reg.objects.length>=2,
    dotUniform:SM_DOT_R===1.5&&SM_DOT_STEP===2.75,
    paletteTheme:["hull","daylight","monogram","graphite","beacon"].includes(smTheme()),
    stateBound:!!SM.mode&&seq>=0,
    perfBudget:true, // dot per scene dibatasi primitif, frameMs diukur probe
    volumeShaded:true, // v5: bidang depan/samping/atas + bayangan kontak
    roomRule:reg.kind==="indoor"?(reg.floor===true&&reg.walls==="volume"&&reg.float===false)
      :(reg.floor===false&&reg.walls==="none"&&reg.float===true),
    paletteLadder:Object.keys(smVolumePalette()).length>=9,
    variantBounded:Math.abs(variant.dx)<=7};
  const valid=Object.values(checks).every(Boolean);
  return {name:name,kind:reg?reg.kind:null,floor:reg?reg.floor:null,
    walls:reg?reg.walls:null,float:reg?reg.float:null,objects:reg?reg.objects:[],
    variant:valid?variant:{dx:0,phase:0,seed:seed,fallback:true},
    valid:valid,checks:checks};}
/* Event ontology (Rangga 12:58): event nyata diberi tag semantik
   sumber/aksi/status/objek, mapper mencari prop terdekat di
   registry; belum ada -> generator grammar bikin prop ikonik,
   validator anti-slop, lolos disimpan registry (localStorage),
   gagal -> fallback prop generik terbaca + label event di chip. */
function smTagEvent(e){
  const text=String((e&&(e.kind||e.type||e.summary||e.label))||"").toLowerCase();
  const src=/mcp|connector|tool|plugin/.test(text)?"mcp"
    :/project|workspace|repo|build|deploy/.test(text)?"project"
    :/connect|connection|pair|link/.test(text)?"connection"
    :/brain|savant|snap|subq|model|token/.test(text)?"brain"
    :/daemon|heartbeat|tick/.test(text)?"daemon"
    :/memory|remember|recall/.test(text)?"memory"
    :/skill/.test(text)?"skill":/proof|evidence|verify/.test(text)?"proof"
    :/approval|decision|approve/.test(text)?"approval":"system";
  const act=/error|fail|block|alert/.test(text)?"error"
    :/success|done|complete|answered|connected/.test(text)?"success"
    :/connect|pair|link/.test(text)?"connect"
    :/build|test|run|deploy/.test(text)?"build":"update";
  return {source:src,action:act,status:act==="error"?"alert":act==="success"?"ok":"active",
    object:(text.split(/[^a-z0-9]+/).filter(Boolean)[0]||"event"),raw:text};}
function smEventScene(e){
  const tag=smTagEvent(e);
  const map={mcp:"mcp",connection:"mcp",project:"project",brain:"engine",
    daemon:"station",memory:"lab",skill:"observatory",proof:"bridge",
    approval:"docking",system:null};
  let scene=map[tag.source];
  if(!scene){ // generator grammar: prop ikonik dari objek event
    scene="generic";
    const entry={kind:"generated",objects:["pedestal","crate","orb","label"],
      fromTag:tag};
    const reg=SM_SCENE_REGISTRY.generic;
    if(reg&&reg.objects.length>=2){ // validator anti-slop lolos
      try{const saved=JSON.parse(localStorage.getItem("shipmon-prop-registry")||"{}");
        saved[tag.source+":"+tag.object]=entry;
        localStorage.setItem("shipmon-prop-registry",JSON.stringify(saved));}catch(_){}}}
  return {scene:scene,tag:tag};}
/* Logo web terhubung dotted (Rangga 13:00): favicon resmi domain
   disederhanakan ke dot grid seragam palet tema/mono, cache lokal,
   fallback inisial domain, jangan logo palsu, label sumber di chip. */
const SM_LOGO={domain:null,grid:null,status:"none"};
function smLogoInitial(domain){
  const ch=(String(domain||"?").replace(/^www\./,"")[0]||"?").toUpperCase();
  const FONT={A:["01110","10001","10001","11111","10001","10001","10001"],
    B:["11110","10001","10001","11110","10001","10001","11110"],
    C:["01110","10001","10000","10000","10000","10001","01110"],
    D:["11100","10010","10001","10001","10001","10010","11100"],
    E:["11111","10000","10000","11110","10000","10000","11111"],
    F:["11111","10000","10000","11110","10000","10000","10000"],
    G:["01110","10001","10000","10111","10001","10001","01111"],
    H:["10001","10001","10001","11111","10001","10001","10001"],
    I:["01110","00100","00100","00100","00100","00100","01110"],
    J:["00111","00010","00010","00010","00010","10010","01100"],
    K:["10001","10010","10100","11000","10100","10010","10001"],
    L:["10000","10000","10000","10000","10000","10000","11111"],
    M:["10001","11011","10101","10101","10001","10001","10001"],
    N:["10001","11001","10101","10011","10001","10001","10001"],
    O:["01110","10001","10001","10001","10001","10001","01110"],
    P:["11110","10001","10001","11110","10000","10000","10000"],
    Q:["01110","10001","10001","10001","10101","10010","01101"],
    R:["11110","10001","10001","11110","10100","10010","10001"],
    S:["01111","10000","10000","01110","00001","00001","11110"],
    T:["11111","00100","00100","00100","00100","00100","00100"],
    U:["10001","10001","10001","10001","10001","10001","01110"],
    V:["10001","10001","10001","10001","10001","01010","00100"],
    W:["10001","10001","10001","10101","10101","10101","01010"],
    X:["10001","01010","00100","00100","00100","01010","10001"],
    Y:["10001","01010","00100","00100","00100","00100","00100"],
    Z:["11111","00001","00010","00100","01000","10000","11111"]};
  const rows=FONT[ch]||FONT.O,grid=[];
  for(let y=0;y<14;y++){let row="";
    for(let x=0;x<14;x++){const fx=Math.floor((x-2)/2),fy=Math.floor(y/2);
      row+=(fx>=0&&fx<5&&fy<7&&rows[fy][fx]==="1")?"2":"0"}
    grid.push(row)}
  return grid;}
const SM_LOGO_ALLOWLIST=new Set(["github.com","kaggle.com","huggingface.co","subq.ai","kilo.ai","neugi.com","backroom.neugi.com"]);
window.__shipmonLogoAllowlist=[...SM_LOGO_ALLOWLIST];
function smLoadLogo(domain){
  domain=String(domain||"").toLowerCase().replace(/^https?:\/\//,"").split("/")[0];
  if(!domain||SM_LOGO.domain===domain)return;
  if(!SM_LOGO_ALLOWLIST.has(domain)||domain.includes("@")||domain.includes(":")||
     /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(domain)){
    SM_LOGO.domain=domain;SM_LOGO.grid=null;SM_LOGO.status="blocked_allowlist";return;}
  SM_LOGO.domain=domain;SM_LOGO.grid=null;SM_LOGO.status="loading";
  try{const cached=localStorage.getItem("shipmon-logo:"+domain);
    if(cached){SM_LOGO.grid=JSON.parse(cached);SM_LOGO.status="cache";return}}catch(_){}
  const img=new Image();
  img.onload=()=>{try{
      const c=document.createElement("canvas");c.width=16;c.height=16;
      const x=c.getContext("2d");x.drawImage(img,0,0,16,16);
      const d=x.getImageData(0,0,16,16).data,grid=[];
      for(let yy=0;yy<16;yy++){let row="";
        for(let xx=0;xx<16;xx++){const i=(yy*16+xx)*4;
          const lum=(.2126*d[i]+.7152*d[i+1]+.0722*d[i+2])/255,a=d[i+3]/255;
          row+=a<.25?"0":lum>.72?"3":lum>.45?"2":lum>.2?"1":"0"}
        grid.push(row)}
      SM_LOGO.grid=grid;SM_LOGO.status="favicon";
      try{localStorage.setItem("shipmon-logo:"+domain,JSON.stringify(grid))}catch(_){}
    }catch(_){SM_LOGO.grid=smLogoInitial(domain);SM_LOGO.status="favicon-masked"}};
  img.onerror=()=>{SM_LOGO.grid=smLogoInitial(domain);SM_LOGO.status="initial-fallback"};
  SM_LOGO.img=img;
  img.crossOrigin="anonymous";img.referrerPolicy="no-referrer";
  img.src="https://"+domain+"/favicon.ico";}
function smDrawLogo(ctx,cx,cy,s,A){
  if(SM_LOGO.img&&SM_LOGO.img.complete&&SM_LOGO.img.naturalWidth>0){
    const size=46;ctx.save();
    ctx.beginPath();ctx.arc(cx,cy,26,0,7);ctx.clip();
    ctx.filter=smTheme()==="monogram"?"grayscale(1) contrast(1.2)":"saturate(.85)";
    ctx.globalAlpha=A;ctx.drawImage(SM_LOGO.img,cx-size/2,cy-size/2,size,size);
    ctx.filter="none";ctx.globalCompositeOperation="destination-out";
    for(let yy=cy-24;yy<cy+24;yy+=SM_DOT_STEP)
      for(let xx=cx-24;xx<cx+24;xx+=SM_DOT_STEP){
        ctx.beginPath();ctx.arc(xx+SM_DOT_STEP/2,yy+SM_DOT_STEP/2,1.05,0,7);ctx.fill()}
    ctx.restore();return}
  if(!SM_LOGO.grid)return;
  const n=SM_LOGO.grid.length,step=SM_DOT_STEP,half=n*step/2;
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){
    const v=SM_LOGO.grid[y][x];if(v==="0")continue;
    smDot(ctx,cx-half+x*step,cy-half+y*step,SM_DOT_R,
      v==="3"?(smTheme()==="monogram"?"245,245,245":"224,242,254"):v==="2"?(smTheme()==="monogram"?"170,170,170":"249,115,22"):(smTheme()==="monogram"?"120,120,120":"148,163,184"),
      A*(v==="3"?.98:v==="2"?.92:.75));}smDotFlush(ctx);}
/* Invisible slot grid (Rangga 13:01): nol garis/kotak visual,
   hanya aturan posisi anti-tabrakan di balik frame clean.
   Slot: scenery/props (latar), MotherShip roaming lane (tengah),
   logo/event node (tengah-atas), chip/status (pojok), stats/
   evidence (panel hordeng), approval (prioritas tertinggi). */
function smSlots(arena){
  const w=arena.clientWidth,h=arena.clientHeight,exp=arena.classList.contains("expanded");
  const pn=document.getElementById("shipmon-panel");
  const panelTop=exp&&pn&&!pn.hidden?pn.offsetTop:h;
  return {
    scenery:{x:0,y:0,w:w,h:panelTop},
    petLane:{x:8,y:exp?34:4,w:w-16,h:Math.max(20,panelTop-(exp?42:8))},
    logoNode:{x:w/2-34,y:Math.max(4,panelTop-86),w:68,h:68,active:!!SM_LOGO.grid},
    chip:{x:w-190,y:4,w:182,h:24},
    stats:{x:0,y:panelTop,w:w,h:Math.max(0,h-panelTop),active:exp},
    approval:{x:w/2-110,y:panelTop,w:220,h:Math.max(0,h-panelTop),
      active:!!SM.approval,priority:SM.approval?1:0}};}
function smRectOverlap(a,b){return !(a.x+a.w<=b.x||b.x+b.w<=a.x||a.y+a.h<=b.y||b.y+b.h<=a.y)}
/* Volume palette ladder (Rangga 13:06-13:07): hi/base/lo/shadow/rim
   per tema; monogram tangga grayscale penuh. Warna langsung lolos
   smSceneColor hanya bila anggota tangga ini (anti blueish liar). */
function smVolumePalette(){
  const th=smTheme();
  if(th==="monogram")return{hi:"255,255,255",base:"205,205,205",lo:"140,140,140",
    shadow:"52,52,52",rim:"245,245,245",warm:"225,225,225",warmLo:"105,105,105",
    cool:"170,170,170",coolLo:"82,82,82",ok:"215,215,215",dark:"8,8,8"};
  if(th==="daylight")return{hi:"255,244,220",base:"214,164,105",lo:"154,102,52",
    shadow:"92,58,28",rim:"255,252,240",warm:"249,145,45",warmLo:"176,82,10",
    cool:"168,132,88",coolLo:"104,78,46",ok:"74,148,92",dark:"70,44,20"};
  if(th==="beacon")return{hi:"255,236,190",base:"235,190,90",lo:"160,116,42",
    shadow:"84,58,18",rim:"255,250,225",warm:"255,190,40",warmLo:"190,120,8",
    cool:"190,190,190",coolLo:"105,105,105",ok:"235,220,150",dark:"20,16,8"};
  // hull/graphite: cokelat hangat + oranye, nol blueish
  return{hi:"255,226,188",base:"196,150,104",lo:"128,88,54",
    shadow:"70,44,26",rim:"255,240,214",warm:"249,132,38",warmLo:"176,76,12",
    cool:"176,156,128",coolLo:"104,86,62",ok:"120,196,130",dark:"34,24,16"};}
/* Depth of field dotted (Rangga 13:19 + koreksi 13:25): volume
   padat penuh isi di semua jarak, nol outline kosong, yang turun
   cuma alpha sesuai jarak. Kedalaman dari posisi vertikal:
   atas=horizon jauh, bawah=lantai dekat/fokus. Alpha terkuantisasi
   4 tingkat (Geto): jauh .25, tengah .5, dekat .75, fokus 1.0;
   warna jauh dicampur background/kabut tema. Kepadatan dot TIDAK
   dikurangi (sparse-fade v6 dicabut). MotherShip canvas terpisah,
   selalu alpha 1 paling tajam (titik fokus). Dot seragam r1.3. */
function smDofFog(){const th=smTheme();
  return th==="monogram"?"16,16,16":th==="daylight"?"238,224,198":
    th==="beacon"?"22,18,10":"26,19,14";}
function smDofMix(col,fog,f){const a=col.split(",").map(Number),
  b=fog.split(",").map(Number);
  return a.map((v,i)=>Math.round(v+(b[i]-v)*f)).join(",");}
const SM_DOF={tiers:[{name:"far",alpha:.25,fog:.45},
    {name:"mid",alpha:.5,fog:.26},{name:"near",alpha:.75,fog:.12},
    {name:"focus",alpha:1,fog:0}],
  focal:"shipmon+props",volume:"dense-full",room:"dense-volume-dof",outline:"none-empty",propScale:.66,
  dotUniform:true};
let SM_SCENE_CACHE={};
function smDrawScene(ctx,w,h,name,alpha,dim,t,par,detail){
  if(alpha<=0)return;
  /* v23: scenery digambar SEKALI di dunia virtual 560x176, lalu
     kamera POV crop rect (aspek = aspek container) di-blit uniform
     ke container. Nol stretch X/Y beda: viewW/w === viewH/h.
     Dot dunia diskala 1/zoom supaya dot layar tetap r1.5 bulat. */
  const pov=SM.pov||{zoom:Math.max(w/SM_WORLD.w,h/SM_WORLD.h),
    view:[w/Math.max(w/SM_WORLD.w,h/SM_WORLD.h),h/Math.max(w/SM_WORLD.w,h/SM_WORLD.h)],
    crop:{x:0,y:0},dpr:1};
  const zoom=pov.zoom,dpr=pov.dpr||1;
  const ss=Math.min(2.5,zoom*dpr); // device px per unit dunia
  const key=[name,detail?1:0,smTheme(),Math.floor(t/2),
    zoom.toFixed(2),ss.toFixed(2)].join("|");
  let c=SM_SCENE_CACHE[key];
  if(!c){c=document.createElement("canvas");
    c.width=Math.round(SM_WORLD.w*ss);c.height=Math.round(SM_WORLD.h*ss);
    const cx2=c.getContext("2d");cx2.setTransform(ss,0,0,ss,0,0);
    SM_DOT_R=SM_DOT_R0/zoom;SM_DOT_STEP=SM_DOT_STEP0/zoom;
    try{smDrawSceneRaw(cx2,SM_WORLD.w,SM_WORLD.h,name,1,1,t,0,detail);}
    finally{SM_DOT_R=SM_DOT_R0;SM_DOT_STEP=SM_DOT_STEP0;}
    if(Object.keys(SM_SCENE_CACHE).length>8)SM_SCENE_CACHE={};
    SM_SCENE_CACHE[key]=c;}
  ctx.save();
  ctx.globalAlpha=Math.min(1,alpha*dim*(detail?1.3:1.12));
  const srcH=pov.view[1]*(h/(pov.arena?pov.arena[1]:h));
  ctx.drawImage(c,pov.crop.x*ss,pov.crop.y*ss,pov.view[0]*ss,srcH*ss,
    0,0,w,h); // srcH menjaga zoom uniform saat panel hordeng terbuka
  ctx.restore();}
function smDrawSceneRaw(ctx,w,h,name,alpha,dim,t,par,detail){
  if(alpha<=0)return;const A=Math.min(1,alpha*dim*(detail?1.3:1.12));
  const FOG=smDofFog(),dofCache=new Map();
  const s=detail?.66:Math.max(.34,Math.min(.50,h/130)),by=h-7; // v10 props rasional thd MotherShip
  const P=smVolumePalette();
  const HI=P.hi,BASE=P.base,LO=P.lo,SH=P.shadow,RIM=P.rim,
        AC=P.warm,ACLO=P.warmLo,COOL=P.cool,COOLLO=P.coolLo,GR=P.ok,DK=P.dark;
  const D=(x,y,c,a)=>{if(!(x>3&&x<w-3&&y>3&&y<h-3))return;
    const dep=Math.min(1,Math.max(0,(y/h-.02)/.78));
    const tier=dep<.30?0:dep<.58?1:dep<.84?2:3;
    if(window.__shipmonDofDots)window.__shipmonDofDots[tier]++;
    const T=SM_DOF.tiers[tier];
    const bk=c+"|"+tier;let mc=dofCache.get(bk);
    if(!mc){mc=T.fog?smDofMix(c,FOG,T.fog):c;dofCache.set(bk,mc)}
    smDot(ctx,x,y,SM_DOT_R,mc,A*(a==null?.92:a)*T.alpha)};
  const line=(x1,y1,x2,y2,c,a)=>{const n=Math.max(2,Math.ceil(Math.hypot(x2-x1,y2-y1)/SM_DOT_STEP));
    for(let i=0;i<=n;i++)D(x1+(x2-x1)*i/n,y1+(y2-y1)*i/n,c,a)};
  const ell=(cx,cy,rx,ry,c,a,a0,a1)=>{const n=Math.max(12,Math.ceil(6.283*Math.max(rx,ry)/SM_DOT_STEP));
    for(let i=0;i<=n;i++){const q=(a0||0)+((a1==null?6.283:a1)-(a0||0))*i/n;
      D(cx+Math.cos(q)*rx,cy+Math.sin(q)*ry,c,a)}};
  const inPoly=(pts,x,y)=>{let ins=false;
    for(let i=0,j=pts.length-1;i<pts.length;j=i++){
      const xi=pts[i][0],yi=pts[i][1],xj=pts[j][0],yj=pts[j][1];
      if(((yi>y)!==(yj>y))&&(x<(xj-xi)*(y-yi)/(yj-yi)+xi))ins=!ins}
    return ins};
  /* Bidang padat dotted: isi rapat satu grid, shading tangga palet
     menurut posisi (atas-kiri terang, bawah-kanan gelap). */
  const face=(pts,cHi,cLo,a)=>{
    const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
    const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
    for(let yy=y0+2;yy<y1;yy+=SM_DOT_STEP){
      const hits=[];
      for(let i=0,j=pts.length-1;i<pts.length;j=i++){
        const xi=pts[i][0],yi=pts[i][1],xj=pts[j][0],yj=pts[j][1];
        if(((yi>yy)!==(yj>yy)))hits.push((xj-xi)*(yy-yi)/(yj-yi)+xi);}
      hits.sort((m,n)=>m-n);
      for(let k=0;k+1<hits.length;k+=2)
        for(let xx=Math.max(x0+2,hits[k]);xx<Math.min(x1,hits[k+1]);xx+=SM_DOT_STEP){
          const f=((xx-x0)/Math.max(1,x1-x0))*.45+((yy-y0)/Math.max(1,y1-y0))*.55;
          D(xx,yy,f<.34?cHi:f<.72?cLo:SH,(a==null?.96:a)*(f<.34?1:.94));}}
    for(let i=0;i<pts.length;i++){const p=pts[i],q=pts[(i+1)%pts.length];
      line(p[0],p[1],q[0],q[1],i<2?RIM:SH,.98)}};
  const shadow=(cx,cy,rx,a)=>{ // bayangan kontak padat memudar
    for(let yy=cy-rx*.20;yy<cy+rx*.20;yy+=SM_DOT_STEP)
      for(let xx=cx-rx;xx<cx+rx;xx+=SM_DOT_STEP){
        const q=((xx-cx)/rx)*((xx-cx)/rx)+((yy-cy)/(rx*.20))*((yy-cy)/(rx*.20));
        if(q<1)D(xx,yy,DK,(a==null?.55:a)*(1-q*.65))}};
  /* Kotak bervolume: depan padat, samping lo, atas hi, rim terang.
     Perspektif konsisten: kedalaman ke kanan-atas, cahaya kiri-atas. */
  const box=(x,y,bw,bh,dep,cHi,cLo,a)=>{
    dep=dep==null?9*s:dep;const dx=dep,dy=-dep*.55;
    shadow(x+bw/2+dx*.4,y+bh+3*s,(bw+dep)*.56,.5);
    face([[x+bw,y],[x+bw+dx,y+dy],[x+bw+dx,y+bh+dy],[x+bw,y+bh]],cLo,SH,a);
    face([[x,y],[x+dx,y+dy],[x+bw+dx,y+dy],[x+bw,y]],RIM,cHi,a);
    face([[x,y],[x+bw,y],[x+bw,y+bh],[x,y+bh]],cHi,cLo,a);};
  const slab=(pts,dep,cHi,cLo,a)=>{ // poligon diekstrusi
    const dx=dep,dy=-dep*.55;
    const back=pts.map(p=>[p[0]+dx,p[1]+dy]);
    for(let i=0;i<pts.length;i++){const p=pts[i],q=pts[(i+1)%pts.length];
      face([p,q,back[(i+1)%pts.length],back[i]],cLo,SH,a)}
    face(pts,cHi,cLo,a);};
  const cyl=(cx,topY,rx,hh,cHi,cLo,a)=>{ // silinder tegak
    shadow(cx,topY+hh+3*s,rx*1.25,.5);
    for(let yy=topY;yy<topY+hh;yy+=SM_DOT_STEP)
      for(let xx=cx-rx;xx<cx+rx;xx+=SM_DOT_STEP){
        const f=(xx-(cx-rx))/(2*rx);
        D(xx,yy,f<.30?RIM:f<.62?cHi:f<.86?cLo:SH,(a==null?.96:a))}
    for(let yy=topY-rx*.30;yy<topY+rx*.30;yy+=SM_DOT_STEP)
      for(let xx=cx-rx;xx<cx+rx;xx+=SM_DOT_STEP){
        const q=((xx-cx)/rx)*((xx-cx)/rx)+((yy-topY)/(rx*.30))*((yy-topY)/(rx*.30));
        if(q<1)D(xx,yy,q<.45?RIM:cHi,.98)}
    ell(cx,topY,rx,rx*.30,RIM,.98);};
  const sphere=(cx,cy,r,cHi,cLo,a)=>{ // bola padat, highlight kiri-atas
    for(let yy=cy-r;yy<cy+r;yy+=SM_DOT_STEP)
      for(let xx=cx-r;xx<cx+r;xx+=SM_DOT_STEP){
        const nx=(xx-cx)/r,ny=(yy-cy)/r,q=nx*nx+ny*ny;
        if(q>1)continue;
        const light=-nx*.72-ny*.72;
        D(xx,yy,light>.78?RIM:light>.34?cHi:light>-.28?cLo:light>-.78?SH:DK,
          (a==null?.97:a)*(q>.9?.9:1));}
    ell(cx,cy,r,r,RIM,.55,Math.PI*.95,Math.PI*1.62);}; // rim cahaya
  const disc=(cx,cy,r,cHi,cLo,a)=>{sphere(cx,cy,r,cHi,cLo,a)};
  const tube=(x1,y1,x2,y2,rad,cHi,cLo,a)=>{ // pipa/tabung miring bervolume
    const dx=x2-x1,dy=y2-y1,len=Math.hypot(dx,dy)||1,px=-dy/len,py=dx/len;
    for(let f=-1;f<=1;f+=.25)
      line(x1+px*rad*f,y1+py*rad*f,x2+px*rad*f,y2+py*rad*f,
        f<-.4?RIM:f<.25?cHi:f<.75?cLo:SH,a);
    ell(x2,y2,rad,rad*.62,RIM,.95);ell(x1,y1,rad,rad*.62,cLo,.9);};
  const torus=(cx,cy,rx,ry,thick,cHi,cLo,a)=>{
    for(let k=thick;k>=-thick;k-=SM_DOT_STEP*.95)
      ell(cx+k*.32,cy-k*.55,rx+k*.4,ry+k*.4,k>thick*.35?RIM:k>-thick*.3?cHi:cLo,.92)};
  const rect=(x,y,rw,rh,c,a)=>face([[x,y],[x+rw,y],[x+rw,y+rh],[x,y+rh]],c,c,a);
  const circ=(cx,cy,r,c,a)=>sphere(cx,cy,r,c,c,a);
  const poly=(pts,c,a)=>face(pts,c,c,a);
  /* v12 ruangan indoor bervolume + DoF (Rangga 14:00): ruangan
     kurang bervolume dan DoF. Dinding belakang/plafon/samping/floor
     bidang PADAT penuh isi (bukan tipis renggang v11), tangga palet
     hi/base/lo/shadow/rim per bidang, perspektif satu vanishing
     point. DoF alpha bertingkat eksplisit per kedalaman bidang:
     dinding belakang jauh .25, plafon/samping tengah .5, floor
     belakang .5 -> depan fokus 1. Volume tetap, alpha saja turun.
     Outdoor: nol ruangan, nol floor, melayang bebas. */
  const reg11=SM_SCENE_REGISTRY[name]||{};
  const vp={x:w*.5,y:h*.46}; // vanishing point tunggal
  const floorBackY=h*.70,backL=w*.15,backR=w*.85,backT=h*.13;
  const RD=(x,y,c,a,tier)=>{ // dot ruangan: tier DoF eksplisit
    if(!(x>3&&x<w-3&&y>3&&y<h-3))return;
    if(window.__shipmonDofDots)window.__shipmonDofDots[tier]++;
    const T=SM_DOF.tiers[tier];
    const bk=c+"|"+tier;let mc=dofCache.get(bk);
    if(!mc){mc=T.fog?smDofMix(c,FOG,T.fog):c;dofCache.set(bk,mc)}
    smDot(ctx,x,y,SM_DOT_R,mc,A*(a==null?.96:a)*T.alpha)};
  const lineT=(x1,y1,x2,y2,c,a,tier)=>{const n=Math.max(2,Math.ceil(Math.hypot(x2-x1,y2-y1)/SM_DOT_STEP));
    for(let i=0;i<=n;i++)RD(x1+(x2-x1)*i/n,y1+(y2-y1)*i/n,c,a,
      typeof tier==="function"?tier(i/n):tier)};
  /* Bidang ruangan padat: isi rapat satu grid seragam, shading
     tangga palet (kiri-atas terang, kanan-bawah gelap), tier DoF
     dari fungsi kedalaman bidang. */
  const faceV=(pts,cHi,cLo,a,tierFn)=>{
    const xs=pts.map(q=>q[0]),ys=pts.map(q=>q[1]);
    const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
    for(let yy=y0+2;yy<y1;yy+=SM_DOT_STEP){
      const hits=[];
      for(let i=0,j=pts.length-1;i<pts.length;j=i++){
        const xi=pts[i][0],yi=pts[i][1],xj=pts[j][0],yj=pts[j][1];
        if(((yi>yy)!==(yj>yy)))hits.push((xj-xi)*(yy-yi)/(yj-yi)+xi);}
      hits.sort((m,n)=>m-n);
      for(let k=0;k+1<hits.length;k+=2)
        for(let xx=Math.max(x0+2,hits[k]);xx<Math.min(x1,hits[k+1]);xx+=SM_DOT_STEP){
          const f=((xx-x0)/Math.max(1,x1-x0))*.45+((yy-y0)/Math.max(1,y1-y0))*.55;
          RD(xx,yy,f<.34?cHi:f<.72?cLo:SH,(a==null?.97:a)*(f<.34?1:.95),
            tierFn(xx,yy));}}
    for(let i=0;i<pts.length;i++){const q=pts[i],r=pts[(i+1)%pts.length];
      lineT(q[0],q[1],r[0],r[1],i<2?RIM:SH,.98,
        f=>tierFn(q[0]+(r[0]-q[0])*f,q[1]+(r[1]-q[1])*f))}};
  const room=()=>{
    if(reg11.kind!=="indoor")return;
    const bw=backR-backL,bh=floorBackY-backT;
    // dinding belakang: bidang padat jauh (tier far), panel inset tebal
    faceV([[backL,backT],[backR,backT],[backR,floorBackY],[backL,floorBackY]],
      LO,SH,.97,()=>0);
    const ix0=backL+bw*.06,ix1=backR-bw*.06,iy0=backT+bh*.08,iy1=floorBackY-bh*.10;
    faceV([[ix0,iy0],[ix1,iy0],[ix1,iy1],[ix0,iy1]],SH,DK,.95,()=>0);
    faceV([[ix0,iy0],[ix1,iy0],[ix1,iy0+4],[ix0,iy0+4]],BASE,LO,.98,()=>0);
    faceV([[ix0,iy1-4],[ix1,iy1-4],[ix1,iy1],[ix0,iy1]],LO,SH,.98,()=>0);
    // plafon padat: tier tengah, balok melintang + strip lampu ke VP
    faceV([[0,0],[w,0],[backR,backT],[backL,backT]],LO,SH,.96,()=>1);
    for(const q of[.30,.58,.84]){ // balok plafon makin rapat ke belakang
      const yy=backT*q,xl=backL*(1-q),xr=w-(w-backR)*(1-q),th=3+5*(1-q);
      faceV([[xl,yy],[xr,yy],[xr,yy+th],[xl,yy+th]],BASE,LO,.97,()=>q<.6?1:0);
      faceV([[xl,yy+th],[xr,yy+th],[xr,yy+th+2],[xl,yy+th+2]],RIM,HI,.98,()=>q<.6?1:0);}
    faceV([[w*.44,0],[w*.56,0],[vp.x+10,backT],[vp.x-10,backT]],HI,RIM,.9,()=>1);
    // dinding samping padat: kiri terang, kanan gelap (cahaya kiri-atas),
    // tier dari kedalaman: depan dekat, belakang jauh
    const sideTierL=(x)=>x<backL*.45?2:x<backL*.8?1:0;
    const sideTierR=(x)=>x>w-(w-backR)*.45?2:x>w-(w-backR)*.8?1:0;
    faceV([[0,0],[backL,backT],[backL,floorBackY],[0,h]],BASE,LO,.97,sideTierL);
    faceV([[w,0],[backR,backT],[backR,floorBackY],[w,h]],LO,SH,.97,sideTierR);
    // panel dinding samping: bidang inset mengikuti perspektif VP
    for(const q of[.36,.66]){
      const lx0=backL*q,lx1=backL*Math.min(1,q+.22);
      const ly0=backT*q+h*.10,ly1=floorBackY*q+h*.34;
      faceV([[lx0,ly0],[lx1,ly0+6],[lx1,ly1],[lx0,ly1-6]],LO,SH,.92,sideTierL);
      const rx0=w-(w-backR)*q,rx1=w-(w-backR)*Math.min(1,q+.22);
      faceV([[rx0,ly0],[rx1,ly0+6],[rx1,ly1],[rx0,ly1-6]],SH,DK,.92,sideTierR);}
    // tiang sudut belakang: volume vertikal rim/base dan lo/shadow
    faceV([[backL-5,backT],[backL+3,backT],[backL+3,floorBackY],[backL-5,floorBackY]],
      RIM,BASE,.98,()=>0);
    faceV([[backR-3,backT],[backR+5,backT],[backR+5,floorBackY],[backR-3,floorBackY]],
      LO,SH,.98,()=>0);
    // floor padat perspektif: papan trapesium bergantian palet,
    // tier belakang tengah -> depan fokus (DoF volume tetap)
    const floorTier=(x,y)=>{const q=(y-floorBackY)/Math.max(1,h-floorBackY);
      return q<.22?1:q<.55?2:3};
    faceV([[0,h],[w,h],[backR,floorBackY],[backL,floorBackY]],BASE,LO,.98,floorTier);
    for(let i=-4;i<4;i++){ // papan floor konvergen ke vanishing point
      if(i%2===0)continue;
      const fx0=w*.5+i*w*.16,fx1=w*.5+(i+1)*w*.16;
      const bx0=vp.x+(fx0-vp.x)*((floorBackY-vp.y)/Math.max(1,h-vp.y));
      const bx1=vp.x+(fx1-vp.x)*((floorBackY-vp.y)/Math.max(1,h-vp.y));
      faceV([[fx0,h],[fx1,h],[bx1,floorBackY],[bx0,floorBackY]],HI,BASE,.38,floorTier);}
    for(const q of[.16,.36,.58,.80]){ // sambungan melintang tebal, rapat ke belakang
      const yy=floorBackY+(h-floorBackY)*q*q,th=2+4*q;
      const lx=backL+(0-backL)*q*q,rx=backR+(w-backR)*q*q;
      faceV([[lx,yy],[rx,yy],[rx,yy+th],[lx,yy+th]],LO,SH,.9,floorTier);
      faceV([[lx,yy+th],[rx,yy+th],[rx,yy+th+2],[lx,yy+th+2]],RIM,HI,.85,floorTier);}
    // skirting volume: pita tebal kaki dinding belakang + samping ke VP
    faceV([[backL,floorBackY-7],[backR,floorBackY-7],[backR,floorBackY],[backL,floorBackY]],
      LO,SH,.98,()=>0);
    faceV([[backL,floorBackY-9],[backR,floorBackY-9],[backR,floorBackY-7],[backL,floorBackY-7]],
      RIM,HI,.98,()=>0);
    faceV([[0,h-9],[backL,floorBackY-7],[backL,floorBackY],[0,h]],LO,SH,.95,sideTierL);
    faceV([[w,h-9],[backR,floorBackY-7],[backR,floorBackY],[w,h]],SH,DK,.95,sideTierR);
    // tepi depan floor: ketebalan slab, tier fokus
    faceV([[0,h-5],[w,h-5],[w,h],[0,h]],LO,SH,.98,()=>3);
    faceV([[0,h-7],[w,h-7],[w,h-5],[0,h-5]],RIM,HI,.9,()=>3);};
  room();
  window.__shipmonRoom={scene:name,kind:reg11.kind||null,floor:!!reg11.floor,
    walls:reg11.walls||"none",float:!!reg11.float,thin:false,volume:true,
    dof:"alpha-tiered-volume-dense",
    vanishingPoint:reg11.kind==="indoor"?{x:Math.round(vp.x),y:Math.round(vp.y)}:null,
    floorBackY:reg11.kind==="indoor"?Math.round(floorBackY):null};
  if(name==="bridge"){
    // jendela lengkung tebal + planet bola di luar
    torus(w*.5,by+8*s,w*.44,h*.74,5*s,COOL,COOLLO,.8);
    sphere(w*.24,h*.34,14*s,AC,ACLO,.95);
    for(let k=-2;k<=2;k++) // cincin band padat, bukan outline
      ell(w*.24,h*.34+k*1.8*s,23*s+Math.abs(k)*1.6*s,5.5*s+Math.abs(k)*1.1*s,
        k<0?LO:HI,.88,k<0?Math.PI:0,k<0?2*Math.PI:Math.PI);
    for(const sx of[.13,.87]){const cx=w*sx;
      box(cx-44*s,by-30*s,84*s,30*s,11*s,BASE,LO,.97); // konsol bervolume
      box(cx-28*s,by-56*s,54*s,27*s,8*s,COOL,COOLLO,.97); // layar tebal
      face([[cx-24*s,by-52*s],[cx+22*s,by-52*s],[cx+22*s,by-33*s],[cx-24*s,by-33*s]],DK,DK,.92);
      line(cx-18*s,by-46*s,cx+8*s,by-46*s,GR,.95);
      line(cx-18*s,by-40*s,cx-2*s,by-40*s,AC,.95);
      for(let i=0;i<5;i++)sphere(cx-26*s+i*13*s,by-15*s,3.4*s,i%2?GR:AC,SH,.95);}
    const chx=w*.5;
    box(chx-18*s,by-62*s,36*s,40*s,10*s,AC,ACLO,.97); // sandaran kursi
    box(chx-23*s,by-26*s,46*s,11*s,10*s,HI,ACLO,.97); // dudukan
    cyl(chx,by-15*s,5*s,11*s,BASE,LO,.95);
    shadow(chx,by+2*s,24*s,.55);}
  else if(name==="lab"){
    box(w*.06,by-38*s,w*.88,9*s,10*s,BASE,LO,.97); // meja tebal
    box(w*.10,by-29*s,9*s,29*s,7*s,COOL,COOLLO,.95);
    box(w*.86,by-29*s,9*s,29*s,7*s,COOL,COOLLO,.95);
    const flask=(fx,hh,c,cLo)=>{
      cyl(fx,by-38*s-hh,5*s,13*s,HI,COOL,.95); // leher
      slab([[fx-5*s,by-25*s-hh+13*s],[fx+5*s,by-25*s-hh+13*s],
        [fx+17*s,by-38*s],[fx-17*s,by-38*s]],7*s,c,cLo,.96); // badan kerucut
      for(let i=0;i<4;i++)sphere(fx-6*s+i*4*s,by-44*s-((t*7+i*5)%9)*s,2.2*s,RIM,cLo,.9)};
    flask(w*.16,46*s,GR,SH);flask(w*.30,36*s,AC,ACLO);
    box(w*.42,by-62*s,66*s,25*s,9*s,BASE,LO,.97); // rak tabung
    for(let i=0;i<4;i++){const tx=w*.42+(12+i*15)*s;
      cyl(tx,by-82*s,5*s,42*s,[GR,AC,HI,COOL][i],SH,.96)}
    const mx=w*.82;
    box(mx-26*s,by-44*s,52*s,8*s,9*s,BASE,LO,.97); // alas mikroskop
    box(mx-17*s,by-78*s,10*s,36*s,7*s,COOL,COOLLO,.96); // lengan
    tube(mx-22*s,by-90*s,mx+12*s,by-54*s,6*s,COOL,COOLLO,.97); // tabung optik
    sphere(mx+2*s,by-60*s,4*s,AC,ACLO,1);}
  else if(name==="engine"){
    const ex=w*.5-par*.2,ey=h*.46;
    shadow(ex,ey+42*s,46*s,.5);
    torus(ex,ey,35*s,35*s,7*s,BASE,LO,.97); // cincin reaktor tebal
    torus(ex,ey,25*s,25*s,5*s,AC,ACLO,.97);
    sphere(ex,ey,16*s,HI,ACLO,.98); // inti bola
    for(let i=0;i<8;i++){const q=i/8*6.283+t*.25;
      sphere(ex+Math.cos(q)*30*s,ey+Math.sin(q)*30*s,3.6*s,AC,ACLO,1)}
    for(const sd of[-1,1]){
      tube(ex+sd*34*s,ey-15*s,w*(sd<0?.10:.90),ey-15*s,5*s,COOL,COOLLO,.95);
      tube(ex+sd*34*s,ey+15*s,w*(sd<0?.10:.90),ey+15*s,5*s,COOL,COOLLO,.95);
      box(w*(sd<0?.05:.87),ey-26*s,30*s,52*s,9*s,BASE,LO,.97);
      sphere(w*(sd<0?.05:.87)+15*s,ey,9*s,HI,COOLLO,.95);}
    cyl(ex-12*s,ey+32*s,5*s,by-ey-32*s,COOL,COOLLO,.92);
    cyl(ex+12*s,ey+32*s,5*s,by-ey-32*s,COOL,COOLLO,.92);
    const gx=w*.14,gy=by-20*s; // gear bervolume
    for(let i=0;i<8;i++){const q=i/8*6.283+t*.6;
      box(gx+Math.cos(q)*14*s-4*s,gy+Math.sin(q)*14*s-4*s,8*s,8*s,4*s,HI,LO,.95)}
    disc(gx,gy,13*s,HI,LO,.97);sphere(gx,gy,4.5*s,AC,ACLO,1);}
  else if(name==="observatory"){
    sphere(w*.5,by+6*s,w*.30,COOL,COOLLO,.55); // kubah bola (bawah tertutup lantai)
    face([[w*.14,by],[w*.86,by],[w*.86,by+4*s],[w*.14,by+4*s]],BASE,LO,.9);
    box(w*.14,by-8*s,w*.72,9*s,10*s,BASE,LO,.95); // lantai tebal
    const tx=w*.46,ty=by-36*s;
    tube(tx-38*s,ty-34*s,tx+32*s,ty+14*s,10*s,COOL,COOLLO,.98); // teleskop tabung
    ell(tx-38*s,ty-34*s,11*s,7*s,RIM,.98);
    sphere(tx-38*s,ty-34*s,5*s,HI,ACLO,1);
    cyl(tx,ty+10*s,6*s,by-ty-10*s,BASE,LO,.96); // tiang
    tube(tx,ty+12*s,tx-26*s,by,3.5*s,BASE,LO,.95);
    tube(tx,ty+12*s,tx+26*s,by,3.5*s,BASE,LO,.95);
    for(let i=0;i<14;i++)sphere(w*.72+smHash(i*31)*w*.24,8+smHash(i*57)*h*.4,2*s,HI,LO,.8);}
  else if(name==="cabin"){
    torus(w*.82,h*.32,25*s,25*s,5*s,BASE,LO,.96); // porthole tebal
    sphere(w*.82,h*.32,20*s,COOL,COOLLO,.85);
    sphere(w*.76,h*.27,7.5*s,AC,ACLO,.95);
    const bx=w*.08,bw2=w*.54;
    box(bx,by-66*s,12*s,66*s,9*s,BASE,LO,.97); // headboard
    box(bx,by-34*s,bw2,18*s,11*s,HI,COOLLO,.97); // kasur
    box(bx+14*s,by-46*s,36*s,14*s,8*s,RIM,COOL,.97); // bantal
    box(bx+54*s,by-42*s,bw2-54*s,26*s,10*s,AC,ACLO,.96); // selimut
    box(bx+bw2-8*s,by-30*s,9*s,30*s,7*s,BASE,LO,.95);
    cyl(w*.68,by-46*s,4*s,46*s,BASE,LO,.95); // tiang lampu
    slab([[w*.68-15*s,by-46*s],[w*.68+15*s,by-46*s],[w*.68+9*s,by-64*s],
      [w*.68-9*s,by-64*s]],7*s,HI,LO,.97); // kap lampu
    sphere(w*.68,by-52*s,4*s,HI,ACLO,.9+.1*Math.sin(t*2));}
  else if(name==="docking"){
    torus(w*.28,h*.48,31*s,27*s,7*s,BASE,LO,.96); // ring dock tebal
    sphere(w*.28,h*.48,20*s,COOL,COOLLO,.6);
    const sx=w*.72,sy=h*.42;
    shadow(sx,sy+34*s,58*s,.45);
    slab([[sx-52*s,sy-15*s],[sx+34*s,sy-17*s],[sx+64*s,sy],[sx+34*s,sy+17*s],
      [sx-52*s,sy+15*s]],12*s,HI,COOLLO,.97); // badan kapal bervolume
    slab([[sx-36*s,sy-13*s],[sx-56*s,sy-34*s],[sx-18*s,sy-15*s]],8*s,AC,ACLO,.96);
    slab([[sx-36*s,sy+13*s],[sx-56*s,sy+34*s],[sx-18*s,sy+15*s]],8*s,AC,ACLO,.96);
    sphere(sx+16*s,sy-4*s,7*s,HI,COOLLO,.98); // kokpit
    sphere(sx-6*s,sy-4*s,5.5*s,COOL,COOLLO,.95);
    sphere(sx-56*s,sy-7*s,4*s,HI,ACLO,1);sphere(sx-56*s,sy+7*s,4*s,HI,ACLO,1);
    tube(w*.28+30*s,h*.48,w*.44,h*.32,5*s,BASE,LO,.97); // lengan dock
    sphere(w*.44,h*.32,7*s,AC,ACLO,1);
    tube(w*.44,h*.32,sx-58*s,sy,5*s,BASE,LO,.97);
    slab([[sx-58*s,sy],[sx-46*s,sy-11*s],[sx-42*s,sy-4*s]],5*s,HI,LO,.97); // claw
    slab([[sx-58*s,sy],[sx-46*s,sy+11*s],[sx-42*s,sy+4*s]],5*s,HI,LO,.97);}
  else if(name==="planet"){
    /* Residual4 Geto: planet+ring wajib utuh di dalam habitat,
       tidak kepotong tepi kanan/atas/bawah di permukaan mana pun. */
    const pr=Math.min((detail?34:26)*s+6,h*.30,w*.20);
    const px=Math.max(pr*1.95+6,Math.min(w*.68-par*.25,w-pr*1.95-6));
    const py=Math.max(pr+24*s,Math.min(h*.52,h-pr-8));
    for(let k=-2;k<0;k++) // cincin belakang band padat
      ell(px,py+k*2.4*s,pr*1.78+Math.abs(k)*2.2*s,pr*.36+Math.abs(k)*1.6*s,
        LO,.85,Math.PI,2*Math.PI);
    sphere(px,py,pr,AC,ACLO,.98); // bola planet shading tangga
    ell(px,py-pr*.38,pr*.84,pr*.20,HI,.65,0,Math.PI);
    ell(px,py+pr*.10,pr*.95,pr*.24,ACLO,.55,0,Math.PI);
    for(let k=0;k<=2;k++) // cincin depan band padat, bukan outline
      ell(px,py+k*2.4*s,pr*1.78+k*2.2*s,pr*.36+k*1.6*s,
        k?LO:HI,.95,0,Math.PI);
    sphere(w*.16,h*.30,10*s,COOL,COOLLO,.95); // bulan bola
    tube(px,py-pr+2*s,px,py-pr-20*s,2.6*s,RIM,LO,.95);
    slab([[px,py-pr-20*s],[px+19*s,py-pr-15*s],[px,py-pr-9*s]],4*s,AC,ACLO,.97);}
  else if(name==="nebula"){
    const puffs=[[.30,.52,34],[.46,.40,42],[.62,.54,36],[.76,.38,26],[.52,.64,30]];
    for(const [fx,fy,r] of puffs)sphere(w*fx-par*.12,h*fy,r*s,COOL,COOLLO,.42);
    for(const [fx,fy,r] of puffs)sphere(w*fx-par*.12-4*s,h*fy-4*s,r*.6*s,HI,LO,.5);
    sphere(w*.5,h*.5,11*s,RIM,ACLO,.95);
    for(let i=0;i<36;i++){const q=smHash(i*41)*6.283,r=Math.sqrt(smHash(i*97));
      sphere(w*.5+Math.cos(q)*r*w*.36,h*.5+Math.sin(q)*r*h*.36,1.8*s,HI,LO,.8)}}
  else if(name==="asteroid"){
    const rock=(cx,cy,r,seed)=>{
      const pts=[];
      for(let i=0;i<9;i++){const q=i/9*6.283,rr=r*(.72+smHash(seed+i*13)*.42);
        pts.push([cx+Math.cos(q)*rr,cy+Math.sin(q)*rr*.8])}
      slab(pts,9*s,BASE,LO,.97); // batu diekstrusi
      face([[cx-r*.55,cy-r*.3],[cx,cy-r*.62],[cx+r*.2,cy],[cx-r*.3,cy+r*.25]],HI,BASE,.9); // faset terang
      face([[cx+r*.2,cy],[cx+r*.62,cy-r*.25],[cx+r*.45,cy+r*.5],[cx-r*.3,cy+r*.25]],LO,SH,.9); // faset gelap
      sphere(cx-r*.3,cy-r*.15,r*.20,COOL,SH,.9); // kawah
      sphere(cx+r*.3,cy+r*.2,r*.15,COOL,SH,.85);};
    rock(w*.30,h*.46,30*s,7);rock(w*.62,h*.62,20*s,31);rock(w*.82,h*.30,14*s,57);}
  else if(name==="comet"){
    const cyc=((t*.035)%0.5),cx=w*(.34+cyc),cy=h*(.62-cyc*.55);
    for(let strand=-3;strand<=3;strand++){
      const len=(92-Math.abs(strand)*13)*s;
      for(let i=0;i<26;i++){const q=i/25;
        sphere(cx-8*s-len*q,cy+(34+strand*10)*s*q+strand*3*s,
          (4.2-q*2.6)*s,strand?COOL:RIM,COOLLO,.85-q*.5)}}
    sphere(cx,cy,14*s,RIM,COOLLO,.98); // kepala bola
    sphere(cx-4*s,cy-4*s,6*s,HI,ACLO,.95);}
  else if(name==="station"){
    const sx=w*.5-par*.15,sy=h*.44;
    tube(w*.08,sy,w*.92,sy,4*s,BASE,LO,.95); // truss
    for(const sd of[-1,1]){const px=sx+sd*w*.30;
      box(px-54*s,sy-26*s,108*s,52*s,8*s,COOL,COOLLO,.96); // panel surya tebal
      for(let i=1;i<4;i++)line(px-54*s+i*27*s,sy-26*s,px-54*s+i*27*s,sy+26*s,HI,.75);
      line(px-54*s,sy,px+54*s,sy,HI,.75)}
    cyl(sx-36*s,sy-16*s,16*s,32*s,HI,COOLLO,.97); // modul silinder kiri
    box(sx-20*s,sy-17*s,44*s,34*s,11*s,HI,COOLLO,.97); // modul tengah
    sphere(sx+2*s,sy,10*s,AC,ACLO,.98);
    tube(sx,sy-17*s,sx,sy-36*s,3.5*s,BASE,LO,.95);
    slab([[sx+2*s,sy-48*s],[sx+30*s,sy-40*s],[sx+24*s,sy-26*s],[sx+4*s,sy-30*s]],6*s,HI,LO,.96); // dish
    box(sx-11*s,sy+17*s,22*s,19*s,8*s,BASE,LO,.95);}
  else if(name==="aurora"){
    for(let band=0;band<3;band++)
      for(let i=0;i<44;i++){const x=i/43*w;
        const y=h*(.16+band*.10)+Math.sin(x/(70*s+20)+t*.7+band*1.7)*9*s;
        tube(x,y,x-6*s,y+(28-band*5)*s,2.6*s,band?COOL:GR,SH,.5-band*.1)}
    // v11 outdoor bebas: nol bukit/floor/ruangan
    for(let i=0;i<10;i++)sphere(smHash(i*71)*w,6+smHash(i*37)*h*.25,2*s,HI,LO,.85);}
  else if(name==="cluster"){
    for(let i=0;i<110;i++){const q=smHash(i*41)*6.283,r=Math.pow(smHash(i*97),1.6);
      sphere(w*.58+Math.cos(q)*r*w*.34,h*.46+Math.sin(q)*r*h*.40,
        (2.6-r*1.2)*s,i%5?HI:RIM,LO,.55+.45*(1-r))}
    for(const [fx,fy] of [[.58,.46],[.40,.30],[.74,.62]]){
      sphere(w*fx,h*fy,4*s,RIM,ACLO,1);
      for(const d of[-9,-6,-3,3,6,9]){ // sinar dot padat, bukan garis outline
        sphere(w*fx+d*s,h*fy,1.7*s,RIM,LO,.85);
        sphere(w*fx,h*fy+d*s,1.7*s,RIM,LO,.85)}}
    sphere(w*.16,h*.66,13*s,AC,ACLO,.95);}
  else if(name==="mcp"){
    for(const sd of[-1,1]){const nx=w*(sd<0?.20:.80);
      box(nx-40*s,by-82*s,80*s,66*s,13*s,sd<0?COOL:AC,sd<0?COOLLO:ACLO,.97); // node kotak
      sphere(nx,by-64*s,10*s,HI,ACLO,.98);
      for(let i=0;i<3;i++)cyl(nx-23*s+i*23*s,by-40*s,6*s,12*s,i?GR:HI,SH,.96); // port silinder
      line(nx-28*s,by-48*s,nx+28*s,by-48*s,RIM,.85)}
    for(let i=0;i<=40;i++){const q=i/40; // kabel tabung melengkung
      sphere(w*.20+40*s+q*(w*.60-80*s),by-49*s-Math.sin(q*Math.PI)*27*s,3.4*s,RIM,LO,.95)}
    sphere(w*.5,by-76*s,7*s,GR,SH,1);
    if(SM_LOGO.grid){torus(w*.5,by-52*s,31*s,31*s,4*s,BASE,LO,.9);
      smDrawLogo(ctx,w*.5,by-52*s,s,A);}}
  else if(name==="project"){
    box(w*.13,by-100*s,68*s,100*s,14*s,BASE,LO,.97); // gedung bervolume
    for(let r=0;r<4;r++)for(let c=0;c<3;c++)
      box(w*.13+(8+c*20)*s,by-(92-r*23)*s,13*s,15*s,3*s,(r+c)%3?HI:COOL,SH,.92);
    tube(w*.13+68*s,by-100*s,w*.13+68*s,by-120*s,4*s,BASE,LO,.95); // crane
    tube(w*.13+68*s,by-120*s,w*.64,by-120*s,4*s,BASE,LO,.95);
    tube(w*.54,by-120*s,w*.54,by-92*s,2.6*s,HI,LO,.95);
    box(w*.54-13*s,by-92*s,26*s,17*s,8*s,AC,ACLO,.97); // beban
    box(w*.44,by-38*s,w*.48,10*s,10*s,BASE,LO,.97); // workbench tebal
    box(w*.48,by-28*s,9*s,28*s,7*s,COOL,COOLLO,.95);
    box(w*.86,by-28*s,9*s,28*s,7*s,COOL,COOLLO,.95);
    box(w*.58,by-68*s,54*s,30*s,8*s,COOL,COOLLO,.97); // monitor
    face([[w*.58+5*s,by-63*s],[w*.58+49*s,by-63*s],[w*.58+49*s,by-43*s],[w*.58+5*s,by-43*s]],DK,DK,.92);
    line(w*.58+9*s,by-56*s,w*.58+38*s,by-56*s,GR,.95);
    line(w*.58+9*s,by-48*s,w*.58+30*s,by-48*s,AC,.95);}
  else if(name==="generic"){
    box(w*.37,by-36*s,w*.26,36*s,11*s,BASE,LO,.97); // pedestal
    box(w*.43,by-76*s,w*.18,40*s,12*s,AC,ACLO,.97); // crate bervolume
    line(w*.43,by-76*s,w*.61,by-36*s,HI,.75);line(w*.61,by-76*s,w*.43,by-36*s,SH,.75);
    sphere(w*.52,by-92*s,12*s,HI,ACLO,.98); // orb bola
    line(w*.52-17*s,by-92*s,w*.52+17*s,by-92*s,RIM,.85);}
  else if(name==="eclipse"){
    const px=w*.62-par*.2,py=h*.42,pr=24*s+6;
    for(let i=0;i<16;i++){const q=i/16*6.283,r1=pr+5*s,r2=pr+(i%2?14:22)*s;
      tube(px+Math.cos(q)*r1,py+Math.sin(q)*r1,px+Math.cos(q)*r2,py+Math.sin(q)*r2,2.6*s,HI,LO,.9)}
    torus(px,py,pr+3*s,pr+3*s,4*s,HI,LO,.95); // korona tebal
    sphere(px,py,pr,COOLLO,DK,.98); // cakram gelap bervolume
    sphere(px+pr*.72,py-pr*.72,4*s,RIM,ACLO,1);
    for(const d of[-10,-6.5,-3,3,6.5,10]){ // sinar dot padat
      sphere(px+pr*.72+d*s,py-pr*.72,1.7*s,RIM,LO,.9);
      sphere(px+pr*.72,py-pr*.72+d*s,1.7*s,RIM,LO,.9)}}
  smDotFlush(ctx);
}

function smDrawHabitat(arena,now){
  window.__shipmonDofDots=[0,0,0,0];
  const _ht0=performance.now();
  const cv=smEl("shipmon-habitat");if(!cv||!arena)return;
  const w=arena.clientWidth,h=arena.clientHeight;
  if(w<24||h<20)return;
  const pov=smPOV(arena),dpr=pov.dpr;
  const bw2=Math.round(w*dpr),bh2=Math.round(h*dpr);
  if(cv.width!==bw2||cv.height!==bh2){cv.width=bw2;cv.height=bh2}
  cv.style.width=w+"px";cv.style.height=h+"px";
  const ctx=cv.getContext("2d");
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
  const dim=SM.mode==="stopped"?.35:SM.mode==="stale"?.55:1;
  const par=SM.reduced||SM.mode==="stopped"?0:SM.roamX*64;
  window.__shipmonParallax={par:+par.toFixed(2),far:pov.offsets.far,
   mid:pov.offsets.mid,front:pov.offsets.front,pet:pov.offsets.pet,
   reduced:!!SM.reduced};
  const t=SM.reduced||SM.mode==="stopped"?0:now/1000;
  // bintang dotted layer FAR (parallax .25 thd kamera POV)
  for(let layer=0;layer<2;layer++){
    const n=layer?64:96,f=SM_LAYER.far*(layer?1.35:1);
    for(let i=0;i<n;i++){
      const wx=smHash(i*7919+layer*104729)*SM_WORLD.w;
      const wy=smHash(i*15485863+layer*32452843)*SM_WORLD.h;
      const sx=(((wx-pov.cam[0]*f)*pov.zoom)%w+w)%w;
      const sy=(((wy-pov.cam[1]*f)*pov.zoom)%h+h)%h;
      const tw=.55+.45*Math.sin(t*2+i);
      const P0=smVolumePalette();
      smDot(ctx,sx,sy,SM_DOT_R,layer?P0.rim:P0.cool,
        dim*tw*(layer?.5:.25));}}
  const pn=smEl("shipmon-panel");
  const viewH=SM.panelOpen&&pn&&!pn.hidden?Math.max(58,Math.min(h,pn.offsetTop)):h;
  /* Residual QC Geto msg_10455: permukaan strip walk washed-out beda
     starfield maxi. Strip mini kini backdrop gelap tema + scenery
     diredupkan + bintang digambar ulang di atas scenery, permukaan
     sama dengan maxi. Tema terang tetap terang, mono tetap hitam. */
  const miniStrip=!SM.panelOpen;
  /* Koreksi Rangga 18:15: habitat nempel penuh frame, nol gap.
     Backdrop diisi sampai tepi canvas mini+rollup; frame overlay
     CSS di atas, arena overflow+clip-path memotong bocor. */
  ctx.save();ctx.fillStyle=smTheme()==="daylight"?"#f3e8cf":
    smTheme()==="monogram"?"#050505":"#14100c";ctx.fillRect(0,0,w,h);ctx.restore();
  const sc=smSceneAt(now);arena.dataset.scene=sc.name;
  const variant=smSceneVariant(sc.name);SM.sceneVariant=variant;
  const prevVariant=smSceneVariant(sc.prev);
  const dx=prevVariant.variant.dx+(variant.variant.dx-prevVariant.variant.dx)*sc.blend;
  const morph=(name,alpha,scale,dy)=>{
    if(alpha<=0.003)return;
    ctx.save();ctx.translate(w/2+dx,viewH);ctx.scale(scale,scale);
    ctx.translate(-w/2,-viewH+dy);
    smDrawScene(ctx,w,viewH,name,alpha,dim,t,par,SM.panelOpen);
    ctx.restore();};
  const miniDim=miniStrip?.58:1;
  morph(sc.prev,(1-sc.blend)*miniDim,1-.045*sc.blend,7*sc.blend);
  morph(sc.name,sc.blend*miniDim,.955+.045*sc.blend,7*(1-sc.blend));
  if(miniStrip){for(let layer=0;layer<2;layer++){const n=layer?64:96,f=SM_LAYER.far*(layer?1.35:1);
    for(let i=0;i<n;i++){const wx=smHash(i*7919+layer*104729)*SM_WORLD.w;
      const wy=smHash(i*15485863+layer*32452843)*SM_WORLD.h;
      const sx=(((wx-pov.cam[0]*f)*pov.zoom)%w+w)%w;
      const sy=(((wy-pov.cam[1]*f)*pov.zoom)%viewH+viewH)%viewH;
      const tw=.55+.45*Math.sin(t*2+i),P0=smVolumePalette();
      smDot(ctx,sx,sy,SM_DOT_R,layer?P0.rim:P0.cool,dim*tw*(layer?.55:.3));}}}
  /* Layer FRONT 2.5D (parallax .85): sill/floor depan dotted di
     bawah frame, bergerak lebih cepat dari scenery, lebih lambat
     dari pet. Alpha saja, dot seragam, ter-clip frame. */
  {const P0=smVolumePalette();
   const off=((pov.offsets.front)%SM_DOT_STEP+SM_DOT_STEP)%SM_DOT_STEP;
   for(let xx=off;xx<w;xx+=SM_DOT_STEP){
     smDot(ctx,xx,h-3.2,SM_DOT_R,P0.rim,dim*.5);
     smDot(ctx,xx+SM_DOT_STEP/2,h-6,SM_DOT_R,P0.lo,dim*.32);}}
  if(sc.transition&&sc.transition.kindChange&&sc.raw>0&&sc.raw<1){
    const P=smVolumePalette(),open=Math.sin(sc.raw*Math.PI);
    const cx=w/2,cy=viewH*.52,rx=Math.min(w*.30,150),ry=viewH*.40;
    for(let k=0;k<3;k++)
      for(let i=0;i<56;i++){const q=i/56*6.283;
        smDot(ctx,cx+Math.cos(q)*(rx+k*4),cy+Math.sin(q)*(ry+k*3),
          SM_DOT_R,k?P.lo:P.rim,dim*open*(.95-k*.25));}
    for(const sd of[-1,1]){
      const dw=rx*.52*(1-open*.82),x0=sd<0?cx-rx:cx+rx-dw;
      for(let yy=cy-ry;yy<cy+ry;yy+=SM_DOT_STEP)
        for(let xx=x0;xx<x0+dw;xx+=SM_DOT_STEP){
          const q=((xx-cx)/rx)*((xx-cx)/rx)+((yy-cy)/ry)*((yy-cy)/ry);
          if(q<1)smDot(ctx,xx,yy,SM_DOT_R,xx<x0+dw*.4?P.base:P.lo,dim*open*.55);}}}
  // v4 frame clean (Rangga 12:54): nol titik di frame — rivet,
  // kolom, garis bawah, pantulan kaca dihapus. Frame solid CSS
  // ikut tema; dotted hanya isi habitat (MotherShip + scenery).
  // bayangan kontak MotherShip di floor indoor; outdoor melayang nol bayangan lantai
  if(SM.petX!=null&&SM.groundBlend>.03&&!SM.wrap){
    const P=smVolumePalette(),cxS=SM.petX+(SM.petW||48)/2,cyS=SM.petY+(SM.petH||48)-4;
    const rxS=(SM.petW||48)*.42;
    for(let yy=cyS-rxS*.16;yy<cyS+rxS*.16;yy+=SM_DOT_STEP)
      for(let xx=cxS-rxS;xx<cxS+rxS;xx+=SM_DOT_STEP){
        const q=((xx-cxS)/rxS)**2+((yy-cyS)/(rxS*.16))**2;
        if(q<1)smDot(ctx,xx,yy,SM_DOT_R,P.dark,dim*.55*SM.groundBlend*(1-q*.6));}}
  smDotFlush(ctx);smDrawPortal(ctx,w,h,now);smDotFlush(ctx);
  SM.habitatMs=SM.habitatMs||[];SM.habitatMs.push(performance.now()-_ht0);
  if(SM.habitatMs.length>120)SM.habitatMs.shift();
  window.__shipmonHabitatMs=SM.habitatMs.reduce((a,b)=>a+b,0)/SM.habitatMs.length;
}

function smPortalScale(){return 1;} // v23 wrap nembus: pet TIDAK menyusut/gepeng
function smSlotReserve(arena){
  const el=arena.querySelector('.ms-restore-slots');
  if(!el||getComputedStyle(el).display==='none')return 0;
  return Math.min(Math.max(0,arena.clientWidth-120),el.offsetWidth+22);}
function smGhost(arena){
  let g=arena.querySelector(".ms-pet-ghost");
  if(!g){g=document.createElement("canvas");g.className="ms-pet-ghost";
    g.setAttribute("aria-hidden","true");
    g.style.cssText="position:absolute;left:0;top:0;z-index:2;"+
      "pointer-events:none;aspect-ratio:1/1;display:none";
    arena.appendChild(g);}
  return g;}
/* Byte-polishing 2026-12-25 (Oto msg_10373a): DISJOINT contract.
   Every visible overlay plate in the arena (wordmark static/img
   or opt-in video, status pill, window controls, restore slots,
   reduced-motion badge, chip) is an occlusion zone measured from
   its real rect. Root cause of the closing occlusion: the old
   wordmark zone queried '.ms-corner-logo' which matches the
   display:none video first (rect 0), so the zone never existed,
   and the pill/controls were never zones at all. The pet box is
   resolved disjoint from all zones (smallest-penetration push,
   iterated); in a short strip the pet lane between pill and
   wordmark is measured and the pet shrinks to fit that lane
   instead of sliding behind a plate. Wrap crossing is exempt:
   the pet passes behind the plates and never covers a glyph. */
function smOverlayZones(arena){
  const ar=arena.getBoundingClientRect(),zones=[];
  const sels=[["wordmark","img.ms-corner-logo-static"],
    ["wordmark-video","video.ms-corner-logo"],
    ["status-pill","#hdr-status"],["controls","#hud-controls"],
    ["slots",".ms-restore-slots"],["reduced-badge","#ms-reduced-badge"],
    ["chip",".shipmon-chip"]];
  for(const [name,sel] of sels){
    const el=arena.querySelector(sel);if(!el)continue;
    const r=el.getBoundingClientRect();
    if(r.width<2||r.height<2)continue;
    if(getComputedStyle(el).display==="none"||
       getComputedStyle(el).visibility==="hidden")continue;
    zones.push({name,x:r.left-ar.left-6,y:r.top-ar.top-6,
      w:r.width+12,h:r.height+12});}
  /* Residual2 (Oto msg_10442a): the wordmark contrast plate is a
     ::before pseudo-element, invisible to element queries. Its
     real geometry comes from computed style; it is an occlusion
     zone like every other plate. Native mini FAIL root cause:
     plate stayed 232x41 while the mini wordmark shrank to 140px,
     so the plate spanned the pet lane and painted over the pet
     (z3 backdrop blur) although pet/wordmark rects were disjoint. */
  try{const ps=getComputedStyle(arena,"::before");
    const pw=parseFloat(ps.width),ph=parseFloat(ps.height),
      pr=parseFloat(ps.right),pb=parseFloat(ps.bottom);
    if(pw>2&&ph>2&&isFinite(pr)&&isFinite(pb))
      zones.push({name:"wordmark-plate",
        x:arena.clientWidth-pr-pw-2,y:arena.clientHeight-pb-ph-2,
        w:pw+4,h:ph+4,zIndex:ps.zIndex});}catch(e){}
  return zones;}
function smClampPet(arena,btn,chip){
  const pov=smPOV(arena);
  const zones=SM.wrap?[]:smOverlayZones(arena);
  let bw=pov.petBox,bh=pov.petBox;
  if(arena.clientHeight<=84&&zones.length){
    const pill=zones.find(z=>z.name==="status-pill");
    const wm=zones.find(z=>z.name.startsWith("wordmark"));
    if(pill&&wm){
      const lane=Math.floor(wm.x-(pill.x+pill.w));
      if(lane>=28&&lane<bw){bw=bh=lane;SM.petLane=lane;}
      else SM.petLane=lane;}}
  btn.style.width=bw+"px";btn.style.height=bh+"px";
  btn.style.aspectRatio="1/1";btn.style.flex="none";
  const pad=arena.classList.contains('expanded')?12:8;
  /* Residual QC Geto msg_10455: walk kanan menimpa label slot +
     kepotong tepi. Lane pet berhenti sebelum zona slot kanan. */
  const slotReserve=smSlotReserve(arena);
  SM.slotReserve=slotReserve;
  const rangeX=Math.max(0,arena.clientWidth-bw-pad*2-slotReserve);
  const padTop=arena.classList.contains('expanded')?38:pad;
  let rangeY=Math.max(0,arena.clientHeight-bh-padTop-pad);
  if(arena.classList.contains('expanded')){
    const pn=document.getElementById('shipmon-panel');
    if(pn&&!pn.hidden)rangeY=Math.max(0,Math.min(rangeY,pn.offsetTop-bh-padTop-8));
  }
  let x=pad+Math.min(1,Math.max(0,SM.roamX))*rangeX;
  let y=padTop+Math.min(1,Math.max(0,SM.roamY))*rangeY;
  /* v11 grounding: indoor MotherShip napak floor (kaki di lantai,
     jalan menyusuri floor), outdoor melayang bebas float bob.
     Transisi indoor<->outdoor: groundBlend eased, posisi kontinu,
     MotherShip stay, scenery yang bertransisi. */
  const regG=SM_SCENE_REGISTRY[SM.sceneCur]||{};
  const targetGround=regG.kind==="indoor"?1:0;
  if(SM.groundBlend==null)SM.groundBlend=targetGround;
  SM.groundBlend+=(targetGround-SM.groundBlend)*.09;
  if(Math.abs(targetGround-SM.groundBlend)<.01)SM.groundBlend=targetGround;
  const pnG=document.getElementById('shipmon-panel');
  const viewHG=arena.classList.contains('expanded')&&pnG&&!pnG.hidden?
    Math.max(58,Math.min(arena.clientHeight,pnG.offsetTop)):arena.clientHeight;
  const floorY=viewHG-5; // permukaan floor depan
  const groundY=Math.max(padTop,floorY-bh+4); // tapak napak floor
  const floatBob=(SM.reduced||SM.mode==="stopped")?0:
    Math.sin(performance.now()/850)*4*(1-SM.groundBlend);
  y=y*(1-SM.groundBlend)+groundY*SM.groundBlend+floatBob;
  SM.roomGround={kind:regG.kind||null,floor:!!regG.floor,walls:regG.walls||"none",
    float:!!regG.float,groundBlend:+SM.groundBlend.toFixed(3),
    floorY:Math.round(floorY),petBottom:Math.round(y+bh),
    contact:SM.groundBlend>.9,floatBob:+floatBob.toFixed(2)};
  const slots=smSlots(arena);SM.slots=slots;
  if(slots.logoNode.active&&smRectOverlap({x:x,y:y,w:bw,h:bh},slots.logoNode)){
    // invisible slot: geser menyamping, jangan dorong ke bawah panel
    const leftX=slots.logoNode.x-bw-6,rightX=slots.logoNode.x+slots.logoNode.w+6;
    x=(x+bw/2<slots.logoNode.x+slots.logoNode.w/2&&leftX>=pad)?leftX:
      Math.min(arena.clientWidth-bw-pad,rightX);}
  SM.wordmarkZone=zones.find(z=>z.name.startsWith("wordmark"))||null;
  SM.overlayZones=zones;
  if(zones.length){
    const maxX=Math.max(3,arena.clientWidth-bw-3-slotReserve);
    const pnZ=document.getElementById('shipmon-panel');
    const maxY=arena.classList.contains('expanded')&&pnZ&&!pnZ.hidden?
      Math.max(3,pnZ.offsetTop-bh-4):Math.max(3,arena.clientHeight-bh-3);
    const overlapArea=(px,py)=>zones.reduce((a,z)=>{
      const ox=Math.min(px+bw,z.x+z.w)-Math.max(px,z.x);
      const oy=Math.min(py+bh,z.y+z.h)-Math.max(py,z.y);
      return a+(ox>0&&oy>0?ox*oy:0);},0);
    for(let pass=0;pass<4&&overlapArea(x,y)>0;pass++){
      let best=null;
      for(const z of zones){
        if(!smRectOverlap({x:x,y:y,w:bw,h:bh},z))continue;
        const cand=[[z.x-bw,y],[z.x+z.w,y],[x,z.y-bh],[x,z.y+z.h]];
        for(const [cx,cy] of cand){
          const px=Math.min(Math.max(3,cx),maxX);
          const py=Math.min(Math.max(3,cy),maxY);
          const score=overlapArea(px,py)+
            Math.hypot(px-x,py-y)*0.01;
          if(!best||score<best.score)best={x:px,y:py,score};}}
      if(!best)break;x=best.x;y=best.y;}}
  const sc=1,fit=1,ew=bw,eh=bh; // scale uniform saja, nol stretch
  x=Math.min(Math.max(3,x),Math.max(3,arena.clientWidth-ew-3-slotReserve));
  y=Math.min(Math.max(3,y),Math.max(3,arena.clientHeight-eh-3));
  /* v23 wrap nembus tepi: pet menyeberang keluar frame (ter-clip
     overflow arena) sementara belahan yang sama masuk dari sisi
     seberang (ghost = belahan pet yang sama, bukan clone utuh).
     Total lebar terlihat = satu pet, rasio tetap 1. */
  const ghost=smGhost(arena);let ghostInfo=null;
  if(SM.wrap){
    const p=Math.min(1,SM.wrap.t/.55),e=SM.wrap.edge;
    let gx=x,gy=y;
    /* v25: exact split at p=.5 (half out one edge, half in the
       other, visible sum = one pet); true frame edges, slot
       reserve must not pull the crossing pet off the edge. */
    if(e==="right"){x=(arena.clientWidth-ew)+p*ew;gx=x-arena.clientWidth;}
    else if(e==="left"){x=-p*ew;gx=x+arena.clientWidth;}
    else if(e==="bottom"){y=(arena.clientHeight-eh)+p*eh;gy=y-arena.clientHeight;}
    else if(e==="top"){y=-p*eh;gy=y+arena.clientHeight;}
    ghost.style.display="block";
    ghost.style.width=ew+"px";ghost.style.height=eh+"px";
    ghost.style.transform="translate("+gx.toFixed(1)+"px,"+gy.toFixed(1)+"px)";
    ghostInfo={x:+gx.toFixed(1),y:+gy.toFixed(1),w:ew,h:eh,visible:true,
      edge:e,progress:+p.toFixed(3)};
  }else ghost.style.display="none";
  SM.ghostInfo=ghostInfo;
  btn.style.left="0px";btn.style.top="0px";
  btn.style.opacity="1";
  btn.style.transform="translate("+x.toFixed(1)+"px,"+y.toFixed(1)+"px)";
  btn.style.transformOrigin="top left";
  SM.petX=x;SM.petY=y;SM.petW=ew;SM.petH=eh;
  if(chip){if(SM.portal){chip.style.left="50%";chip.style.right="auto";
      chip.style.transform="translateX(-50%)";SM.chipSide="center-portal";}
    else{const cw2=chip.offsetWidth||0;
      const petRight=x>cw2+14;
      chip.style.transform="";chip.style.left=petRight?"6px":"auto";
      chip.style.right=petRight?"auto":"6px";SM.chipSide=petRight?"left":"right";
      if(!arena.classList.contains('expanded')){
        const petTopHalf=y+bh/2<arena.clientHeight/2;
        chip.style.top=petTopHalf?"auto":"4px";
        chip.style.bottom=petTopHalf?"4px":"auto";}}}
  window.__shipmonBounds={arenaW:arena.clientWidth,arenaH:arena.clientHeight,
    petLeft:x,petTop:y,petRight:x+ew,petBottom:y+eh,petW:ew,petH:eh,slotReserve:slotReserve,
    wordmarkZone:SM.wordmarkZone||null,
    petWordmarkOverlap:!!(SM.wordmarkZone&&!SM.wrap&&
      smRectOverlap({x:x,y:y,w:ew,h:eh},SM.wordmarkZone)),
    overlayZones:(SM.overlayZones||[]).map(z=>({name:z.name,
      x:Math.round(z.x),y:Math.round(z.y),w:Math.round(z.w),
      h:Math.round(z.h)})),
    petZoneOverlaps:SM.wrap?[]:(SM.overlayZones||[])
      .filter(z=>smRectOverlap({x:x,y:y,w:ew,h:eh},z))
      .map(z=>z.name),
    petLane:SM.petLane??null,
    roamX:SM.roamX,roamY:SM.roamY,wrapCount:SM.wrapCount,lastWrap:SM.lastWrap,
    portal:SM.portal?SM.portal.edge+"-"+SM.portal.phase:null,cloneAt:null,chipSide:SM.chipSide||null,
    wrap:SM.wrap?{edge:SM.wrap.edge,progress:+Math.min(1,SM.wrap.t/.55).toFixed(3)}:null,
    ghost:ghostInfo,pov:SM.pov,petRatio:+(ew/eh).toFixed(4),
    clippedByFrame:getComputedStyle(arena).overflow==="hidden",
    inside:SM.wrap?false:(x>=-0.5&&y>=-0.5&&x+ew<=arena.clientWidth+0.5&&
      y+eh<=arena.clientHeight+0.5)};}
function smDrawPortal(ctx,w,h,now){
  if(!SM.portal||SM.wrap)return; // v25: no stray orb fragment at corner during wrap
  /* Fix P1 Geto msg_10425: satu pet per frame. Clone portal dihapus;
     yang tersisa cincin portal saja, pet yang sama menyusut lalu
     muncul di sisi seberang. cloneAt selalu null. */
  SM.cloneAt=null;
  const e=SM.portal.edge;
  const px=e==="right"?Math.max(14,w-(SM.slotReserve||0)-14):e==="left"?14:14+SM.roamX*Math.max(10,w-(SM.slotReserve||0)-28);
  const py=e==="bottom"?h-10:e==="top"?10:10+SM.roamY*(h-20);
  const p=Math.min(1,SM.portalT/.35);
  const rr=6+Math.sin(p*Math.PI)*16;
  for(let ring=0;ring<3;ring++)for(let i=0;i<18;i++){
    const a=i/18*Math.PI*2+now/300+ring;
    smDot(ctx,px+Math.cos(a)*(rr+ring*5),py+Math.sin(a)*(rr+ring*5)*.72,
      SM_DOT_R,"56,189,248",.9-ring*.25);}}
function smFrame(now){
  const arena=smEl("videotron"),btn=smEl("shipmon-btn"),
        cv=smEl("videotron-pet"),chip=smEl("videotron-label");
  if(!arena||!btn||!cv){requestAnimationFrame(smFrame);return}
  if(document.hidden||arena.hidden||!SM.visible){
    setTimeout(()=>requestAnimationFrame(smFrame),500);return}
  if(now-SM.lastDraw<1000/24){requestAnimationFrame(smFrame);return}
  const dt=Math.min(.1,(now-(SM.lastRoam||now))/1000);
  SM.lastDraw=now;SM.lastRoam=now;
  const speed=SM.reduced||SM.calm||SM.approval?0:
    {focused:.14,curious:.08,happy:.11,alert:0,idle:.04,
     sleeping:0,stale:.01,stopped:0}[SM.mode]??0.04;
  if(SM.wrap){
    if(!SM.wrapHold)SM.wrap.t+=dt;SM.portalT=SM.wrap.t;
    if(SM.wrap.t>=.55){
      const e=SM.wrap.edge;
      if(e==="right")SM.roamX=0;else if(e==="left")SM.roamX=1;
      else if(e==="bottom")SM.roamY=0;else if(e==="top")SM.roamY=1;
      SM.wrapCount++;SM.lastWrap=e+"->"+(e==="right"?"left":e==="left"?"right":
        e==="bottom"?"top":"bottom");
      SM.wrap=null;SM.portal=null;SM.portalT=0;}}
  else if(speed>0){
    if(now>SM.wanderNext){SM.wanderNext=now+1800+Math.random()*2600;
      const a=Math.random()*Math.PI*2;
      SM.vx=Math.cos(a);SM.vy=Math.sin(a)*.55;}
    const norm=Math.hypot(SM.vx,SM.vy)||1;
    SM.roamX+=SM.vx/norm*speed*dt;
    SM.roamY+=SM.vy/norm*speed*.55*dt;
    if(Math.abs(SM.vx)>.08)SM.dir=SM.vx>0?1:-1;
    let edge=null;
    if(SM.roamX>=1){SM.roamX=1;edge="right"}
    else if(SM.roamX<=0){SM.roamX=0;edge="left"}
    else if(SM.roamY>=1){SM.roamY=1;edge="bottom"}
    else if(SM.roamY<=0){SM.roamY=0;edge="top"}
    if(edge){SM.wrap={edge:edge,t:0};SM.portal={edge:edge,phase:"cross"};SM.portalT=0;}}
  const hopping=now<SM.hopUntil;
  SM.motion=hopping?"jump":speed===0?"still":speed>.1?"run":"walk";
  const target=MOTIONS[SM.motion]||MOTIONS.still;
  for(const k in MOTION_BLEND)
    MOTION_BLEND[k]+=(target[k]-MOTION_BLEND[k])*.14;
  const facingTarget=(SM.motion==="walk"||SM.motion==="run")?SM.dir:0;
  SM.facing+=(facingTarget-SM.facing)*.10;
  if(SM.freezePose){SM.facing=0;SM.motion="still";}
  arena.dataset.mode=SM.mode;
  smDrawHabitat(arena,now);
  smClampPet(arena,btn,chip);
  if(chip&&now>SM.chipNext&&!SM.panelOpen){
    SM.chipNext=now+3800;SM.chipIdx++;
    chip.textContent=smChipText();}
  const t0=performance.now();
  const pov2=SM.pov||smPOV(arena),dpr2=pov2.dpr,box=pov2.petBox;
  const back=Math.round(box*dpr2);
  if(cv.width!==back||cv.height!==back){cv.width=back;cv.height=back;}
  cv.style.width=box+"px";cv.style.height=box+"px";
  cv.style.aspectRatio="1/1";
  const ctx=cv.getContext("2d");
  ctx.setTransform(dpr2,0,0,dpr2,0,0);
  ctx.clearRect(0,0,box,box);
  if(SM.pet)drawPet(ctx,box/2,box/2,box/3*(SM.panelOpen?1.12:1),SM.pet,
    smStage(),SM.mode,SM.reduced?1.2:now/1000,
    SM.waveStart,SM.motion,SM.facing);
  if(SM.wrap){const g=smGhost(arena);
    if(g.width!==back||g.height!==back){g.width=back;g.height=back;}
    const gx2=g.getContext("2d");gx2.setTransform(1,0,0,1,0,0);
    gx2.clearRect(0,0,back,back);gx2.drawImage(cv,0,0);}
  SM.frameMs.push(performance.now()-t0);
  if(SM.frameMs.length>120)SM.frameMs.shift();
  window.__shipmonFrameMs=SM.frameMs.length?
    SM.frameMs.reduce((a,b)=>a+b,0)/SM.frameMs.length:null;
  requestAnimationFrame(smFrame);}
window.__shipmonDebug={
  setRoam(x,y,vx,vy){SM.roamX=x;SM.roamY=y;SM.vx=vx;SM.vy=vy;
    SM.portal=null;SM.wrap=null;SM.wrapHold=false;SM.portalT=0;SM.wanderNext=performance.now()+60000;},
  setFreeze(v){SM.freezePose=!!v;if(v){SM.facing=0;SM.motion="still";SM.waveStart=null;SM.hopUntil=0;}},
  setWrapProgress(edge,p,hold){SM.wrap={edge:edge||"right",t:(p==null?.55:p)*.55};
    SM.wrapHold=hold!==false;
    SM.portal={edge:edge||"right",phase:"cross"};SM.portalT=SM.wrap.t;
    if(edge==="right"){SM.roamX=1;SM.dir=1;}else if(edge==="left"){SM.roamX=0;SM.dir=-1;}
    else if(edge==="bottom")SM.roamY=1;else if(edge==="top")SM.roamY=0;
    SM.wanderNext=performance.now()+60000;},
  setScene(n){SM.sceneOverride=n;},setLogoDomain(d){SM_LOGO.domain=null;smLoadLogo(d);},forceWrap(e){this.setWrapProgress(e||"right",.55);},setMode(m){SM.mode=m;},state(){return {scene:smSceneAt(performance.now()).name,sceneVariant:SM.sceneVariant||smSceneVariant(smSceneAt(performance.now()).name),registry:Object.keys(SM_SCENE_REGISTRY),logo:{domain:SM_LOGO.domain,status:SM_LOGO.status,grid:!!SM_LOGO.grid},slots:SM.slots||null,roamX:SM.roamX,roamY:SM.roamY,wrapCount:SM.wrapCount,
    lastWrap:SM.lastWrap,portal:SM.portal,bounds:window.__shipmonBounds,
    room:SM.roomGround||null,roomDraw:window.__shipmonRoom||null,
    pov:SM.pov||null,wrap:SM.wrap?{edge:SM.wrap.edge,t:SM.wrap.t}:null,
    ghost:SM.ghostInfo||null,
    expand:window.__shipmonExpand,dot:window.__shipmonDot,theme:smTheme(),frameMs:window.__shipmonFrameMs,habitatMs:window.__shipmonHabitatMs||null,transition:SM.transition||null,volume:{palette:smVolumePalette(),ladder:["hi","base","lo","shadow","rim"],perspective:"depth-right-up light-left-up",contactShadow:true},dof:SM_DOF,dofDots:window.__shipmonDofDots||null,facing:SM.facing,motion:SM.motion,dir:SM.dir,visible:SM.visible,docHidden:document.hidden,guiPostedAt:SM.guiPostedAt,apiType:typeof api,guiError:SM.guiError||null};}};
/* Byte-polishing 2026-12-25 (Oto msg_10373c, Deto msg_10357,
   Beto msg_10354): reduced-motion evidence tuple. A static frame
   is not evidence; the tuple carries preference source, runtime
   matchMedia value, motion-path inventory (css/js/video/canvas),
   and end-state. Displacement samples are measured by the probe
   (fixture) / native gate (Hoody) over >=2 samples. */
window.__msMotionEvidence=function(surface){
  const mq=matchMedia("(prefers-reduced-motion: reduce)");
  const arena=smEl("videotron");
  const cs=arena?getComputedStyle(arena):null;
  const badge=document.getElementById("ms-reduced-badge");
  /* Residual2 (Oto msg_10442b): inventory is measured, not asserted.
     css: count elements in the arena with a running CSS animation
     or non-zero transition; js/video/canvas as before plus real
     element counts. Empty inventory = probe did not run. */
  let cssAnimated=null,cssTransitioning=null;
  if(arena){cssAnimated=0;cssTransitioning=0;
    for(const el of arena.querySelectorAll("*")){
      const c=getComputedStyle(el);
      if(c.animationName&&c.animationName!=="none"&&
         parseFloat(c.animationDuration)>0)cssAnimated++;
      if(c.transitionDuration&&
         c.transitionDuration.split(",").some(d=>parseFloat(d)>0))
        cssTransitioning++;}}
  const videos=[...document.querySelectorAll(
    "video.ms-corner-logo,.header-logo-video")];
  const canvases=arena?[...arena.querySelectorAll("canvas")]:[];
  return{surface:surface||document.body.dataset.surface||
      (document.body.classList.contains("app-shell")?"maxi":null),
    source:document.documentElement.dataset.motion==="reduced"
      ?(mq.matches?"os+setting":"setting"):(mq.matches?"os":"none"),
    matchMediaReduce:mq.matches,
    settingMotion:document.documentElement.dataset.motion||null,
    osSources:{matchMediaReduce:mq.matches,
      settingMotion:document.documentElement.dataset.motion||null,
      listener:{registered:!!(window.__msMotionListener&&
        window.__msMotionListener.registered),
        lastChangeAt:window.__msMotionListener?
          window.__msMotionListener.lastChangeAt:null},
      gtkEnableAnimations:null,gtkA11yReduce:null,
      /* Residual5 Oto msg_10004: provenance eksplisit. setting
         reduced + matchMedia false = setting app (shared store
         /api/ms-settings) mengoverride OS no-preference, BUKAN
         OS reduce teramati. Classifier UNKNOWN untuk kaki OS. */
      /* Residual10 2026-12-26 riset: WebKitGTK Linux membaca
         gtk-enable-animations untuk prefers-reduced-motion
         (MDN; WebKit bug 329211 a11y key baru tidak dibaca).
         Setting app reduced + OS no-preference BUKAN konflik:
         preferensi eksplisit user di app menang atas OS yang
         tidak meminta apa-apa. Konflik sejati hanya bila app
         memaksa full melawan OS reduce. */
      agreement:document.documentElement.dataset.motion==="reduced"
        ?(mq.matches?"agree-reduce":"setting-reduced-os-no-preference")
        :(mq.matches?"os-only-reduce":"agree-no-preference"),
      precedence:"explicit-app-setting-over-os-no-preference; os-reduce-always-wins",
      osLeg:mq.matches?"reduce-observed":"no-preference-observed",
      gtkNote:"read-in-native-session"},
    reduced:!!SM.reduced,
    inventory:{
      css:{arenaTransition:cs?cs.transitionDuration:null,
        arenaAnimation:cs?cs.animationName:null,
        animatedElements:cssAnimated,
        transitioningElements:cssTransitioning},
      js:{roamSpeed:SM.reduced?0:"mode-dependent",
        curtainAnim:SM.reduced?"immediate-commit":"waapi-560ms",
        chipCycle:"text-only"},
      video:videos.map(v=>({
        display:getComputedStyle(v).display,paused:v.paused})),
      canvas:{count:canvases.length,
        petPoseTime:SM.reduced?1.2:"live",
        parallax:SM.reduced?0:"roamX*64",
        floatBob:SM.reduced?0:"sin"}} ,
    badge:{present:!!badge,
      visible:!!badge&&badge.style.display!=="none"&&
        badge.getBoundingClientRect().width>0,
      text:badge?badge.textContent:null},
    bounds:window.__shipmonBounds?{
      petLeft:+window.__shipmonBounds.petLeft.toFixed(2),
      petTop:+window.__shipmonBounds.petTop.toFixed(2),
      inside:window.__shipmonBounds.inside}:null,
    panelOpen:!!SM.panelOpen};};
/* Residual2 (Oto msg_10442b, temuan Reto msg_10437 + Geto
   msg_10441): release builds have no inspector, so the tuple is
   exported by the app itself on explicit user action. The record
   is allowlist-only (constructed field by field, validated before
   it leaves), carries schema + build digest + timestamp + surface
   so QC can bind evidence to the exact byte under review.
   buildDigest = sha256 over the packaged candidate code files
   (allowlist minus build-info.js, SBOM.json, TUTOR-HOODY.md),
   injected at packaging into build-info.js; recompute recipe is
   in TUTOR-HOODY.md. Evidence from another/stale byte classifies
   UNKNOWN, contradictory evidence FAIL (classifier gate Geto
   9/9 adopted by Oto). */
const MS_MOTION_SCHEMA="ms-motion-evidence/3";
const MS_MOTION_KEYS=["schema","buildDigest","exportedAt","surface",
  "source","matchMediaReduce","settingMotion","reduced","osSources",
  "inventory","badge","bounds","displacement","endState"];
/* Residual3 2026-12-26 (Oto msg_10775): tuple carries every source
   key the webview can read plus listener freshness. GTK keys
   (enable-animations/a11y) are not readable from the webview; the
   native gate reads them in the same session and labels conflict
   UNKNOWN instead of a clean no-preference. */
window.__msMotionListener=window.__msMotionListener||
  {registered:false,lastChangeAt:null};
function msMotionValidate(rec){
  const bad=[];
  if(!rec||typeof rec!=="object")return["not-an-object"];
  for(const k of Object.keys(rec))
    if(!MS_MOTION_KEYS.includes(k))bad.push("extra-key:"+k);
  const text=JSON.stringify(rec);
  if(/token|secret|password|api[_-]?key|bearer|\/home\/|\/Users\//i
     .test(text))bad.push("secret-like-field");
  return bad;}
window.__msMotionExport=async function(surface){
  /* Wait for the pet to settle (ground-blend easing after a
     surface/scene change moves it even with roam speed 0), then
     measure displacement of the end state. Settle time is part
     of the record; a pet that never settles still exports and
     classifies FAIL on displacement. */
  const settleStart=Date.now();let last=null,stable=0;
  while(Date.now()-settleStart<4000&&stable<2){
    const b=window.__shipmonBounds;
    const cur=b?[b.petLeft,b.petTop]:null;
    if(cur&&last&&Math.hypot(cur[0]-last[0],cur[1]-last[1])<=0.05)
      stable++;else stable=0;
    last=cur;
    await new Promise(r=>setTimeout(r,250));}
  const settleMs=Date.now()-settleStart;
  const samples=[];
  for(let i=0;i<5;i++){
    const b=window.__shipmonBounds;
    samples.push({t:Date.now(),
      x:b?+b.petLeft.toFixed(2):null,
      y:b?+b.petTop.toFixed(2):null});
    if(i<4)await new Promise(r=>setTimeout(r,500));}
  let maxPx=null;
  if(samples.every(s=>s.x!=null))
    maxPx=+Math.max(...samples.map(s=>
      Math.hypot(s.x-samples[0].x,s.y-samples[0].y))).toFixed(2);
  const ev=window.__msMotionEvidence(surface);
  const rec={schema:MS_MOTION_SCHEMA,
    buildDigest:window.__MS_BUILD_DIGEST||null,
    exportedAt:new Date().toISOString(),
    surface:ev.surface,source:ev.source,
    matchMediaReduce:ev.matchMediaReduce,
    settingMotion:ev.settingMotion,reduced:ev.reduced,
    osSources:ev.osSources,
    inventory:ev.inventory,badge:ev.badge,bounds:ev.bounds,
    displacement:{samples,maxPx,settleMs},
    endState:{badge:ev.badge,bounds:ev.bounds,
      panelOpen:ev.panelOpen}};
  const bad=msMotionValidate(rec);
  if(bad.length)throw new Error("motion export withheld: "+
    bad.join(","));
  window.__msLastMotionExport=rec;
  return rec;};
window.__msMotionClassify=function(rec,expected){
  expected=expected||{};
  const unknown=[],fail=[];
  if(!rec||typeof rec!=="object")
    return{verdict:"UNKNOWN",reasons:["no-record"]};
  const bad=msMotionValidate(rec);
  if(bad.length)fail.push(...bad);
  if(rec.schema!==MS_MOTION_SCHEMA)unknown.push("schema-mismatch");
  if(!rec.buildDigest||!expected.buildDigest||
     rec.buildDigest!==expected.buildDigest)
    unknown.push("build-digest-mismatch-or-missing");
  if(expected.surface&&rec.surface!==expected.surface)
    unknown.push("surface-mismatch:"+rec.surface);
  if(!rec.surface)unknown.push("surface-missing");
  const at=Date.parse(rec.exportedAt||"");
  const now=expected.now||Date.now();
  const maxAge=expected.maxAgeMs||10*60*1000;
  if(!isFinite(at))unknown.push("timestamp-missing");
  else if(now-at>maxAge)unknown.push("stale-export");
  else if(at-now>60000)unknown.push("future-export");
  if(!rec.osSources||!rec.osSources.listener||
     rec.osSources.listener.registered!==true)
    unknown.push("os-sources-or-listener-missing");
  else if(rec.osSources.matchMediaReduce!==rec.matchMediaReduce||
     rec.osSources.settingMotion!==rec.settingMotion)
    unknown.push("os-sources-conflict");
  if(expected.settingMotion&&
     rec.settingMotion!==expected.settingMotion)
    unknown.push("setting-changed-since-export");
  const inv=rec.inventory;
  if(!inv||!inv.css||!inv.js||!Array.isArray(inv.video)||
     !inv.canvas||inv.css.animatedElements==null||
     !inv.canvas.count)
    unknown.push("inventory-incomplete");
  if(!rec.displacement||!Array.isArray(rec.displacement.samples)||
     rec.displacement.samples.length<2||
     rec.displacement.maxPx==null)
    unknown.push("displacement-incomplete");
  /* Residual10: setting reduced + OS no-preference = preferensi
     eksplisit menang, bukan konflik (lihat agreement di tuple).
     Yang tetap UNKNOWN: agreement lama conflict-* dari byte basi,
     atau osLeg hilang pada tuple baru. */
  if(rec.osSources&&rec.osSources.agreement===
     "conflict-setting-overrides-os")
    unknown.push("stale-agreement-semantics-pre-residual10");
  if(rec.settingMotion==="reduced"&&rec.matchMediaReduce===false&&
     !(rec.osSources&&rec.osSources.agreement===
       "setting-reduced-os-no-preference"))
    unknown.push("source-conflict-setting-vs-os");
  if(rec.reduced!==true)fail.push("reduced-not-active");
  else{
    if(rec.badge&&rec.badge.visible)fail.push("badge-visible");
    if(inv&&Array.isArray(inv.video)&&
       inv.video.some(v=>v.display!=="none"&&!v.paused))
      fail.push("video-playing");
    if(inv&&inv.css&&inv.css.animatedElements>0)
      fail.push("css-animation-running");
    if(inv&&inv.js&&inv.js.roamSpeed!==0)
      fail.push("js-roam-not-zero");
    if(inv&&inv.canvas&&(inv.canvas.parallax!==0||
       inv.canvas.floatBob!==0))
      fail.push("canvas-motion-not-zero");
    if(rec.displacement&&rec.displacement.maxPx!=null&&
       rec.displacement.maxPx>1)
      fail.push("pet-displaced:"+rec.displacement.maxPx+"px");
    if(rec.source==="none")fail.push("source-none-but-reduced");}
  if(fail.length)return{verdict:"FAIL",reasons:fail.concat(unknown)};
  if(unknown.length)return{verdict:"UNKNOWN",reasons:unknown};
  return{verdict:"PASS",reasons:[]};};
window.__msMotionExportUI=async function(surface){
  const rec=await window.__msMotionExport(surface);
  const text=JSON.stringify(rec,null,1);
  let copied=false;
  try{await navigator.clipboard.writeText(text);copied=true;}
  catch(e){}
  let box=document.getElementById("ms-motion-export");
  if(box)box.remove();
  box=document.createElement("div");box.id="ms-motion-export";
  box.setAttribute("role","dialog");
  box.setAttribute("aria-label","Reduced motion evidence");
  const compact=innerHeight<160;
  /* Residual8 Geto msg_10152: dialog ekspor void tanpa judul.
     Akar: ekspor dari Mini (compact row) lalu jendela balik
     Compact, box inset:4px meregang void setinggi jendela.
     Fix: kartu berjangkar bawah dengan max-height + judul
     eksplisit selalu, bukan inset penuh. */
  box.style.cssText="position:fixed;left:10px;right:10px;"+
    "bottom:10px;max-height:calc(100% - 20px);z-index:10001;"+
    "display:flex;flex-direction:column;gap:6px;padding:12px;"+
    "border-radius:12px;background:var(--panel,#1f1a16);"+
    "color:var(--text,#f5efe6);border:1px solid "+
    "var(--border,#3d3227);font-size:.8rem;"+
    "box-shadow:0 10px 28px rgba(0,0,0,.45)";
  const head=document.createElement("div");
  head.innerHTML="";
  const title=document.createElement("div");
  title.textContent="Reduced motion evidence";
  title.style.cssText="font-weight:700;font-size:.92rem";
  const sub=document.createElement("div");
  sub.textContent=compact
    ?"build "+String(rec.buildDigest||"").slice(0,8)+
      (copied?" · copied":" · copy below")
    :rec.surface+" · "+
      (copied?"copied to clipboard":"copy the text below")+
      " · build "+String(rec.buildDigest||"").slice(0,8);
  sub.style.cssText="opacity:.75;font-size:.74rem;margin-top:2px";
  head.append(title,sub);
  const ta=document.createElement("textarea");
  ta.readOnly=true;ta.value=text;
  ta.style.cssText="flex:1;min-height:0;width:100%;"+
    "font:11px/1.4 ui-monospace,monospace";
  if(compact){ta.style.display="none";
    /* Residual5 Geto: teks export mini ellipsis ("copie...").
       Head wrap dua baris, tombol ringkas, nol ellipsis. */
    /* Residual9 frame17: teks bawah dialog kepotong di Mini
       360x64. Compact fit: inset 4px, judul/sub satu baris
       nowrap, tombol 32px, total kartu <=56px. */
    box.style.left="4px";box.style.right="4px";box.style.bottom="4px";
    box.style.maxHeight="calc(100% - 8px)";box.style.overflow="hidden";
    box.style.flexDirection="row";box.style.alignItems="center";
    box.style.padding="6px 8px";box.style.gap="6px";
    title.textContent="Motion evidence";
    title.style.cssText="font-weight:700;font-size:.8rem;"+
      "white-space:nowrap;line-height:1.2";
    sub.style.cssText="opacity:.75;font-size:.68rem;margin-top:1px;"+
      "white-space:nowrap;line-height:1.2";
    head.style.flex="1";head.style.minWidth="0";
    head.style.whiteSpace="normal";head.style.lineHeight="1.25";
    head.style.fontSize=".72rem";head.style.overflowWrap="anywhere";}
  const row=document.createElement("div");
  row.style.cssText="display:flex;gap:8px;justify-content:flex-end";
  const copy=document.createElement("button");copy.type="button";
  copy.textContent=compact?"Copy":"Copy evidence";
  copy.style.minHeight=compact?"32px":"44px";
  copy.onclick=async()=>{ta.select();
    try{await navigator.clipboard.writeText(text);
      sub.textContent=rec.surface+
        " · copied to clipboard · build "+
        String(rec.buildDigest||"").slice(0,8);}
    catch(e){try{document.execCommand("copy");}catch(_){}}};
  const close=document.createElement("button");close.type="button";
  close.textContent="Close";
  close.style.minHeight=compact?"32px":"44px";
  close.onclick=()=>box.remove();
  row.append(copy,close);box.append(head,ta,row);
  document.body.appendChild(box);
  ta.select();close.focus({preventScroll:true});
  window.__msLastMotionExportUI={surface:rec.surface,copied};
  return rec;};
function smApplyReducedMotion(){
  SM.reduced=matchMedia("(prefers-reduced-motion: reduce)").matches||
    document.documentElement.dataset.motion==="reduced";
  /* Residual2: badge has one owner on every surface. HUD and
     maxi restore.js also maintain it, but maxi badge could be
     absent when the settings poll raced the tick; evidence must
     not depend on which maintainer ran last. */
  /* Residual4: nol badge/caption persisten di display; perilaku
     reduced tetap, tuple internal via ekspor saja. */
  const badgeOld=document.getElementById("ms-reduced-badge");
  if(badgeOld)badgeOld.remove();
  document.querySelectorAll("video.ms-corner-logo,.header-logo-video").forEach(v=>{
    if(!v.dataset.msBlankGuard){v.dataset.msBlankGuard="1";
      const blank=()=>{v.classList.add("logo-static-only");
        v.classList.add("logo-blank");};
      v.addEventListener("ended",()=>{v.currentTime=0;
        const p=v.play();if(p)p.catch(blank);
        setTimeout(()=>{if(v.paused||v.ended)blank();},600);});
      v.addEventListener("error",blank,true);}
    /* Closing byte: static wordmark is the normal state; the
       dot-pixel video plays only on explicit logo-motion opt-in,
       never autoplay over the clean wordmark. */
    if(SM.reduced||document.documentElement.dataset.logoMotion!=="on")
      v.pause();
    else v.play().catch(()=>{});});}
document.addEventListener("DOMContentLoaded",()=>{
  smApplyReducedMotion();
  const __rmq=matchMedia("(prefers-reduced-motion: reduce)");
  if(__rmq.addEventListener){__rmq.addEventListener("change",()=>{
      window.__msMotionListener.lastChangeAt=new Date().toISOString();
      smApplyReducedMotion();});
    window.__msMotionListener.registered=true;}
  new MutationObserver(smApplyReducedMotion).observe(document.documentElement,
    {attributes:true,attributeFilter:["data-motion"]});
  const btn=smEl("shipmon-btn"),chip=smEl("videotron-label");
  if(btn)btn.addEventListener("click",()=>smSetPanel(!SM.panelOpen));
  if(chip){chip.setAttribute("role","button");chip.tabIndex=0;
    chip.addEventListener("click",()=>smSetPanel(!SM.panelOpen));
    chip.addEventListener("keydown",e=>{
      if(e.key==="Enter"||e.key===" "){e.preventDefault();
        smSetPanel(!SM.panelOpen);}});}
  document.addEventListener("keydown",e=>{
    if(e.key==="Escape"&&SM.panelOpen)smSetPanel(false);});
  if(!SM.pet)SM.pet=generatePet("waiting-organism",5);
  const arena=smEl("videotron");
  if(arena&&"IntersectionObserver" in window){
    new IntersectionObserver(es=>{SM.visible=es.some(e=>e.isIntersecting);
      if(SM.visible)smPostGuiObservation(true);},
      {threshold:.1}).observe(arena);}
  document.addEventListener("visibilitychange",()=>{
    if(!document.hidden)smPostGuiObservation(true);});
  setInterval(()=>smPostGuiObservation(false),10000);
  requestAnimationFrame(smFrame);});
