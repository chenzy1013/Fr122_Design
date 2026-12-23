const $ = (id) => document.getElementById(id);
const labels = ["工况一", "工况二"];
const load_fields = [["Msh", "中拱静水弯矩", "kN·m"], ["Mss", "中垂静水弯矩", "kN·m"],
  ["Nsh", "正静水剪力", "kN"], ["Nss", "负静水剪力", "kN"]];
const state = {
  settings: null, layout: { plates: {}, bones: {} }, kind: "plates", component: "",
  manifest: null, run: "", stage: "07", work_case: labels[0], record: null, candidate_page: 0,
  filter: "all", file: "", timer: null, generation: 0, preview: 0, drawing: {}, progress_steps: [],
};

function node(tag, text, attrs = {}) {
  const el = document.createElement(tag);
  if (text !== undefined && text !== null) el.textContent = text;
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  return el;
}

function button(text, click, options = {}) {
  const el = node("button", text, { type: "button", ...options });
  el.addEventListener("click", click);
  return el;
}

async function request(url, params) {
  const response = await fetch(url, params);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "无法读取本地结果。");
  return data;
}

function fileURL(path, run = state.run) {
  return `/files/${encodeURIComponent(run)}/${path.split("/").map(encodeURIComponent).join("/")}`;
}

function renderInput() {
  const options = [...state.settings.presets.map((p) => [p.group, `${p.group} 组`]), ["custom", "自定义"]];
  $("preset").replaceChildren(...options.map(([value, text]) => node("option", text, { value })));
  for (const [i, label] of labels.entries()) {
    const group = node("div", null, { class: "load-col" });
    group.append(node("h3", label));
    for (const [key, name, unit] of load_fields) {
      const control = node("label", `${name} `);
      control.append(node("span", unit), node("input", null, { type: "number", step: "any", required: "", name: `${i}_${key}` }));
      group.append(control);
    }
    $("load-grid").append(group);
  }
  $("preset").addEventListener("change", () => applyPreset($("preset").value));
  $("task-form").addEventListener("input", (event) => {
    if (event.target.matches('input[type="number"]')) $("preset").value = "custom";
  });
  $("task-form").addEventListener("submit", startRun);
  $("preset").value = "D";
  applyPreset("D");
}

function applyPreset(name) {
  const data = state.settings.presets.find((p) => p.group === name);
  if (!data) return;
  const fields = $("task-form").elements;
  fields.L.value = data.L;
  fields.d.value = data.d;
  for (const [i, load] of data.cases.entries()) {
    for (const [key] of load_fields) fields[`${i}_${key}`].value = load[key];
  }
}

async function startRun(event) {
  event.preventDefault();
  if ($("run-btn").disabled) return;
  const fields = new FormData(event.currentTarget);
  const payload = { group: fields.get("preset") === "custom" ? "自定义" : fields.get("preset"),
    L: Number(fields.get("L")), d: Number(fields.get("d")),
    cases: labels.map((_, i) => Object.fromEntries(load_fields.map(([key]) => [key, Number(fields.get(`${i}_${key}`))]))),
    layout: state.layout, fem_check: fields.has("fem_check") };
  $("run-btn").disabled = true;
  $("feedback").textContent = "";
  clearTimeout(state.timer);
  ++state.generation;
  showProgress(payload.group, payload.fem_check);
  try {
    const data = await request("/api/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    $("run-select").prepend(runOption({ run: data.run, group: payload.group }));
    $("run-select").value = data.run;
    openRun(data.run, true);
  } catch (error) {
    $("feedback").textContent = error.message;
    $("run-btn").disabled = false;
    $("calculation-progress").close();
    $("run-btn").focus();
  }
}

function layoutChanged() {
  const count = Object.keys(state.layout.plates).length + Object.keys(state.layout.bones).length;
  $("layout-status").textContent = count ? `构件布置 · ${count} 项调整` : "查看构件布置";
  $("layout-feedback").textContent = count ? `已为下一次运行记录 ${count} 项构件调整。` : "当前采用课程布置。";
  localStorage.setItem("fr122-course-layout", JSON.stringify(state.layout));
  renderMemberDetail();
  sketch($("input-drawing"));
  sketch($("layout-drawing"));
}

function updateComponent(id, field, value, default_value = 0) {
  const changes = state.layout[state.kind];
  const row = changes[id] ?? {};
  if (value === default_value) delete row[field];
  else row[field] = value;
  if (Object.keys(row).length) changes[id] = row;
  else delete changes[id];
  layoutChanged();
}

function setDrawingView(canvas, view) {
  state.drawing[canvas.id] = view;
  for (const peer of document.querySelectorAll(`[data-drawing="${canvas.id}"] button`)) {
    peer.setAttribute("aria-pressed", peer.dataset.region === view);
  }
  sketch(canvas);
}

function renderMemberDetail() {
  const detail = $("member-detail");
  const geom = state.settings.geometry;
  const plate = geom.plates.find((p) => p.id === state.component);
  const bone = geom.bones.find((b) => b.id === state.component);
  if (!plate && !bone) {
    detail.replaceChildren(node("p", "选择构件即可查看坐标。", { class: "helper" }));
    return;
  }
  const coords = ([y,z]) => `(${y.toFixed(3)}, ${z.toFixed(3)})`;
  const obj = plate ?? bone;
  const disabled = plate ? state.layout.plates[plate.id]?.enabled === false :
    !(state.layout.bones[bone.id]?.enabled ?? bone.default_enabled ?? true) || state.layout.plates[bone.plate]?.enabled === false;
  const heading = node("p", null);
  heading.append(node("strong", obj.id), node("span", plate ? plate.name : `宿主板 ${bone.plate}　${bone.direction}`));
  if (disabled) heading.append(node("span", "停算", { class: "feedback" }));
  const location = plate ? `端点 ${platePoints(plate).map(coords).join(" 至 ")} m` :
    `根部 ${coords(boneRoot(bone, geom.plates.find((p) => p.id === bone.plate)))} m`;
  detail.replaceChildren(heading, node("p", location));
}

function selectMember(id, from_drawing = false) {
  state.component = id;
  const kind = state.settings.geometry.plates.some((plate) => plate.id === id) ? "plates" : "bones";
  if (from_drawing) {
    state.kind = kind;
    for (const el of document.querySelectorAll("[data-kind]")) el.setAttribute("aria-pressed", el.dataset.kind === kind);
    const filter = $("component-filter");
    const obj = state.settings.geometry[kind].find((item) => item.id === id);
    const name = kind === "plates" ? obj.name : obj.plate;
    if (!`${id} ${name}`.toLowerCase().includes(filter.value.trim().toLowerCase())) filter.value = "";
    renderComponents();
  }
  const list = $("component-list");
  for (const row of list.querySelectorAll("[data-member]")) row.classList.toggle("current", row.dataset.member === id);
  if (from_drawing) {
    const row = list.querySelector(`[data-member="${id}"]`);
    if (row) list.scrollTop += row.getBoundingClientRect().top - list.getBoundingClientRect().top - 48;
  }
  const canvas = $("layout-drawing");
  const view = state.drawing[canvas.id] ?? "all";
  setDrawingView(canvas, from_drawing || labelOffset(view,id) ? view : memberView(id));
  renderMemberDetail();
}

function renderComponents() {
  const group = state.kind;
  const is_plate = group === "plates";
  const edits = state.layout[group];
  const fields = is_plate ? ["dy", "dz"] : ["offset"];
  const query = $("component-filter").value.trim().toLowerCase();
  const table = node("table");
  const header = node("tr");
  for (const name of ["编号", is_plate ? "板段" : "宿主板", "纳入"]) header.append(node("th", name, { scope: "col" }));
  for (const name of is_plate ? ["Δy（m）", "Δz（m）"] : ["沿板偏移（m）"]) {
    header.append(node("th", name, { scope: "col", class: "coord-cell" }));
  }
  const head = node("thead");
  head.append(header);
  const body = node("tbody");
  for (const obj of state.settings.geometry[group]) {
    const name = is_plate ? obj.name : obj.plate;
    if (query && !`${obj.id} ${name}`.toLowerCase().includes(query)) continue;
    const row = node("tr", null, { "data-member": obj.id });
    if (obj.id === state.component) row.classList.add("current");
    const select = () => {
      if (state.component !== obj.id || !labelOffset(state.drawing["layout-drawing"],obj.id)) selectMember(obj.id);
    };
    row.addEventListener("focusin", select);
    row.addEventListener("click", select);
    const default_enabled = obj.default_enabled ?? true;
    const checked = edits[obj.id]?.enabled ?? default_enabled;
    const host_enabled = is_plate || state.layout.plates[obj.plate]?.enabled !== false;
    const toggle = node("input", null, { type: "checkbox", "aria-label": `${obj.id} 纳入计算` });
    toggle.checked = checked && host_enabled;
    toggle.disabled = !host_enabled;
    toggle.addEventListener("change", () => updateComponent(obj.id, "enabled", toggle.checked, default_enabled));
    const included = node("td");
    included.append(toggle);
    const id_cell = node("td", null, { class: "component-id" });
    id_cell.append(button(obj.id, select, { class: "member-link", "aria-label": `定位 ${obj.id}` }));
    row.append(id_cell, node("td", name, { class: "component-name" }), included);
    for (const field of fields) {
      const label = field === "offset" ? "沿板偏移" : `Δ${field.slice(1)}`;
      const input = node("input", null, { type: "number", step: "0.001", "aria-label": `${obj.id} ${label}（m）` });
      input.value = edits[obj.id]?.[field] ?? 0;
      input.disabled = obj.id === "CL-BL" || obj.id.startsWith("BG-") || (is_plate && obj.count === 1 && field === "dy");
      input.addEventListener("change", () => {
        if (input.value === "") input.value = 0;
        if (Number.isFinite(input.valueAsNumber)) updateComponent(obj.id, field, input.valueAsNumber);
      });
      const td = node("td");
      td.append(input);
      row.append(td);
    }
    body.append(row);
  }
  table.append(head, body);
  $("component-list").replaceChildren(body.rows.length ? table : node("p", "未找到匹配构件。", { class: "helper" }));
}

async function listRuns() {
  const runs = await request("/api/runs");
  const select = $("run-select");
  select.replaceChildren(...runs.map(runOption));
  if (state.run) select.value = state.run;
  return runs;
}

function runOption(run) {
  return node("option", `${run.run} · ${run.group} 组`, { value: run.run });
}

function showProgress(group, fem_check) {
  const dialog = $("calculation-progress");
  if (dialog.open) return;
  $("progress-group").textContent = group === "自定义" ? group : `${group} 组`;
  const steps = state.settings.steps.filter(({ id }) => id !== "08" || fem_check);
  state.progress_steps = steps;
  $("progress-bar").max = steps.length;
  $("progress-bar").value = 0;
  $("progress-feedback").textContent = "";
  $("progress-steps").replaceChildren(...steps.map(({ id, title }) => {
    const row = node("li", null, { "data-status": "待开始" });
    row.append(node("b", id), node("span", title), node("small", "待开始"));
    return row;
  }));
  renderProgress({});
  dialog.showModal();
}

function renderProgress(progress) {
  const steps = state.progress_steps;
  const active = steps.findIndex(({ id }) => id === progress.active);
  const completed = Math.max(0, active);
  const count = `已完成 ${completed} / ${steps.length} 步`;
  const caption = active < 0 ? "正在建立运行记录…" : `${count} · 正在进行${steps[active].title}`;
  const details = (progress.cases ?? []).map(({ label, status, rounds, candidates }) => {
    if (status) return `${label} ${status}`;
    if (progress.active === "05" && rounds) return `${label} 已校核第 ${rounds - 1} 轮`;
    if (progress.active === "06" && candidates) return `${label} 已试算 ${candidates} 个候选`;
    return `${label} 计算中`;
  }).join("\n");
  const bar = $("progress-bar");
  if (bar.value !== completed) bar.value = completed;
  if (bar.getAttribute("aria-valuetext") !== count) bar.setAttribute("aria-valuetext", count);
  if ($("progress-status").textContent !== caption) $("progress-status").textContent = caption;
  if ($("progress-detail").textContent !== details) $("progress-detail").textContent = details;
  for (const [i, row] of Array.from($("progress-steps").children).entries()) {
    const status = i < completed ? "已完成" : i === active ? "进行中" : "待开始";
    if (row.dataset.status === status) continue;
    row.dataset.status = status;
    row.lastElementChild.textContent = status;
    if (i === active) row.setAttribute("aria-current", "step");
    else row.removeAttribute("aria-current");
  }
}

function openRun(run, tracking = false) {
  if (!run) return;
  clearTimeout(state.timer);
  state.run = run;
  state.manifest = null;
  state.work_case = labels[0];
  resetRecord();
  const generation = ++state.generation;
  const manifest_url = fileURL("manifest.json");
  const progress_url = `/api/runs/${encodeURIComponent(run)}/progress`;
  let failures = 0;
  const update = async () => {
    try {
      const data = await request(tracking ? progress_url : manifest_url);
      if (generation !== state.generation) return;
      if (data.status === "计算中") {
        tracking = true;
        failures = 0;
        $("run-btn").disabled = true;
        showProgress(data.group, data.fem_check);
        $("progress-feedback").textContent = "";
        renderProgress(data);
        state.timer = setTimeout(update, 650);
        return;
      }
      const result = tracking ? await request(manifest_url) : data;
      if (generation !== state.generation) return;
      state.stage = result.error || result.active === "08" ? result.active : "07";
      state.manifest = result;
      $("run-select").value = run;
      $("run-btn").disabled = false;
      if (tracking) {
        if (location.hash !== "#results") history.pushState(null, "", "#results");
        showView();
        $("calculation-progress").close();
        $("results-title").focus({ preventScroll: true });
      } else {
        renderResults();
      }
    } catch (error) {
      if (generation !== state.generation) return;
      if (tracking && ++failures < 3) {
        $("progress-feedback").textContent = "暂时无法读取计算进度，正在重试。";
        state.timer = setTimeout(update, 1000);
        return;
      }
      $("run-btn").disabled = false;
      if ($("calculation-progress").open) $("calculation-progress").close();
      $(location.hash === "#results" ? "run-status" : "feedback").textContent = error.message;
    }
  };
  update();
}

function resetRecord() {
  state.record = null;
  state.candidate_page = 0;
  state.filter = "all";
  state.file = "";
}

function renderResults() {
  const run = state.manifest;
  if (!run) return;
  $("run-status").textContent = run.error ? `${run.status}。${run.error}`
    : [`${run.group} 组`, run.status, run.fem_status].filter(Boolean).join("　");
  const steps = run.stages.map((stage) => {
    const el = button(null, () => { state.stage = stage.id; resetRecord(); renderResults(); });
    el.append(node("b", stage.id), node("span", stage.title));
    if (stage.id === state.stage) el.setAttribute("aria-current", "step");
    return el;
  });
  $("steps").replaceChildren(...steps);
  const current = run.stages.find((stage) => stage.id === state.stage);
  const box = $("result-stage");
  box.replaceChildren(node("h2", `${current.id} ${current.title}`, { class: "stage-title" }), node("p", current.description, { class: "stage-desc" }));
  const cases = Object.keys(current.cases);
  if (!cases.length) {
    showFiles(box, stepFiles(current));
    return;
  }
  if (!cases.includes(state.work_case)) state.work_case = cases[0];
  const switcher = node("div", null, { class: "switch result-switch", "aria-label": "结果工况" });
  for (const label of cases) switcher.append(button(label, () => { state.work_case = label; resetRecord(); renderResults(); }, { "aria-pressed": label === state.work_case }));
  box.append(switcher);
  const branch = current.cases[state.work_case];
  if (branch.status) box.append(node("p", branch.status, { class: "branch-status" }));
  if (current.id === "07") {
    const summary = run.summary.find((entry) => entry.case === state.work_case);
    if (summary?.area !== undefined) showMetrics(box, [
      `基准面积 ${summary.baseline.toFixed(6)} m²`, `最终面积 ${summary.area.toFixed(6)} m²`,
      `减幅 ${(100 * summary.saving).toFixed(3)}%`, `弯曲比 ${summary.bend.toFixed(8)}`,
    ]);
  }
  if (current.id === "05" || current.id === "06") {
    renderRecords(box, branch, current);
  } else {
    const initial_file = current.id === "08" ? "优化截面_Q1_应力分布.png" : undefined;
    showFiles(box, stepFiles(current, branch.files), initial_file);
  }
}

function showMetrics(parent, entries) {
  const row = node("div", null, { class: "metrics" });
  row.append(...entries.map((text) => node("span", text)));
  parent.append(row);
}

function renderRecords(box, branch, stage) {
  const candidate = stage.id === "06";
  const records = candidate ? branch.candidates : branch.rounds;
  if (candidate && branch.candidate_count !== undefined) showMetrics(box, [
    `候选 ${branch.candidate_count} 个`, `接纳 ${branch.accepted_count} 个`, `选定编号 ${branch.selection}`,
  ]);
  const layout = node("div", null, { class: "record-layout" });
  const list = node("div", null, { class: "record-list", "aria-label": candidate ? "优化候选" : "基准轮次" });
  const detail = node("div", null, { class: "record-detail" });
  const select = (id) => { state.record = id; state.file = ""; renderResults(); };
  list.append(button("本工况总表", () => select(null), { "aria-pressed": state.record === null }));
  let shown = records;
  if (candidate && records.length) {
    const controls = node("div", null, { class: "record-controls" });
    const filter = node("select", null, { "aria-label": "候选阶段筛选" });
    const options = [["all", "全部候选"], ["pass", "已接纳"], ["fail", "已淘汰"]];
    filter.replaceChildren(...options.map(([value, text]) => node("option", text, { value })));
    filter.value = state.filter;
    filter.addEventListener("change", () => { state.filter = filter.value; state.candidate_page = 0; select(null); });
    controls.append(filter);
    const filtered = records.filter((r) => state.filter === "all" || (state.filter === "pass") === (r.status === "接纳"));
    const page_size = 10;
    const jump = node("form", null, { class: "candidate-jump" });
    const number = node("input", null, {
      type: "text", inputmode: "numeric", pattern: "[0-9]+", required: "",
      placeholder: "候选编号", "aria-label": "候选编号",
    });
    number.addEventListener("input", () => number.setCustomValidity(""));
    jump.append(number, node("button", "跳转", { type: "submit", class: "secondary" }));
    jump.addEventListener("submit", (event) => {
      event.preventDefault();
      const id = Number(number.value);
      const index = records.findIndex((r) => r.id === id);
      if (index === -1) {
        number.setCustomValidity("当前工况没有这个候选编号。");
        number.reportValidity();
        return;
      }
      const filtered_index = filtered.findIndex((r) => r.id === id);
      if (filtered_index === -1) state.filter = "all";
      state.candidate_page = Math.floor((filtered_index === -1 ? index : filtered_index) / page_size);
      select(id);
      $("candidate-title").focus();
    });
    controls.append(jump);
    const count = Math.max(1, Math.ceil(filtered.length / page_size));
    const current = Math.min(state.candidate_page, count - 1);
    const go = (step) => { state.candidate_page = current + step; renderResults(); };
    const controls_page = node("div", null, { class: "pagination" });
    const prev = button("上一页", () => go(-1), { class: "secondary" });
    const next = button("下一页", () => go(+1), { class: "secondary" });
    prev.disabled = current === 0;
    next.disabled = current === count - 1;
    controls_page.append(prev, node("span", `${current + 1} / ${count}`), next);
    controls.append(controls_page);
    list.append(controls);
    shown = filtered.slice(current * page_size, (current + 1) * page_size);
  }
  for (const record of shown) {
    const el = button(null, () => select(record.id), { "aria-pressed": state.record === record.id });
    el.append(node("span", record.title), node("small", record.status, { class: ["淘汰", "有超限"].includes(record.status) ? "warning" : "" }));
    list.append(el);
  }
  const selected = records.find((e) => e.id === state.record);
  if (selected) {
    const title_attrs = candidate ? { id: "candidate-title", tabindex: "-1" } : {};
    detail.append(node("h3", `${selected.title} · ${selected.status}`, title_attrs));
    showMetrics(detail, [`面积 ${selected.section.gross.toFixed(6)} m²`, `甲板侧模数 ${selected.section.wd.toFixed(6)} m³`, `弯曲比 ${selected.ratios.bend.toFixed(6)}`]);
    if (!candidate || selected.failed.length) {
      const notes = node("div", null, { class: "record-notes" });
      if (!candidate) {
        const changes = node("div");
        changes.append(node("h4", "本轮改动"), itemList(splitItems(selected.change)));
        notes.append(changes);
      }
      if (selected.failed.length) {
        const failed = node("div");
        failed.append(node("h4", "超限项目"), itemList(selected.failed));
        notes.append(failed);
      }
      detail.append(notes);
    }
    if (candidate) {
      const comparisons = node("div", null, { class: "candidate-changes" });
      detail.append(comparisons);
      renderCandidateChanges(comparisons, records, selected);
    }
    showFiles(detail, stepFiles(stage, selected.files, false));
  } else {
    detail.append(node("h3", `${state.work_case}总表`));
    showFiles(detail, stepFiles(stage, branch.files));
  }
  layout.append(list, detail);
  box.append(layout);
}

function sizeDiff(before, after) {
  return Object.entries(after)
    .filter(([id, size]) => before[id] !== size)
    .map(([id, size]) => [id, before[id], size]);
}

async function renderCandidateChanges(container, records, selected) {
  const run = state.run;
  const baseline = state.manifest.stages.find((stage) => stage.id === "05").cases[state.work_case];
  const base_file = baseline.files.find((file) => file.name === "基准实选尺寸.csv");
  const by_id = new Map(records.map((record) => [record.id, record]));
  const snapshots = new Map();
  const plateSize = (value) => `${Number(value).toFixed(1)} mm`;
  const getSizes = (id) => {
    if (!snapshots.has(id)) {
      const sizes = id ? request(fileURL(by_id.get(id).files[0].path, run)).then(({ plate, bone }) => ({
        ...Object.fromEntries(Object.entries(plate).map(([key, value]) => [key, plateSize(value)])),
        ...bone,
      })) : fetch(fileURL(base_file.path, run)).then(async (response) => {
        if (!response.ok) throw new Error("05 独立基准的尺寸文件未能打开。");
        return Object.fromEntries(csvRows(await response.text()).slice(1).map(
          ([key, kind, , size]) => [key, kind === "板材" ? plateSize(size) : size],
        ));
      });
      snapshots.set(id, sizes);
    }
    return snapshots.get(id);
  };
  const status = node("p", "正在读取构件尺寸…", { class: "helper", role: "status" });
  container.append(status);
  try {
    const [base, start, current] = await Promise.all([getSizes(0), getSizes(selected.start), getSizes(selected.id)]);
    if (!container.isConnected) return;
    const columns = ["构件编号", "修改前", "修改后"];
    const current_rows = sizeDiff(start, current);
    const cumulative_rows = sizeDiff(base, current);
    const origin = selected.start ? by_id.get(selected.start).title : "05 独立基准";
    container.replaceChildren(
      node("h4", `本次调整（起点为${origin}）`),
      current_rows.length ? buildTable(columns, current_rows, "本次调整") : node("p", "构件尺寸与起点相同。", { class: "helper" }),
      node("h4", "累计调整（从 05 独立基准到当前候选）"),
      cumulative_rows.length ? buildTable(columns, cumulative_rows, "累计调整") : node("p", "构件尺寸与 05 独立基准相同。", { class: "helper" }),
    );
    if (!selected.start) return;
    const history = node("details", null, { class: "candidate-history" });
    history.append(node("summary", "查看前序已接纳方案的逐次调整"));
    history.addEventListener("toggle", async () => {
      if (!history.open || history.children.length > 1) return;
      const loading = node("p", "正在读取前序方案…", { class: "helper", role: "status" });
      history.append(loading);
      try {
        const chain = [];
        for (let id = selected.start; id; id = by_id.get(id).start) chain.push(by_id.get(id));
        const prior = chain.reverse();
        const sizes = await Promise.all(prior.map(({ id }) => getSizes(id)));
        const rows = prior.flatMap((record, i) =>
          sizeDiff(i ? sizes[i - 1] : base, sizes[i]).map((row) => [record.title, ...row]));
        loading.replaceWith(buildTable(["已接纳方案", ...columns], rows, "前序逐次调整"));
      } catch (error) {
        loading.textContent = error.message;
      }
    });
    container.append(history);
  } catch (error) {
    status.textContent = error.message;
  }
}

function stepFiles(stage, files = [], include_output = true) {
  const guides = [{ name: "步骤说明.md", path: `/guides/${stage.id}.md`, type: "guide" }];
  if (stage.id === "02") guides.push({ name: "控制条款.md", path: "/guides/02-clauses.md", type: "guide" });
  const output = include_output ? stage.files.filter((f) => f.name !== "步骤说明.md") : [];
  return [...guides, ...files, ...output];
}

function showFiles(container, files, initial_file) {
  if (!files.length) {
    container.append(node("p", "本步骤暂未生成文件。", { class: "helper" }));
    return;
  }
  const file = files.find((item) => item.path === state.file)
    || files.find((item) => item.name === initial_file)
    || files.find((item) => item.type === "csv")
    || files[0];
  const nav = node("div", null, { class: "files", "aria-label": "过程文件" });
  for (const item of files) nav.append(button(item.name, () => { state.file = item.path; renderResults(); }, {
    class: "secondary", "aria-pressed": item.path === file.path,
  }));
  const preview = node("section", null, { class: "preview" });
  container.append(nav, preview);
  previewFile(preview, file);
}

function csvRows(text) {
  const rows = [];
  let row = [], field = "", quoted = false;
  for (let i = text.charCodeAt(0) === 0xfeff ? 1 : 0; i < text.length; i++) {
    const c = text[i];
    if (c === '"' && quoted && text[i + 1] === '"') { field += '"'; i++; }
    else if (c === '"') quoted = !quoted;
    else if (c === "," && !quoted) { row.push(field); field = ""; }
    else if ((c === "\n" || c === "\r") && !quoted) {
      row.push(field); rows.push(row); row = []; field = "";
      if (c === "\r" && text[i + 1] === "\n") i++;
    } else field += c;
  }
  if (row.length || field) { row.push(field); rows.push(row); }
  return rows;
}

function buildTable(columns, rows, label, format = (value) => node("td", value), numeric = []) {
  const top = node("tr");
  top.append(...columns.map((name, i) => node("th", name, { scope: "col", class: numeric[i] ? "number" : "" })));
  const head = node("thead");
  head.append(top);
  const body = node("tbody");
  body.append(...rows.map((row) => {
    const tr = node("tr");
    tr.append(...row.map(format));
    return tr;
  }));
  const table = node("table");
  table.append(head, body);
  const scroll = node("div", null, { class: "table-scroll", tabindex: "0", role: "region", "aria-label": label });
  scroll.append(table);
  return scroll;
}

function splitItems(text) {
  return text.split(/[、；;\r\n]+/).map((item) => item.trim()).filter(Boolean);
}

function itemList(items) {
  const list = node("ul", null, { class: "item-list" });
  list.append(...items.map((item) => node("li", item)));
  return list;
}

function guideArticle(text, legacy_round = false) {
  const article = node("article", null, { class: "step-guide" });
  // 文件名和表格内容均按纯文本插入。
  function inline(tag, value) {
    const el = node(tag);
    value.split("`").forEach((part, i) => {
      el.append(i % 2 ? node("code", part) : part);
    });
    return el;
  }
  let paragraph = [], list, tableBody;
  const finishParagraph = () => {
    if (paragraph.length) article.append(inline("p", paragraph.join(" ")));
    paragraph = [];
  };
  const lines = text.split(/\r?\n/);
  const readable = legacy_round ? lines.flatMap((source) => {
    const line = source.trim().replace(/。$/, "");
    const failed = line.startsWith("超限项为");
    if (!failed && !line.includes("→")) return [source];
    return [failed ? "## 超限项目" : "## 本轮改动", ...splitItems(failed ? line.slice(4) : line).map((item) => `- ${item}`)];
  }) : lines;
  for (const source of readable) {
    const line = source.trim();
    const heading = /^(#{1,3}) (.+)$/.exec(line);
    const bullet = /^- (.+)$/.exec(line);
    if (line.startsWith("|") && line.endsWith("|")) {
      finishParagraph();
      list = null;
      const cells = line.slice(1, -1).split("|").map((cell) => cell.trim());
      if (cells.every((cell) => /^:?-{3,}:?$/.test(cell))) continue;
      const header = !tableBody;
      const row = node("tr");
      for (const cell of cells) row.append(inline(header ? "th" : "td", cell));
      if (header) {
        const table = node("table");
        table.createTHead().append(row);
        tableBody = table.createTBody();
        article.append(table);
      } else tableBody.append(row);
      continue;
    }
    tableBody = null;
    if (bullet) {
      finishParagraph();
      if (!list) {
        list = node("ul");
        article.append(list);
      }
      list.append(inline("li", bullet[1]));
      continue;
    }
    list = null;
    if (!line || heading || line.startsWith("> ")) finishParagraph();
    if (heading) article.append(node(`h${heading[1].length + 2}`, heading[2]));
    else if (line.startsWith("> ")) article.append(node("div", line.slice(2), { class: "guide-formula" }));
    else if (line) paragraph.push(line);
  }
  finishParagraph();
  return article;
}

function processTable(file, columns, rows) {
  const supplementary = state.settings.detail_checks;
  if (file.name === "校核汇总.csv" && ["04","05"].includes(state.stage)) {
    const item = columns.indexOf("校核项目"), status = columns.indexOf("判定");
    return [columns, rows.filter((row) => !supplementary.includes(row[item]) || row[status] !== "通过")];
  }
  if (!["基准逐轮索引.csv","优化候选索引.csv"].includes(file.name)) return [columns, rows];
  const names = ["编号","轮次","起点","判定","目标面积_m²","超限项目","改动","总纵弯曲","总纵剪切",
    "板格压屈","板格剪屈","纵骨屈曲","邻近实腹区验算","最小 W/I","局部板厚","纵骨局部 W/I",
    "中和轴_m","甲板侧模数_m³","船底模数_m³"];
  if (!columns.includes("超限项目")) {
    const baseline = file.name === "基准逐轮索引.csv";
    const stage = state.manifest.stages.find((entry) => entry.id === (baseline ? "05" : "06"));
    const records = stage.cases[state.work_case][baseline ? "rounds" : "candidates"];
    const reasons = new Map(records.map((record) => [record.id,record.failed.join("、")]));
    columns = [...columns,"超限项目"];
    rows = rows.map((row) => [...row,reasons.get(Number(row[0])) ?? ""]);
  }
  const visible = names.filter((name) => columns.includes(name));
  const indices = visible.map((name) => columns.indexOf(name));
  return [visible, rows.map((row) => indices.map((i) => row[i]))];
}

async function previewFile(preview, file) {
  const generation = ++state.preview;
  const url = file.type === "guide" ? file.path : fileURL(file.path);
  if (file.type !== "guide") {
    const header = node("div", null, { class: "file-meta" });
    header.append(node("span", file.name),node("a", "下载文件", { href: url, download: file.name }));
    preview.append(header);
  }
  if (file.type === "png") {
    const plot = node("img", null, { src: url, alt: file.name });
    plot.addEventListener("error", () => plot.replaceWith(node("p", "应力图未能打开。", { class: "feedback" })));
    preview.append(plot);
    return;
  }
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error("过程文件未能打开。");
    const text = await response.text();
    if (generation !== state.preview || !preview.isConnected) return;
    if (file.type === "guide" || file.type === "md") {
      preview.append(guideArticle(text, file.name === "本轮说明.md" && !/^## /m.test(text)));
      return;
    }
    if (file.type !== "csv") {
      preview.append(node("pre", text));
      return;
    }
    const [source_columns = [], ...source_rows] = csvRows(text);
    const [columns,rows] = processTable(file,source_columns,source_rows);
    const isNumber = (value) => value?.trim() && Number.isFinite(Number(value));
    const numericColumns = columns.map((_, i) => {
      const values = rows.map((r) => r[i]).filter((v) => v?.trim());
      return values.length > 0 && values.every(isNumber);
    });
    const checks = new Set(state.settings.check_labels);
    const format = (value, i) => {
      const label = columns[i] ?? "";
      if (label === "改动" || label === "超限项目") {
        const cell = node("td", null, { class: label === "改动" ? "reading-cell change-cell" : "reading-cell" });
        if (value?.trim()) cell.append(itemList(splitItems(value)));
        return cell;
      }
      const key = /^(编号|起点|轮次|件数|根数|工况)$/.test(label);
      const attrs = numericColumns[i] ? { class: key ? "number key-cell" : "number", title: value } : {};
      const digits = checks.has(label) || /比|减幅|_m[²³⁴]|中和轴_m|波浪系数/.test(label) ? 6 :
        /_MPa|_kN|_cm[³⁴]/.test(label) ? 2 : /公式值/.test(label) ? 4 : /_mm/.test(label) ? 2 : 3;
      const num = Number(value);
      const formatted = isNumber(value) && !key ?
        (label === "面积减幅" ? `${(num * 100).toFixed(3)}%` : num.toFixed(digits)) : value;
      return node("td", formatted, attrs);
    };
    const page_size = 100;
    if (rows.length <= page_size) {
      preview.append(buildTable(columns, rows, file.name, format, numericColumns));
      return;
    }
    let page = 0;
    const page_count = Math.ceil(rows.length / page_size);
    const pagination = node("div", null, { class: "pagination csv-pagination", role: "group", "aria-label": "表格分页" });
    const showPage = (index) => {
      page = index;
      const start = page * page_size;
      const end = Math.min(start + page_size, rows.length);
      const next_table = buildTable(columns, rows.slice(start, end), file.name, format, numericColumns);
      if (pagination.nextElementSibling) pagination.nextElementSibling.replaceWith(next_table);
      else pagination.after(next_table);
      count.textContent = `第 ${page + 1} / ${page_count} 页 · 第 ${start + 1}–${end} 行，共 ${rows.length} 行`;
      prev.disabled = page === 0;
      next.disabled = page === page_count - 1;
    };
    const prev = button("上一页", () => showPage(page - 1), { class: "secondary" });
    const next = button("下一页", () => showPage(page + 1), { class: "secondary" });
    const count = node("span", null, { role: "status" });
    pagination.append(prev, count, next);
    preview.append(pagination);
    showPage(0);
  } catch (error) {
    if (preview.isConnected) preview.append(node("p", error.message, { class: "feedback" }));
  }
}

function showView() {
  const name = location.hash.slice(1) || "input";
  const view = ["input", "layout", "results"].includes(name) ? name : "input";
  for (const page of document.querySelectorAll("main.page")) page.hidden = page.id !== view;
  for (const link of document.querySelectorAll("nav [data-view]")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (view === "layout") { renderComponents(); layoutChanged(); }
  if (view === "input") sketch($("input-drawing"));
  if (view === "results" && state.manifest) renderResults();
  window.scrollTo(0, 0);
}

async function boot() {
  state.settings = await request("/api/settings");
  try { state.layout = JSON.parse(localStorage.getItem("fr122-course-layout")) || state.layout; } catch { /* Keep the course layout. */ }
  renderInput();
  for (const bar of document.querySelectorAll(".drawing-switch")) {
    for (const [key, view] of Object.entries(drawing_views)) {
      const el = button(view.title, () => setDrawingView($(bar.dataset.drawing),key),
        { "aria-pressed": key==="all", "data-region": key });
      bar.append(el);
    }
  }
  $("component-filter").addEventListener("input", renderComponents);
  for (const el of document.querySelectorAll("[data-kind]")) el.addEventListener("click", () => {
    state.kind = el.dataset.kind; state.component = "";
    for (const peer of document.querySelectorAll("[data-kind]")) peer.setAttribute("aria-pressed", peer === el);
    renderComponents();
    renderMemberDetail();
    sketch($("layout-drawing"));
  });
  $("layout-drawing").addEventListener("click", (event) => {
    const id = drawingMemberAt(event.currentTarget,event);
    if (id) selectMember(id,true);
  });
  $("reset-layout").addEventListener("click", () => {
    state.layout = { plates: {}, bones: {} }; state.component = ""; renderComponents(); layoutChanged();
  });
  $("run-select").addEventListener("change", (event) => openRun(event.target.value));
  $("calculation-progress").addEventListener("cancel", (event) => event.preventDefault());
  window.addEventListener("hashchange", showView);
  window.addEventListener("resize", () => { sketch($("input-drawing")); sketch($("layout-drawing")); });
  const runs = await listRuns();
  if (runs.length) openRun(runs[0].run);
  else $("run-status").textContent = "填写任务参数并运行，过程文件会在此处出现。";
  showView();
  layoutChanged();
}

boot().catch((error) => { $("feedback").textContent = error.message; });
