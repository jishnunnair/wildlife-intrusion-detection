const camera = document.querySelector("#live-camera");
const statusText = document.querySelector("#live-status");
const lastSeen = document.querySelector("#live-last");
const frame = document.querySelector("#live-frame");
const start = document.querySelector("#live-start");
const stop = document.querySelector("#live-stop");
const activeStates = ["connecting", "live", "stale", "reconnecting", "stopping"];
const timeFormat = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "short", timeStyle: "medium", timeZone: "Asia/Kolkata",
});

const messages = {
  idle: "Camera idle. Start a camera to view its live feed.",
  connecting: "Connecting to the camera. Waiting for the first frame.",
  reconnecting: "Connection lost. The station is reconnecting.",
  stale: "Waiting for a fresh camera frame.",
  stopping: "Stopping the camera.",
  stopped: "Camera stopped.",
  failed: "Camera processing failed. Check the source and station logs.",
};
frame.addEventListener("load", () => {
  if (frame.hasAttribute("src")) {
    frame.hidden = false;
    statusText.textContent = "Live";
  }
});
frame.addEventListener("error", () => {
  if (frame.hasAttribute("src")) {
    frame.hidden = true;
    frame.removeAttribute("src");
    statusText.textContent = "Camera preview unavailable. Retrying.";
  }
});

const approval = start?.elements.private_photo_reviewed;
if (approval) start.elements.camera_id.addEventListener("change", () => { approval.checked = false; });

async function refreshCamera() {
  try {
    const response = await fetch(camera.dataset.status, { cache: "no-store" });
    if (response.status === 401) {
      statusText.textContent = "Sign in again to view the camera.";
      frame.hidden = true;
      frame.removeAttribute("src");
      return;
    }
    if (!response.ok) throw new Error("Camera status unavailable");
    const { state, observed_ms, has_preview, run_id } = await response.json();
    const label = messages[state] || (frame.hidden ? "Waiting for a camera frame." : "Live");
    if (statusText.textContent !== label) statusText.textContent = label;
    lastSeen.textContent = observed_ms ? "Last frame " + timeFormat.format(observed_ms) + " IST" : "";
    if (start && stop) {
      const active = activeStates.includes(state);
      if (active) start.reset();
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
