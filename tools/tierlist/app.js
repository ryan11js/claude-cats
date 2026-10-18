// The tier list maker: board, pool, inspector and preview, each in a WM window.
"use strict";

const $ = s => document.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) e.append(k.nodeType ? k : document.createTextNode(k));
  return e;
};
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const typing = () => /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;

const FORMS = ["normal", "evolved", "true", "ultra"];
const RARITIES = [["Normal", "Normal"], ["Special", "Special"], ["Rare", "Rare"], ["Super Rare", "Super Rare"], ["Uber Rare", "Uber"], ["Legend Rare", "Legend"]];
const SECTION_NAMES = { menu: "Non-Uber", extra: "Other", base: "Base sets", collab: "Collabs", seasonal: "Seasonal", misc: "Fests & misc", other: "Other pools" };

let CAT, UNITS = new Map(), DATA = null, SLUG = null, SEL = null, DRAG = null;
const PER_FORM = new Set();   // units switched to per-form text that have none written yet
const POOL_FORM = new Map();  // unit id -> form picked from the pool's right-click menu
const filt = { q: "", rar: new Set(), cat: "", ban: "", hidePlaced: false };

// Per-viewer conveniences, so localStorage is fine (and optional).
const prefs = { form: "highest", zoom: 0.8, fit: false, poolZoom: 0.62 };
try { Object.assign(prefs, JSON.parse(localStorage.getItem("tierlist.prefs") || "{}")); } catch (e) {}
function savePrefs() { try { localStorage.setItem("tierlist.prefs", JSON.stringify(prefs)); } catch (e) {} }

// ---------- rules shared with core.py ----------
function unitOf(item) { return UNITS.get(item.unit_id); }
function formOf(unit, form) { return unit.forms.find(f => f.form === form) || unit.forms[0]; }
function iconUrl(unit, form) { const f = formOf(unit, form); return f && f.icon ? `/icon/${f.icon}.png` : ""; }
function autoTag(item, unit) {
  if (item.form === "ultra") return "(UF)";
  if (item.talents) return unit.has_ultra_talent ? "(UT)" : "(TL)";
  if (item.form === "true" && unit.display_form !== "true") return "(T)";
  return "";
}
function itemTag(item, unit) { return item.tag === null || item.tag === undefined ? autoTag(item, unit) : item.tag; }
function isDimmed(item, unit) {
  if (item.dim !== null && item.dim !== undefined) return !!item.dim;
  return !!(unit.has_ultra_form || unit.has_ultra_talent) && item.form !== "ultra" && !item.talents;
}
function unitName(uid) { return (DATA.units[String(uid)] || {}).name || (UNITS.get(uid) || {}).name || `#${uid}`; }
function itemLabel(item) { const u = unitOf(item); const t = itemTag(item, u); return t ? `${unitName(item.unit_id)} ${t}` : unitName(item.unit_id); }
function colorKey(label) { const k = label.trim().replace(/[+-]+$/, "").toLowerCase(); return k in CAT.tier_colors ? k : ""; }
function tierBg(tier) {
  let c = tier.color || colorKey(tier.label);
  if (typeof c === "string" && c.startsWith("#")) return c;
  c = CAT.tier_colors[c];
  if (!c) return "#BFBFBF";
  return Array.isArray(c) ? `linear-gradient(90deg, ${c[0]} 0%, ${c[1]} 50%, ${c[0]} 100%)` : c;
}
// The form a unit takes when dropped from the pool.
function defaultForm(u) {
  if (POOL_FORM.has(u.id)) return POOL_FORM.get(u.id);
  if (prefs.form === "first") return u.display_form;
  const forms = u.forms.filter(f => prefs.form === "ultra" || f.form !== "ultra");
  const best = forms.length ? forms[forms.length - 1].form : u.display_form;
  // Ancient Eggs show their own art from the true form on; never drop below that.
  return FORMS.indexOf(best) < FORMS.indexOf(u.display_form) ? u.display_form : best;
}
function newId() { return "p" + Math.random().toString(16).slice(2, 10); }
function findItem(id) {
  for (const [ti, t] of DATA.tiers.entries()) {
    const ii = t.items.findIndex(i => i.id === id);
    if (ii >= 0) return { ti, ii, item: t.items[ii] };
  }
  return null;
}
function placedCounts() {
  const m = new Map();
  for (const t of DATA.tiers) for (const i of t.items) m.set(i.unit_id, (m.get(i.unit_id) || 0) + 1);
  return m;
}
function setForm(item, form) { item.form = form; if (form === "ultra") item.talents = false; }

// ---------- history, saving ----------
const hist = { undo: [], redo: [], last: null, key: null, t: 0 };
function resetHistory() { hist.undo = []; hist.redo = []; hist.last = JSON.stringify(DATA); hist.key = null; updateUndo(); }
function record(coalesce) {
  const now = JSON.stringify(DATA);
  if (now === hist.last) return;
  const merge = coalesce && hist.key === coalesce && Date.now() - hist.t < 1500;
  if (!merge) { hist.undo.push(hist.last); if (hist.undo.length > 300) hist.undo.shift(); }
  hist.redo = []; hist.last = now; hist.key = coalesce || null; hist.t = Date.now();
  updateUndo();
}
function travel(from, to) {
  if (!DATA || !from.length) return;
  to.push(hist.last);
  hist.last = from.pop(); hist.key = null;
  DATA = JSON.parse(hist.last);
  if (SEL && !findItem(SEL)) SEL = null;
  syncBoardTools();
  renderAll();
  updateUndo();
  queueSave();
}
const undo = () => travel(hist.undo, hist.redo), redo = () => travel(hist.redo, hist.undo);
function updateUndo() { $("#undoBtn").disabled = !hist.undo.length; $("#redoBtn").disabled = !hist.redo.length; }

let saveTimer = null;
function status(s) { $("#status").textContent = s; }
function queueSave() { status("unsaved…"); clearTimeout(saveTimer); saveTimer = setTimeout(save, 600); }
function changed({ board = true, pool = false, details = false, coalesce = null } = {}) {
  if (board) renderBoard();
  if (pool) renderPool();
  if (details) renderDetails();
  record(coalesce);
  queueSave();
}
async function save() {
  if (!SLUG) return;
  try {
    const r = await fetch(`/list/${SLUG}`, { method: "POST", body: JSON.stringify({ data: DATA }) });
    const j = await r.json();
    status(j.ok ? "saved" : `save failed: ${j.error}`);
  } catch (e) { status("save failed: is serve.py running?"); }
}
function renderAll() { renderBoard(); renderPool(); renderDetails(); }

// ---------- board ----------
function renderBoard() {
  const board = $("#board");
  board.textContent = "";
  if (!DATA) { board.append(el("div", { class: "board-empty" }, "Pick a tier list at the top, or make a new one.")); return; }
  const grid = el("div", { class: "grid" });
  DATA.tiers.forEach((t, ti) => {
    const label = el("div", { class: "label", title: "Right-click for tier options, double-click to rename",
      oncontextmenu: e => tierMenu(e, ti), ondblclick: () => renameTier(ti, label) }, t.label);
    label.style.background = tierBg(t);
    label.addEventListener("dragover", e => { if (!DRAG) return; e.preventDefault(); label.classList.add("drop"); });
    label.addEventListener("dragleave", () => label.classList.remove("drop"));
    label.addEventListener("drop", e => { label.classList.remove("drop"); dropAt(e, ti, DATA.tiers[ti].items.length); });
    const items = el("div", { class: "items", "data-t": ti });
    for (const item of t.items) {
      const u = unitOf(item);
      if (!u) continue;
      const box = el("div", { class: "item", draggable: "true", "data-id": item.id, title: itemLabel(item) },
        el("img", { class: "icon", src: iconUrl(u, item.form), draggable: "false", alt: "", onerror: e => e.target.style.background = "#555" }));
      if (isDimmed(item, u)) box.classList.add("dim");
      if (item.id === SEL) box.classList.add("sel");
      if (item.standing > 0) box.append(el("img", { class: "badge b-plus", src: "/asset/plus.png" }));
      if (item.standing < 0) box.append(el("img", { class: "badge b-minus", src: "/asset/minus.png" }));
      if (item.talents && item.form !== "ultra") box.append(el("img", { class: "badge b-tal", src: "/asset/talent.png" }));
      box.addEventListener("dragstart", e => startDrag(e, { kind: "board", id: item.id }, box));
      box.addEventListener("click", () => select(item.id));
      box.addEventListener("contextmenu", e => itemMenu(e, item.id));
      items.append(box);
    }
    items.addEventListener("dragover", e => overTier(e, items));
    items.addEventListener("drop", e => dropTier(e, items));
    grid.append(el("div", { class: "tier" }, label, items));
  });

  const h1 = el("h1", { class: DATA.title ? "" : "placeholder", title: "Click to edit the title" }, DATA.title || "Untitled tier list");
  h1.addEventListener("click", () => editTitle(h1));
  const lines = el("div", { class: "lines" + (textW() ? " wrap" : "") });
  const sep = DATA.list_sep ?? ": ";
  for (const t of DATA.tiers) {
    const names = t.items.filter(i => UNITS.has(i.unit_id)).map(itemLabel);
    // Each name stays whole; a long tier wraps between names with a hanging indent.
    const toks = names.length ? names.map((n, i) => el("span", {}, i < names.length - 1 ? n + "," : n)) : [el("span", {}, "n/a")];
    const namesEl = el("span", { class: "names" });
    toks.forEach((s, i) => { if (i) namesEl.append(" "); namesEl.append(s); });
    lines.append(el("div", { class: "ln" }, el("span", { class: "pre" }, `${t.label}${sep}`), namesEl));
  }
  if (textW()) lines.style.width = `calc(${textW()}px * var(--z))`;
  const side = el("div", { class: "side" }, h1, lines);
  board.append(grid, side, splitter(side, grid, lines, h1));
  document.documentElement.style.setProperty("--per", perRow());
  if (prefs.fit) requestAnimationFrame(fit);
}
const perRow = () => (DATA && DATA.layout && DATA.layout.per_row) || CAT.layout.per_row;
const textW = () => (DATA && DATA.layout && DATA.layout.text_w) || null;
const zoom = () => +getComputedStyle(document.documentElement).getPropertyValue("--z") || prefs.zoom;

// The bar on the board's right edge sets how wide the tier lines may run.
// render.py wraps the same way, so the PNG matches what you see.
function splitter(side, grid, lines, h1) {
  const readout = el("div", { class: "readout" });
  const bar = el("div", { class: "splitter", title: "Drag to wrap the tier lines. Double-click for one line per tier." },
    el("div", { class: "grip" }), readout);
  const describe = () => {
    const z = zoom(), b = $("#board");
    const w = Math.round(b.offsetWidth / z), h = Math.round(b.offsetHeight / z);
    const tw = textW();
    readout.textContent = "";
    readout.append(tw ? `Text ${tw} px` : "Text: one line per tier", ` · image ${w}×${h} (${(w / h).toFixed(2)}:1)`);
    if (bar.balanced && tw === bar.balanced) readout.append(" · ", el("b", {}, "balanced"));
  };
  bar.addEventListener("pointerenter", describe);
  bar.addEventListener("dblclick", () => { if (DATA.layout.text_w) { delete DATA.layout.text_w; changed({ coalesce: "textw" }); } });
  bar.addEventListener("pointerdown", e => {
    if (e.button !== 0) return;
    e.preventDefault();
    bar.setPointerCapture(e.pointerId);
    bar.classList.add("on");
    const z = zoom();
    const natural = w => { lines.style.width = w ? `${w * z}px` : ""; lines.classList.toggle("wrap", !!w); };
    // Narrowest the text may get: the title, which never wraps.
    const minW = Math.ceil(Math.max(h1.scrollWidth / z, 160));
    natural(null);
    const autoW = Math.ceil(lines.scrollWidth / z) + 1;
    // "Balanced": the narrowest width whose text is no taller than the grid.
    bar.balanced = null;
    const gridH = grid.offsetHeight;
    const fits = w => { natural(w); return side.offsetHeight <= gridH; };
    if (autoW > minW && fits(autoW) && !fits(minW)) {
      let lo = minW, hi = autoW;
      while (hi - lo > 2) { const mid = (lo + hi) >> 1; if (fits(mid)) hi = mid; else lo = mid; }
      bar.balanced = hi;
    }
    natural(textW());
    const left = lines.getBoundingClientRect().left;
    const move = ev => {
      let w = Math.round((ev.clientX - left) / z - 60);   // 60 = the panel's right margin
      if (bar.balanced && !ev.altKey && Math.abs(w - bar.balanced) <= 14 / z) w = bar.balanced;
      w = clamp(w, minW, autoW);
      if (w >= autoW - 1) delete DATA.layout.text_w; else DATA.layout.text_w = w;
      natural(textW());
      describe();
    };
    const up = () => {
      bar.removeEventListener("pointermove", move);
      bar.removeEventListener("pointerup", up);
      bar.classList.remove("on");
      changed({ coalesce: "textw" });
    };
    bar.addEventListener("pointermove", move);
    bar.addEventListener("pointerup", up);
    describe();
  });
  return bar;
}

function editInline(node, initial, commit) {
  node.textContent = initial;
  node.contentEditable = "plaintext-only";
  node.focus();
  getSelection().selectAllChildren(node);
  let done = false;
  const finish = ok => {
    if (done) return; done = true;
    node.removeAttribute("contenteditable");
    const v = node.textContent.trim();
    if (ok && v !== initial) commit(v); else renderBoard();
  };
  node.addEventListener("keydown", e => {
    if (e.key === "Enter") { e.preventDefault(); finish(true); }
    if (e.key === "Escape") { e.preventDefault(); finish(false); }
    e.stopPropagation();
  });
  node.addEventListener("blur", () => finish(true), { once: true });
}
function editTitle(h1) {
  if (h1.isContentEditable) return;
  h1.classList.remove("placeholder");
  editInline(h1, DATA.title || "", v => { DATA.title = v; changed(); });
}
function renameTier(ti, node) {
  const t = DATA.tiers[ti];
  node = node || document.querySelectorAll("#board .label")[ti];
  editInline(node, t.label, v => {
    if (!v) return renderBoard();
    const follows = !t.color || t.color === colorKey(t.label);   // colour tracks the label unless set by hand
    t.label = v;
    if (follows) t.color = colorKey(v);
    changed();
  });
}

// ---------- zoom ----------
function setZoom(z, { keepFit = false } = {}) {
  z = clamp(Math.round(z * 100) / 100, 0.25, 1.6);
  document.documentElement.style.setProperty("--z", z);
  prefs.zoom = z;
  if (!keepFit) prefs.fit = false;
  savePrefs();
  $("#zoomVal").textContent = Math.round(z * 100) + "%";
  $("#fitBtn").classList.toggle("on", prefs.fit);
}
function fit() {
  const b = $("#board"), st = $("#stage");
  if (!b.offsetWidth || !st.clientWidth) return;
  const z = zoom();
  const nw = b.offsetWidth / z, nh = b.offsetHeight / z;
  const target = Math.min((st.clientWidth - 40) / nw, (st.clientHeight - 40) / nh);
  if (Math.abs(target - z) > 0.005) setZoom(target, { keepFit: true });
}
$("#zoomIn").addEventListener("click", () => setZoom(zoom() * 1.1));
$("#zoomOut").addEventListener("click", () => setZoom(zoom() / 1.1));
$("#zoomVal").addEventListener("click", () => setZoom(1));
$("#fitBtn").addEventListener("click", () => { prefs.fit = !prefs.fit; setZoom(zoom(), { keepFit: true }); if (prefs.fit) fit(); });
$("#stage").addEventListener("click", e => {
  if (SEL && !e.target.closest(".item, .label, h1, .splitter")) { SEL = null; renderBoard(); renderDetails(); }
});
$("#stage").addEventListener("wheel", e => {
  if (!e.ctrlKey) return;
  e.preventDefault();
  setZoom(zoom() * (e.deltaY < 0 ? 1.08 : 1 / 1.08));
}, { passive: false });
new ResizeObserver(() => { if (prefs.fit) fit(); }).observe($("#stage"));

function syncBoardTools() {
  $("#perVal").textContent = perRow();
}
$("#perDown").addEventListener("click", () => { if (!DATA) return; DATA.layout.per_row = Math.max(1, perRow() - 1); syncBoardTools(); changed({ coalesce: "per" }); });
$("#perUp").addEventListener("click", () => { if (!DATA) return; DATA.layout.per_row = Math.min(20, perRow() + 1); syncBoardTools(); changed({ coalesce: "per" }); });
$("#boardSettings").addEventListener("click", e => {
  if (!DATA) return;
  openMenuAt(e.currentTarget, m => {
    m.append(el("div", { class: "t" }, "List settings"));
    const title = el("input", { value: DATA.title || "" });
    title.addEventListener("input", () => { DATA.title = title.value; changed({ coalesce: "title" }); });
    m.append(el("label", {}, "Title", title));
    m.append(el("div", { class: "h" }, "Tier line style"));
    m.append(segRow([[": ", "S: Name"], [" - ", "S - Name"]], DATA.list_sep ?? ": ", v => { DATA.list_sep = v; changed(); }));
    m.append(el("div", { class: "h" }, "Text width"));
    m.append(el("div", { class: "row" }, el("span", { class: "muted", style: "flex:2;padding:3px 0" },
      textW() ? `${textW()} px, wrapped` : "One line per tier"),
      el("button", { disabled: !textW(), onclick: () => { delete DATA.layout.text_w; changed(); closeMenu(); } }, "Reset")));
    m.append(el("div", { class: "row muted", style: "font-size:12px" }, "Drag the bar on the board's right edge to wrap long tiers."));
  });
});

// ---------- selection and keyboard editing ----------
function select(id) { SEL = id; renderBoard(); renderDetails(); }
function moveItem(id, ti, idx) {
  const f = findItem(id); if (!f) return;
  DATA.tiers[f.ti].items.splice(f.ii, 1);
  const items = DATA.tiers[ti].items;
  items.splice(clamp(idx, 0, items.length), 0, f.item);
  changed({ details: true });
}
document.addEventListener("keydown", e => {
  if (e.key === "Escape") closeMenu();
  if (typing()) return;
  const k = e.key, mod = e.ctrlKey || e.metaKey;
  if (mod && !e.altKey && k.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
  if (mod && !e.altKey && k.toLowerCase() === "y") { e.preventDefault(); redo(); return; }
  if (k === "/" && !mod) { e.preventDefault(); if (!WM.isOpen("w-pool")) WM.focus("w-pool"); $("#q").focus(); $("#q").select(); return; }
  if (!DATA || !SEL || e.altKey) return;
  const f = findItem(SEL); if (!f) return;
  const item = f.item, u = unitOf(item);
  if (mod && k.toLowerCase() === "d") { e.preventDefault(); duplicate(f); return; }
  if (mod) return;
  if (k === "Delete" || k === "Backspace") { e.preventDefault(); removeItem(SEL); }
  else if (k === "Escape") { SEL = null; renderBoard(); renderDetails(); }
  else if (/^[1-9]$/.test(k) && +k <= DATA.tiers.length) moveItem(SEL, +k - 1, Infinity);
  else if (k === "ArrowLeft") { e.preventDefault(); moveItem(SEL, f.ti, f.ii - 1); }
  else if (k === "ArrowRight") { e.preventDefault(); moveItem(SEL, f.ti, f.ii + 1); }
  else if (k === "ArrowUp" && f.ti > 0) { e.preventDefault(); moveItem(SEL, f.ti - 1, f.ii); }
  else if (k === "ArrowDown" && f.ti < DATA.tiers.length - 1) { e.preventDefault(); moveItem(SEL, f.ti + 1, f.ii); }
  else if (k === "+" || k === "=") { item.standing = item.standing > 0 ? 0 : 1; changed({ details: true }); }
  else if (k === "-" || k === "_") { item.standing = item.standing < 0 ? 0 : -1; changed({ details: true }); }
  else if (k.toLowerCase() === "t" && u.has_talents && item.form !== "ultra") { item.talents = !item.talents; changed({ details: true }); }
  else if (k.toLowerCase() === "f" && u.forms.length > 1) {
    const i = u.forms.findIndex(x => x.form === item.form), n = u.forms.length;
    setForm(item, u.forms[(i + (e.shiftKey ? n - 1 : 1)) % n].form); changed({ details: true });
  }
  else if (k.toLowerCase() === "d") { const cyc = [null, true, false]; item.dim = cyc[(cyc.indexOf(item.dim ?? null) + 1) % 3]; changed({ details: true }); }
  else if (k === "Enter") { e.preventDefault(); WM.focus("w-inspector"); const t = $("#details textarea"); if (t) t.focus(); }
});

// ---------- drag and drop ----------
let ph = null;
function startDrag(e, src, node) {
  DRAG = src;
  closeMenu();
  e.dataTransfer.effectAllowed = "copyMove";
  e.dataTransfer.setData("text/plain", src.kind === "pool" ? `unit:${src.unit}` : `item:${src.id}`);
  if (node && src.kind === "board") setTimeout(() => node.classList.add("dragging"), 0);
}
function placeholder() { if (!ph) ph = el("div", { class: "ph" }); return ph; }
const liveItems = c => [...c.children].filter(x => x.classList.contains("item") && !x.classList.contains("dragging"));
function dropIndex(container, x, y) {
  const kids = liveItems(container);
  for (let i = 0; i < kids.length; i++) {
    const r = kids[i].getBoundingClientRect();
    if (y < r.top) return i;
    if (y <= r.bottom && x < r.left + r.width / 2) return i;
  }
  return kids.length;
}
function overTier(e, container) {
  if (!DRAG) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = DRAG.kind === "pool" ? "copy" : "move";
  const idx = dropIndex(container, e.clientX, e.clientY);
  const p = placeholder();
  if (p.parentNode === container && p.dataset.idx === String(idx)) return;
  p.dataset.idx = idx;
  container.insertBefore(p, liveItems(container)[idx] || null);
}
function dropTier(e, container) {
  if (!DRAG) return;
  const p = placeholder();
  const idx = p.parentNode === container ? +p.dataset.idx : dropIndex(container, e.clientX, e.clientY);
  dropAt(e, +container.dataset.t, idx);
}
function dropAt(e, ti, idx) {
  if (!DRAG) return;
  e.preventDefault();
  if (DRAG.kind === "pool") {
    const item = placeUnit(UNITS.get(DRAG.unit), ti, idx);
    endDrag();
    SEL = item.id;
    changed({ pool: true, details: true });
  } else {
    const f = findItem(DRAG.id);
    endDrag();
    if (f) {
      DATA.tiers[f.ti].items.splice(f.ii, 1);
      DATA.tiers[ti].items.splice(Math.min(idx, DATA.tiers[ti].items.length), 0, f.item);
      changed({ details: true });
    }
  }
}
function placeUnit(u, ti, idx) {
  const item = { id: newId(), unit_id: u.id, form: defaultForm(u), talents: false, standing: 0, dim: null, tag: null };
  DATA.tiers[ti].items.splice(idx, 0, item);
  return item;
}
function endDrag() {
  DRAG = null;
  if (ph && ph.parentNode) ph.remove();
  document.querySelectorAll(".dragging").forEach(n => n.classList.remove("dragging"));
  document.querySelectorAll(".label.drop").forEach(n => n.classList.remove("drop"));
  $("#poolBody").classList.remove("drop");
}
document.addEventListener("dragend", endDrag);
document.addEventListener("dragover", e => e.preventDefault());   // a stray drop must not open the image
document.addEventListener("drop", e => e.preventDefault());
const poolBody = $("#poolBody");
poolBody.addEventListener("dragover", e => {
  if (!DRAG || DRAG.kind !== "board") return;
  e.preventDefault(); e.dataTransfer.dropEffect = "move";
  poolBody.classList.add("drop");
  if (ph && ph.parentNode) ph.remove();
});
poolBody.addEventListener("dragleave", e => { if (!poolBody.contains(e.relatedTarget)) poolBody.classList.remove("drop"); });
poolBody.addEventListener("drop", e => {
  if (!DRAG || DRAG.kind !== "board") return;
  e.preventDefault();
  const id = DRAG.id;
  endDrag();
  removeItem(id);
});
function removeItem(id) {
  const f = findItem(id);
  if (!f) return;
  DATA.tiers[f.ti].items.splice(f.ii, 1);
  if (SEL === id) SEL = null;
  changed({ pool: true, details: true });
}
function duplicate(f) {
  const copy = { ...f.item, id: newId() };
  DATA.tiers[f.ti].items.splice(f.ii + 1, 0, copy);
  SEL = copy.id;
  changed({ pool: true, details: true });
}

// ---------- menus ----------
const ctx = $("#ctx");
function showMenu(x, y, build) {
  ctx.textContent = "";
  build(ctx);
  ctx.style.display = "block";
  ctx.style.left = "0px"; ctx.style.top = "0px";
  const r = ctx.getBoundingClientRect();
  ctx.style.left = Math.max(8, Math.min(x, innerWidth - r.width - 8)) + "px";
  ctx.style.top = Math.max(8, Math.min(y, innerHeight - r.height - 8)) + "px";
}
function openMenu(e, build) { e.preventDefault(); showMenu(e.clientX, e.clientY, build); }
function openMenuAt(anchor, build) {
  const r = anchor.getBoundingClientRect();
  if (ctx.style.display === "block" && ctx.anchor === anchor) { closeMenu(); return; }
  showMenu(r.right - 240, r.bottom + 4, build);
  ctx.anchor = anchor;
}
function closeMenu() { ctx.style.display = "none"; ctx.anchor = null; }
document.addEventListener("pointerdown", e => { if (!ctx.contains(e.target) && !(ctx.anchor && ctx.anchor.contains(e.target))) closeMenu(); });
addEventListener("blur", closeMenu);
function opt(label, onClick, { on = false, disabled = false, img = null, title = null, kb = null } = {}) {
  return el("div", { class: "opt" + (disabled ? " off" : ""), title, onclick: () => { closeMenu(); onClick(); } },
    el("span", { class: "mark" }, on ? "●" : ""), img ? el("img", { src: img }) : null, el("span", {}, label), kb ? el("span", { class: "kb" }, kb) : null);
}
function segRow(choices, current, onPick, { close = true } = {}) {
  return el("div", { class: "row" }, choices.map(([v, label, title]) =>
    el("button", { class: v === current ? "on" : "", title, onclick: () => { if (close) closeMenu(); onPick(v); } }, label)));
}
function tierRow(onPick, current = -1) {
  return segRow(DATA.tiers.map((t, i) => [i, t.label, `Tier ${t.label} (key ${i + 1})`]), current, onPick);
}
function itemMenu(e, id) {
  const f = findItem(id); if (!f) return;
  const item = f.item, u = unitOf(item);
  SEL = id; renderBoard(); renderDetails();
  openMenu(e, m => {
    m.append(el("div", { class: "t" }, `${unitName(u.id)} `, el("span", { class: "muted" }, `· ${u.rarity}`)));
    if (u.forms.length > 1) {
      m.append(el("div", { class: "h" }, "Form"));
      for (const fm of u.forms) m.append(opt(`${CAT.form_labels[fm.form]} — ${fm.name}`, () => { setForm(item, fm.form); changed({ details: true }); },
        { on: item.form === fm.form, img: `/icon/${fm.icon}.png` }));
    }
    m.append(el("hr"));
    m.append(opt(u.has_ultra_talent ? "Ultra Talents (UT)" : "Talents (TL)", () => { item.talents = !item.talents; changed({ details: true }); }, {
      on: item.talents, disabled: !u.has_talents || item.form === "ultra", kb: "T",
      title: item.form === "ultra" ? "Ultra Form and talents are exclusive" : (u.has_talents ? null : "This unit has no talents") }));
    m.append(el("div", { class: "h" }, "Standing in tier  (+ / −)"));
    m.append(segRow([[1, "+"], [0, "none"], [-1, "−"]], item.standing || 0, v => { item.standing = v; changed({ details: true }); }));
    m.append(el("div", { class: "h" }, "Dim (uninvested)  (D)"));
    m.append(segRow([[null, "Auto"], [true, "On"], [false, "Off"]], item.dim ?? null, v => { item.dim = v; changed({ details: true }); }));
    m.append(el("div", { class: "h" }, "Move to tier  (1–9)"));
    m.append(tierRow(ti => moveItem(id, ti, Infinity), f.ti));
    m.append(el("hr"));
    m.append(opt("Edit name & description", () => { WM.focus("w-inspector"); const t = $("#details textarea"); if (t) t.focus(); }, { kb: "Enter" }));
    m.append(opt("Duplicate", () => duplicate(findItem(id)), { kb: "Ctrl+D" }));
    m.append(opt("Remove", () => removeItem(id), { kb: "Del" }));
  });
}
function tierMenu(e, ti) {
  const t = DATA.tiers[ti];
  openMenu(e, m => {
    m.append(el("div", { class: "t" }, `Tier ${t.label}`, el("span", { class: "muted" }, ` · ${t.items.length} units`)));
    m.append(opt("Rename", () => renameTier(ti), { kb: "double-click" }));
    m.append(el("div", { class: "h" }, "Colour"));
    const keys = ["", ...Object.keys(CAT.tier_colors)];
    m.append(el("div", { class: "row" }, keys.map(k => {
      const b = el("button", { title: k ? k.toUpperCase() : "match label", class: (t.color || "") === k ? "on" : "",
        onclick: () => { t.color = k || colorKey(t.label); closeMenu(); changed(); } }, k ? k.toUpperCase() : "auto");
      if (k) b.style.background = tierBg({ color: k, label: "" }), b.style.color = "#1a1a1a";
      return b;
    })));
    m.append(el("hr"));
    m.append(opt("Move up", () => { DATA.tiers.splice(ti - 1, 0, DATA.tiers.splice(ti, 1)[0]); changed(); }, { disabled: ti === 0 }));
    m.append(opt("Move down", () => { DATA.tiers.splice(ti + 1, 0, DATA.tiers.splice(ti, 1)[0]); changed(); }, { disabled: ti === DATA.tiers.length - 1 }));
    m.append(opt("Add tier above", () => addTier(ti)));
    m.append(opt("Add tier below", () => addTier(ti + 1)));
    m.append(opt("Sort by name", () => { t.items.sort((a, b) => itemLabel(a).localeCompare(itemLabel(b))); changed(); }, { disabled: t.items.length < 2 }));
    m.append(opt(`Delete tier${t.items.length ? ` (${t.items.length} units go back to the pool)` : ""}`, () => {
      DATA.tiers.splice(ti, 1); changed({ pool: true, details: true });
      if (t.items.length) status(`deleted ${t.label} (Ctrl+Z to undo)`);
    }, { disabled: DATA.tiers.length === 1 }));
  });
}
function addTier(at) {
  DATA.tiers.splice(at, 0, { label: "New", color: "", items: [] });
  changed();
  renameTier(at);
}
function poolMenu(e, u) {
  openMenu(e, m => {
    m.append(el("div", { class: "t" }, u.name, el("span", { class: "muted" }, ` · ${u.rarity} · #${u.id}`)));
    if (u.forms.length > 1) {
      m.append(el("div", { class: "h" }, "Drop this unit as"));
      m.append(opt("Follow the Drop as setting", () => { POOL_FORM.delete(u.id); renderPool(); }, { on: !POOL_FORM.has(u.id) }));
      for (const fm of u.forms) m.append(opt(`${CAT.form_labels[fm.form]} — ${fm.name}`, () => { POOL_FORM.set(u.id, fm.form); renderPool(); },
        { on: POOL_FORM.get(u.id) === fm.form, img: `/icon/${fm.icon}.png` }));
    }
    if (DATA) {
      m.append(el("div", { class: "h" }, "Add to tier"));
      m.append(tierRow(ti => { const it = placeUnit(u, ti, DATA.tiers[ti].items.length); SEL = it.id; changed({ pool: true, details: true }); }));
    }
    if (u.wiki_url) m.append(el("hr"), opt("Open wiki page", () => open(u.wiki_url, "_blank")));
  });
}

// ---------- inspector ----------
function renderDetails() {
  const box = $("#details");
  box.textContent = "";
  if (!DATA) { box.append(el("p", { class: "muted" }, "No tier list open.")); return; }
  const f = SEL && findItem(SEL);
  if (!f) return renderSummary(box);
  const item = f.item, u = unitOf(item), key = String(u.id);
  // Only units with something written get an entry in the file.
  const entry = DATA.units[key] || {};
  const commit = () => {
    for (const k of Object.keys(entry)) {
      const v = entry[k];
      if (v === "" || (typeof v === "object" && v !== null && !Object.keys(v).length)) delete entry[k];
    }
    if (Object.keys(entry).length) DATA.units[key] = entry; else delete DATA.units[key];
  };
  const groups = u.groups.map(g => (CAT.groups.find(x => `${x.kind}:${x.slug}` === g) || {}).name).filter(Boolean);
  const others = DATA.tiers.flatMap(t => t.items.filter(i => i.unit_id === u.id && i.id !== item.id).map(() => t.label));

  box.append(el("div", { class: "hd" + (isDimmed(item, u) ? " dim" : "") }, el("img", { src: iconUrl(u, item.form), alt: "" }),
    el("div", {}, el("h2", {}, unitName(u.id), " ", el("span", { class: "tag" }, itemTag(item, u))),
      el("div", { class: "meta" }, `#${u.id} · ${u.rarity} · tier ${DATA.tiers[f.ti].label}, #${f.ii + 1}`,
        others.length ? ` · also in ${others.join(", ")}` : "", u.wiki_url ? " · " : "",
        u.wiki_url ? el("a", { href: u.wiki_url, target: "_blank" }, "wiki ↗") : null),
      groups.length ? el("div", { class: "meta" }, groups.join(", ")) : null)));

  if (u.forms.length > 1) {
    box.append(el("div", { class: "sec" }, "Form  (F)"));
    box.append(el("div", { class: "forms" }, u.forms.map(fm => el("button", {
      class: item.form === fm.form ? "on" : "", title: `${CAT.form_labels[fm.form]}: ${fm.name}`,
      onclick: () => { setForm(item, fm.form); changed({ details: true }); } },
      el("img", { src: `/icon/${fm.icon}.png`, alt: "" }), CAT.form_labels[fm.form].replace(" Form", "")))));
  }

  box.append(el("div", { class: "sec" }, "Placement"));
  const talBtn = el("button", { class: "chip" + (item.talents ? " on" : ""), disabled: !u.has_talents || item.form === "ultra",
    title: item.form === "ultra" ? "Ultra Form and talents are exclusive" : (u.has_talents ? "T" : "This unit has no talents"),
    onclick: () => { item.talents = !item.talents; changed({ details: true }); } }, u.has_ultra_talent ? "Ultra Talents (UT)" : "Talents (TL)");
  const seg = (choices, cur, set) => el("span", { class: "seg" }, choices.map(([v, l, t]) =>
    el("button", { class: v === cur ? "on" : "", title: t, onclick: () => { set(v); changed({ details: true }); } }, l)));
  box.append(el("div", { class: "ctrls" },
    el("span", {}, "Talents"), el("div", {}, talBtn),
    el("span", {}, "Standing"), el("div", {}, seg([[1, "+", "+"], [0, "none"], [-1, "−", "−"]], item.standing || 0, v => item.standing = v)),
    el("span", {}, "Dim"), el("div", {}, seg([[null, "Auto", "Dimmed when an Ultra Form or Ultra Talents exist but are not used"], [true, "On"], [false, "Off"]],
      item.dim ?? null, v => item.dim = v))));

  box.append(el("div", { class: "sec" }, "Text"));
  const nameIn = el("input", { type: "text", value: entry.name || "", placeholder: u.name });
  nameIn.addEventListener("input", () => { if (nameIn.value.trim()) entry.name = nameIn.value; else delete entry.name; commit(); changed({ coalesce: "name" + key }); });
  box.append(el("label", { class: "field" }, el("span", {}, "Name on the list (every placement of this unit)"), nameIn));

  const tagIn = el("input", { type: "text", value: item.tag ?? "", placeholder: `auto: ${autoTag(item, u) || "(none)"}` });
  tagIn.addEventListener("input", () => { item.tag = tagIn.value === "" ? null : (tagIn.value.trim() === "-" ? "" : tagIn.value); changed({ coalesce: "tag" + item.id }); });
  box.append(el("label", { class: "field" }, el("span", {}, "Tag for this placement (blank = auto, - = none)"), tagIn));

  const perForm = PER_FORM.has(key) || (typeof entry.description === "object" && entry.description !== null);
  const toggle = el("input", { type: "checkbox", checked: perForm });
  toggle.addEventListener("change", () => {
    if (toggle.checked) PER_FORM.add(key); else PER_FORM.delete(key);
    if (toggle.checked) {
      const text = typeof entry.description === "string" ? entry.description : "";
      entry.description = {}; if (text) entry.description[u.display_form] = text;
    } else {
      const d = entry.description || {};
      entry.description = FORMS.filter(k => d[k]).map(k => `(${CAT.form_labels[k]}): ${d[k]}`).join(" ");
    }
    commit();
    changed({ board: false, details: true });
  });
  if (u.forms.length > 1) box.append(el("label", { class: "check" }, toggle, "Separate description per form (only when forms play differently)"));

  if (perForm) {
    for (const fm of u.forms) {
      const ta = el("textarea", { placeholder: `What the ${CAT.form_labels[fm.form].toLowerCase()} does` });
      ta.value = (entry.description || {})[fm.form] || "";
      ta.addEventListener("input", () => {
        if (typeof entry.description !== "object" || entry.description === null) entry.description = {};
        if (ta.value.trim()) entry.description[fm.form] = ta.value; else delete entry.description[fm.form];
        commit(); changed({ board: false, coalesce: `desc${key}${fm.form}` });
      });
      box.append(el("label", { class: "field" }, el("span", {}, `(${CAT.form_labels[fm.form]}) ${fm.name}`), ta));
    }
  } else {
    const ta = el("textarea", { placeholder: "Judge the unit in its best form (usually True Form)." });
    ta.value = entry.description || "";
    ta.addEventListener("input", () => { entry.description = ta.value; commit(); changed({ board: false, coalesce: "desc" + key }); });
    box.append(el("label", { class: "field" }, el("span", {}, "Description"), ta));
  }
}
function renderSummary(box) {
  const total = DATA.tiers.reduce((n, t) => n + t.items.length, 0);
  const written = new Set(Object.entries(DATA.units).filter(([, v]) => v.description).map(([k]) => +k));
  const placed = new Set(DATA.tiers.flatMap(t => t.items.map(i => i.unit_id)));
  const missing = [...placed].filter(id => !written.has(id)).length;
  box.append(el("h2", {}, DATA.title || SLUG));
  box.append(el("div", { class: "meta" }, `${total} placements · ${placed.size} units · ${missing ? `${missing} without a description` : "every unit described"}`));
  box.append(el("div", { class: "sec" }, "Tiers"));
  box.append(el("div", { class: "summary" }, DATA.tiers.map(t => el("div", {}, el("b", {}, t.label), el("span", { class: "muted" }, `${t.items.length}`)))));
  box.append(el("div", { class: "tip" }, "Click a unit on the board to edit it here. Right-click it for forms. Press ", el("kbd", {}, "?"), " in the top bar for shortcuts."));
}

// ---------- pool ----------
function renderPool() {
  const pool = $("#pool");
  pool.textContent = "";
  const counts = DATA ? placedCounts() : new Map();
  const terms = filt.q.toLowerCase().split(/\s+/).filter(Boolean);
  let n = 0;
  const frag = document.createDocumentFragment();
  for (const u of CAT.units) {
    if (filt.rar.size && !filt.rar.has(u.rarity)) continue;
    if (filt.cat && !u.groups.includes(filt.cat)) continue;
    if (filt.ban && !u.groups.includes(filt.ban)) continue;
    if (terms.length && !terms.every(t => u.search.includes(t))) continue;
    const c = counts.get(u.id) || 0;
    if (filt.hidePlaced && c) continue;
    n++;
    const form = defaultForm(u);
    const box = el("div", { class: "pitem" + (c ? " placed" : ""), draggable: DATA ? "true" : "false",
      title: `${u.name} — ${u.forms.map(f => f.name).join(" / ")} (${u.rarity}, #${u.id})\nDrag onto a tier, or right-click to pick a form or tier.` },
      el("img", { src: iconUrl(u, form), loading: "lazy", draggable: "false", alt: u.name }),
      c ? el("span", { class: "n" }, c) : null,
      POOL_FORM.has(u.id) ? el("span", { class: "ov" }, { normal: "1st", evolved: "EV", true: "TF", ultra: "UF" }[form]) : null);
    box.addEventListener("dragstart", e => startDrag(e, { kind: "pool", unit: u.id }, box));
    box.addEventListener("contextmenu", e => poolMenu(e, u));
    frag.append(box);
  }
  pool.append(frag);
  if (!n) pool.append(el("div", { class: "pool-empty" }, "No units match these filters."));
  $("#count").textContent = `${n} unit${n === 1 ? "" : "s"}`;
}
function buildFilters() {
  const chips = $("#rarities");
  for (const [r, label] of RARITIES) {
    const b = el("button", { class: "chip", "data-r": r, onclick: () => { filt.rar.has(r) ? filt.rar.delete(r) : filt.rar.add(r); b.classList.toggle("on"); renderPool(); } }, label);
    chips.append(b);
  }
  const fill = (sel, kind, empty) => {
    sel.append(el("option", { value: "" }, empty));
    const bySection = new Map();
    for (const g of CAT.groups.filter(g => g.kind === kind)) {
      if (!bySection.has(g.section)) bySection.set(g.section, []);
      bySection.get(g.section).push(g);
    }
    for (const [section, gs] of bySection) {
      sel.append(el("optgroup", { label: SECTION_NAMES[section] || section },
        gs.map(g => el("option", { value: `${kind}:${g.slug}` }, `${g.name} (${g.n})`))));
    }
  };
  fill($("#cat"), "category", "All categories");
  fill($("#ban"), "banner", "All banners");
  $("#cat").addEventListener("change", e => { filt.cat = e.target.value; renderPool(); });
  $("#ban").addEventListener("change", e => { filt.ban = e.target.value; renderPool(); });
  let qt = null;
  $("#q").addEventListener("input", e => { clearTimeout(qt); qt = setTimeout(() => { filt.q = e.target.value; renderPool(); }, 120); });
  $("#q").addEventListener("keydown", e => { if (e.key === "Escape") { e.target.value = ""; filt.q = ""; renderPool(); e.target.blur(); } });
  $("#hidePlaced").addEventListener("click", e => { filt.hidePlaced = !filt.hidePlaced; e.target.classList.toggle("on", filt.hidePlaced); renderPool(); });
  $("#clearFilters").addEventListener("click", () => {
    Object.assign(filt, { q: "", cat: "", ban: "", hidePlaced: false }); filt.rar.clear();
    $("#q").value = ""; $("#cat").value = ""; $("#ban").value = "";
    document.querySelectorAll("#rarities .chip, #hidePlaced").forEach(b => b.classList.remove("on"));
    renderPool();
  });
  const modeBtns = [...document.querySelectorAll("#formMode button")];
  const syncMode = () => modeBtns.forEach(b => b.classList.toggle("on", b.dataset.v === prefs.form));
  modeBtns.forEach(b => b.addEventListener("click", () => { prefs.form = b.dataset.v; savePrefs(); syncMode(); renderPool(); }));
  syncMode();
  $("#poolZoom").value = prefs.poolZoom;
  document.documentElement.style.setProperty("--pz", prefs.poolZoom);
  $("#poolZoom").addEventListener("input", e => { prefs.poolZoom = +e.target.value; document.documentElement.style.setProperty("--pz", e.target.value); savePrefs(); });
}

// ---------- lists ----------
async function refreshLists(select) {
  const lists = await (await fetch("/lists")).json();
  const sel = $("#lists");
  sel.textContent = "";
  if (!lists.length) sel.append(el("option", { value: "" }, "(no tier lists yet)"));
  for (const l of lists) sel.append(el("option", { value: l.slug }, `${l.title} — ${l.slug}`));
  if (select) sel.value = select;
  return lists;
}
async function openList(slug) {
  if (saveTimer && SLUG) { clearTimeout(saveTimer); await save(); }
  if (!slug) { DATA = null; SLUG = null; renderAll(); return; }
  const r = await fetch(`/list/${slug}`);
  if (!r.ok) { status(`could not open ${slug}`); return; }
  DATA = await r.json();
  DATA.units = DATA.units || {};
  DATA.layout = DATA.layout || {};
  SLUG = slug; SEL = null;
  try { localStorage.setItem("tierlist.last", slug); } catch (e) {}
  syncBoardTools();
  renderAll();
  resetHistory();
  status("opened");
}
$("#lists").addEventListener("change", e => openList(e.target.value));
$("#undoBtn").addEventListener("click", undo);
$("#redoBtn").addEventListener("click", redo);
$("#newBtn").addEventListener("click", () => {
  $("#nTitle").value = ""; $("#nSlug").value = "";
  $("#newDlg").showModal();
});
$("#nTitle").addEventListener("input", e => {
  $("#nSlug").value = e.target.value.toLowerCase().replace(/tier list/g, "").trim().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
});
$("#newDlg").addEventListener("close", async () => {
  if ($("#newDlg").returnValue !== "ok") return;
  const body = { title: $("#nTitle").value.trim(), slug: $("#nSlug").value.trim(), preset: $("#nPreset").value };
  const r = await fetch("/new", { method: "POST", body: JSON.stringify(body) });
  const j = await r.json();
  if (!j.ok) { alert(j.error); return; }
  await refreshLists(j.slug);
  openList(j.slug);
});

async function doRender() {
  if (!SLUG) return;
  clearTimeout(saveTimer); await save();
  status("rendering…");
  const r = await fetch(`/render/${SLUG}`, { method: "POST", body: "{}" });
  const j = await r.json();
  if (!j.ok) { status("render failed"); alert(j.error); return; }
  status("rendered");
  const body = $("#pvBody");
  body.textContent = "";
  const img = el("img", { src: `${j.png_url}?t=${Date.now()}`, alt: "Rendered tier list", title: "Click for actual size" });
  img.addEventListener("click", () => img.classList.toggle("full"));
  body.append(img, el("code", {}, `${j.png}\n${j.md}`));
  WM.focus("w-preview");
}
$("#renderBtn").addEventListener("click", doRender);
$("#pvRefresh").addEventListener("click", doRender);

// ---------- layouts ----------
const LAYOUTS = {
  classic: { label: "Board, inspector, pool below", spec: {
    "w-board": { rect: { x: 0, y: 0, w: .72, h: .62 } }, "w-inspector": { rect: { x: .72, y: 0, w: .28, h: .62 } },
    "w-pool": { rect: { x: 0, y: .62, w: 1, h: .38 } }, "w-preview": { rect: { x: .2, y: .1, w: .6, h: .7 }, min: true },
    _order: ["w-preview", "w-pool", "w-inspector", "w-board"] } },
  side: { label: "Board left, pool and inspector right", spec: {
    "w-board": { rect: { x: 0, y: 0, w: .6, h: 1 } }, "w-pool": { rect: { x: .6, y: 0, w: .4, h: .58 } },
    "w-inspector": { rect: { x: .6, y: .58, w: .4, h: .42 } }, "w-preview": { rect: { x: .2, y: .1, w: .6, h: .7 }, min: true } } },
  write: { label: "Writing: board and inspector halves", spec: {
    "w-board": { zone: "left" }, "w-inspector": { zone: "right" },
    "w-pool": { rect: { x: 0, y: .6, w: .5, h: .4 }, min: true }, "w-preview": { rect: { x: .2, y: .1, w: .6, h: .7 }, min: true } } },
  check: { label: "Checking: board and render preview", spec: {
    "w-board": { zone: "left" }, "w-preview": { zone: "right" },
    "w-pool": { rect: { x: 0, y: .6, w: .5, h: .4 }, min: true }, "w-inspector": { rect: { x: .7, y: 0, w: .3, h: .6 }, min: true } } },
  focus: { label: "Board only", spec: {
    "w-board": { zone: "max" }, "w-pool": { rect: { x: 0, y: .62, w: 1, h: .38 }, min: true },
    "w-inspector": { rect: { x: .72, y: 0, w: .28, h: .62 }, min: true }, "w-preview": { rect: { x: .2, y: .1, w: .6, h: .7 }, min: true } } },
};
$("#layoutBtn").addEventListener("click", e => openMenuAt(e.currentTarget, m => {
  m.append(el("div", { class: "h" }, "Layouts"));
  for (const [, l] of Object.entries(LAYOUTS)) m.append(opt(l.label, () => WM.setLayout(l.spec)));
  m.append(el("hr"));
  m.append(el("div", { class: "h" }, "Snap the active window"));
  m.append(segRow([["left", "◧ Left"], ["max", "▣ Full"], ["right", "◨ Right"]], null, z => WM.active && WM.snap(WM.active, z, { withAssist: z !== "max" })));
  m.append(segRow([["tl", "◰"], ["tr", "◳"], ["bl", "◱"], ["br", "◲"]], null, z => WM.active && WM.snap(WM.active, z)));
  m.append(el("div", { class: "row muted", style: "font-size:12px" }, "Or drag a title bar to an edge or corner."));
}));
$("#helpBtn").addEventListener("click", e => openMenuAt(e.currentTarget, m => {
  const keys = (title, rows) => { m.append(el("div", { class: "h" }, title)); m.append(el("div", { class: "keys" }, rows.flatMap(([k, d]) => [el("span", {}, ...k.split(" ").map(x => el("kbd", {}, x))), el("span", {}, d)]))); };
  keys("Selected unit", [["1–9", "move to that tier"], ["← →", "move within the tier"], ["↑ ↓", "tier above / below"],
    ["+ −", "standing in tier"], ["F", "next form (Shift: previous)"], ["T", "talents"], ["D", "dim: auto / on / off"],
    ["Ctrl+D", "duplicate"], ["Del", "remove"], ["Enter", "write the description"], ["Esc", "deselect"]]);
  keys("Anywhere", [["Ctrl+Z", "undo"], ["Ctrl+Y", "redo"], ["/", "search the pool"], ["Ctrl+wheel", "zoom the board"]]);
  keys("Windows", [["Ctrl+Alt+←", "snap left"], ["Ctrl+Alt+→", "snap right"], ["Ctrl+Alt+↑", "maximise, or top quarter"], ["Ctrl+Alt+↓", "restore, bottom quarter, minimise"]]);
  m.append(el("div", { class: "row muted", style: "font-size:12px;display:block" },
    "Drag a title bar to an edge to snap, to the top to maximise. Touching edges resize together; hold Alt to move one alone. Double-click a title bar to maximise."));
}));

// ---------- start ----------
(async function init() {
  WM.init($("#desk"), $("#taskbar"));
  WM.add($("#w-board"), { title: "Board", minW: 380, minH: 220 });
  WM.add($("#w-pool"), { title: "Pool", minW: 320, minH: 170 });
  WM.add($("#w-inspector"), { title: "Inspector", minW: 270, minH: 200 });
  WM.add($("#w-preview"), { title: "Preview", minW: 280, minH: 200 });
  WM.start(LAYOUTS.classic.spec);

  CAT = await (await fetch("/catalog")).json();
  for (const u of CAT.units) UNITS.set(u.id, u);
  const L = CAT.layout, B = CAT.badges, root = document.documentElement.style;
  const px = (k, v) => root.setProperty(k, v + "px");
  px("--iw", CAT.icon_size[0]); px("--ih", CAT.icon_size[1]);
  px("--label-w", L.label_w); px("--row-h", L.row_h); px("--pad", L.pad); px("--gap", L.gap); px("--pad-r", L.pad_r);
  root.setProperty("--per", L.per_row);
  px("--plus-l", B.plus.left); px("--plus-b", B.plus.bottom); px("--plus-s", B.plus.size);
  px("--minus-l", B.minus.left); px("--minus-b", B.minus.bottom); px("--minus-w", B.minus.w);
  px("--tal-r", B.talent.right); px("--tal-b", B.talent.bottom); px("--tal-s", B.talent.size);
  for (const [k, labels] of Object.entries(CAT.presets)) $("#nPreset").append(el("option", { value: k }, labels.join(" ")));
  setZoom(prefs.zoom, { keepFit: true });
  buildFilters();
  const lists = await refreshLists();
  let last = null;
  try { last = localStorage.getItem("tierlist.last"); } catch (e) {}
  const pick = lists.find(l => l.slug === last) ? last : (lists[0] || {}).slug;
  if (pick) { $("#lists").value = pick; await openList(pick); } else renderAll();
})();
