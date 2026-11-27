import { create_section } from "./dashboard-section.js";
import { requested_case } from "./dashboard-reports.js";
import { layout_is_custom, read_layout, save_layout } from "./layout-store.js";

const form = document.getElementById("layout-form");
const search = document.getElementById("layout-search");
const status = document.getElementById("layout-status");
const summary = document.getElementById("edit-summary");
const tabs = [...form.querySelectorAll("[data-kind]")];
const reset = document.getElementById("reset-layout");
const save = document.getElementById("save-layout");
const rows = { plates: [], bones: [] };
const profile_fields = new Map();
const hosts = new Map();
let model;
let kind = "plates";
let selected;

const draw = create_section(document.getElementById("reference-canvas"), id => {
  selected = id;
  search.value = "";
  show_kind(rows.plates.some(row => row.member.id === id) ? "plates" : "bones");
  rows[kind].find(row => row.member.id === id).tr.scrollIntoView({ block: "nearest" });
});

function show_kind(next) {
  kind = next;
  for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.kind === kind));
  document.getElementById("plates-table").hidden = kind !== "plates";
  document.getElementById("bones-table").hidden = kind !== "bones";
  document.getElementById("plate-hint").hidden = kind !== "plates";
  document.getElementById("bone-hint").hidden = kind !== "bones";
  filter();
  draw(model, null, selected);
}

function filter() {
  const query = search.value.trim().toLowerCase();
  let matches = 0;
  for (const { tr, member } of rows[kind]) {
    tr.hidden = !tr.dataset.search.includes(query);
    tr.classList.toggle("selected", member.id === selected);
    if (!tr.hidden) matches++;
  }
  document.getElementById("layout-empty").hidden = matches > 0;
}

function update_rows() {
  const host_enabled = new Map(rows.plates.map(({ member, enabled }) => [member.id, enabled.checked]));
  for (const list of Object.values(rows)) {
    for (const row of list) {
      const has_host = !row.member.plate || host_enabled.get(row.member.plate);
      row.enabled.disabled = !has_host;
      row.active = has_host && row.enabled.checked;
      row.tr.classList.toggle("inactive", !row.active);
      row.tr.querySelector(".layout-count").textContent = row.active ? row.member.count : 0;
      for (const { field, locked } of row.fields) field.disabled = locked || !row.active;
    }
  }
  const counts = Object.values(rows).map(list => list.reduce((n, row) => n + (row.active ? row.member.count : 0), 0));
  summary.textContent = `启用板段 ${counts[0]} 件，纵骨 ${counts[1]} 件。件数已计入左右舷。`;
}

function add_row(member, type) {
  const plate = type === "plates";
  const tr = document.getElementById(type + "-rows").insertRow();
  const label = plate ? member.name : `${member.plate} · ${member.group}`;
  tr.dataset.search = `${member.id} ${label}`.toLowerCase();
  const enabled = document.createElement("input");
  enabled.type = "checkbox";
  enabled.setAttribute("aria-label", `${member.id} 启用`);
  tr.insertCell().append(enabled);
  const id = document.createElement("button");
  id.type = "button";
  id.className = "member-button";
  id.textContent = member.id;
  id.onclick = () => {
    selected = member.id;
    filter();
    draw(model, null, selected);
  };
  const detail = document.createElement("small");
  detail.textContent = label;
  tr.insertCell().append(id, detail);
  tr.insertCell().className = "layout-count";
  const fields = [];

  function number(key, name, value, min, max, locked = false) {
    const field = document.createElement("input");
    field.type = "number";
    field.setAttribute("aria-label", `${member.id} ${name}`);
    field.step = "any";
    field.min = min;
    field.max = max;
    field.required = true;
    tr.insertCell().append(field);
    fields.push({ key, field, value, locked });
  }

  if (plate) {
    const curved = member.id.startsWith("BG");
    number("dy", "横向偏移", 0, -Math.min(member.y1, member.y2), model.b / 2 - Math.max(member.y1, member.y2), curved || member.count === 1);
    number("dz", "竖向偏移", 0, -Math.min(member.z1, member.z2), model.depth + 2.25 - Math.max(member.z1, member.z2), curved);
  } else {
    const host = hosts.get(member.plate);
    const dy = host.id === "BG-01" ? .7 : host.y2 - host.y1;
    const dz = host.id === "BG-01" ? 0 : host.z2 - host.z1;
    const length = Math.hypot(dy, dz);
    const along = ((member.y - host.y1) * dy + (member.z - host.z1) * dz) / length;
    const start = host.count === 1 ? -host.y1 : 0;
    number("offset", "沿板偏移", 0, start - along + 1e-7, length - along - 1e-7);
    const select = document.createElement("select");
    select.setAttribute("aria-label", `${member.id} 型材类别`);
    select.add(new Option("球扁钢", "HP"));
    select.add(new Option("焊接 T 型", "T"));
    if (!profile_fields.has(member.group)) profile_fields.set(member.group, []);
    const peers = profile_fields.get(member.group);
    peers.push(select);
    select.onchange = () => peers.forEach(peer => { peer.value = select.value; });
    tr.insertCell().append(select);
  }
  number("s", "间距", member.s, .001, model.b);
  if (!plate) number("be", "带板宽度", member.be, .001, model.b);
  number("span", "跨距", member.span, .001, 30);
  rows[type].push({ member, tr, enabled, fields });
}

function default_profile(group) {
  return group.endsWith("-T") ? "T" : "HP";
}

function fill(layout = {}) {
  for (const [type, list] of Object.entries(rows)) {
    for (const { member, enabled, fields } of list) {
      const edit = layout[type]?.[member.id] ?? {};
      enabled.checked = edit.enabled ?? true;
      for (const { key, field, value } of fields) field.value = edit[key] ?? value;
    }
  }
  for (const [group, fields] of profile_fields) {
    for (const field of fields) field.value = layout.profiles?.[group] ?? default_profile(group);
  }
  update_rows();
}

function capture_layout() {
  const layout = {};
  for (const [type, list] of Object.entries(rows)) {
    layout[type] = {};
    for (const row of list) {
      const edit = {};
      if (!row.enabled.checked) edit.enabled = false;
      for (const { key, field, value } of row.fields) {
        if (!field.disabled && field.valueAsNumber !== value) {
          edit[key] = field.valueAsNumber;
        }
      }
      if (Object.keys(edit).length) layout[type][row.member.id] = edit;
    }
  }
  layout.profiles = {};
  for (const [group, fields] of profile_fields) {
    if (fields[0].value !== default_profile(group)) layout.profiles[group] = fields[0].value;
  }
  return layout;
}

form.noValidate = true;
form.addEventListener("submit", event => {
  event.preventDefault();
  const invalid = form.querySelector("input:invalid");
  if (invalid) {
    search.value = "";
    show_kind(invalid.closest("table").id === "plates-table" ? "plates" : "bones");
    invalid.reportValidity();
    return;
  }
  const layout = capture_layout();
  save_layout(layout);
  status.textContent = layout_is_custom(layout) ? "自定义配置已保存。" : "已保存基准配置。";
});
form.addEventListener("input", event => {
  if (event.target === search) return;
  update_rows();
  status.textContent = "有未保存的更改。";
});
reset.onclick = () => {
  fill();
  status.textContent = "已恢复基准值，保存后生效。";
};
search.addEventListener("input", filter);
for (const tab of tabs) tab.onclick = () => show_kind(tab.dataset.kind);

async function initialize() {
  const response = await fetch("../data/fr122_geometry.json");
  if (!response.ok) throw new Error("基准构件读取失败");
  model = { b: 28.8, depth: 14.6, radius: 1.7, ...await response.json() };
  for (const plate of model.plates) {
    plate.effective ||= plate.id.startsWith("BG");
    hosts.set(plate.id, plate);
    add_row(plate, "plates");
  }
  for (const bone of model.bones) add_row(bone, "bones");
  fill(read_layout());
  show_kind(kind);
  reset.disabled = save.disabled = false;
  const requested = requested_case();
  if (requested) {
    for (const link of document.querySelectorAll("[data-input-link]")) {
      link.href = link.href.split("?")[0] + "?case=" + encodeURIComponent(requested);
    }
    if (requested !== "draft") {
      document.querySelector("[data-result-link]").href = "dashboard.html?case=" + encodeURIComponent(requested);
    }
  }
}

initialize().catch(error => {
  console.error(error);
  summary.textContent = "基准构件未加载，请运行 python start_web.py 打开页面。";
});
