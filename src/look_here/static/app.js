import { warpEye } from "./eye-warp.mjs";

const $ = (id) => document.getElementById(id);
const canvas = $("photo");
const context = canvas.getContext("2d");
const viewport = $("photo-viewport");
const state = { file: null, original: null, result: null, eyes: [], busy: false, loading: false, comparing: false, dragging: -1, cursor: null, resultUrl: null, gazeX: 0, gazeY: 0, appliedGaze: [0, 0], seed: null };
const view = { zoom: 1, pan: false, drag: null };
let eyeDrag = null;
let dragPreview = null;
let undoUrl = null;
let exporting = false;
let activeJob = null;
let activeNumber = null;
let photoUrl = null;

function randomSeed() {
  return crypto.getRandomValues(new Uint32Array(1))[0];
}

function gazeChanged() {
  return state.gazeX !== state.appliedGaze[0] || state.gazeY !== state.appliedGaze[1];
}

function readGaze() {
  state.gazeX = Number($("gaze-x").value);
  state.gazeY = Number($("gaze-y").value);
  update();
}

$("gaze-x").addEventListener("input", readGaze);
$("gaze-y").addEventListener("input", readGaze);
$("link-eyes").addEventListener("change", update);
$("gaze-reset").addEventListener("click", () => {
  $("gaze-x").value = 0;
  $("gaze-y").value = 0;
  readGaze();
});

function layoutPhoto() {
  if (!state.original || !viewport.clientWidth) return;
  const fit = Math.min(viewport.clientWidth / canvas.width, 590 / canvas.height);
  const width = Math.floor(canvas.width * fit), height = Math.floor(canvas.height * fit);
  viewport.style.height = `${height}px`;
  canvas.style.width = `${width * view.zoom}px`;
  canvas.style.height = `${height * view.zoom}px`;
}

function updateViewTools() {
  const locked = state.busy || state.loading || Boolean(eyeDrag) || exporting;
  $("zoom-level").value = `${Math.round(view.zoom * 100)}%`;
  $("zoom-out").disabled = locked || view.zoom === 1;
  $("zoom-in").disabled = locked || view.zoom === 8;
  $("zoom-fit").disabled = locked || view.zoom === 1;
  $("pan").disabled = locked;
  $("pan").setAttribute("aria-pressed", String(view.pan));
  canvas.classList.toggle("pan-mode", view.pan);
}

function setZoom(zoom, anchor = null) {
  if (!state.original || state.busy || state.loading || eyeDrag || exporting) return;
  const frame = viewport.getBoundingClientRect();
  const center = anchor ?? { x: frame.left + viewport.clientWidth / 2, y: frame.top + viewport.clientHeight / 2 };
  const before = canvas.getBoundingClientRect();
  const point = { x: (center.x - before.left) / before.width, y: (center.y - before.top) / before.height };
  view.zoom = Math.max(1, Math.min(8, zoom));
  layoutPhoto();
  const after = canvas.getBoundingClientRect();
  viewport.scrollBy(after.left + point.x * after.width - center.x, after.top + point.y * after.height - center.y);
  updateViewTools();
}

new ResizeObserver(layoutPhoto).observe($("photo-stage"));
$("zoom-in").addEventListener("click", () => setZoom(view.zoom * 1.5));
$("zoom-out").addEventListener("click", () => setZoom(view.zoom / 1.5));
$("zoom-fit").addEventListener("click", () => setZoom(1));
$("pan").addEventListener("click", () => { view.pan = !view.pan; state.cursor = null; updateViewTools(); draw(); });
viewport.addEventListener("wheel", (event) => {
  if (!event.ctrlKey || state.busy || state.loading) return;
  event.preventDefault();
  setZoom(view.zoom * Math.exp(-event.deltaY * .01), { x: event.clientX, y: event.clientY });
}, { passive: false });

function showError(message = "") {
  $("error").textContent = message;
  $("error").hidden = !message;
}

function draw() {
  if (!state.original) return;
  context.clearRect(0, 0, canvas.width, canvas.height);
  context.drawImage(eyeDrag ? eyeDrag.surface : dragPreview ?? (state.result && !state.comparing ? state.result : state.original), 0, 0, canvas.width, canvas.height);
  if (state.result) return;
  const [a, b] = state.eyes;
  const distance = b ? Math.hypot((a.x - b.x) * canvas.width, (a.y - b.y) * canvas.height) : canvas.width * .13;
  const angle = b ? Math.atan2((b.y - a.y) * canvas.height, (b.x - a.x) * canvas.width) : 0;
  context.lineWidth = Math.max(1.5, canvas.width / 650);
  state.eyes.forEach((eye) => {
    const x = eye.x * canvas.width, y = eye.y * canvas.height;
    context.beginPath();
    context.ellipse(x, y, distance * .31, distance * .19, angle, 0, Math.PI * 2);
    context.fillStyle = "rgba(96, 226, 157, .12)";
    context.fill();
    context.strokeStyle = "#66f3ac";
    context.stroke();
    context.beginPath();
    context.arc(x, y, Math.max(2.5, canvas.width / 280), 0, Math.PI * 2);
    context.fillStyle = "#fff";
    context.fill();
    context.strokeStyle = "#32634c";
    context.stroke();
  });
  if (state.cursor) {
    const x = state.cursor.x * canvas.width, y = state.cursor.y * canvas.height;
    const length = canvas.width / 50;
    context.strokeStyle = "#66f3ac";
    context.beginPath();
    context.moveTo(x - length, y); context.lineTo(x + length, y);
    context.moveTo(x, y - length); context.lineTo(x, y + length);
    context.stroke();
  }
}

function update() {
  const hasPhoto = Boolean(state.original), done = Boolean(state.result);
  const locked = state.busy || state.loading || Boolean(eyeDrag) || exporting;
  $("upload").disabled = locked;
  document.querySelectorAll(".example-button").forEach(button => { button.disabled = locked; });
  $("drop-zone").hidden = hasPhoto;
  $("photo-stage").hidden = !hasPhoto;
  $("view-tools").hidden = !hasPhoto;
  $("actions").hidden = !hasPhoto;
  $("change-photo").hidden = !hasPhoto;
  $("change-photo").disabled = locked;
  $("working").hidden = !state.busy;
  canvas.setAttribute("aria-busy", String(state.busy || exporting));
  $("reset").hidden = !state.eyes.length || done;
  $("reset").disabled = state.busy || state.loading;
  $("correct").disabled = state.eyes.length !== 2 || locked;
  $("correct").textContent = state.busy ? "Correcting…" : done ? gazeChanged() ? "Update gaze" : "Try again" : "Look at camera";
  $("correct").className = done ? "secondary-button" : "primary-button";
  $("download").hidden = !done || locked;
  $("compare").hidden = !done;
  $("compare").disabled = locked;
  $("undo-drag").hidden = !undoUrl;
  $("undo-drag").disabled = locked;
  $("compare").textContent = state.comparing ? "Show correction" : "Show original";
  $("compare").setAttribute("aria-pressed", String(state.comparing));
  $("fine-tune").hidden = !done;
  $("gaze-controls").disabled = locked;
  $("gaze-x-value").value = state.gazeX === 0 ? "Centered" : `${Math.round(Math.abs(state.gazeX) * 100)} steps ${state.gazeX < 0 ? "left" : "right"}`;
  $("gaze-y-value").value = state.gazeY === 0 ? "Centered" : `${Math.round(Math.abs(state.gazeY) * 100)} steps ${state.gazeY < 0 ? "up" : "down"}`;
  $("selection-count").hidden = done;
  $("selection-count").textContent = `${state.eyes.length} of 2 eyes selected`;
  $("instruction").textContent = state.busy ? "One moment. Your original is kept safe." : exporting ? "Preparing your adjusted photo…" : done ? state.comparing ? "Showing the original. Select Show correction to adjust the eyes." : $("link-eyes").checked ? "Drag either eye to nudge both eyes together." : "Hold and drag one eye to adjust it. Release to keep the change." : !hasPhoto ? "Start with a photo you love." : state.eyes.length === 0 ? "Click the center of one eye." : state.eyes.length === 1 ? "Now click the center of the other eye." : "Ready. Drag either marker to adjust.";
  canvas.classList.toggle("has-result", done);
  canvas.setAttribute("aria-label", done ? "Corrected photo. Drag inside an eye to adjust it instantly. Use Undo drag to revert, or Show original to compare." : "Photo editor. Click the center of each eye. You can drag a selection to adjust it.");
  updateViewTools();
  layoutPhoto();
  draw();
}

async function loadExample(example) {
  if (state.busy || state.loading || eyeDrag || exporting) return;
  let file;
  state.loading = true;
  showError();
  update();
  try {
    const response = await fetch(`/static/examples/${encodeURIComponent(example.file)}`);
    if (!response.ok) throw new Error("This example could not be loaded. Please try again.");
    file = new File([await response.blob()], example.file, { type: "image/jpeg" });
  } catch (error) { showError(error.message); }
  finally { state.loading = false; update(); }
  if (!file) return;
  await loadPhoto(file);
  if (state.file !== file) return;
  state.eyes = example.eyes.map(([x, y]) => ({ x, y }));
  update();
  canvas.focus({ preventScroll: true });
}

async function showExamples() {
  try {
    const response = await fetch("/static/examples/examples.json");
    if (!response.ok) return;
    const examples = await response.json();
    for (const example of examples) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "example-button";
      button.setAttribute("aria-label", `Try ${example.label.toLowerCase()}`);
      const photo = document.createElement("img");
      photo.src = `/static/examples/${encodeURIComponent(example.file)}`;
      photo.alt = "";
      photo.width = example.width; photo.height = example.height;
      const label = document.createElement("span");
      label.textContent = example.label;
      button.append(photo, label);
      button.addEventListener("click", () => loadExample(example));
      $("example-list").append(button);
      const credit = document.createElement("li");
      const source = document.createElement("a");
      source.href = example.source; source.target = "_blank"; source.rel = "noopener noreferrer";
      source.textContent = `${example.label} by ${example.author}`;
      const license = document.createElement("a");
      license.href = example.license_url; license.target = "_blank"; license.rel = "noopener noreferrer";
      license.textContent = "CC0";
      credit.append(source, " · ", license);
      $("example-credits").append(credit);
    }
    $("examples").hidden = false;
    update();
  } catch {
    $("examples").hidden = false;
    $("examples").textContent = "Example photos are unavailable. You can still upload a photo.";
  }
}
showExamples();

async function loadPhoto(file) {
  if (!file || state.busy || state.loading || eyeDrag || exporting) return;
  showError();
  if (file.size > 20 * 1024 * 1024) return showError("Choose a photo smaller than 20 MB.");
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) return showError("Choose a JPG, PNG, or WebP photo.");
  const url = URL.createObjectURL(file);
  const image = new Image();
  image.src = url;
  state.loading = true;
  update();
  try {
    await image.decode();
  } catch {
    URL.revokeObjectURL(url);
    return showError("This photo could not be opened. Please try another.");
  } finally {
    state.loading = false;
    update();
  }
  if (image.naturalWidth * image.naturalHeight > 25_000_000) {
    URL.revokeObjectURL(url);
    return showError("Choose a photo with at most 25 megapixels.");
  }
  if (photoUrl) URL.revokeObjectURL(photoUrl);
  if (state.resultUrl) URL.revokeObjectURL(state.resultUrl);
  if (undoUrl) URL.revokeObjectURL(undoUrl);
  undoUrl = null;
  photoUrl = url;
  Object.assign(state, { file, original: image, result: null, resultUrl: null, eyes: [], comparing: false, cursor: null, dragging: -1, gazeX: 0, gazeY: 0, appliedGaze: [0, 0], seed: randomSeed() });
  $("gaze-x").value = 0;
  $("gaze-y").value = 0;
  $("fine-tune").open = false;
  $("link-eyes").checked = true;
  Object.assign(view, { zoom: 1, pan: false, drag: null });
  viewport.scrollTo(0, 0);
  const scale = Math.min(1, 4096 / Math.max(image.naturalWidth, image.naturalHeight));
  canvas.width = Math.round(image.naturalWidth * scale);
  canvas.height = Math.round(image.naturalHeight * scale);
  update();
}

function locate(event) {
  const box = canvas.getBoundingClientRect();
  return { x: Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)), y: Math.max(0, Math.min(1, (event.clientY - box.top) / box.height)) };
}

function putEye(point) {
  if (state.eyes.length < 2) state.eyes.push(point);
  showError();
  update();
}

function beginEyeDrag(event) {
  if (state.comparing) return;
  const point = locate(event);
  const width = state.result.naturalWidth, height = state.result.naturalHeight;
  const [a, b] = state.eyes;
  const distance = Math.hypot((b.x - a.x) * width, (b.y - a.y) * height);
  const angle = Math.atan2((b.y - a.y) * height, (b.x - a.x) * width);
  const hitRx = distance * .31, hitRy = distance * .19;
  // Keep the warp inside the eye opening so eyelids and surrounding skin
  // move less than the iris during a small adjustment.
  const rx = distance * .27, ry = distance * .095;
  const index = state.eyes.findIndex((eye) => {
    const dx = (point.x - eye.x) * width, dy = (point.y - eye.y) * height;
    return Math.hypot((dx * Math.cos(angle) + dy * Math.sin(angle)) / hitRx,
      (-dx * Math.sin(angle) + dy * Math.cos(angle)) / hitRy) < 1;
  });
  if (index < 0) return;
  const extent = Math.ceil(rx + ry);
  const surface = document.createElement("canvas");
  surface.width = width; surface.height = height;
  const painter = surface.getContext("2d", { willReadFrequently: true });
  painter.drawImage(state.result, 0, 0);
  const affected = $("link-eyes").checked ? state.eyes : [state.eyes[index]];
  const regions = affected.map(eye => {
    const left = Math.max(0, Math.floor(eye.x * width) - extent);
    const top = Math.max(0, Math.floor(eye.y * height) - extent);
    const right = Math.min(width, Math.ceil(eye.x * width) + extent);
    const bottom = Math.min(height, Math.ceil(eye.y * height) + extent);
    return { left, top, cx: eye.x * width - left, cy: eye.y * height - top,
      source: painter.getImageData(left, top, right - left, bottom - top) };
  });
  eyeDrag = { surface, painter, regions, rx, ry, angle, pointerId: event.pointerId,
    start: point, dx: 0, dy: 0, moved: false, frame: null };
  canvas.setPointerCapture(event.pointerId);
  update();
}

function moveEye(event) {
  const point = locate(event);
  const drag = eyeDrag;
  drag.dx = Math.max(-drag.rx * .25, Math.min(drag.rx * .25, (point.x - drag.start.x) * drag.surface.width));
  drag.dy = Math.max(-drag.ry * .25, Math.min(drag.ry * .25, (point.y - drag.start.y) * drag.surface.height));
  drag.moved = Math.hypot(drag.dx, drag.dy) > .5;
  if (drag.frame !== null) return;
  drag.frame = requestAnimationFrame(() => {
    drag.frame = null;
    if (eyeDrag !== drag) return;
    paintEyeDrag();
  });
}

function paintEyeDrag() {
  const drag = eyeDrag;
  for (const region of drag.regions) {
    const data = warpEye(region.source, region.cx, region.cy, drag.rx, drag.ry, drag.angle, drag.dx, drag.dy);
    drag.painter.putImageData(new ImageData(data, region.source.width, region.source.height), region.left, region.top);
  }
  draw();
}

async function finishEyeDrag(cancel = false) {
  const drag = eyeDrag;
  if (!drag) return;
  if (drag.frame !== null) cancelAnimationFrame(drag.frame);
  if (cancel || !drag.moved) { eyeDrag = null; update(); return; }
  paintEyeDrag();
  dragPreview = drag.surface;
  eyeDrag = null;
  exporting = true;
  update();
  let url = null;
  try {
    const blob = await new Promise(resolve => drag.surface.toBlob(resolve, "image/png"));
    if (!blob) throw new Error("The adjustment could not be saved. Please try again.");
    url = URL.createObjectURL(blob);
    const image = new Image();
    image.src = url;
    await image.decode();
    if (undoUrl) URL.revokeObjectURL(undoUrl);
    undoUrl = state.resultUrl;
    state.resultUrl = url;
    state.result = image;
    $("download").href = url;
  } catch (error) {
    if (url) URL.revokeObjectURL(url);
    showError(error.message);
  } finally {
    dragPreview = null;
    exporting = false;
    update();
  }
}

$("upload").addEventListener("click", () => $("file-input").click());
$("change-photo").addEventListener("click", () => $("file-input").click());
$("file-input").addEventListener("change", (event) => { loadPhoto(event.target.files[0]); event.target.value = ""; });

for (const name of ["dragenter", "dragover", "dragleave", "drop"]) {
  $("drop-zone").addEventListener(name, (event) => {
    event.preventDefault();
    $("drop-zone").classList.toggle("drag-over", name === "dragenter" || name === "dragover");
    if (name === "drop") loadPhoto(event.dataTransfer.files[0]);
  });
}
// Dropping a file outside the target must not navigate away from the editor.
window.addEventListener("dragover", (event) => event.preventDefault());
window.addEventListener("drop", (event) => event.preventDefault());

canvas.addEventListener("pointerdown", (event) => {
  if (state.busy || state.loading || exporting || eyeDrag || event.button !== 0) return;
  canvas.focus({ preventScroll: true });
  state.cursor = null;
  if (view.pan) {
    view.drag = { x: event.clientX, y: event.clientY, left: viewport.scrollLeft, top: viewport.scrollTop };
    canvas.setPointerCapture(event.pointerId);
    canvas.classList.add("is-panning");
    return;
  }
  if (state.result) { beginEyeDrag(event); return; }
  const point = locate(event);
  const rect = canvas.getBoundingClientRect();
  const hitRadius = Math.min(18, rect.width * .018);
  const index = state.eyes.findIndex((eye) => Math.hypot((eye.x - point.x) * rect.width, (eye.y - point.y) * rect.height) < hitRadius);
  if (index >= 0) state.dragging = index;
  else if (state.eyes.length < 2) { putEye(point); state.dragging = state.eyes.length - 1; }
  if (state.dragging >= 0) canvas.setPointerCapture(event.pointerId);
  draw();
});
canvas.addEventListener("pointermove", (event) => {
  if (eyeDrag) { if (event.pointerId === eyeDrag.pointerId) moveEye(event); return; }
  if (view.drag) {
    viewport.scrollTo(view.drag.left - (event.clientX - view.drag.x), view.drag.top - (event.clientY - view.drag.y));
    return;
  }
  if (state.dragging < 0 || state.busy || state.loading || state.result) return;
  state.eyes[state.dragging] = locate(event);
  draw();
});
canvas.addEventListener("pointerup", event => { if (eyeDrag?.pointerId === event.pointerId) finishEyeDrag(); });
canvas.addEventListener("pointercancel", event => { if (eyeDrag?.pointerId === event.pointerId) finishEyeDrag(true); });
canvas.addEventListener("lostpointercapture", event => { if (eyeDrag?.pointerId === event.pointerId) finishEyeDrag(true); });
for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) {
  canvas.addEventListener(name, () => { state.dragging = -1; view.drag = null; canvas.classList.remove("is-panning"); });
}
canvas.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && eyeDrag) { finishEyeDrag(true); return; }
  if (eyeDrag || exporting) return;
  if (["+", "=", "-", "0"].includes(event.key)) {
    event.preventDefault();
    setZoom(event.key === "0" ? 1 : view.zoom * (event.key === "-" ? 1 / 1.5 : 1.5));
    return;
  }
  if (state.busy || state.loading || state.result) return;
  if (event.key === "Escape") { state.eyes = []; state.cursor = null; showError(); update(); return; }
  if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Enter", " "].includes(event.key)) return;
  event.preventDefault();
  state.cursor ??= { x: state.eyes.length ? .6 : .4, y: .4 };
  const step = event.shiftKey ? .03 : .005;
  if (event.key === "ArrowLeft") state.cursor.x -= step;
  if (event.key === "ArrowRight") state.cursor.x += step;
  if (event.key === "ArrowUp") state.cursor.y -= step;
  if (event.key === "ArrowDown") state.cursor.y += step;
  state.cursor.x = Math.max(0, Math.min(1, state.cursor.x));
  state.cursor.y = Math.max(0, Math.min(1, state.cursor.y));
  if (event.key === "Enter" || event.key === " ") { putEye({ ...state.cursor }); state.cursor = null; }
  draw();
});

$("reset").addEventListener("click", () => { state.eyes = []; state.cursor = null; showError(); update(); });
$("compare").addEventListener("click", () => { state.comparing = !state.comparing; update(); });
$("undo-drag").addEventListener("click", async () => {
  if (!undoUrl || exporting || state.busy) return;
  exporting = true;
  update();
  try {
    const image = new Image();
    image.src = undoUrl;
    await image.decode();
    URL.revokeObjectURL(state.resultUrl);
    state.resultUrl = undoUrl;
    state.result = image;
    undoUrl = null;
    state.comparing = false;
    $("download").href = state.resultUrl;
  } catch (error) { showError(error.message); }
  finally { exporting = false; update(); }
});

$("correct").addEventListener("click", async () => {
  if (state.busy || state.loading || eyeDrag || exporting || state.eyes.length !== 2) return;
  state.busy = true;
  $("job-message").textContent = "Submitting photo…";
  $("job-detail").textContent = "Your correction will appear here.";
  state.cursor = null;
  showError();
  update();
  const form = new FormData();
  const gaze = [state.gazeX, state.gazeY];
  const seed = state.result && !gazeChanged() ? randomSeed() : state.seed;
  form.append("photo", state.file);
  form.append("selection", JSON.stringify({ eyes: state.eyes.map(({ x, y }) => [x, y]), target: gaze.map(value => .5 + value), seed }));
  try {
    let response = await fetch("/api/jobs", { method: "POST", body: form });
    if (!response.ok) {
      const error = await response.json();
      throw new Error(typeof error.detail === "string" ? error.detail : "Correction failed. Please try again.");
    }
    let job = await response.json();
    activeJob = job.id;
    activeNumber = job.number;
    while (true) {
      $("job-message").textContent = job.status === "queued" ? `Waiting · position ${job.position}` : `Correction #${job.number} · ${job.phase}`;
      $("job-detail").textContent = job.status === "queued" ? "The running correction will finish first." : job.phase === "Loading model" ? "First use downloads and loads the model. This can take a few minutes." : job.phase === "Generating" ? `Step ${job.step} of ${job.total}` : "Your original photo is kept safe.";
      $("cancel-job").hidden = job.status !== "queued";
      refreshQueue();
      if (job.status === "done") break;
      if (job.status === "failed") throw new Error(job.error);
      if (job.status === "cancelled") throw new Error("This waiting correction was cancelled. You can submit it again.");
      await new Promise(resolve => setTimeout(resolve, 750));
      response = await fetch(`/api/jobs/${activeJob}`, { cache: "no-store" });
      if (!response.ok) throw new Error("The correction expired or the server restarted. Please submit it again.");
      job = await response.json();
    }
    response = await fetch(`/api/jobs/${activeJob}/result`, { cache: "no-store" });
    if (!response.ok) throw new Error("The corrected photo could not be retrieved. Please try again.");
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const image = new Image();
    image.src = url;
    try { await image.decode(); } catch { URL.revokeObjectURL(url); throw new Error("The corrected photo could not be opened. Please try again."); }
    if (state.resultUrl) URL.revokeObjectURL(state.resultUrl);
    if (undoUrl) URL.revokeObjectURL(undoUrl);
    undoUrl = null;
    state.resultUrl = url;
    state.result = image;
    state.seed = seed;
    state.appliedGaze = gaze;
    state.comparing = false;
    $("download").href = url;
    $("download").download = `${state.file.name.replace(/\.[^.]+$/, "")}-look-here.png`;
  } catch (error) {
    showError(error instanceof TypeError ? "The app disconnected. Check that it is still running, then try again." : error.message);
  } finally {
    activeJob = null;
    activeNumber = null;
    $("cancel-job").hidden = true;
    state.busy = false;
    update();
    refreshQueue();
  }
});

async function refreshQueue() {
  try {
    const response = await fetch("/api/queue", { cache: "no-store" });
    if (!response.ok) return;
    const queue = await response.json();
    $("queue-count").textContent = `${queue.waiting.length} waiting${queue.running ? " · 1 running" : ""}`;
    $("clear-queue").disabled = queue.waiting.length === 0;
    const items = [...(queue.running ? [queue.running] : []), ...queue.waiting, ...queue.recent];
    $("queue-empty").hidden = items.length > 0;
    $("queue-list").replaceChildren();
    for (const item of items) {
      const row = document.createElement("li");
      const title = document.createElement("strong");
      title.textContent = `#${item.number}${item.number === activeNumber ? " · your photo" : ""}`;
      row.append(title);
      if (item.status === "running" && item.phase === "Generating") {
        const progress = document.createElement("progress");
        progress.max = item.total; progress.value = item.step;
        progress.setAttribute("aria-label", `Correction ${item.number} progress`);
        row.append(progress);
      }
      const status = document.createElement("span");
      status.textContent = item.status === "queued" ? `Waiting · position ${item.position}` : item.phase;
      row.append(status);
      $("queue-list").append(row);
    }
  } catch { $("queue-count").textContent = "Connection unavailable"; }
}

$("clear-queue").addEventListener("click", async () => {
  $("clear-queue").disabled = true;
  try {
    const response = await fetch("/api/queue", { method: "DELETE" });
    if (!response.ok) throw new Error("The waiting list could not be cleared.");
    await refreshQueue();
  } catch (error) { showError(error.message); }
});
$("cancel-job").addEventListener("click", async () => {
  if (!activeJob) return;
  $("cancel-job").disabled = true;
  try { await fetch(`/api/jobs/${activeJob}`, { method: "DELETE" }); }
  catch { showError("The waiting correction could not be cancelled. Check your connection."); }
  finally { $("cancel-job").disabled = false; }
});
refreshQueue();
setInterval(refreshQueue, 1500);

fetch("/api/status").then((response) => response.json()).then((status) => { $("setup").hidden = status.installed; }).catch(() => {});
update();
