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

// The cover is a plotter drawing, not sampled experiment data.
function plot(canvas) {
  const c = canvas.getContext("2d");
  if (!c) return;
  const relay = canvas.dataset.shape === "relay";
  const ink = getComputedStyle(canvas).getPropertyValue("--ink").trim();
  const {PI, sin, cos, abs} = Math;
  function draw() {
    const size = canvas.getBoundingClientRect();
    const dpr = Math.max(2,window.devicePixelRatio || 1);
    if (!size.width || !size.height) return;
    canvas.width = Math.round(size.width * dpr);
    canvas.height = Math.round(size.height * dpr);
    c.scale(canvas.width / 740,canvas.height / 510);
    c.lineCap = "round";
    const line = (x1,y1,x2,y2) => {
      c.beginPath(); c.moveTo(x1,y1); c.lineTo(x2,y2); c.stroke();
    };
    c.fillStyle = "#d8dce2";
    for (let x=18;x<=722;x+=16) for(let y=15;y<=495;y+=16) {
      c.fillRect(x-.7,y-.7,1.5,1.5);
    }
    c.lineWidth=1.2;
    c.strokeStyle = "#858a91";
    for (const x of [18,722]) for (const y of [15,495]) {
      line(x-6,y,x+6,y); line(x,y-6,x,y+6);
    }
    c.translate(relay ? 350 : 370,258);
    c.rotate(-.16);
    if (relay) c.scale(.99,.89);
    c.strokeStyle=ink;
    const count = size.width<430 ? 50 : 72;
    c.globalAlpha=.86;
    for (let i=0;i<count;i++) {
      const u = (i/(count-1)-.5)*2*PI;
      c.beginPath();
      for(let j=0;j<=720;j++) {
        const t=j/720*PI*2;
        let x,y;
        // Vary the phase of each strand along a closed orbit.
        if (relay) {
          const wave=3*t+.28;
          const r=222+67*cos(wave)+28*cos(wave+u);
          x=r*cos(2*t)*1.04;
          y=r*sin(2*t)*.584+73*sin(wave)+36*sin(wave+u);
        } else {
          const v=u+2*t;
          x=245*sin(t)+54*cos(v)*sin(t)+28*sin(v);
          y=122*sin(2*t)+63*cos(t+v)+24*sin(v);
        }
        if (!j)c.moveTo(x,y);else c.lineTo(x,y);
      }
      c.lineWidth=.93+.29*abs(cos(u));
      c.closePath();c.stroke();
    }
    c.globalAlpha=1;
  }
  draw();
  if ("ResizeObserver" in window) new ResizeObserver(draw).observe(canvas);
  else window.addEventListener("resize",draw);
}
document.querySelectorAll("canvas[data-shape]").forEach(plot);
