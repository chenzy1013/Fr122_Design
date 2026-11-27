"""用一套课程参数计算 Fr122 设计，输出 HTML 简报和 JSON 计算记录。"""

import argparse
import json
from pathlib import Path

from fr122.model import load_model
from fr122.pipeline import calculate
from fr122.rules import read_input
from fr122.summary import summary_html


ROOT = Path(__file__).resolve().parent


def run(input_path: Path, output_path: Path) -> dict:
    inputs = read_input(input_path)
    model = load_model(ROOT / "data")
    result = calculate(model, inputs, input_path.stem)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(summary_html(result), encoding="utf-8")
    output_path.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?", default=ROOT / "inputs" / "D_1.json")
    parser.add_argument("-o", "--output", type=Path, help="指定输出 HTML 的路径")
    args = parser.parse_args()
    output = args.output or ROOT / "output" / f"{args.input.stem}_Fr122.html"
    if output.suffix.lower() != ".html":
        parser.error("输出路径应使用 .html 后缀。")
    if output.with_suffix(".json").resolve() == args.input.resolve():
        parser.error("JSON 计算记录的路径与输入文件相同，请更换输出路径。")
    try:
        result = run(args.input, output)
    except (OSError, ValueError) as error:
        parser.exit(2, f"输入错误：{error}\n")
    print(result["status_text"])
    if result["final"]:
        print(f'最终毛面积 {result["final"]["section"]["gross"]:.6f} m^2')
    print(output.resolve())
    print(output.with_suffix(".json").resolve())
    return 0 if result["final"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
