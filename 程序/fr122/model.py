"""基准型线、构件安装数据和离散规格库。"""

import json
from dataclasses import dataclass
from itertools import product
from math import hypot, isfinite
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Profile:
    height: float
    web: float
    bf: float
    tf: float
    area: float
    cg: float
    ix: float
    tee: bool = False

    @property
    def depth(self):
        return self.height + self.tf if self.tee else self.height

    @property
    def name(self):
        if self.tee:
            return f"T {self.height:g}×{self.web:g} + {self.bf:g}×{self.tf:g}"
        return f"HP {self.height:g}×{self.web:g}"


def tee_profile(h, tw, bf, tf):
    aw, af = h * tw, bf * tf
    zw, zf = h / 2, h + tf / 2
    cg = (aw * zw + af * zf) / (aw + af)
    ix = aw * (h**2 / 12 + (zw - cg)**2) + af * (tf**2 / 12 + (zf - cg)**2)
    return Profile(h, tw, bf, tf, aw + af, cg, ix, True)


class Geometry:
    b = 28.8
    depth = 14.6
    cb = 0.701
    x = 96.2
    k = 0.78
    ey = 315.0
    e = 206000.0
    rho = 1.025
    zt = 14.77391
    zo = 15.53391
    deck_load = 2 * 9.81
    grab = 20.0
    frame = 0.80
    radius = 1.70
    bottom_height = 1.75
    box_width = 2.40
    clearance = 1.30

    def __init__(self, plates, bones, hp, tees, profile_types=None):
        self.plates, self.bones = plates, bones
        self.pi = {row["id"]: i for i, row in enumerate(plates)}
        self.bi = {row["id"]: i for i, row in enumerate(bones)}
        self.groups = list(dict.fromkeys(row["group"] for row in bones))
        self.gi = {group: i for i, group in enumerate(self.groups)}
        self.host = np.array([self.pi[row["plate"]] for row in bones], dtype=int)
        self.gid = np.array([self.gi[row["group"]] for row in bones], dtype=int)
        self.members = [np.flatnonzero(self.gid == i) for i in range(len(self.groups))]
        self.profile_types = {group: (profile_types or {}).get(group, "T" if group.endswith("-T") else "HP")
                              for group in self.groups}
        self.catalogs = [tees if self.profile_types[group] == "T" else hp for group in self.groups]
        self.hp = hp
        self.tees = tees
        self.y1, self.z1, self.y2, self.z2, self.length, self.count, self.s, self.span = (
            np.array([row[key] for row in plates], dtype=float)
            for key in ("y1", "z1", "y2", "z2", "length", "count", "s", "span")
        )
        self.active = np.array([row.get("enabled", True) for row in plates], dtype=bool)
        self.count *= self.active
        self.effective = self.active & np.array([bool(row["effective"]) or row["id"].startswith("BG")
                                                 for row in plates])
        self.a_per_mm = self.count * self.length / 1000
        self.z_lo = np.minimum(self.z1, self.z2)
        self.z_hi = np.maximum(self.z1, self.z2)
        self.bg = self.plate_indices("BG")
        self.outer = self.plate_indices("SS")
        self.inner = self.plate_indices("IS")
        self.plate_cat = np.zeros(len(plates), dtype=int)
        self.plate_cat[self.plate_indices("DK", "BG", "OB", "IB", "GR", "SF")] = 1
        self.plate_cat[self.pi["GR-01"]] = 0
        self.plate_cat[[self.pi["IB-08"], self.pi["SF-02"]]] = 2
        self.by, self.bz, self.bs, self.be, self.bl, self.cz, self.bn = (
            np.array([row[key] for row in bones], dtype=float)
            for key in ("y", "z", "s", "be", "span", "cz", "count")
        )
        side = {"向内舷": -1, "向外舷": 1, "沿斜板法向向顶边舱": 1, "向上": 0, "向下": 0}
        self.cy = np.array([side[row["direction"]] for row in bones]) * np.sqrt(1 - self.cz**2)
        self.web_cat = 1 + (abs(self.cz) < np.sin(np.deg2rad(25))).astype(int)
        self.flange_cat = 1 + (abs(self.cz) >= np.cos(np.deg2rad(25))).astype(int)
        self.sl = self.bone_indices("SL")
        self.hl = self.bone_indices("HL")
        self.clear_pairs = np.array([(self.bi[f"SL{j}"], self.bi[f"HL{j}"])
                                     for j in range(1,10) if f"SL{j}" in self.bi and f"HL{j}" in self.bi],
                                    dtype=int).reshape(-1,2)
        self.clear_width = np.full(len(self.clear_pairs), self.clearance*1000)

        # 按壳板厚度变化划分剪流区间。10.60 m 以上采用单侧外板上包络。
        end = self.z_hi[self.inner].max()
        cuts = np.unique(np.r_[self.z_lo[self.outer], self.z_hi[self.outer],
                              self.z_lo[self.inner], self.z_hi[self.inner]])
        self.shear_bands = []
        for lo, hi in zip(cuts[:-1], cuts[1:]):
            center = (lo + hi) / 2
            outer = self.outer[(self.z_lo[self.outer] < center) & (center < self.z_hi[self.outer])]
            inner = self.inner[(self.z_lo[self.inner] < center) & (center < self.z_hi[self.inner])]
            oi = int(outer[0]) if len(outer) else int(self.bg[1])
            ii = int(inner[0]) if len(inner) and center < end else None
            oi = oi if self.active[oi] and (len(outer) or len(inner)) else None
            ii = ii if ii is not None and self.active[ii] else None
            if oi is not None or ii is not None:
                self.shear_bands.append((float(lo), float(hi), oi, ii))

    def plate_indices(self, *prefixes):
        return np.array([i for name, i in self.pi.items() if name.startswith(prefixes)], dtype=int)

    def bone_indices(self, *prefixes):
        return np.array([i for name, i in self.bi.items() if name.startswith(prefixes)], dtype=int)

    def report_geometry(self):
        plates = [dict(row, effective=bool(self.effective[i]), s=float(self.s[i]),
                       span=float(self.span[i])) for i, row in enumerate(self.plates) if self.active[i]]
        bones = [dict(row, cy=float(self.cy[i])) for i, row in enumerate(self.bones)]
        return dict(plates=plates, bones=bones, b=self.b, depth=self.depth,
                    x=self.x, radius=self.radius, groups=self.groups)

    def with_layout(self, layout):
        if not layout or not any(layout.values()):
            return self
        plates, bones = [], []
        plate_changes = layout.get("plates", {})
        bone_changes = layout.get("bones", {})
        if set(layout)-{'plates','bones'}:
            raise ValueError('构件输入仅含板段与纵骨。')
        for names, edits, accepted in ((self.pi,plate_changes,{'enabled','dy','dz'}),
                                       (self.bi,bone_changes,{'enabled','offset'})):
            if not isinstance(edits,dict):
                raise ValueError('构件输入应按编号组织。')
            for key,edit in edits.items():
                if key not in names:
                    raise ValueError(f'未找到既有构件 {key}。')
                if not isinstance(edit,dict) or set(edit)-accepted:
                    raise ValueError(f'{key} 只接受位置与勾选状态。')
                for name,value in edit.items():
                    if name=='enabled' and type(value) is bool:
                        continue
                    if name!='enabled' and type(value) in (int,float) and isfinite(value):
                        continue
                    raise ValueError(f'{key} 的 {name} 输入格式错误。')

        for i, base in enumerate(self.plates):
            key = base["id"]
            edit = plate_changes.get(key, {})
            dy = edit.get('dy',0)
            dz = edit.get('dz',0)
            if (key.startswith("BG") and (dy or dz)) or (base["count"] == 1 and dy):
                raise ValueError(f"{key} 的位置受舭圆弧或中线约束。")
            row = dict(base, enabled=edit.get("enabled", True),
                       y1=base["y1"]+dy, y2=base["y2"]+dy, z1=base["z1"]+dz, z2=base["z2"]+dz)
            if (dy or dz) and (min(row["z1"],row["z2"]) < 0 or max(row["z1"],row["z2"]) > self.depth+2.25+1e-8
                               or max(row["y1"],row["y2"]) > self.b/2+1e-8 or (base["count"] == 2 and min(row["y1"],row["y2"]) < 0)):
                raise ValueError(f"{key} 平移后超出本剖面坐标范围。")
            plates.append(row)

        for base in self.bones:
            key = base["id"]
            edit = bone_changes.get(key, {})
            p = self.pi[base["plate"]]
            original, host = self.plates[p], plates[p]
            if not edit.get("enabled",base.get("default_enabled",True)) or not host["enabled"]:
                continue
            offset = edit.get('offset',0)
            if key=='CL-BL' and offset:
                raise ValueError('CL-BL 位于船体中线。')
            dy, dz = original["y2"]-original["y1"], original["z2"]-original["z1"]
            y_min = original["y1"]
            if original["id"] == "BG-01":
                dy, dz = .70, 0
            length = hypot(dy,dz)
            origin = ((base["y"]-y_min)*dy+(base["z"]-original["z1"])*dz)/length
            if offset and not max(0, -y_min if original["count"]==1 else 0) < origin+offset < length:
                raise ValueError(f"{key} 超出宿主板 {host['id']} 的可安装直线段。")
            bones.append(dict(base, y=base["y"]+(host["y1"]-y_min)+offset*dy/length,
                              z=base["z"]+(host["z1"]-original["z1"])+offset*dz/length))
        model = Geometry(plates,bones,self.hp,self.tees)
        # CL-BL 在半剖面中线边界上，启用状态用于选取局部验算构件。
        geometry_edits = {key: edit for key, edit in bone_changes.items() if key != "CL-BL"}
        if plate_changes or geometry_edits:
            a,b = model.clear_pairs.T
            model.clear_width = 1000*np.round(model.by[a]-model.by[b], 9)
            model.layout = {'plates':plate_changes,'bones':geometry_edits}
            model.standard_bones = {b['id']:b for b in self.bones}
        return model


def fitted_profile(bone, profile, thickness):
    """桁材扶强腹板随宿主腹板取等厚，其余纵骨按选型组。"""
    if bone['id'].startswith(('BX','GS')) and thickness != profile.web:
        return tee_profile(profile.height,thickness,profile.bf,profile.tf)
    return profile


def installed_profiles(model, thickness, grouped):
    return tuple(fitted_profile(bone,grouped[model.gid[i]],thickness[model.host[i]])
                 for i,bone in enumerate(model.bones))


def load_model(data_dir: Path):
    doc = json.loads((data_dir / "fr122_geometry.json").read_text(encoding="utf-8"))
    rows = np.loadtxt(data_dir / "bulb_flats.csv", delimiter=",", skiprows=1)
    hp = tuple(sorted((Profile(h, tw, bf, (a * 100 - h * tw) / bf,
                               a * 100, cg * 10, ix * 1e4)
                       for h, tw, bf, a, cg, ix in rows), key=lambda p: (p.area, p.depth)))
    # 课程焊接规格搜索范围。翼缘与腹板交接尺寸保留可制造空间。
    tees = tuple(sorted((tee_profile(h, tw, bf, tf)
                         for h, tw, bf, tf in product(range(180, 451, 10),
                                                      range(8, 21, 2),
                                                      range(80, 181, 10),
                                                      range(10, 23, 2))
                         if bf >= 4 * tw and bf >= 5 * tf),
                        key=lambda p: (p.area, p.depth, p.web)))
    return Geometry(doc["plates"], doc["bones"], hp, tees)
