// Cat combo tier list. Scores come from combos.py via /combo-scores, so this page,
// the planner and the terminal agree on what a combo is worth.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(kid);
  return el;
};

const TIER_COLOR = { SSS: "#ff7f7f", SS: "#ffbf7f", S: "#ffdf7f", A: "#ffff7f", B: "#bfff7f", C: "#7fff7f", D: "#7fffff", E: "#7fbfff", F: "#bf7fbf" };
let UNITS = new Map(), DATA = null, selId = null;
const f = { effect: "", q: "", meta: false, avail: false, battle: true };

const icon = (uid, idx) => {
  const u = UNITS.get(uid);
  if (!u) return "";
  const forms = u.forms;
  const fm = forms[Math.min(idx, forms.length - 1)] || forms[0];
  return fm && fm.icon ? `/icon/${fm.icon}.png` : "";
};
const qColor = q => q >= 0.8 ? "#57d17a" : q >= 0.5 ? "#ffcf5a" : q > 0 ? "#ff9f5a" : "#888";

async function boot() {
  const cat = await (await fetch("/catalog")).json();
  for (const u of cat.units) UNITS.set(u.id, u);
  $("#effect").addEventListener("change", e => { f.effect = e.target.value; render(); });
  $("#q").addEventListener("input", e => { f.q = e.target.value.trim().toLowerCase(); render(); });
  for (const k of ["meta", "avail", "battle"]) $("#" + k).addEventListener("click", e => { f[k] = !f[k]; e.target.classList.toggle("on", f[k]); render(); });
  await load();
}

async function load() {
  DATA = await (await fetch("/combo-scores")).json();
  research();
  const eff = $("#effect"), keep = eff.value;
  eff.innerHTML = "";
  eff.append(h("option", { value: "" }, "All effects"));
  for (const e of [...new Set(DATA.combos.map(c => c.effect))].sort()) eff.append(h("option", { value: e }, e));
  eff.value = keep;
  render();
}

function visible() {
  return DATA.combos.filter(c =>
    (!f.meta || c.meta) && (!f.avail || c.available) && (!f.battle || c.battle || c.meta) &&
    (!f.effect || c.effect === f.effect) &&
    (!f.q || c.name.toLowerCase().includes(f.q) || c.members.some(m => (m.name || "").toLowerCase().includes(f.q))));
}

function render() {
  const board = $("#board");
  board.innerHTML = "";
  const list = visible();
  for (const t of DATA.tiers) {
    const row = list.filter(c => c.tier === t);
    if (!row.length) continue;
    board.append(h("div", { class: "tier" }, h("div", { class: "tl", style: `background:${TIER_COLOR[t]}` }, t),
      h("div", { class: "tc" }, row.map(card))));
  }
  if (!list.length) board.append(h("div", { class: "help" }, "No combos match these filters."));
  if (selId !== null) detail(DATA.combos.find(c => c.id === selId));
}

function card(c) {
  return h("div", { class: "card" + (c.id === selId ? " sel" : ""), onclick: () => { selId = c.id; render(); } },
    h("div", { class: "hd" }, h("span", { class: "n", title: c.name }, c.name), h("span", { class: "sc" }, c.score.toFixed(2))),
    h("div", { class: "ef" }, `${c.effect} ${c.level}`, c.meta ? h("span", { class: "tag meta" }, "meta") : null,
      c.override ? h("span", { class: "tag ov" }, "yours") : null, c.available ? null : h("span", { class: "tag na" }, "not owned")),
    h("div", { class: "ms" }, c.members.map(m => member(m))));
}

function member(m) {
  return h("div", { class: "m" + (m.q < 0.35 ? " dead" : ""), title: `${m.name}: ${m.why}${m.limited ? " (limited)" : ""}${m.owned ? "" : " (not owned)"}` },
    h("img", { src: icon(m.unit_id, m.form_idx), alt: m.name }),
    h("span", { class: "q", style: `background:${qColor(m.q)}` }, m.q.toFixed(1)));
}

function detail(c) {
  const side = $("#side");
  side.innerHTML = "";
  if (!c) return;
  const names = ids => ids.map(id => (DATA.combos.find(x => x.id === id) || {}).name || id).join(", ");
  side.append(h("h3", {}, c.name),
    h("div", { class: "kv" }, h("span", {}, "Effect"), h("b", {}, `${c.effect} ${c.level} (${c.value})`)),
    h("div", { class: "kv" }, h("span", {}, "Effect value E" + (c.conditional ? " (needs the ability in your lineup)" : "")), h("b", {}, c.E)),
    c.effect === "Research Power" ? h("div", { class: "help" }, `Research is a flat ${(c.value * 0.088).toFixed(2)} s off every recharge (2 s floor), valued as the spawn-rate gain on the ${DATA.research.units} units in your saved lineups.`) : null,
    h("div", { class: "kv" }, h("span", {}, "Dead slots D"), h("b", {}, c.dead_slots)),
    h("div", { class: "kv" }, h("span", {}, `Score = E / (D + ${DATA.weights.size_cost} × ${c.size}) × sharing`), h("b", {}, c.score)),
    h("div", { class: "kv" }, h("span", {}, "Tier"), h("b", {}, c.tier + (c.override ? ` (computed ${c.computed_tier})` : ""))));
  side.append(h("h3", {}, "Members"));
  for (const m of c.members)
    side.append(h("div", { class: "mrow" }, h("div", { class: "m" }, h("img", { src: icon(m.unit_id, m.form_idx) })),
      h("div", {}, h("b", {}, m.name), h("div", { class: "help" }, `quality ${m.q} · ${m.why}${m.rarity ? " · " + m.rarity : ""}${m.limited ? " · limited" : ""}${m.owned ? "" : " · not owned"}`))));
  if (c.shares_with.length) side.append(h("h3", {}, "Shares members with"), h("div", { class: "help" }, names(c.shares_with)));
  side.append(h("h3", {}, "Your tier"));
  const sel = h("select", {}, h("option", { value: "" }, "Computed"), DATA.tiers.map(t => h("option", { value: t }, t)));
  sel.value = c.override ? c.tier : "";
  sel.addEventListener("change", async () => {
    await fetch("/combo-tier", { method: "POST", body: JSON.stringify({ id: c.id, tier: sel.value || null }) });
    await load();
  });
  side.append(sel, h("div", { class: "help", style: "margin-top:4px" }, "Saved to lineups/_combo_tiers.json; wins over the computed tier."));
}

function research() {
  const r = DATA.research, el = $("#research");
  if (!el) return;
  el.textContent = r.units
    ? `Research measured on your ${r.units} fielded units: ` + Object.entries(r.gain).map(([k, g]) => `${k} +${Math.round(g * 100)}%`).join(", ") + " spawn rate."
    : "No saved lineups to measure Research on; using the v16.0 figures.";
}

boot();
