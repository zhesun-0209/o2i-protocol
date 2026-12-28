"use strict";
const zh = document.documentElement.lang.startsWith("zh");
for (const lab of document.querySelectorAll(".lab")) {
  const controls = lab.querySelectorAll(".options button");
  const panels = lab.querySelectorAll(".scene");
  controls.forEach((item, index) => item.addEventListener("click", () => {
    controls.forEach((other, j) => {
      other.setAttribute("aria-pressed", String(index === j));
      panels[j].hidden = index !== j;
    });
  }));
}
for (const button of document.querySelectorAll(".copy")) {
  const label = zh ? "复制" : "Copy";
  button.textContent = label;
  button.setAttribute("aria-live","polite");
  let reset;
  button.addEventListener("click", async () => {
    const code = button.closest(".snippet").querySelector("code");
    try {
      await navigator.clipboard.writeText(code.textContent.trimEnd());
      button.textContent = zh ? "已复制" : "Copied";
    } catch {
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.selectAllChildren(code);
      button.textContent = zh ? "已选中，请手动复制" : "Selected for manual copy";
    }
    clearTimeout(reset);
    reset = setTimeout(() => {button.textContent = label}, 2200);
  });
}


function presentation(root) {
  const pages = Array.from(root.querySelectorAll(".spread"));
  const top = root.querySelector(".stagebar");
  const controls = root.querySelector(".controlbar");
  const prev = root.querySelector("[data-back]");
  const next = root.querySelector("[data-forward]");
  const start = root.querySelector("[data-start]");
  let current = 0;
  let active = false;
  let pending;

  function fit() {
    cancelAnimationFrame(pending);
    pending = requestAnimationFrame(() => {
      if (!active) return;
      const frame = pages[current];
      const sheet = frame.querySelector(".sheet");
      sheet.style.zoom = "";
      if (window.innerWidth < 820 || frame.clientHeight < 460) return;
      const ratio = Math.min(1,(frame.clientHeight-4)/sheet.offsetHeight);
      if (ratio < 1) sheet.style.zoom = Math.max(.82,ratio);
    });
  }

  for (const demo of root.querySelectorAll(".replay")) {
    const buttons = [...demo.querySelectorAll(".choice button")];
    const results = [...demo.querySelectorAll(".outcome")];
    buttons.forEach((button,i)=>button.addEventListener("click",()=>{
      buttons.forEach((part,j)=>{
        part.setAttribute("aria-pressed",String(i===j));
        results[j].hidden=i!==j;
      });
      fit();
    }));
  }

  function go(index, write = true) {
    if (index<0 || index>=pages.length) return;
    if (!active) {
      active = true;
      document.body.classList.add("talking");
      top.hidden=controls.hidden=false;
    }
    current=index;
    pages.forEach((panel,i)=>panel.classList.toggle("current",i===index));
    pages[index].scrollTop=0;
    top.querySelector(".stage-name").textContent=pages[index].getAttribute("aria-label");
    prev.disabled=index===0;
    next.textContent= index===pages.length-1 ? next.dataset.restart : next.dataset.default;
    const shortcut=top.querySelector(".shortcuts");
    shortcut.textContent=pages[index].querySelector(".replay") ?
      (zh?"数字 1–5 切换步骤 · 方向键翻页":"1–5 for steps · Arrows for pages") :
      (zh?"方向键翻页 · Esc 退出":"Arrow keys · Esc");
    controls.querySelector("[role=status]").textContent=(index+1)+"  /  "+pages.length;
    controls.style.setProperty("--position",100*(index+1)/pages.length+"%");
    if(write) remember("#present-"+pages[index].id);
    fit();
  }

  function remember(hash) {
    try {history.replaceState(null,"",hash);}
    catch {location.hash=hash;}
  }

  function leave(write=true) {
    active=false;
    top.hidden=controls.hidden=true;
    document.body.classList.remove("talking");
    root.querySelectorAll(".sheet").forEach(el=>el.style.zoom="");
    if (write) {
      remember("#"+pages[current].id);
      if(current===0)window.scrollTo(0,0);
      else pages[current].scrollIntoView();
    }
  }

  function readHash() {
    const i=pages.findIndex(p=>location.hash==="#present-"+p.id);
    if(i>=0) go(i,false);
    else if(active) {
      leave(false);
      const destination=document.getElementById(location.hash.slice(1));
      destination?.scrollIntoView();
    }
  }

  start.addEventListener("click",()=>go(0));
  prev.addEventListener("click",()=>go(current-1));
  next.addEventListener("click",()=>go((current+1)%pages.length));
  root.querySelector("[data-exit]").addEventListener("click",()=>leave());
  document.addEventListener("keydown",e=>{
    if (e.metaKey||e.ctrlKey||e.altKey||e.target.closest("input,select,textarea,[contenteditable]")) return;
    if (!active) {
      if (e.key.toLowerCase()==="p") {
        const i=pages.findLastIndex(p=>p.getBoundingClientRect().top<=innerHeight*.32);
        go(Math.max(0,i));
      }
      return;
    }
    if(e.key==="Escape") leave();
    else if(e.key==="Home") go(0);
    else if(e.key==="End") go(pages.length-1);
    else if(e.key==="ArrowRight"||e.key==="PageDown") go(current+1);
    else if(e.key==="ArrowLeft"||e.key==="PageUp") go(current-1);
    else if(/^[1-5]$/.test(e.key)) {
      pages[current].querySelectorAll(".choice button")[Number(e.key)-1]?.click();
    } else return;
    e.preventDefault();
  });
  window.addEventListener("resize",fit);
  window.addEventListener("hashchange",readHash);
  window.addEventListener("pageshow",fit);
  readHash();
}
document.querySelectorAll(".brief").forEach(presentation);
