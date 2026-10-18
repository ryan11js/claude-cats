// A small window manager for the tier list maker.
//
// Every panel is a window on the desk: drag it by its title bar, resize it from
// any edge or corner, and it behaves like a desktop OS:
//
//   - drag to the left or right edge to snap to that half, to a corner for a
//     quarter, to the top to maximise; a preview shows where it will land
//   - after a half snap, Snap Assist offers the other windows for the empty half
//   - dragging a snapped or maximised window off restores its earlier size
//   - edges that touch move together when you resize (tiled windows stay tiled),
//     and edges are magnetic near other windows and the desk; hold Alt for neither
//   - double-click a title bar to maximise or restore
//   - Ctrl+Alt+arrows snap the active window, Windows-key style
//
// Rects are kept as fractions of the desk, so a layout survives the browser
// window changing size. The layout is a per-viewer convenience in localStorage.
"use strict";

const WM = (() => {
  const KEY = "tierlist.wm.v1";
  const MAG = 10;        // magnet distance, px
  const EDGE = 8;        // how close the pointer must be to a desk edge to snap
  const CORNER = 0.2;    // share of the desk height that counts as a corner
  const LINK = 3;        // edges this close count as touching
  const ZONES = {
    left: { x: 0, y: 0, w: .5, h: 1 }, right: { x: .5, y: 0, w: .5, h: 1 }, max: { x: 0, y: 0, w: 1, h: 1 },
    tl: { x: 0, y: 0, w: .5, h: .5 }, tr: { x: .5, y: 0, w: .5, h: .5 },
    bl: { x: 0, y: .5, w: .5, h: .5 }, br: { x: .5, y: .5, w: .5, h: .5 },
  };
  const OPPOSITE = { left: "right", right: "left" };

  let desk, ghost, assist, taskbar;
  const wins = new Map();
  let order = [];          // ids, bottom to top
  let active = null;
  const subs = [];

  const W = () => desk.clientWidth, H = () => desk.clientHeight;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const fr = p => ({ x: p.x / W(), y: p.y / H(), w: p.w / W(), h: p.h / H() });
  function px(w) {
    const r = w.rect, dw = W(), dh = H();
    const width = clamp(r.w * dw, Math.min(w.minW, dw), dw), height = clamp(r.h * dh, Math.min(w.minH, dh), dh);
    return { x: r.x * dw, y: r.y * dh, w: width, h: height };
  }
  const visible = () => order.map(id => wins.get(id)).filter(w => !w.min);
  const emit = () => { renderTaskbar(); subs.forEach(f => f()); };

  // ---------- setup ----------
  function init(deskEl, taskbarEl) {
    desk = deskEl; taskbar = taskbarEl;
    ghost = Object.assign(document.createElement("div"), { className: "wm-ghost" });
    assist = Object.assign(document.createElement("div"), { className: "wm-assist" });
    desk.append(ghost, assist);
    new ResizeObserver(() => wins.forEach(apply)).observe(desk);
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", e => { if (!assist.contains(e.target)) hideAssist(); }, true);
  }

  // `section` holds a .wbody and optionally a .tools strip for the title bar.
  function add(section, { title, minW = 260, minH = 150, onFocus = null } = {}) {
    const id = section.id;
    const tb = el("div", "wm-tb");
    const tt = el("span", "wm-title"); tt.textContent = title;
    const tools = section.querySelector(":scope > .tools");
    const bMin = button("wm-btn", "Minimise", "—"), bMax = button("wm-btn", "Maximise (double-click the title bar)", "▢");
    tb.append(tt, tools || el("span", "tools"), bMin, bMax);
    section.prepend(tb);
    for (const d of ["n", "s", "e", "w", "ne", "nw", "se", "sw"]) {
      const h = el("div", "wm-rz " + d);
      h.addEventListener("pointerdown", e => startResize(w, d, e));
      section.append(h);
    }
    const w = { id, title, section, tb, bMax, minW, minH, rect: { x: .1, y: .1, w: .4, h: .4 },
                mode: "free", zone: null, restore: null, prevSnap: null, min: false, onFocus };
    wins.set(id, w); order.push(id);
    section.classList.add("win");
    section.addEventListener("pointerdown", () => focus(id), true);
    tb.addEventListener("pointerdown", e => startMove(w, e));
    tb.addEventListener("dblclick", e => { if (!e.target.closest("button, input, select, label, a, .seg")) toggleMax(id); });
    bMin.addEventListener("click", () => minimise(id));
    bMax.addEventListener("click", () => toggleMax(id));
    return w;
  }
  function el(tag, cls) { const e = document.createElement(tag); if (cls) e.className = cls; return e; }
  function button(cls, title, text) { const b = el("button", cls); b.title = title; b.textContent = text; b.type = "button"; return b; }

  // ---------- drawing ----------
  function apply(w) {
    const s = w.section;
    s.style.display = w.min ? "none" : "";
    if (w.min) return;
    const p = px(w);
    Object.assign(s.style, { left: p.x + "px", top: p.y + "px", width: p.w + "px", height: p.h + "px" });
    s.classList.toggle("max", w.mode === "max");
    s.classList.toggle("snapped", w.mode === "snap");
    w.bMax.textContent = w.mode === "max" ? "❐" : "▢";
    w.bMax.title = w.mode === "max" ? "Restore" : "Maximise (double-click the title bar)";
  }
  function animate(ws) {
    for (const w of ws) w.section.classList.add("wm-anim");
    setTimeout(() => ws.forEach(w => w.section.classList.remove("wm-anim")), 200);
  }
  function restack() {
    order.forEach((id, i) => { wins.get(id).section.style.zIndex = 10 + i; });
    wins.forEach(w => w.section.classList.toggle("active", w.id === active));
  }
  function focus(id) {
    if (!wins.has(id)) return;
    const w = wins.get(id);
    if (w.min) { w.min = false; apply(w); }
    order = order.filter(x => x !== id).concat(id);
    const changed = active !== id;
    active = id;
    restack();
    if (changed) { emit(); if (w.onFocus) w.onFocus(); }
  }

  // ---------- state changes ----------
  function snap(id, zone, { withAssist = false, anim = true } = {}) {
    const w = wins.get(id);
    if (!w || !ZONES[zone]) return;
    if (w.mode === "free") w.restore = { ...w.rect };
    w.prevSnap = zone === "max" && w.mode === "snap" ? { rect: { ...w.rect }, zone: w.zone } : null;
    w.rect = { ...ZONES[zone] };
    w.mode = zone === "max" ? "max" : "snap";
    w.zone = zone;
    w.min = false;
    if (anim) animate([w]);
    apply(w); focus(id); save(); emit();
    if (withAssist && OPPOSITE[zone]) showAssist(id, OPPOSITE[zone]);
  }
  function unsnap(w) {
    if (w.mode === "max" && w.prevSnap) {
      w.rect = w.prevSnap.rect; w.zone = w.prevSnap.zone; w.mode = "snap"; w.prevSnap = null;
    } else {
      w.rect = w.restore ? { ...w.restore } : centred(w);
      w.mode = "free"; w.zone = null; w.restore = null; w.prevSnap = null;
    }
  }
  function centred(w) {
    const r = w.rect;
    return { w: Math.min(r.w, .6), h: Math.min(r.h, .7), x: (1 - Math.min(r.w, .6)) / 2, y: (1 - Math.min(r.h, .7)) / 2 };
  }
  function toggleMax(id) {
    const w = wins.get(id);
    if (w.mode === "max") { unsnap(w); animate([w]); apply(w); save(); emit(); }
    else snap(id, "max");
  }
  function minimise(id) {
    const w = wins.get(id);
    w.min = true; apply(w);
    if (active === id) {
      const top = visible().pop();
      active = null;
      if (top) focus(top.id); else restack();
    }
    save(); emit();
  }
  function toggle(id) {
    const w = wins.get(id);
    if (w.min) focus(id);
    else if (active === id) minimise(id);
    else focus(id);
  }

  // ---------- moving ----------
  function startMove(w, e) {
    if (e.button !== 0 || e.target.closest("button, input, select, label, a, .seg")) return;
    e.preventDefault();
    const d = desk.getBoundingClientRect();
    let start = px(w), cx = e.clientX, cy = e.clientY, moved = false, zone = null;
    const grabY = clamp(cy - d.top - start.y, 4, 26);
    w.tb.setPointerCapture(e.pointerId);
    const move = ev => {
      const dx = ev.clientX - cx, dy = ev.clientY - cy;
      if (!moved && Math.hypot(dx, dy) < 4) return;
      if (!moved) { moved = true; document.body.classList.add("wm-busy"); }
      const pxX = ev.clientX - d.left, pxY = ev.clientY - d.top;
      if (w.mode !== "free") {
        // Tear off: back to the pre-snap size, with the pointer at the same
        // proportion along the title bar.
        const ratio = clamp((pxX - start.x) / start.w, .05, .95);
        w.rect = w.restore ? { ...w.restore } : centred(w);
        w.mode = "free"; w.zone = null; w.restore = null; w.prevSnap = null;
        const p = px(w);
        start = { ...p, x: pxX - ratio * p.w, y: pxY - grabY };
        cx = ev.clientX; cy = ev.clientY;
      }
      let r = { ...start, x: start.x + ev.clientX - cx, y: start.y + ev.clientY - cy };
      if (!ev.altKey) r = magnetMove(r, w);
      r.x = clamp(r.x, -r.w + 120, W() - 120);
      r.y = clamp(r.y, 0, H() - 32);
      w.rect = fr(r); apply(w);
      zone = zoneAt(pxX, pxY);
      showGhost(zone);
    };
    const up = () => {
      w.tb.removeEventListener("pointermove", move);
      w.tb.removeEventListener("pointerup", up);
      w.tb.removeEventListener("pointercancel", up);
      document.body.classList.remove("wm-busy");
      showGhost(null);
      if (zone) snap(w.id, zone, { withAssist: true });
      else if (moved) { save(); emit(); }
    };
    w.tb.addEventListener("pointermove", move);
    w.tb.addEventListener("pointerup", up);
    w.tb.addEventListener("pointercancel", up);
  }
  function zoneAt(x, y) {
    const dw = W(), dh = H();
    const top = y < dh * CORNER, bottom = y > dh * (1 - CORNER);
    if (x <= EDGE) return top ? "tl" : bottom ? "bl" : "left";
    if (x >= dw - EDGE) return top ? "tr" : bottom ? "br" : "right";
    if (y <= EDGE) return "max";
    return null;
  }
  function showGhost(zone) {
    if (!zone) { ghost.classList.remove("on"); return; }
    const z = ZONES[zone];
    Object.assign(ghost.style, { left: z.x * W() + "px", top: z.y * H() + "px", width: z.w * W() + "px", height: z.h * H() + "px" });
    ghost.classList.add("on");
  }
  // Pull the moving rect's edges onto nearby desk and window edges.
  function magnetMove(r, self) {
    const xs = [0, W()], ys = [0, H()];
    for (const o of visible()) {
      if (o === self) continue;
      const p = px(o);
      if (r.y < p.y + p.h + MAG && r.y + r.h > p.y - MAG) xs.push(p.x, p.x + p.w);
      if (r.x < p.x + p.w + MAG && r.x + r.w > p.x - MAG) ys.push(p.y, p.y + p.h);
    }
    const best = (a, b, cands) => {
      let d = null;
      for (const c of cands) for (const e of [a, b]) if (Math.abs(c - e) <= MAG && (d === null || Math.abs(c - e) < Math.abs(d))) d = c - e;
      return d || 0;
    };
    return { ...r, x: r.x + best(r.x, r.x + r.w, xs), y: r.y + best(r.y, r.y + r.h, ys) };
  }

  // ---------- resizing ----------
  // Each moving edge is a "line". Windows whose edges sit on that line and
  // touch the chain move with it, so tiled windows stay tiled.
  function chain(self, axis, pos, lo, hi) {
    const out = [];
    const dim = axis === "v" ? W() : H();
    if (pos <= LINK || pos >= dim - LINK) return out;   // never link along the desk border
    let grew = true;
    while (grew) {
      grew = false;
      for (const o of visible()) {
        if (o === self || out.some(m => m.w === o)) continue;
        const p = px(o);
        const [a, b, s0, s1] = axis === "v" ? [p.x, p.x + p.w, p.y, p.y + p.h] : [p.y, p.y + p.h, p.x, p.x + p.w];
        const side = Math.abs(a - pos) <= LINK ? "lo" : Math.abs(b - pos) <= LINK ? "hi" : null;
        if (!side || s0 > hi + LINK || s1 < lo - LINK) continue;
        out.push({ w: o, side }); lo = Math.min(lo, s0); hi = Math.max(hi, s1); grew = true;
      }
    }
    return out;
  }
  function startResize(w, dir, e) {
    if (e.button !== 0 || w.mode === "max") return;
    e.preventDefault(); e.stopPropagation();
    focus(w.id);
    const target = e.currentTarget;
    target.setPointerCapture(e.pointerId);
    document.body.classList.add("wm-busy", "wm-rz-" + dir);
    const s = px(w);
    const lines = [];
    const mk = (axis, side) => {
      const pos = axis === "v" ? (side === "lo" ? s.x : s.x + s.w) : (side === "lo" ? s.y : s.y + s.h);
      const [lo, hi] = axis === "v" ? [s.y, s.y + s.h] : [s.x, s.x + s.w];
      return { axis, pos, members: [{ w, side }], links: e.altKey ? [] : chain(w, axis, pos, lo, hi) };
    };
    if (dir.includes("w")) lines.push(mk("v", "lo"));
    if (dir.includes("e")) lines.push(mk("v", "hi"));
    if (dir.includes("n")) lines.push(mk("h", "lo"));
    if (dir.includes("s")) lines.push(mk("h", "hi"));
    for (const l of lines) l.members.push(...l.links);
    const involved = new Set(lines.flatMap(l => l.members.map(m => m.w)));
    const starts = new Map([...involved].map(o => [o, px(o)]));
    const cx = e.clientX, cy = e.clientY;

    const move = ev => {
      const work = new Map([...starts].map(([o, p]) => [o, { ...p }]));
      for (const l of lines) {
        let delta = l.axis === "v" ? ev.clientX - cx : ev.clientY - cy;
        if (!ev.altKey) {
          const cands = [0, l.axis === "v" ? W() : H()];
          for (const o of visible()) {
            if (involved.has(o)) continue;
            const p = px(o);
            cands.push(...(l.axis === "v" ? [p.x, p.x + p.w] : [p.y, p.y + p.h]));
          }
          const at = l.pos + delta;
          for (const c of cands) if (Math.abs(c - at) <= MAG) { delta = c - l.pos; break; }
        }
        let dmin = -l.pos, dmax = (l.axis === "v" ? W() : H()) - l.pos;
        for (const m of l.members) {
          const p = starts.get(m.w), size = l.axis === "v" ? p.w : p.h, mn = l.axis === "v" ? m.w.minW : m.w.minH;
          if (m.side === "hi") dmin = Math.max(dmin, mn - size); else dmax = Math.min(dmax, size - mn);
        }
        delta = clamp(delta, dmin, Math.max(dmin, dmax));
        for (const m of l.members) {
          const p = work.get(m.w);
          if (l.axis === "v") { if (m.side === "lo") { p.x += delta; p.w -= delta; } else p.w += delta; }
          else { if (m.side === "lo") { p.y += delta; p.h -= delta; } else p.h += delta; }
        }
      }
      for (const [o, p] of work) { o.rect = fr(p); apply(o); }
    };
    const up = () => {
      target.removeEventListener("pointermove", move);
      target.removeEventListener("pointerup", up);
      target.removeEventListener("pointercancel", up);
      document.body.classList.remove("wm-busy", "wm-rz-" + dir);
      save(); emit();
    };
    target.addEventListener("pointermove", move);
    target.addEventListener("pointerup", up);
    target.addEventListener("pointercancel", up);
  }

  // ---------- snap assist ----------
  function showAssist(id, zone) {
    const others = visible().filter(o => o.id !== id && !(o.mode === "snap" && o.zone === zone));
    const hidden = order.map(x => wins.get(x)).filter(o => o.min && o.id !== id);
    const cands = [...others, ...hidden];
    if (!cands.length) return;
    const z = ZONES[zone];
    Object.assign(assist.style, { left: z.x * W() + "px", top: z.y * H() + "px", width: z.w * W() + "px", height: z.h * H() + "px" });
    assist.textContent = "";
    const box = el("div", "wm-assist-box");
    const h = el("div", "wm-assist-h"); h.textContent = "Fill this half with…";
    box.append(h);
    for (const o of cands) {
      const b = button("wm-assist-card", `Snap ${o.title} here`, o.title);
      b.addEventListener("click", () => { hideAssist(); snap(o.id, zone); });
      box.append(b);
    }
    const skip = button("wm-assist-skip", "Esc", "Leave it empty");
    skip.addEventListener("click", hideAssist);
    box.append(skip);
    assist.append(box);
    assist.classList.add("on");
  }
  function hideAssist() { assist.classList.remove("on"); }

  // ---------- keyboard ----------
  // Windows-key semantics: Up from a half goes to its top quarter, Down to the
  // bottom quarter, and the opposite arrow from a half restores the window.
  function onKey(e) {
    if (e.key === "Escape") hideAssist();
    if (!(e.ctrlKey && e.altKey) || !active || !e.key.startsWith("Arrow")) return;
    e.preventDefault();
    const w = wins.get(active), z = w.mode === "free" ? "free" : w.zone;
    const next = {
      ArrowLeft:  { right: "free", tr: "tl", br: "bl" }[z] || "left",
      ArrowRight: { left: "free", tl: "tr", bl: "br" }[z] || "right",
      ArrowUp:    { left: "tl", right: "tr", bl: "left", br: "right", free: "max", max: "max", tl: "tl", tr: "tr" }[z],
      ArrowDown:  { left: "bl", right: "br", tl: "left", tr: "right", max: "free", free: "min", bl: "bl", br: "br" }[z],
    }[e.key];
    if (next === "min") minimise(w.id);
    else if (next === "free") { unsnap(w); animate([w]); apply(w); save(); emit(); }
    else if (next !== z) snap(w.id, next, { withAssist: e.key === "ArrowLeft" || e.key === "ArrowRight" });
  }

  // ---------- layouts and persistence ----------
  // layout: {id: {zone} | {rect, min}} plus optional "_order"
  function setLayout(layout, { anim = true } = {}) {
    hideAssist();
    for (const [id, spec] of Object.entries(layout)) {
      const w = wins.get(id);
      if (!w) continue;
      w.min = !!spec.min; w.restore = spec.restore || null; w.prevSnap = null;
      if (spec.zone) { w.rect = { ...ZONES[spec.zone] }; w.mode = spec.zone === "max" ? "max" : "snap"; w.zone = spec.zone; }
      else { w.rect = { ...spec.rect }; w.mode = spec.mode || "free"; w.zone = spec.zoneName || null; }
    }
    if (layout._order) order = [...layout._order.filter(id => wins.has(id)), ...order.filter(id => !layout._order.includes(id))];
    if (anim) animate([...wins.values()]);
    wins.forEach(apply);
    const top = visible().pop();
    active = null;
    if (top) focus(top.id); else restack();
    save(); emit();
  }
  function save() {
    const out = { _order: order };
    wins.forEach(w => { out[w.id] = { rect: w.rect, mode: w.mode, zoneName: w.zone, restore: w.restore, min: w.min }; });
    try { localStorage.setItem(KEY, JSON.stringify(out)); } catch (e) {}
  }
  function start(defaults) {
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) {}
    const ok = saved && [...wins.keys()].every(id => saved[id] && saved[id].rect);
    setLayout(ok ? saved : defaults, { anim: false });
  }

  // ---------- taskbar ----------
  function renderTaskbar() {
    if (!taskbar) return;
    taskbar.textContent = "";
    for (const id of [...wins.keys()]) {
      const w = wins.get(id);
      const b = button("wm-task" + (w.min ? " min" : "") + (active === id && !w.min ? " on" : ""),
        w.min ? `Show ${w.title}` : active === id ? `Minimise ${w.title}` : `Bring ${w.title} to front`, w.title);
      b.addEventListener("click", () => toggle(id));
      taskbar.append(b);
    }
  }

  return {
    init, add, start, setLayout, snap, focus, minimise, toggle, toggleMax,
    isOpen: id => wins.has(id) && !wins.get(id).min,
    get active() { return active; },
    onChange: f => subs.push(f),
  };
})();
