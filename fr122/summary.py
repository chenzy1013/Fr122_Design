"""生成可直接打开和打印的单工况 HTML 简报。"""

from html import escape


def summary_html(result):
    inputs = {key: format(value, ",").removesuffix(".0") for key, value in result["inputs"].items()}
    final = result["final"]
    baseline = result["baseline"]
    rounds = result["rounds"]
    stage = final or rounds[-1]["data"]
    stage_name = "最终方案" if final else "末轮试算"
    reduction = result["improvement"]
    reduction_text = "—" if reduction is None else f"{reduction:.3%}"
    label = escape(result["input_name"])
    status = escape(result["status_text"])
    area_rows = []
    for name, data in (("局部初选", result["initial"]), ("可行基准", baseline), (stage_name, stage)):
        area = "—" if data is None else f'{data["section"]["gross"]:.6f}'
        area_rows.append(f'<tr><th scope="row">{name}</th><td>{area}</td></tr>')

    checks = []
    unavailable = result.get("unavailable_checks", [])
    controls = {"plate_buck": "plate", "shear_buck": "shear", "bone_buck": "bone"}
    for key, name in result["labels"].items():
        ratio = stage["ratios"][key]
        value = "—" if key in unavailable else f"{ratio:.6f}"
        if key in unavailable:
            outcome = "不适用"
        else:
            outcome = "超限" if key in stage["failed"] else "通过"
        member = stage["controls"].get(controls.get(key), "—")
        checks.append(f'<tr><th scope="row">{name}</th><td>{value}</td><td>{member}</td><td>{outcome}</td></tr>')

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fr122 设计简报 · {label}</title>
<style>
  body {{ max-width: 760px; margin: 28px auto; padding: 0 18px; color: #17263a;
          font: 15px/1.5 system-ui, "Microsoft YaHei", sans-serif; }}
  h1 {{ margin: 0; font-size: 28px; }}
  h2 {{ margin: 18px 0 6px; font-size: 17px; }}
  p {{ margin: 6px 0; }}
  table {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
  th, td {{ padding: 3px 8px; border-bottom: 1px solid #dce4ec; text-align: right; }}
  th:first-child {{ text-align: left; }}
  thead {{ background: #edf2f5; }}
  tbody th {{ font-weight: 500; }}
  @media print {{ body {{ margin: 0; padding: 0; font-size: 11pt; }} }}
</style>
</head>
<body>
<main>
  <h1>Fr122 横剖面设计简报</h1>
  <p>34,800 DWT 散货船第 3 货舱 · {label} · CCS 2022</p>
  <p><strong>{status}</strong></p>
  <h2>工况参数</h2>
  <p>规范船长 {inputs["L"]} m，结构吃水 {inputs["d"]} m。</p>
  <p>中拱、中垂静水弯矩 {inputs["Msh"]}、{inputs["Mss"]} kN·m。<br>
     正、负静水剪力 {inputs["Nsh"]}、{inputs["Nss"]} kN。</p>
  <h2>纵向构件面积</h2>
  <table>
    <thead><tr><th scope="col">尺寸阶段</th><th scope="col">毛面积（m²）</th></tr></thead>
    <tbody>{"".join(area_rows)}</tbody>
  </table>
  <p>相对本工况基准减幅 {reduction_text}，调整 {len(rounds) - 1} 轮，比较 {len(result["candidates"])} 个优化候选。</p>
  <h2>{stage_name}校核</h2>
  <table>
    <thead><tr><th scope="col">校核项目</th><th scope="col">利用比</th><th scope="col">控制构件</th><th scope="col">判定</th></tr></thead>
    <tbody>{"".join(checks)}</tbody>
  </table>
  <p>利用比限值 1.000。计算沿用课程 Fr122 剖面及支承假设，CCS 8.15.3 附加侧向屈曲暂缓。</p>
</main>
</body>
</html>
"""
