// Lineup builder. The page holds one set of lineups at a time; every change is
// sent to /evaluate (engine.py) so combos and coverage come from the same code
// that writes the markdown.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else if (v !== null && v !== undefined && v !== false) el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(kid);
  return el;
};

let CAT = null, UNITS = new Map(), COMBOS = new Map();
let set = null, slug = null, cur = 0, sel = null, ev = null;
let undoStack = [], redoStack = [], saveTimer = null, evalSeq = 0;
const pool = { q: "", rarity: new Set(), roles: new Set(), trait: "", sort: "my" };

const FORMS = ["normal", "evolved", "true", "ultra"];
const TIER_ORDER = ["SSS", "SS", "S", "A", "B", "C", "D", "E", "F"];
const ROLE_CHIPS = [
  ["deploy", "Deployable"], ["meat", "Meatshield"], ["wave", "Wave-immune"], ["surge", "Surge-immune"],
  ["metal", "Metal (crit / killer)"], ["ld", "LD / Omni"], ["cc", "Freeze / Slow / Weaken"],
  ["combo", "Has combos"], ["owned", "Not known missing"], ["mylist", "On my tier lists"],
];

const lineup = () => set.lineups[cur];
const icon = (u, form) => { const f = formOf(u, form); return f && f.icon ? `/icon/${f.icon}.png` : ""; };
const formOf = (u, form) => u.forms.find(f => f.form === form) || u.forms[u.forms.length - 1] || u.forms[0];
const ch2 = c => Math.round((c || 0) * CAT.ch2);
// Cost Down talents are counted at max level, as engine.slot_cost does.
const slotCost = (u, s) => Math.max(0, (formOf(u, s.form).cost || 0) - (s.talents ? u.cost_down || 0 : 0));
const allowed = () => new Set(CAT.restrictions[set.restriction || "none"].rarities);
const deployable = u => allowed().has(u.rarity);
const hasTalents = u => (u.talents || []).length > 0;

function highestForm(u, mode) {
  const forms = u.forms.map(f => f.form);
  if (mode === "first") return u.display_form || forms[0];
  if (mode === "ultra" && forms.includes("ultra")) return "ultra";
  const nonUltra = forms.filter(f => f !== "ultra");
  return nonUltra[nonUltra.length - 1] || forms[0];
}

// ---- the unit's kit, client-side (for pool filters only; the panels use /evaluate)
function kit(u, form, talents) {
  const f = formOf(u, form) || {};
  const t = new Set(f.traits || []), a = new Set(f.abilities || []), i = new Set(f.immunities || []);
  if (talents) for (const x of u.talents || []) {
    const n = x.name || "";
    if (n.startsWith("Immune to ")) i.add(n.slice(10));
    else if (n.startsWith("Target ")) t.add(n.slice(7));
    else if (!n.startsWith("Resist ")) a.add(n === "Explosion Attack" ? "Explosion" : n);
  }
  return { t, a, i };
}

// ---- persistence and history ----------------------------------------------
function snapshot() { return JSON.stringify(set); }
function commit(fn, { noUndo = false } = {}) {
  if (!noUndo) { undoStack.push(snapshot()); if (undoStack.length > 200) undoStack.shift(); redoStack = []; }
  fn();
  scheduleSave();
  renderAll();
}
function scheduleSave() {
  status("Unsaved…");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 500);
}
async function save() {
  const r = await fetch(`/set/${slug}`, { method: "POST", body: JSON.stringify({ data: set }) });
  const j = await r.json();
  status(j.ok ? "Saved" : `Save failed: ${j.error}`);
}
function status(t) { $("#status").textContent = t; }
function undo() { if (!undoStack.length) return; redoStack.push(snapshot()); set = JSON.parse(undoStack.pop()); cur = Math.min(cur, set.lineups.length - 1); scheduleSave(); renderAll(); }
function redo() { if (!redoStack.length) return; undoStack.push(snapshot()); set = JSON.parse(redoStack.pop()); cur = Math.min(cur, set.lineups.length - 1); scheduleSave(); renderAll(); }

// ---- loading ----------------------------------------------------------------
async function boot() {
  CAT = await (await fetch("/catalog")).json();
  for (const u of CAT.units) UNITS.set(u.id, u);
  for (const c of CAT.combos) COMBOS.set(c.id, c);
  for (const [k, r] of Object.entries(CAT.restrictions)) $("#restriction").append(h("option", { value: k }, r.label));
  buildPoolBar();
  buildFinder();
  buildPlanner();
  await loadSets();
  bindUi();
}

async function loadSets(want) {
  const sets = await (await fetch("/sets")).json();
  const sel = $("#sets");
  sel.innerHTML = "";
  for (const s of sets) sel.append(h("option", { value: s.slug }, `${s.title}  (${s.count})`));
  if (!sets.length) {
    await fetch("/new", { method: "POST", body: JSON.stringify({ title: "My lineups", restriction: "none" }) });
    return loadSets();
  }
  const pick = want || localStorage.getItem("lineup.set") || sets[0].slug;
  sel.value = sets.some(s => s.slug === pick) ? pick : sets[0].slug;
  await openSet(sel.value);
}

async function openSet(s) {
  slug = s;
  try { localStorage.setItem("lineup.set", s); } catch (e) {}
  set = await (await fetch(`/set/${s}`)).json();
  set.restriction = set.restriction || "none";
  cur = 0; sel = null; undoStack = []; redoStack = [];
  renderAll();
  status("");
}

// ---- rendering --------------------------------------------------------------
function renderAll() {
  $("#restriction").value = set.restriction;
  $("#setTitle").value = set.title || "";
  $("#setNotes").value = set.notes || "";
  renderLineupList();
  const lu = lineup();
  $("#luName").value = lu.name || "";
  $("#luPurpose").value = lu.purpose || "";
  $("#luNotes").value = lu.notes || "";
  renderBoard();
  renderInspector();
  renderPool();
  evaluate();
}

function renderLineupList() {
  const box = $("#lineups");
  box.innerHTML = "";
  set.lineups.forEach((lu, i) => {
    const n = lu.slots.filter(Boolean).length;
    box.append(h("div", { class: "lu" + (i === cur ? " on" : ""), onclick: () => { cur = i; sel = null; renderAll(); } },
      h("span", { class: "n", title: lu.purpose || "" }, lu.name || `Lineup ${i + 1}`), h("span", { class: "c" }, `${n}/10`)));
  });
}

function renderBoard() {
  const b = $("#board");
  b.innerHTML = "";
  const lu = lineup();
  for (let row = 0; row < 2; row++) {
    const r = h("div", { class: "brow" }, h("div", { class: "plabel", title: row === 0 ? "Cat combos are read from this row only" : "Combo members here do nothing" }, `Page ${row + 1}`, row === 0 ? h("div", { style: "font-size:9px;font-weight:600" }, "combos") : null));
    for (let col = 0; col < 5; col++) r.append(slotEl(row * 5 + col, lu.slots[row * 5 + col]));
    b.append(r);
  }
}

function slotEl(i, s) {
  const u = s && UNITS.get(s.unit_id);
  const el = h("div", { class: "slot" + (u ? " filled" : "") + (sel === i ? " sel" : ""), draggable: !!u, "data-i": i });
  if (u) {
    const f = formOf(u, s.form);
    el.title = `${f.name} (${u.rarity})${s.role ? "\nRole: " + s.role : ""}${s.note ? "\n" + s.note : ""}`;
    el.append(h("img", { class: "icon", src: icon(u, s.form), alt: f.name }));
    el.append(h("span", { class: "cost" }, `${ch2(slotCost(u, s))}¢`));
    if (!deployable(u)) el.append(h("span", { class: "tag" }, "COMBO"));
    if (s.talents && hasTalents(u)) el.append(h("span", { class: "tal" }, "P"));
    if (u.owned === "no") el.append(h("span", { class: "own" }, "not owned"));
  } else {
    el.append(h("span", { class: "num" }, String(i + 1)));
  }
  el.addEventListener("click", () => { sel = sel === i ? null : i; renderBoard(); renderInspector(); });
  el.addEventListener("contextmenu", e => { e.preventDefault(); if (u) commit(() => { lineup().slots[i] = null; }); });
  el.addEventListener("dragstart", e => { e.dataTransfer.setData("text/slot", String(i)); el.classList.add("dragging"); });
  el.addEventListener("dragend", () => el.classList.remove("dragging"));
  el.addEventListener("dragover", e => { e.preventDefault(); el.classList.add("drop"); });
  el.addEventListener("dragleave", () => el.classList.remove("drop"));
  el.addEventListener("drop", e => {
    e.preventDefault(); el.classList.remove("drop");
    const from = e.dataTransfer.getData("text/slot"), uid = e.dataTransfer.getData("text/unit");
    if (from !== "") {
      const a = +from;
      if (a !== i) commit(() => { const sl = lineup().slots; [sl[a], sl[i]] = [sl[i], sl[a]]; sel = i; });
    } else if (uid) placeUnit(+uid, i);
  });
  return el;
}

function placeUnit(uid, at = null) {
  const u = UNITS.get(uid);
  if (!u) return;
  const lu = lineup();
  const existing = lu.slots.findIndex(s => s && s.unit_id === uid);
  let i = at ?? (sel !== null ? sel : lu.slots.findIndex(s => !s));
  if (i < 0) { status("Lineup is full: select a slot to replace"); return; }
  commit(() => {
    if (existing >= 0 && existing !== i) lu.slots[existing] = lu.slots[i] && lu.slots[i].unit_id !== uid ? lu.slots[i] : null;
    lu.slots[i] = { unit_id: uid, form: highestForm(u, $("#dropForm").value), talents: false, role: "", note: "" };
    const next = lu.slots.findIndex(s => !s);
    sel = at === null && sel !== null && next >= 0 ? next : sel;
  });
}

function renderInspector() {
  const box = $("#inspector");
  box.innerHTML = "";
  const s = sel !== null ? lineup().slots[sel] : null;
  const u = s && UNITS.get(s.unit_id);
  if (!u) {
    box.append(h("div", { class: "help", style: "padding:8px 2px" }, sel !== null
      ? `Slot ${sel + 1} is empty. Click a unit in the pool to place it here.`
      : "Select a slot to edit its form, talents, role and note."));
    return;
  }
  const f = formOf(u, s.form);
  const k = kit(u, s.form, s.talents);
  const forms = h("div", { class: "row" }, ...u.forms.map(x =>
    h("button", { class: "small" + (x.form === s.form ? " on" : ""), onclick: () => commit(() => { s.form = x.form; }) }, CAT.form_labels[x.form] || x.form)));
  if (hasTalents(u)) forms.append(h("button", { class: "small" + (s.talents ? " on" : ""), onclick: () => commit(() => { s.talents = !s.talents; }) }, "Talents"));
  forms.append(h("button", { class: "small", onclick: () => commit(() => { lineup().slots[sel] = null; }) }, "Remove"));
  const myt = Object.entries(u.my_tiers || {}).map(([k2, v]) => `${v} on ${k2}`).join(" · ");
  const role = h("input", { placeholder: "Role (meatshield, rusher, anti-red CC…)", value: s.role || "" });
  role.addEventListener("change", () => commit(() => { s.role = role.value.trim(); }));
  const note = h("input", { placeholder: "Why this unit is here", value: s.note || "" });
  note.addEventListener("change", () => commit(() => { s.note = note.value.trim(); }));
  const xs = u.xskull ? `XSkull ${u.xskull.tier}` : "";
  box.append(h("div", { class: "box" },
    h("img", { src: icon(u, s.form) }),
    h("div", { class: "meta" },
      h("div", { class: "name" }, `${f.name} `, h("span", { class: "muted", style: "font-weight:400" }, `#${u.id} · ${u.rarity}${deployable(u) ? "" : " · combo only here"}`)),
      h("div", { class: "stats" }, `${ch2(slotCost(u, s))}¢${s.talents && u.cost_down ? " (Cost Down talent)" : ""} · ${f.recharge}s recharge · range ${f.range}${f.ld ? ` (LD ${f.ld[0]}–${f.ld[0] + f.ld[1]})` : ""} · ${(f.hp || 0).toLocaleString()} HP · ${(f.dps || 0).toLocaleString()} DPS at max · ${f.kb} KB · ${f.area}` +
        (xs || myt ? ` · ${[xs, myt].filter(Boolean).join(" · ")}` : "")),
      forms,
      h("div", { class: "kit" }, h("b", {}, "Targets "), [...k.t].join(", ") || "—", "  ", h("b", {}, " Abilities "), [...k.a].join(", ") || "—", "  ", h("b", {}, " Immune "), [...k.i].join(", ") || "—"),
      u.combos.length ? h("div", { class: "kit" }, h("b", {}, "Combos "), u.combos.map(id => COMBOS.get(id)).map(c => `${c.name} (${c.effect} ${c.level || ""})`).join(" · ")) : null,
      role, note)));
}

// ---- pool ---------------------------------------------------------------------
function buildPoolBar() {
  const rc = $("#rarityChips");
  for (const r of ["Normal", "Special", "Rare", "Super Rare", "Uber Rare", "Legend Rare"])
    rc.append(h("span", { class: "chip click", "data-r": r, onclick: e => { toggle(pool.rarity, r); e.target.classList.toggle("sel"); renderPool(); } }, r));
  const tsel = h("select", { onchange: e => { pool.trait = e.target.value; renderPool(); } }, h("option", { value: "" }, "Targets: any trait"),
    ...CAT.traits.map(t => h("option", { value: t }, `Targets ${t}`)));
  rc.append(tsel);
  const ro = $("#roleChips");
  for (const [k, label] of ROLE_CHIPS)
    ro.append(h("span", { class: "chip click", onclick: e => { toggle(pool.roles, k); e.target.classList.toggle("sel"); renderPool(); } }, label));
}
const toggle = (s, v) => (s.has(v) ? s.delete(v) : s.add(v));

function myRank(u) {
  const ranks = Object.values(u.my_tiers || {}).map(t => TIER_ORDER.indexOf(t.replace(/[+-]$/, ""))).filter(x => x >= 0);
  return ranks.length ? Math.min(...ranks) : 99;
}

function poolUnits() {
  const q = pool.q.trim().toLowerCase();
  const inLu = new Set(lineup().slots.filter(Boolean).map(s => s.unit_id));
  let list = CAT.units.filter(u => {
    if (q && !u.search.includes(q) && String(u.id) !== q) return false;
    if (pool.rarity.size && !pool.rarity.has(u.rarity)) return false;
    const form = highestForm(u, $("#dropForm").value);
    const f = formOf(u, form) || {};
    const k = kit(u, form, true);
    for (const r of pool.roles) {
      if (r === "deploy" && !deployable(u)) return false;
      if (r === "meat" && !((f.cost || 9999) <= 250 && (f.recharge || 99) <= 14)) return false;
      if (r === "wave" && !(k.i.has("Waves") || k.a.has("Wave Shield"))) return false;
      if (r === "surge" && !k.i.has("Surge")) return false;
      if (r === "metal" && !(k.a.has("Critical") || k.a.has("Metal Killer"))) return false;
      if (r === "ld" && !(k.a.has("Long Distance") || k.a.has("Omni Strike"))) return false;
      if (r === "cc" && !["Freeze", "Slow", "Weaken"].some(x => k.a.has(x))) return false;
      if (r === "combo" && !u.combos.length) return false;
      if (r === "owned" && u.owned === "no") return false;
      if (r === "mylist" && !Object.keys(u.my_tiers || {}).length) return false;
    }
    if (pool.trait && !k.t.has(pool.trait)) return false;
    return true;
  });
  const key = {
    my: u => [myRank(u), u.xskull ? u.xskull.rank : 99, u.id],
    xs: u => [u.xskull ? u.xskull.rank : 99, myRank(u), u.id],
    cost: u => [(formOf(u, highestForm(u, "highest")) || {}).cost || 0, u.id],
    range: u => [-((formOf(u, highestForm(u, "highest")) || {}).range || 0), u.id],
    dps: u => [-((formOf(u, highestForm(u, "highest")) || {}).dps || 0), u.id],
    id: u => [u.id],
  }[pool.sort];
  list.sort((a, b) => { const x = key(a), y = key(b); for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return x[i] < y[i] ? -1 : 1; return 0; });
  return { list, inLu };
}

function renderPool() {
  const { list, inLu } = poolUnits();
  const box = $("#pool");
  box.innerHTML = "";
  const frag = document.createDocumentFragment();
  for (const u of list.slice(0, 600)) {
    const form = highestForm(u, $("#dropForm").value);
    const f = formOf(u, form) || {};
    const mt = Object.values(u.my_tiers || {})[0];
    const el = h("div", { class: "pu" + (deployable(u) ? "" : " nodeploy") + (inLu.has(u.id) ? " inlu" : ""), draggable: true,
      title: `${f.name || u.name} · #${u.id} · ${u.rarity}${deployable(u) ? "" : " (combo only here)"}\n${ch2(f.cost)}¢ · range ${f.range} · ${f.recharge}s` +
        (u.xskull ? `\nXSkull: ${u.xskull.tier}` : "") + (mt ? `\nMy lists: ${Object.entries(u.my_tiers).map(([a, b]) => `${b} (${a})`).join(", ")}` : "") +
        (u.combos.length ? `\nCombos: ${u.combos.map(id => COMBOS.get(id).name).join(", ")}` : "") },
      h("img", { src: icon(u, form), loading: "lazy" }), h("span", { class: "pc" }, `${ch2(f.cost)}`), mt ? h("span", { class: "pt" }, mt) : null);
    el.addEventListener("click", () => placeUnit(u.id));
    el.addEventListener("dragstart", e => e.dataTransfer.setData("text/unit", String(u.id)));
    frag.append(el);
  }
  box.append(frag);
  $("#poolCount").textContent = `${list.length} units${list.length > 600 ? " (first 600 shown)" : ""}`;
}

// ---- evaluation panels ------------------------------------------------------
async function evaluate() {
  const seq = ++evalSeq;
  const r = await fetch("/evaluate", { method: "POST", body: JSON.stringify({ lineup: lineup(), restriction: set.restriction }) });
  const j = await r.json();
  if (seq !== evalSeq) return;
  ev = j;
  renderLive(); renderNear(); renderFinderList(); renderSummary(); renderCoverage();
}

function memberEl(m, state) {
  const u = UNITS.get(m.unit_id);
  const form = FORMS[m.form_idx] || "normal";
  const f = u ? formOf(u, form) : null;
  const label = state === "low" ? `needs ${CAT.form_labels[form]}` : state === "move" ? "on page 2" : (CAT.form_labels[form] || "").replace(" Form", "");
  const el = h("div", { class: "m " + (state || ""), title: u ? `${f.name} (${u.rarity}) — ${CAT.form_labels[form]} or later${u && !deployable(u) ? "\nCannot be deployed here: combo slot only" : ""}${state === "miss" ? "\nClick to add" : ""}` : `unit ${m.unit_id}` },
    u ? h("img", { src: icon(u, form) }) : h("span", {}, `#${m.unit_id}`), h("span", { class: "f" }, label), u && !deployable(u) ? h("span", { class: "r" }, "C") : null);
  if (u && state === "miss") el.addEventListener("click", () => addMembers([m]));
  if (u && state === "low") el.addEventListener("click", () => raiseForm(m));
  if (u && state === "move") el.addEventListener("click", () => moveToTop([m]));
  return el;
}

// Combos only read page 1, so "have" ignores page 2.
function topRow() {
  const have = new Map(), below = new Map();
  lineup().slots.forEach((s, i) => {
    if (!s) return;
    const m = i < 5 ? have : below;
    m.set(s.unit_id, Math.max(m.get(s.unit_id) ?? -1, CAT.form_idx[s.form] ?? 0));
  });
  return { have, below };
}

function comboCard(c, opts = {}) {
  const lu = lineup();
  const { have, below } = topRow();
  const stateOf = m => {
    const g = have.get(m.unit_id);
    if (g === undefined) return (below.get(m.unit_id) ?? -1) >= m.form_idx ? "move" : "miss";
    return g < m.form_idx ? "low" : "";
  };
  const mem = h("div", { class: "mem" }, ...c.members.map(m => memberEl(m, stateOf(m))));
  const missing = c.members.filter(m => stateOf(m) === "miss" && !below.has(m.unit_id));
  const low = c.members.filter(m => stateOf(m) === "low");
  const move = c.members.filter(m => stateOf(m) === "move");
  const free = lu.slots.slice(0, 5).filter(s => !s).length;
  const act = [];
  if (missing.length) act.push(h("button", { class: "small", disabled: missing.length > free, onclick: () => addMembers(missing) }, `Add ${missing.length} to page 1`), h("span", { class: "muted" }, missing.length > free ? `needs ${missing.length} free page-1 slots, ${free} left` : ""));
  if (move.length) act.push(h("button", { class: "small", onclick: () => moveToTop(move) }, `Move ${move.length} to page 1`));
  if (low.length) act.push(h("button", { class: "small", onclick: () => low.forEach(raiseForm) }, `Raise ${low.length} form${low.length > 1 ? "s" : ""}`));
  return h("div", { class: "combo" },
    h("div", { class: "hd" }, h("span", { class: "cn" }, c.name), h("span", { class: "ce" }, c.effect), h("span", { class: "cv" }, `${c.level || ""} +${c.value} · ${c.size} unit${c.size > 1 ? "s" : ""}`)),
    mem, act.length && !opts.noActions ? h("div", { class: "act" }, ...act) : null);
}

function addMembers(ms) {
  const lu = lineup();
  commit(() => {
    for (const m of ms) {
      if (lu.slots.some(s => s && s.unit_id === m.unit_id)) continue;
      const i = lu.slots.slice(0, 5).findIndex(s => !s);   // combos only count on page 1
      if (i < 0) break;
      const u = UNITS.get(m.unit_id);
      const want = FORMS[m.form_idx];
      const form = u.forms.some(f => f.form === want) ? want : highestForm(u, "highest");
      lu.slots[i] = { unit_id: m.unit_id, form, talents: false, role: deployable(u) ? "" : "combo", note: "" };
    }
  });
}
function moveToTop(ms) {
  const lu = lineup();
  const needed = new Set(CAT.combos.filter(c => ev.active.includes(c.id)).flatMap(c => c.members.map(x => x.unit_id)));
  commit(() => {
    for (const m of ms) {
      const j = lu.slots.findIndex((s, k) => k >= 5 && s && s.unit_id === m.unit_id);
      if (j < 0) continue;
      // An empty page-1 slot, else a page-1 unit no live combo depends on.
      let i = lu.slots.slice(0, 5).findIndex(s => !s);
      if (i < 0) i = [4, 3, 2, 1, 0].find(k => !needed.has(lu.slots[k].unit_id) && !ms.some(x => x.unit_id === lu.slots[k].unit_id)) ?? -1;
      if (i < 0) { status("Page 1 is all combo members already"); break; }
      [lu.slots[i], lu.slots[j]] = [lu.slots[j], lu.slots[i]];
    }
  });
}
function raiseForm(m) {
  commit(() => { for (const s of lineup().slots) if (s && s.unit_id === m.unit_id) s.form = FORMS[m.form_idx]; });
}

function renderLive() {
  const box = $("#tab-live");
  box.innerHTML = "";
  if (!ev.active.length) { box.append(h("div", { class: "empty" }, "No combos active. Try the Combo finder.")); return; }
  const eff = h("div", { style: "margin-bottom:8px" });
  for (const e of ev.effects) {
    const parts = e.combos.length > 1 ? ` (${e.combos.length} combos, ${ev.stacking === "sum" ? "summed" : "best applies"})` : "";
    eff.append(h("div", { class: "eff" }, h("span", {}, e.effect, h("span", { class: "muted" }, parts)), h("b", {}, `+${e.applied}`)));
  }
  box.append(eff);
  for (const id of ev.active) box.append(comboCard(COMBOS.get(id), { noActions: true }));
}

function renderNear() {
  const box = $("#tab-near");
  box.innerHTML = "";
  const short = c => c.missing.length + c.upgrade.length + (c.move || []).length;
  const near = [...ev.near].sort((a, b) => short(a) - short(b) || (b.battle - a.battle));
  if (!near.length) { box.append(h("div", { class: "empty" }, "Nothing is one or two units away.")); return; }
  box.append(h("div", { class: "help", style: "margin-bottom:6px" }, "Combos this lineup is one or two units, a form upgrade or a row swap away from. Grey members are missing, brown ones are in too early a form, and 'on page 2' ones need moving up: combos only read page 1. Click a member to fix it."));
  for (const c of near) box.append(comboCard(COMBOS.get(c.id)));
}

function buildFinder() {
  const effects = new Map();
  for (const c of CAT.combos) {
    const e = effects.get(c.effect) || { n: 0, battle: c.battle };
    e.n++; effects.set(c.effect, e);
  }
  const s = $("#finderEffect");
  s.append(h("option", { value: "" }, "All effects"));
  const sorted = [...effects.entries()].sort((a, b) => (b[1].battle - a[1].battle) || a[0].localeCompare(b[0]));
  for (const [e, x] of sorted) s.append(h("option", { value: e }, `${e} (${x.n})${x.battle ? "" : " · non-battle"}`));
  s.addEventListener("change", renderFinderList);
  $("#finderText").addEventListener("input", renderFinderList);
  $("#finderDeploy").addEventListener("change", renderFinderList);
}

function renderFinderList() {
  const box = $("#finderList");
  if (!box || !ev) return;
  box.innerHTML = "";
  const e = $("#finderEffect").value, q = $("#finderText").value.trim().toLowerCase(), dep = $("#finderDeploy").checked;
  const levelRank = { Sm: 1, M: 2, L: 3, XL: 4, Grant: 5 };
  const inLu = new Set(lineup().slots.filter(Boolean).map(s => s.unit_id));
  let list = CAT.combos.filter(c => (!e || c.effect === e) &&
    (!q || c.name.toLowerCase().includes(q) || c.members.some(m => (UNITS.get(m.unit_id)?.search || "").includes(q))) &&
    (!dep || c.members.every(m => UNITS.get(m.unit_id) && deployable(UNITS.get(m.unit_id)))));
  // Most valuable first: biggest effect, then fewest new slots needed.
  list.sort((a, b) => (levelRank[b.level] || 0) - (levelRank[a.level] || 0) ||
    a.members.filter(m => !inLu.has(m.unit_id)).length - b.members.filter(m => !inLu.has(m.unit_id)).length || a.size - b.size);
  const shown = list.slice(0, 80);
  box.append(h("div", { class: "help" }, `${list.length} combo${list.length === 1 ? "" : "s"}${list.length > 80 ? ", first 80 shown" : ""}. A red C marks a member that cannot be deployed under this restriction; it only takes a slot.`));
  for (const c of shown) box.append(comboCard(c));
}

function renderSummary() {
  const box = $("#summary");
  box.innerHTML = "";
  const s = ev.summary;
  box.append(h("div", {}, `${s.deployable} deployable · ${s.combo_only} combo-only · ${s.empty} empty`));
  box.append(h("div", { class: "muted" }, `Deploy costs: ${s.costs_ch2.map(c => c + "¢").join(", ") || "—"}`));
  box.append(h("div", { class: "muted" }, `Cheap fast units (≤${ch2(250)}¢, ≤14s): ${s.cheap_units} · longest range: ${s.max_range}`));
  for (const w of ev.warnings.filter(w => !w.includes("cannot be deployed"))) box.append(h("div", { class: "warn" }, "⚠ " + w));
}

function renderCoverage() {
  const box = $("#coverage");
  box.innerHTML = "";
  const names = i => ev.slots[i] ? ev.slots[i].name : "";
  const row = (title, obj, keys) => {
    const r = h("div", { class: "cov-row" }, h("div", { class: "muted", style: "font-size:11px;margin-bottom:3px" }, title));
    for (const k of keys) {
      const idx = obj[k] || [];
      r.append(h("span", { class: "chip " + (idx.length ? "on" : "off"), title: idx.map(names).join("\n") }, k, idx.length ? h("b", {}, idx.length) : null));
    }
    return r;
  };
  box.append(row("Traits targeted", ev.coverage.traits, CAT.traits));
  box.append(row("Immunities", ev.coverage.immunities, CAT.key_immunities));
  const abil = CAT.key_abilities.filter(a => (ev.coverage.abilities[a] || []).length);
  box.append(row("Abilities present", ev.coverage.abilities, abil.length ? abil : []));
  if (!abil.length) box.append(h("div", { class: "empty" }, "No notable abilities yet."));
}

// ---- stage planner (planner.py) ----------------------------------------------
const plan = { stages: new Map(), stage: null, timer: null };

function buildPlanner() {
  const inp = $("#planStage"), crown = $("#planCrown"), ub = $("#planUbers");
  const pick = () => {
    const st = plan.stages.get(inp.value);
    plan.stage = st || null;
    $("#planGo").disabled = !st;
    crown.innerHTML = "";
    const n = st ? st.crowns : 1;
    for (let c = 1; c <= n; c++) crown.append(h("option", { value: c }, c === 4 ? "4 (Rare + Special only)" : String(c)));
    crown.value = String(n);
    lockUbers();
  };
  const lockUbers = () => {
    const four = crown.value === "4";
    ub.disabled = four;
    if (four) ub.value = 0;
    $("#planUbersVal").textContent = ub.value;
  };
  inp.addEventListener("input", () => {
    clearTimeout(plan.timer);
    if (plan.stages.has(inp.value)) return pick();
    plan.timer = setTimeout(async () => {
      const q = inp.value.trim();
      if (q.length < 2) return;
      const list = await (await fetch(`/stages?q=${encodeURIComponent(q)}`)).json();
      const dl = $("#planStages");
      dl.innerHTML = "";
      plan.stages.clear();
      for (const st of list) {
        const label = `${st.name} (${st.map}) #${st.stage_id}`;
        plan.stages.set(label, st);
        dl.append(h("option", { value: label }));
      }
      pick();
    }, 200);
  });
  inp.addEventListener("change", pick);
  crown.addEventListener("change", lockUbers);
  ub.addEventListener("input", () => { $("#planUbersVal").textContent = ub.value; });
  $("#planGo").addEventListener("click", runPlan);
}

async function runPlan() {
  if (!plan.stage) return;
  $("#planStatus").textContent = "Planning…";
  $("#planGo").disabled = true;
  try {
    const r = await (await fetch("/plan", { method: "POST", body: JSON.stringify({
      stage_id: plan.stage.stage_id, crown: +$("#planCrown").value, ubers: +$("#planUbers").value }) })).json();
    if (r.error) throw new Error(r.error);
    commit(() => {
      set.lineups.push({ ...r.lineup, id: "l" + Math.random().toString(16).slice(2, 10) });
      cur = set.lineups.length - 1; sel = null;
    });
    renderPlan(r);
    $("#planStatus").textContent = `Added "${r.lineup.name}"`;
  } catch (e) {
    $("#planStatus").textContent = `Plan failed: ${e.message}`;
  } finally {
    $("#planGo").disabled = false;
  }
}

function renderPlan(r) {
  const box = $("#planOut");
  box.innerHTML = "";
  const s = r.stage;
  box.append(h("div", { class: "help" }, `${s.map} · crown ${s.crown}/${s.crowns} at ${s.crown_mag}% · base HP ${s.base_hp.toLocaleString()} · restriction ${r.restriction}`));
  if (set.restriction !== r.restriction)
    box.append(h("div", { class: "warn" }, `⚠ This set is checked as "${set.restriction}" but the plan assumes "${r.restriction}". `,
      h("button", { class: "small", onclick: () => commit(() => { set.restriction = r.restriction; }) }, "Switch the set")));
  box.append(h("h3", { style: "margin-top:8px" }, "Threats"));
  for (const e of r.enemies.slice(0, 8)) {
    box.append(h("div", { class: "thr" }, h("span", { class: "w" }, Math.round(e.weight * 100) + "%"),
      h("span", {}, e.name.replace(/_/g, " "), e.boss ? h("b", { style: "color:var(--danger)" }, " boss") : null),
      h("span", { class: "muted" }, `${(e.traits.join("/") || "-")}`),
      h("span", { class: "s" }, `HP ${e.hp.toLocaleString()} · DPS ${e.dps.toLocaleString()} · range ${e.range}${e.abilities.length ? " · " + e.abilities.slice(0, 4).join(", ") : ""}`)));
  }
  const hz = Object.entries(s.hazards).map(([k, v]) => `${k} ${Math.round(v * 100)}%`).join(", ");
  if (hz) box.append(h("div", { class: "help" }, "Hazards: " + hz));
  box.append(h("h3", { style: "margin-top:8px" }, "Meta combos"));
  for (const n of r.combos) box.append(h("div", { class: "note" + (n.startsWith("Skipped") ? " skip" : "") }, n));
  if (s.guide) box.append(h("h3", { style: "margin-top:8px" }, `Fandom: ${s.guide.section}`), h("div", { class: "guide" }, s.guide.text));
}

// ---- UI wiring ----------------------------------------------------------------
function bindUi() {
  $("#sets").addEventListener("change", e => openSet(e.target.value));
  $("#newSet").addEventListener("click", async () => {
    const title = prompt("Title for the new lineup set:", "New lineups");
    if (!title) return;
    const r = await (await fetch("/new", { method: "POST", body: JSON.stringify({ title, restriction: set ? set.restriction : "4crown" }) })).json();
    if (r.error) return status(r.error);
    await loadSets(r.slug);
  });
  $("#restriction").addEventListener("change", e => commit(() => { set.restriction = e.target.value; }));
  $("#undo").addEventListener("click", undo);
  $("#redo").addEventListener("click", redo);
  $("#render").addEventListener("click", async () => {
    status("Rendering…");
    clearTimeout(saveTimer); await save();
    const j = await (await fetch(`/render/${slug}`, { method: "POST", body: "{}" })).json();
    status(j.ok ? `Rendered lineups/${slug}/lineups.md` : `Render failed: ${j.error}`);
  });
  const bindText = (id, get, setv) => $(id).addEventListener("change", e => commit(() => setv(e.target.value)));
  bindText("#luName", null, v => { lineup().name = v; });
  bindText("#luPurpose", null, v => { lineup().purpose = v; });
  bindText("#luNotes", null, v => { lineup().notes = v; });
  bindText("#setTitle", null, v => { set.title = v; });
  bindText("#setNotes", null, v => { set.notes = v; });
  $("#addLu").addEventListener("click", () => commit(() => {
    set.lineups.push({ id: "l" + Math.random().toString(16).slice(2, 10), name: `Lineup ${set.lineups.length + 1}`, purpose: "", notes: "", slots: Array(10).fill(null) });
    cur = set.lineups.length - 1; sel = null;
  }));
  $("#dupLu").addEventListener("click", () => commit(() => {
    const c = JSON.parse(JSON.stringify(lineup()));
    c.id = "l" + Math.random().toString(16).slice(2, 10); c.name += " (copy)";
    set.lineups.splice(cur + 1, 0, c); cur++;
  }));
  $("#delLu").addEventListener("click", () => {
    if (set.lineups.length < 2) return status("A set keeps at least one lineup");
    if (!confirm(`Delete "${lineup().name}"?`)) return;
    commit(() => { set.lineups.splice(cur, 1); cur = Math.max(0, cur - 1); });
  });
  const move = d => commit(() => { const j = cur + d; if (j < 0 || j >= set.lineups.length) return; [set.lineups[cur], set.lineups[j]] = [set.lineups[j], set.lineups[cur]]; cur = j; });
  $("#upLu").addEventListener("click", () => move(-1));
  $("#downLu").addEventListener("click", () => move(1));

  $("#search").addEventListener("input", e => { pool.q = e.target.value; renderPool(); });
  $("#sort").addEventListener("change", e => { pool.sort = e.target.value; renderPool(); });
  $("#dropForm").addEventListener("change", renderPool);
  $$(".tabs button").forEach(b => b.addEventListener("click", () => {
    $$(".tabs button").forEach(x => x.classList.toggle("on", x === b));
    for (const t of ["live", "near", "finder", "plan"]) $(`#tab-${t}`).hidden = t !== b.dataset.tab;
  }));

  document.addEventListener("keydown", e => {
    const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !typing) { e.preventDefault(); return undo(); }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y" && !typing) { e.preventDefault(); return redo(); }
    if (typing) { if (e.key === "Escape") document.activeElement.blur(); return; }
    if (e.key === "/") { e.preventDefault(); $("#search").focus(); return; }
    if (sel === null) return;
    const s = lineup().slots[sel];
    const u = s && UNITS.get(s.unit_id);
    if (e.key === "Delete" || e.key === "Backspace") { if (s) commit(() => { lineup().slots[sel] = null; }); }
    else if (e.key.toLowerCase() === "f" && u) {
      const forms = u.forms.map(f => f.form), i = forms.indexOf(s.form);
      commit(() => { s.form = forms[(i + (e.shiftKey ? forms.length - 1 : 1)) % forms.length]; });
    }
    else if (e.key.toLowerCase() === "t" && u && hasTalents(u)) commit(() => { s.talents = !s.talents; });
    else if (e.key === "ArrowRight") { sel = Math.min(9, sel + 1); renderBoard(); renderInspector(); }
    else if (e.key === "ArrowLeft") { sel = Math.max(0, sel - 1); renderBoard(); renderInspector(); }
    else if (e.key === "ArrowDown") { sel = Math.min(9, sel + 5); renderBoard(); renderInspector(); }
    else if (e.key === "ArrowUp") { sel = Math.max(0, sel - 5); renderBoard(); renderInspector(); }
    else if (e.key === "Escape") { sel = null; renderBoard(); renderInspector(); }
  });
}

boot();
