const controls = document.querySelector(".lab form");
function renderDecision() {
  const { runtime, mode } = Object.fromEntries(new FormData(controls));
  const decision = mode === "act" ? runtime : mode;
  document.querySelector(".command span").hidden = mode === "read";
  for (const view of document.querySelectorAll("[data-runtime]")) {
    view.hidden = view.dataset.runtime !== runtime;
  }
  for (const view of document.querySelectorAll("[data-result]")) {
    view.hidden = view.dataset.result !== decision;
  }
}

controls.addEventListener("change", renderDecision);
window.addEventListener("pageshow", renderDecision);

const copy = document.querySelector(".shell button");
const label = copy.textContent;
copy.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(document.querySelector(".shell code").textContent);
    copy.textContent = copy.dataset.done;
  } catch {
    copy.textContent = copy.dataset.manual;
  }
  setTimeout(() => { copy.textContent = label; }, 2200);
});
