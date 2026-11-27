import { read_report, requested_case, saved_cases } from "./dashboard-reports.js";
import { create_section } from "./dashboard-section.js";
import { create_report } from "../fr122/report-content.js";

const by_id = id => document.getElementById(id);
const display = (value, places) => value == null ? "—" : value.toFixed(places);
const over_limit = value => value > 1 + 1e-12;
const case_control = by_id("result-case");
const stage_control = by_id("result-stage");
const search = by_id("member-search");
const filter = by_id("member-filter");
const order = by_id("member-order");
const tabs = document.querySelectorAll("[data-type]");
const result_view = by_id("result");
const download = by_id("download");
const download_record = by_id("download-record");
const overview = by_id("dashboard-overview");
const detail = by_id("report-content");
const section_links = [...document.querySelectorAll("[data-section]")];
const overview_sections = new Set(["overview", "section-view", "member-view"]);
const page_size = 12;
const samples = {
  sample_D_1: "D_1",
  sample_D_2: "D_2",
};

let report;
let stages;
let stage;
let members;
let render_details;
let current_type = "plates";
let active = "";
let page = 0;

function element(tag, text, class_name) {
  const item = document.createElement(tag);
  if (text != null) item.textContent = text;
  if (class_name) item.className = class_name;
  return item;
}

function list_members() {
  const plates = report.model.plates.map((plate, index) => {
    const result = stage.plate[index];
    return {
      id: plate.id, name: plate.name, count: plate.count,
      size: display(result.t, 1), required: display(result.min, 3), extra: display(result.net, 3),
      ratio: Math.max(...result.buck, ...result.shear), rule: result.rule,
    };
  });
  const bones = report.model.bones.map((bone, index) => {
    const result = stage.bone[index];
    return {
      id: bone.id, name: bone.plate, count: bone.count,
      size: result.spec, required: display(result.w_min, 2), extra: display(result.w, 2),
      ratio: Math.max(...result.buck.flat(), result.flange), rule: result.rule,
    };
  });
  return { plates, bones };
}

function filtered_members() {
  const term = search.value.trim().toLocaleLowerCase();
  return members[current_type].filter(member => {
    const match = [member.id, member.name, member.size].some(part => part.toLocaleLowerCase().includes(term));
    return match && (filter.value === "all" || over_limit(member.ratio));
  }).sort((a, b) => order.value === "ratio" ? b.ratio - a.ratio : a.id.localeCompare(b.id, undefined, { numeric: true }));
}

function render_table() {
  const plates = current_type === "plates";
  const headers = plates ? ["编号", "板段位置", "数量", "实选厚度 mm", "厚度下限 mm", "净厚 mm", "屈曲比"]
    : ["编号", "所属板段", "数量", "实选规格 mm", "要求 W cm³", "实选 W cm³", "屈曲比"];
  const header = element("tr");
  headers.forEach((name, index) => {
    const cell = element("th", name, index >= 2 && (index !== 3 || plates) ? "num" : "");
    cell.scope = "col";
    header.append(cell);
  });
  by_id("member-head").replaceChildren(header);

  const data = filtered_members();
  const pages = Math.max(1, Math.ceil(data.length / page_size));
  page = Math.min(page, pages - 1);
  const rows = data.slice(page * page_size, (page + 1) * page_size).map(member => {
    const row = element("tr", null, member.id === active ? "selected" : "");
    const id_cell = element("td");
    const button = element("button", member.id, "member-button");
    button.type = "button";
    button.dataset.member = member.id;
    button.setAttribute("aria-pressed", String(member.id === active));
    id_cell.append(button);
    row.append(id_cell, element("td", member.name), element("td", member.count, "num"),
      element("td", member.size, plates ? "num" : ""), element("td", member.required, "num"), element("td", member.extra, "num"),
      element("td", display(member.ratio, 5), over_limit(member.ratio) ? "num over-text" : "num"));
    return row;
  });
  if (!rows.length) {
    const row = element("tr");
    const cell = element("td", "当前条件下没有匹配的构件。");
    cell.colSpan = headers.length;
    row.append(cell);
    rows.push(row);
  }
  by_id("member-rows").replaceChildren(...rows);
  by_id("member-count").textContent = `${data.length} / ${members[current_type].length} 项`;
  by_id("page-count").textContent = `${page + 1} / ${pages}`;
  by_id("prev-page").disabled = page === 0;
  by_id("next-page").disabled = page === pages - 1;
}

function set_member_type(type) {
  current_type = type;
  page = 0;
  for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.type === type));
}

function show_selection() {
  const panel = by_id("member-selection");
  const plate = members.plates.find(member => member.id === active);
  const bone = members.bones.find(member => member.id === active);
  const member = plate ?? bone;
  if (!member) {
    panel.textContent = "点击剖面或构件编号，查看该阶段的实选尺寸。";
    return;
  }
  const size = plate ? `实选 ${plate.size} mm，净厚 ${plate.extra} mm` : `${bone.size}，带板 W ${bone.extra} cm³`;
  panel.textContent = `${member.id} · ${member.name} · ${size} · 屈曲比 ${display(member.ratio, 5)} · ${member.rule}`;
}

function select_member(id, from_drawing = false) {
  active = id;
  if (from_drawing) {
    set_member_type(members.plates.some(member => member.id === id) ? "plates" : "bones");
    search.value = "";
    filter.value = "all";
    page = Math.floor(filtered_members().findIndex(member => member.id === id) / page_size);
  }
  render_table();
  show_selection();
  draw_section(report.model, stage, active);
}

const draw_section = create_section(by_id("section-canvas"), id => select_member(id, true));

function render_stage() {
  stage = stages.get(stage_control.value);
  const items = [
    ["当前剖面毛面积", display(stage.section.gross, 6), "m²"],
    ["中和轴高度", display(stage.section.zn, 3), "m"],
    ["总纵弯曲利用比", display(stage.ratios.bend, 5), ""],
    ["最终面积减幅", report.improvement == null ? "—" : display(100 * report.improvement, 3), report.improvement == null ? "" : "%"],
  ];
  by_id("metrics").replaceChildren(...items.map(([name, number, unit]) => {
    const card = element("div", null, "metric");
    const value = element("dd", number);
    if (unit) value.append(element("small", unit));
    card.append(element("dt", name), value);
    return card;
  }));

  const status = by_id("stage-status");
  const failures = stage.failed;
  status.textContent = failures.length ? `${failures.length} 项超限` : report.layout ? "试算通过" : "通过";
  status.classList.toggle("over", Boolean(failures.length));
  const limit = Math.max(1.06, ...Object.values(stage.ratios)) * 1.025;
  const checks = Object.entries(report.labels).map(([key, label]) => {
    const value = stage.ratios[key];
    const check = element("div", null, failures.includes(key) ? "check over" : "check");
    const text = element("div", null, "check-label");
    if (report.unavailable_checks?.includes(key)) {
      text.append(element("span", label), element("span", "不适用"));
      check.append(text);
      return check;
    }
    const bar = element("div", null, "bar");
    const fill = element("span");
    bar.setAttribute("aria-hidden", "true");
    bar.style.setProperty("--limit", `${100 / limit}%`);
    fill.style.width = `${100 * value / limit}%`;
    bar.append(fill);
    text.append(element("span", label), element("strong", display(value, 5)));
    check.append(text, bar);
    return check;
  });
  by_id("checks").replaceChildren(...checks);
  members = list_members();
  render_table();
  show_selection();
  draw_section(report.model, stage, active);
}

function show_section() {
  if (!render_details || result_view.hidden) return;
  const hash = location.hash === "#report-view" ? "#loads" : location.hash;
  const link = section_links.find(item => item.hash === hash) ?? section_links[0];
  const section = link.hash.slice(1);
  const show_overview = overview_sections.has(section);
  overview.hidden = !show_overview;
  detail.hidden = show_overview;
  render_details(show_overview ? undefined : section);
  by_id("active-section").textContent = link.textContent;
  for (const item of section_links) {
    if (item === link) item.setAttribute("aria-current", "location");
    else item.removeAttribute("aria-current");
  }
  if (show_overview && section !== "overview") by_id(section).scrollIntoView();
  else window.scrollTo(0, 0);
}

async function read_text(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} 无法读取`);
  return response.text();
}

function set_download(link, filename, content, type) {
  if (link.hasAttribute("href")) URL.revokeObjectURL(link.href);
  link.href = URL.createObjectURL(new Blob([content], { type }));
  link.download = filename;
  link.hidden = false;
}

function show_report(record, source) {
  render_details?.();
  report = record.result;
  render_details = create_report(detail, report);
  const { model } = report;
  const definitions = [
    ["initial", "初选", report.initial],
    ["baseline", "可行基准", report.baseline],
    ["final", "最终", report.final],
  ];
  if (!report.baseline && report.rounds.length > 1) definitions.push(["last", "末轮调整", report.rounds.at(-1).data]);
  const available = definitions.filter(([, , data]) => data);
  stages = new Map(available.map(([stage_key, , data]) => [stage_key, data]));
  stage_control.replaceChildren(...available.map(([stage_key, name]) => new Option(name, stage_key)));
  stage_control.value = available.at(-1)[0];
  by_id("case-source").textContent = `${source} · ${report.status_text}`;
  by_id("section-meta").textContent = `距 Fr0 ${display(model.x, 2)} m · 型宽 ${display(model.b, 2)} m · 型深 ${display(model.depth, 2)} m · 坐标单位 m`;
  for (const link of document.querySelectorAll("[data-edit]")) link.href = `./?case=${case_control.value}`;
  document.querySelector("[data-layout-link]").href = `components.html?case=${case_control.value}`;

  const filename = `${record.key === "custom" ? "自定义" : record.key}_Fr122`;
  set_download(download, filename + ".html", record.summary, "text/html;charset=utf-8");
  set_download(download_record, filename + ".json", JSON.stringify(report), "application/json");

  active = "";
  search.value = "";
  filter.value = "all";
  set_member_type("plates");
  result_view.hidden = false;
  render_stage();
  show_section();
}

async function load_case(key) {
  case_control.disabled = true;
  by_id("case-source").textContent = "正在读取工况结果…";
  try {
    if (Object.hasOwn(samples, key)) {
      const sample = samples[key];
      const path = `../examples/${sample}_Fr122`;
      const [data, summary] = await Promise.all([read_text(path + ".json"), read_text(path + ".html")]);
      show_report({ key: sample, result: JSON.parse(data), summary }, "随附算例");
    } else {
      const record = await read_report(key);
      show_report(record, "浏览器计算");
    }
    const url = new URL(location.href);
    url.searchParams.set("case", key);
    history.replaceState(null, "", url);
  } catch (error) {
    console.error(error);
    result_view.hidden = download.hidden = download_record.hidden = true;
    by_id("case-source").textContent = "当前结果无法读取，可切换工况或重新计算。";
  } finally {
    case_control.disabled = false;
  }
}

stage_control.addEventListener("change", () => { page = 0; render_stage(); });
for (const tab of tabs) tab.addEventListener("click", () => { set_member_type(tab.dataset.type); render_table(); });
for (const control of [search, filter, order]) control.addEventListener("input", () => { page = 0; render_table(); });
by_id("prev-page").addEventListener("click", () => { page--; render_table(); });
by_id("next-page").addEventListener("click", () => { page++; render_table(); });
by_id("member-rows").addEventListener("click", event => {
  const button = event.target.closest("[data-member]");
  if (!button) return;
  select_member(button.dataset.member);
  by_id("member-rows").querySelector(".selected button")?.focus({ preventScroll: true });
});
window.addEventListener("hashchange", show_section);

async function initialize() {
  const [keys, recent] = await Promise.all([saved_cases(), read_report("latest")]).catch(() => [[], null]);
  for (const key of keys) {
    const label = key === "custom" ? "自定义参数" : `${key[0]} 组 · 工况${key.endsWith("1") ? "一" : "二"}`;
    case_control.add(new Option(label, key));
  }
  const requested = requested_case();
  const selected = keys.includes(requested) || Object.hasOwn(samples, requested) ? requested : recent?.key ?? "sample_D_1";
  case_control.value = selected;
  case_control.addEventListener("change", () => load_case(case_control.value));
  await load_case(selected);
}

initialize();
