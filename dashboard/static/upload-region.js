const district = document.querySelector("#upload-district");
const region = document.querySelector("#upload-region");
function updateRegions() {
    for (const option of region.options) {
        if (!option.value) continue;
        option.disabled = option.hidden = option.dataset.district !== district.value;
    }
    if (region.selectedOptions[0]?.disabled) region.value = "";
    region.required = district.required || Boolean(district.value);
}
if (district) {
    district.addEventListener("change", updateRegions);
    updateRegions();
}

const video = document.querySelector("#mask-video");
const canvas = document.querySelector("#mask-canvas");
const ctx = canvas.getContext("2d");
const masks = document.querySelector("#upload-masks");
const confirmLabel = document.querySelector("#mask-confirm");
const reviewed = confirmLabel.querySelector("input");
let rectangles = [];
let start = null;
let clipUrl = null;

function redraw(end) {
    if (!video.videoWidth || video.readyState < 2) return;
    canvas.height = Math.max(1, Math.round(canvas.width * video.videoHeight / video.videoWidth));
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "black";
    const areas = end && start ? [...rectangles, [start, end]] : rectangles;
    for (const [[x, y], [u, v]] of areas) {
        ctx.fillRect(x * canvas.width, y * canvas.height, (u - x) * canvas.width, (v - y) * canvas.height);
    }
}
function updateMasks() {
    masks.value = JSON.stringify(rectangles.map(([[x,y],[u,v]]) => [[x,y],[u,y],[u,v],[x,v]]));
    reviewed.checked = false;
    reviewed.required = rectangles.length > 0;
    confirmLabel.hidden = !reviewed.required;
    document.querySelector("#mask-count").textContent = rectangles.length + " / 16 areas";
    redraw();
}
document.querySelector("#file").addEventListener("change", event => {
    const approval = document.querySelector("[name=private_photo_reviewed]");
    if (approval) approval.checked = false;
    video.removeAttribute("src");
    video.load();
    if (clipUrl) URL.revokeObjectURL(clipUrl);
    clipUrl = event.target.files[0] ? URL.createObjectURL(event.target.files[0]) : null;
    start = null;
    rectangles = [];
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (clipUrl) video.src = clipUrl;
    updateMasks();
});
for (const event of ["loadeddata", "seeked", "timeupdate", "pause"]) {
    video.addEventListener(event, () => redraw());
}
function point(event) {
    const box = canvas.getBoundingClientRect();
    const clamp = value => Math.max(0, Math.min(1, value));
    return [clamp((event.clientX - box.left) / box.width), clamp((event.clientY - box.top) / box.height)];
}
canvas.addEventListener("pointerdown", event => {
    if (!event.isPrimary || video.readyState < 2 || rectangles.length >= 16) return;
    video.pause();
    start = point(event);
    canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", event => {
    if (start && event.isPrimary) redraw(point(event));
});
canvas.addEventListener("pointerup", event => {
    if (!start || !event.isPrimary) return;
    const end = point(event);
    if (Math.abs(end[0]-start[0]) > .005 && Math.abs(end[1]-start[1]) > .005) {
        rectangles.push([start, end]);
    }
    start = null;
    updateMasks();
});
canvas.addEventListener("pointercancel", () => { start = null; redraw(); });
document.querySelector("#mask-clear").addEventListener("click", () => {
    rectangles = [];
    updateMasks();
});
