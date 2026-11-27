"use strict";

const runtime = new URL("./vendor/pyodide/", self.location.href);
const project_files = [
  "fr122/__init__.py",
  "fr122/model.py",
  "fr122/rules.py",
  "fr122/evaluate.py",
  "fr122/search.py",
  "fr122/pipeline.py",
  "fr122/summary.py",
  "data/fr122_geometry.json",
  "data/bulb_flats.csv",
];
let environment;

async function install_project(py) {
  py.FS.mkdirTree("/course/fr122");
  py.FS.mkdirTree("/course/data");
  await Promise.all(project_files.map(async file => {
    const response = await fetch(new URL("../" + file, self.location.href));
    if (!response.ok) throw new Error("本地项目文件无法读取：" + file);
    py.FS.writeFile("/course/" + file, new Uint8Array(await response.arrayBuffer()));
  }));
}

async function initialize() {
  importScripts(new URL("pyodide.js", runtime).href);
  const py = await loadPyodide({
    indexURL: runtime.href,
    // 使用静态资源后缀，避免标准库被浏览器下载管理器接管。
    stdLibURL: new URL("python_stdlib.data", runtime).href,
  });
  await Promise.all([py.loadPackage("numpy"), install_project(py)]);
  py.runPython(`
import json
import sys
from pathlib import Path

root = Path("/course")
sys.path.insert(0, str(root))
from fr122.model import load_model
from fr122.pipeline import calculate
from fr122.summary import summary_html

model = load_model(root / "data")

def run_report(payload):
    request = json.loads(payload)
    try:
        result = calculate(model.with_layout(request.get("layout")), request["inputs"], request["label"])
    except ValueError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
    return json.dumps({
        "key": request["key"],
        "result": result,
        "summary": summary_html(result),
    }, ensure_ascii=False, allow_nan=False)
`);
  return py;
}

self.addEventListener("message", async ({data}) => {
  try {
    if (!environment) {
      self.postMessage({stage: "正在加载本地计算环境…"});
      environment = await initialize();
    }
    self.postMessage({stage: "正在校核、调整尺寸并优化…"});
    const run = environment.globals.get("run_report");
    try {
      self.postMessage(JSON.parse(run(JSON.stringify(data))));
    } finally {
      run.destroy();
    }
  } catch (error) {
    self.postMessage({error: environment ? "计算中断，请检查参数后重试。"
                                        : "本地计算环境加载失败，请重启页面后重试。",
                      detail: error?.stack || error?.message || JSON.stringify(error)});
  }
});
