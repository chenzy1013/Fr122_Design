import { read_report, requested_case, save_report } from "./dashboard-reports.js";
import { layout_is_custom, read_layout } from "./layout-store.js";

const form = document.getElementById("design-form");
const { group, case: load_case } = form.elements;
const inputs = ["L", "d", "Msh", "Mss", "Nsh", "Nss"].map(name => form.elements.namedItem(name));
const button = document.getElementById("calculate");
const status = document.getElementById("run-status");
const groups = new Map();
const draft_key = "fr122-input-draft";
let worker;

function write_values(values) {
  for (const input of inputs) input.value = values[input.name];
}

function select_preset() {
  const preset = groups.get(group.value);
  load_case.disabled = !preset;
  if (preset) write_values({ L: preset.L, d: preset.d, ...preset.cases[Number(load_case.value)] });
  status.textContent = "";
  update_layout_links();
}

function update_layout_links() {
  for (const link of document.querySelectorAll("[data-layout-link]")) {
    const key = group.value === "custom" ? "draft" : `${group.value}_${Number(load_case.value) + 1}`;
    link.href = `components.html?case=${key}`;
    link.onclick = () => {
      if (key === "draft") sessionStorage.setItem(draft_key, JSON.stringify(inputs.map(input => input.value)));
    };
  }
}

function show_layout() {
  document.getElementById("active-layout").textContent = layout_is_custom(read_layout())
    ? "下次计算将使用已保存的自定义配置。"
    : "使用 Fr122 基准配置。";
}

window.addEventListener("pageshow", show_layout);

function set_busy(busy) {
  form.setAttribute("aria-busy", String(busy));
  group.disabled = button.disabled = busy;
  load_case.disabled = busy || group.value === "custom";
  for (const input of inputs) input.readOnly = busy;
}

function show_error(message) {
  set_busy(false);
  status.textContent = message;
  status.classList.add("over-text");
}

function start_worker() {
  worker = new Worker("worker.js");
  worker.addEventListener("message", async ({ data }) => {
    if (data.stage) {
      status.textContent = data.stage;
      return;
    }
    if (data.error) {
      if (data.detail) console.error(data.detail);
      show_error(data.error);
      return;
    }
    try {
      await save_report(data);
      location.assign("dashboard.html?case=latest");
    } catch (error) {
      console.error(error);
      show_error("计算已完成，但浏览器无法保存本次结果。");
    }
  });
  worker.addEventListener("error", () => {
    worker.terminate();
    worker = undefined;
    show_error("计算模块无法启动，请重新加载页面。");
  });
  return worker;
}

group.addEventListener("change", select_preset);
load_case.addEventListener("change", select_preset);
for (const input of inputs) {
  input.addEventListener("input", () => {
    group.value = "custom";
    load_case.disabled = true;
    status.textContent = "";
    update_layout_links();
  });
}

form.addEventListener("submit", event => {
  event.preventDefault();
  const current_inputs = Object.fromEntries(inputs.map(input => [input.name, input.valueAsNumber]));
  const custom = group.value === "custom";
  const second = load_case.value === "1";
  const label = custom ? "自定义参数" : `${group.value} 组 · 工况${second ? "二" : "一"}`;
  const key = custom ? "custom" : `${group.value}_${second ? 2 : 1}`;
  status.classList.remove("over-text");
  status.textContent = "正在准备计算…";
  set_busy(true);
  (worker ?? start_worker()).postMessage({ inputs: current_inputs, label, key, layout: read_layout() });
});

async function initialize() {
  const response = await fetch("presets.json");
  if (!response.ok) throw new Error("工况数据无法读取");
  const { groups: entries } = await response.json();
  for (const entry of entries) {
    groups.set(entry.group, entry);
    group.add(new Option(entry.group + " 组", entry.group));
  }
  const requested = requested_case();
  const saved = requested ? await read_report(requested).catch(() => null) : null;
  if (requested) {
    for (const link of document.querySelectorAll("[data-return]")) {
      const url = new URL(link.href);
      url.searchParams.set("case", requested);
      link.href = url.href;
    }
  }
  const preset = /^(?:sample_)?([A-I])_([12])$/.exec(saved?.key ?? requested ?? "") ?? [null, "D", "1"];
  const draft = requested === "draft" ? JSON.parse(sessionStorage.getItem(draft_key)) : null;
  group.value = draft || saved?.key === "custom" ? "custom" : preset[1];
  load_case.value = String(Number(preset[2]) - 1);
  set_busy(false);
  select_preset();
  show_layout();
  if (saved) write_values(saved.result.inputs);
  if (draft) inputs.forEach((input, index) => { input.value = draft[index]; });
}

initialize().catch(error => {
  console.error(error);
  status.textContent = "工况数据未加载，请运行 python start_web.py 打开页面。";
});
