"use strict";
const $ = id => document.getElementById(id);
const movie = $("movie");
const glyphs = {
  folder:'<path d="M3 6h6l2 3h10v10H3z"/>', plus:'<path d="M12 5v14M5 12h14"/>',
  download:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  monitor:'<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
  film:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4m-4 6h4m10-6h4m-4 6h4"/>',
  play:'<path fill="currentColor" d="m8 5 11 7-11 7z"/>', pause:'<path stroke-width="4" d="M8 5v14m8-14v14"/>',
  volume:'<path d="M3 9h4l5-4v14l-5-4H3zM16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>',
  muted:'<path d="M3 9h4l5-4v14l-5-4H3zM16 9l6 6m0-6-6 6"/>',
  maximize:'<path d="M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6"/>',
  arrow:'<path d="M12 20V4m-7 8 7-8 7 8"/>', x:'<path d="m5 5 14 14M5 19 19 5"/>',
  camera:'<rect x="2" y="6" width="14" height="13" rx="2"/><path d="m16 10 6-3v11l-6-3"/>',
  ref:'<rect x="3" y="3" width="18" height="18" rx="3"/><path d="m10 8 6 4-6 4z"/>',
  check:'<path d="m4 12 5 5L20 6"/>'
};
const icon = name => '<svg viewBox="0 0 24 24" aria-hidden="true">'+glyphs[name]+'</svg>';
document.querySelectorAll("[data-icon]").forEach(el => el.innerHTML = icon(el.dataset.icon));
const token = document.querySelector('meta[name="studio-token"]').content;
const roles = {camera:["Дубли в камеру","camera"],screen:["Запись экрана","monitor"],reference:["Референсы","ref"]};
let key = "", state = null, selected = "", stamp = "", currentFrame = 0, maxFrames = 0, serial = 0;
let noteAnchor = null, toastTimer, polling = false, uploadBusy = false;
const drafts = new Map();
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const clock = n => [Math.floor(n/1800),Math.floor(n/30)%60,n%30].map(v => String(v).padStart(2,"0")).join(":");
const mediaURL = rel => "/media/"+key+"/"+rel.split("/").map(encodeURIComponent).join("/");
const endpoint = () => "/api/projects/"+key;
function toast(text) {
  $("toast").textContent = text; $("toast").hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => $("toast").hidden = true, 4500);
}
async function api(path, method="GET", body=null) {
  const opts = {method, headers:{"X-Studio-Token":token}};
  if (body instanceof File) opts.body = body;
  else if (body !== null) {opts.body=JSON.stringify(body); opts.headers["Content-Type"]="application/json";}
  const response = await fetch(path,opts);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Не удалось выполнить действие.");
  return data;
}
function act(fn) {return async event => {try {await fn(event);} catch(e) {toast(e.message);}};}
const selectedVersion = () => selected.startsWith("v:") ? Number(selected.slice(2)) : null;
function resetNote() {
  const draft = drafts.get(key+"/"+selected);
  $("note").value = draft?.text || "";
  noteAnchor = draft?.frame ?? null;
  $("note").disabled = !selectedVersion();
  $("send").disabled = !$("note").value.trim() || !selectedVersion();
}
function updateTime(n) {
  currentFrame = Math.max(0,Math.min(maxFrames-1,n)) || 0;
  $("seek").value = currentFrame; $("time").textContent = clock(currentFrame);
  $("note-time").textContent = clock(noteAnchor ?? currentFrame);
}
function jump(frame) {
  if (!movie.hasAttribute("src")) return;
  movie.pause(); movie.currentTime=(frame+.1)/30; updateTime(frame);
}
function paintButtons() {
  $("play").innerHTML=icon(movie.paused?"play":"pause");
  $("play").setAttribute("aria-label",movie.paused?"Воспроизвести":"Пауза");
  $("mute").innerHTML=icon(movie.muted?"muted":"volume");
  $("mute").setAttribute("aria-label",movie.muted?"Включить звук":"Выключить звук");
}
function showPlayer(force=false) {
  const v = state?.versions.find(x=>x.number===selectedVersion());
  const a = state?.assets.find(x=>"a:"+x.id===selected);
  const relative = v ? "versions/v"+String(v.number).padStart(4,"0")+"/movie.mp4" : a?.preparation?.preview || a?.path;
  const poster = v ? relative.replace("movie.mp4","poster.jpg") : a?.path.replace(/source\.[^/]+$/,"poster.jpg");
  const src = relative ? mediaURL(relative) : "";
  if (src !== (movie.getAttribute("src") || "") || force) {
    movie.pause();
    if (src) {movie.poster=mediaURL(poster);movie.src=src;} else {movie.removeAttribute("src");movie.removeAttribute("poster");}
    movie.load(); resetNote(); updateTime(0);
  }
  maxFrames = (v||a)?.frames||0;
  $("seek").max=Math.max(0,maxFrames-1); $("duration").textContent=clock(maxFrames);
  $("empty-preview").hidden=!!src;
  $("empty-title").textContent=key?"Добавьте исходники":"Создайте проект";
  $("empty-help").textContent=key?"Дубли, запись экрана и референсы появятся в медиатеке.":"В нём будут храниться исходники, версии и замечания.";
  ["play","mute","seek","full"].forEach(id=>$(id).disabled=!src);
  $("format").textContent=v?"9:16  ·  30 FPS":a?a.width+" × "+a.height:"";
  $("selected-label").textContent=v?(v.title||"Версия "+v.number):a?.name||"Предпросмотр";
  $("selected-type").textContent=v?"Версия "+v.number:a?"Исходник":"";
  $("export").classList.toggle("disabled",!v);$("export").setAttribute("aria-disabled",String(!v));
  if (v) {$("export").href=src+"?download=1";$("export").download="skleyka-v"+v.number+".mp4";}
  else $("export").removeAttribute("href");
  $("note").disabled=!v; $("send").disabled=!v||!$("note").value.trim();
  paintButtons();
}
function selectItem(value) {
  selected=value; showPlayer(); renderPanels();
}
function renderPanels() {
  const assets=state?.assets||[], versions=state?.versions||[];
  $("project-title").textContent=state?.name||"Монтажная";
  $("asset-count").textContent=assets.length; $("version-count").textContent=versions.length;
  $("sources").innerHTML=Object.entries(roles).map(([role,[label,glyph]])=>{
    const entries=assets.filter(a=>a.role===role);
    return '<section class="asset-group" data-role="'+role+'"><div class="group-title">'+icon(glyph)+esc(label)+'</div>'+
      (entries.length?entries.map(a=>{
        const p=a.preparation?.status;
        return '<button class="asset '+(selected==="a:"+a.id?"active":"")+'" data-select="a:'+a.id+'"><img class="thumb" alt="" src="'+mediaURL(a.path.replace(/source\.[^/]+$/,"poster.jpg"))+'"><span class="asset-copy"><b>'+esc(a.name)+'</b><small>'+clock(a.frames)+(p==="ready"?"":p==="error"?" · Ошибка":" · Подготовка…")+'</small></span></button>'+
        (p==="error"?'<button class="retry" data-retry="'+a.id+'" title="'+esc(a.preparation.message)+'">Повторить подготовку</button>':"");
      }).join(""):'<button class="group-drop" data-add="'+role+'">+ Добавить</button>')+'</section>';
  }).join("");
  $("versions").innerHTML=versions.length?[...versions].reverse().map(v=>{
    const active=v.number===selectedVersion();
    return '<button class="version '+(active?"active":"")+'" data-select="v:'+v.number+'"><span class="number">V'+String(v.number).padStart(2,"0")+'</span><span class="asset-copy"><b>'+esc(v.title||"Версия "+v.number)+'</b><small>'+clock(v.frames)+'</small></span>'+(active?'<span class="check">'+icon("check")+'</span>':"")+'</button>';
  }).join(""):'<p class="placeholder">Здесь появится первый черновик.</p>';
  const notes=(state?.notes||[]).filter(n=>n.version===selectedVersion()).sort((a,b)=>a.frame-b.frame);
  $("note-count").textContent=notes.length;
  $("notes").innerHTML=notes.length?notes.map(n=>'<button class="comment" data-frame="'+n.frame+'"><time>'+clock(n.frame)+'</time><p>'+esc(n.text)+'</p></button>').join(""):
    '<p class="placeholder">'+(selectedVersion()?"Поставьте видео на паузу, чтобы оставить замечание.":"Замечания доступны при просмотре версии.")+'</p>';
}
async function refresh() {
  const active=key, ticket=++serial;
  if (!active) {state=null;selected="";renderPanels();showPlayer();return;}
  const data=await api("/api/projects/"+active);
  if (active!==key||ticket!==serial) return;
  const snapshot=JSON.stringify(data);
  if (snapshot===stamp) return;
  const prev=state?.versions.at(-1)?.number, latest=data.versions.at(-1)?.number;
  if (!selected || (latest!==prev && (!prev||selectedVersion()===prev) && !$("note").value && movie.paused)) {
    selected=latest?"v:"+latest:data.assets.length?"a:"+data.assets[0].id:"";
  }
  state=data; stamp=snapshot; renderPanels(); showPlayer();
}
async function library(prefer) {
  const list=await api("/api/projects");
  $("projects").innerHTML=list.length?list.map(p=>'<option value="'+p.id+'">'+esc(p.name)+'</option>').join(""):'<option>Нет проектов</option>';
  const next=list.find(p=>p.id===prefer)?.id||list[0]?.id||"";
  if (key!==next) {key=next; state=null;selected="";stamp="";$("note").value="";noteAnchor=null;}
  if (key) {$("projects").value=key;localStorage.setItem("skleyka-project",key);}
  await refresh();
}
function openImport(role="camera") {
  if (!key) {$("project-dialog").showModal();return;}
  $("role").value=role; $("import-status").textContent="";$("files").value="";$("import-dialog").showModal();
}
async function upload(files, role) {
  const active=key;
  if (!active||uploadBusy||!files.length) return;
  uploadBusy=true;$("submit-import").disabled=true;
  try {
    for (let i=0;i<files.length;i++) {
      const f=files[i];$("import-status").textContent=(i+1)+"/"+files.length+" · "+f.name;
      await api("/api/projects/"+active+"/import?"+new URLSearchParams({name:f.name,role}),"POST",f);
    }
    $("import-dialog").close(); toast("Видео добавлено в проект");
  } finally {uploadBusy=false;$("submit-import").disabled=false;await refresh();}
}
document.addEventListener("click",act(async e=>{
  const b=e.target.closest("button");
  if (!b) return;
  if (b.dataset.close!==undefined) return b.closest("dialog").close();
  if (b.dataset.select) return selectItem(b.dataset.select);
  if (b.dataset.frame!==undefined) return jump(+b.dataset.frame);
  if (b.dataset.add) return openImport(b.dataset.add);
  if (b.dataset.retry) {await api(endpoint()+"/prepare","POST",{asset:b.dataset.retry});toast("Подготовка запущена");}
}));
$("projects").onchange=act(()=>library($("projects").value));
$("create").onclick=()=>{$("new-name").value="";$("project-dialog").showModal();$("new-name").focus();};
$("project-form").onsubmit=act(async e=>{e.preventDefault();const p=await api("/api/projects","POST",{name:$("new-name").value});$("project-dialog").close();await library(p.id);});
$("add-assets").onclick=()=>openImport();
$("import-form").onsubmit=act(async e=>{e.preventDefault();await upload(Array.from($("files").files),$("role").value);});
for (const ev of ["dragover","dragleave","drop"]) $("sources").addEventListener(ev,act(async e=>{
  e.preventDefault();const group=e.target.closest(".asset-group");if(!group)return;
  group.classList.toggle("drag",ev==="dragover");
  if(ev==="drop"){openImport(group.dataset.role);await upload(Array.from(e.dataTransfer.files),group.dataset.role);}
}));
$("seek").oninput=()=>jump(+$("seek").value);
$("play").onclick=act(()=>movie.paused?movie.play():movie.pause());
movie.onclick=()=>{if(movie.hasAttribute("src"))$("play").click();};
$("mute").onclick=()=>{movie.muted=!movie.muted;paintButtons();};
$("full").onclick=act(()=>document.fullscreenElement?document.exitFullscreen():$("stage").requestFullscreen());
movie.onplay=paintButtons;movie.onpause=paintButtons;
movie.ontimeupdate=()=>{if(!movie.requestVideoFrameCallback||movie.ended)updateTime(Math.floor(movie.currentTime*30+.0001));};
movie.onseeked=()=>updateTime(Math.floor(movie.currentTime*30+.0001));
if(movie.requestVideoFrameCallback){
  function presented(_,meta){updateTime(Math.round(meta.mediaTime*30));movie.requestVideoFrameCallback(presented);}
  movie.requestVideoFrameCallback(presented);
}
$("note").onfocus=()=>{movie.pause();if(noteAnchor===null)noteAnchor=currentFrame;updateTime(currentFrame);};
$("note").oninput=()=>{const value=$("note").value;drafts.set(key+"/"+selected,{text:value,frame:noteAnchor});$("send").disabled=!value.trim();};
$("note").onblur=()=>{if(!$("note").value){noteAnchor=null;updateTime(currentFrame);}};
$("note-form").onsubmit=act(async e=>{
  e.preventDefault();const target=key+"/"+selected;
  await api(endpoint()+"/notes","POST",{version:selectedVersion(),frame:noteAnchor??currentFrame,text:$("note").value});
  drafts.delete(target);if(target===key+"/"+selected)resetNote();await refresh();toast("Замечание сохранено");
});
document.addEventListener("keydown",e=>{
  if(e.target.closest("input,textarea,select,button,a,dialog")||document.querySelector("dialog[open]")||!maxFrames)return;
  if(e.code==="Space"){e.preventDefault();$("play").click();}
  if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();jump(Math.max(0,Math.min(maxFrames-1,currentFrame+(e.key==="ArrowRight"?1:-1))));}
});
act(()=>library(localStorage.getItem("skleyka-project")))();
setInterval(async()=>{if(polling||document.hidden)return;polling=true;try{await refresh();}catch(e){toast(e.message);}finally{polling=false;}},2000);
