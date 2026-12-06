const camera = document.querySelector("#live-camera");
const statusText = document.querySelector("#live-status");
const lastSeen = document.querySelector("#live-last");
const frame = document.querySelector("#live-frame");
const start = document.querySelector("#live-start");
const stop = document.querySelector("#live-stop");
const activeStates = ["connecting", "live", "stale", "reconnecting", "stopping"];
const timeFormat = new Intl.DateTimeFormat(undefined, {
  dateStyle: "short", timeStyle: "long", timeZone: "UTC",
});

frame.addEventListener("load", () => { frame.hidden = false; });
frame.addEventListener("error", () => { frame.hidden = true; });

async function refreshCamera() {
  try {
    const response = await fetch(camera.dataset.status, { cache: "no-store" });
    if (response.status === 401) {
      statusText.textContent = "Sign in again to view the camera.";
      frame.hidden = true;
      return;
    }
    if (!response.ok) throw new Error("Camera status unavailable");
    const { state, observed_ms, has_preview, run_id } = await response.json();
    const label = state[0].toUpperCase() + state.slice(1);
    if (statusText.textContent !== label) statusText.textContent = label;
    lastSeen.textContent = observed_ms ? "Last frame " + timeFormat.format(observed_ms) : "";
    if (start && stop) {
      const active = activeStates.includes(state);
      start.hidden = active;
      stop.hidden = !active;
      stop.elements.run_id.value = run_id || "";
      stop.querySelector("button").disabled = state === "stopping";
    }
    if (has_preview) {
      const query = new URLSearchParams({ run: run_id, stamp: observed_ms });
      const source = camera.dataset.preview + "?" + query;
      if (frame.getAttribute("src") !== source) frame.setAttribute("src", source);
    } else {
      frame.hidden = true;
      frame.removeAttribute("src");
    }
  } catch {
    statusText.textContent = "Camera status unavailable";
    frame.hidden = true;
    frame.removeAttribute("src");
  }
  window.setTimeout(refreshCamera, 350);
}

refreshCamera();
