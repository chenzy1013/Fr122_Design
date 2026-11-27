"""命令行与浏览器共用的计算入口。"""

from .rules import CcsRules, validate_input
from .search import design


def calculate(model, inputs, input_name):
    inputs = validate_input(inputs)
    rules = CcsRules(model, inputs)
    result = design(model, rules)
    result.update(
        inputs=inputs,
        input_name=input_name,
        model=model.report_geometry(),
        loads=rules.report_loads(),
        references=rules.references,
        assumptions=rules.assumptions,
    )
    if getattr(model, "layout", None):
        result["layout"] = model.layout
        initial = result["initial"]
        result["unavailable_checks"] = [
            key for key, field in (("coaming", "coaming"), ("transverse", "transverse"),
                                   ("bone_buck", "bone"), ("local", "bone"), ("clearance", "clearance"))
            if not initial[field]
        ]
    return result
