/* MotherShip theme boot — closing byte 2026-12-25.
   Local cache only paints the first frame; the shared settings
   store on this computer (server /api/ms-settings) is the truth
   both maxi and HUD sync from, so a theme chosen on one surface
   survives restart and appears on the other. Unknown/legacy
   values ("dark") fall back to hull instead of a blank header. */
(function(){var THEMES=["hull","daylight","monogram"];
try{var t=localStorage.getItem("ms-theme");
document.documentElement.dataset.theme=THEMES.indexOf(t)>=0?t:"hull";
if(localStorage.getItem("ms-reduced-motion")==="1")
 document.documentElement.dataset.motion="reduced";
var lm=localStorage.getItem("ms-logo-motion");
if(lm==="on"||lm==="off")document.documentElement.dataset.logoMotion=lm;
}catch(e){document.documentElement.dataset.theme="hull";}})();
