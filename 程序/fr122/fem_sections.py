"""为二维截面校核准备原图和优化后的实选尺寸。"""

import json
from pathlib import Path
import re

import numpy as np

from .evaluate import Section
from .layout import course_geometry
from .model import Profile, load_model, tee_profile


ORIGINAL_SIZES = Path(__file__).resolve().parents[1] / "data" / "fr122_original_scantlings.json"


def read_scantlings(model, sizes):
    """把实选尺寸表转换成剖面计算用的板厚和型材。"""
    bulb_catalog = {profile.name: profile for profile in model.hp}
    thickness = np.array([float(sizes[plate["id"]]) for plate in model.plates])
    profiles = []
    for i, bone in enumerate(model.bones):
        name = sizes.get(bone["id"], "")
        if name.startswith("HP "):
            profile = bulb_catalog[name]
        elif name.startswith("T "):
            profile = tee_profile(*map(float, re.findall(r"\d+(?:\.\d+)?", name)))
        elif name.startswith("FB "):
            h, t = map(float, re.findall(r"\d+(?:\.\d+)?", name))
            profile = Profile(h, t, t, 0, h*t, h/2, t*h**3/12)
        elif not name and not (model.bone_effective[i] or model.bone_objective[i]):
            profile = Profile(0, 0, 0, 0, 0, 0, 0)
        else:
            raise ValueError(f"{bone['id']} 缺少可识别的实选规格 {name}")
        profiles.append(profile)
    return tuple(profiles), thickness


def reference_section(section, profiles):
    model = section.m
    shell = next(((outer, inner) for lo, hi, outer, inner in model.shear_bands
                  if lo <= section.zn < hi), None)
    if shell is None:
        raise ValueError("当前中和轴不在任何有效承剪板段内。")
    indices = [i for i in shell if i is not None]
    return {
        "section": section,
        "profiles": profiles,
        "na_names": [model.plates[i]["id"] for i in indices],
        "delta": 2 * sum(section.t[i] for i in indices),
    }


def original_design(data_path):
    source = json.loads(ORIGINAL_SIZES.read_text(encoding="utf-8"))
    sizes = {row["member"]: row["size"] for row in source["scantlings"]}
    effective = set(source["effective_members"])
    # 原图对照沿用课程型线和孔位，采用原图标注尺寸及相应有效构件。
    model = course_geometry(load_model(data_path))
    model.effective = np.array([p["id"] in effective for p in model.plates])
    model.bone_effective = np.array([b["id"] in effective for b in model.bones])
    model.bone_objective = np.array([b["id"] in sizes for b in model.bones])
    profiles, thickness = read_scantlings(model, sizes)
    return reference_section(Section(model, thickness, profiles), profiles)
