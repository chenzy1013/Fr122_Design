"""CCS 2022 第 2 篇在 Fr122 课程设计中的计算分支。"""

import json
from math import isfinite, sqrt
from pathlib import Path

import numpy as np


def read_input(path: Path):
    return validate_input(json.loads(path.read_text(encoding="utf-8-sig")))


def validate_input(data):
    keys = ("L", "d", "Msh", "Mss", "Nsh", "Nss")
    if not isinstance(data, dict):
        raise ValueError("输入文件须包含一个 JSON 对象。")
    for key in keys:
        value = data.get(key)
        if type(value) not in (int, float) or not isfinite(value):
            raise ValueError(f"{key} 须为有限数值。")
    if data["L"] <= 0 or data["d"] <= 0:
        raise ValueError("L 和 d 须大于零。")
    if min(data["Msh"], data["Nsh"]) < 0 or max(data["Mss"], data["Nss"]) > 0:
        raise ValueError("中拱弯矩、正剪力取正，中垂弯矩、负剪力取负。")
    return {key: float(data[key]) for key in keys}


def roundup(value):
    return np.ceil(np.asarray(value) * 2 - 1e-9) / 2


def plate_allowance(value):
    integer = np.floor(value)
    fraction = np.round(value-integer, 10)
    return integer + np.where(fraction <= .25, 0., np.where(fraction < .75, .5, 1.))


def net_thickness(gross, category):
    """CCS 表 2.2.7.4，mm。"""
    rate = np.array([0.05, 0.10, 0.15])[category]
    lower = np.array([0.5, 2.0, 2.0])[category]
    upper = np.array([1.0, 3.0, 4.0])[category]
    return gross - np.clip(gross * rate, lower, upper)


def critical(elastic, yield_limit):
    """CCS 2.2.7.6、2.2.7.7，MPa。"""
    return np.where(elastic <= yield_limit / 2, elastic,
                    yield_limit * (1 - yield_limit / (4 * np.maximum(elastic, yield_limit / 2))))


def section_with_plate(area, cg, ix, depth, be, thickness):
    """CCS 1.2.4.1 带板合成，内部用 mm。返回 W (cm³)、I (cm⁴)。"""
    ap = 1000 * be * thickness
    y = (area * cg - ap * thickness / 2) / (area + ap)
    inert = ix + area * (cg - y)**2 + ap * (thickness**2 / 12 + (y + thickness / 2)**2)
    return inert / (depth - y) / 1000, inert / 10000


def tee_limits(h, tw, bf, tf, be, thickness):
    """CCS 1.2.4.2 的薄翼缘近似。与几何合成结果取小值。"""
    a = bf * tf / 100
    a_plate = np.maximum(10 * be * thickness, a)
    fs = h * tw / 100
    w = h / 10 * (a + fs / 6 * (1 + 2 * (a_plate - a) / (2 * a_plate + fs)))
    i = h**2 / 100 * (fs / 3 + (a_plate * a - 0.25 * fs**2) / (a_plate + a + fs))
    valid = (tf <= h / 10) & (thickness <= h / 10)
    return np.where(valid, w, np.inf), np.where(valid, i, np.inf)


def material_grade(pid, thickness, length):
    """表 1.3.2.2(1)、(4)、(7)，按 Fr122 的材料级别查高强度钢。"""
    if pid.startswith("HC"):
        return "待核连续长度"
    if thickness > 50:
        return "超表列厚度，待核"
    category = "I"
    if pid in ("DK-02","SS-06") or (pid.startswith("BG") and length>=150):
        category = "III"
    elif pid.startswith(("DK","OB","BG")) or pid in ("TS-01","TS-02","IS-05"):
        category = "II"
    limits = {"I":(35,50),"II":(25,40),"III":(20,30)}
    a,d = limits[category]
    grade = "AH32" if thickness<=a else "DH32" if thickness<=d else "EH32"
    if length>250:
        if pid in ("DK-02","SS-06"):
            grade = "EH32"
        elif pid.startswith("BG") and grade=="AH32":
            grade = "DH32"
    return f"{category} / {grade}"


class CcsRules:
    references = [
        ["1.2.1–1.2.4、1.2.8、1.3.2", "实选尺寸、有效跨距、带板、纵骨截面及钢级", 625],
        ["2.2.3–2.2.6", "波浪载荷、有效剖面、许用弯矩和剪力", 688],
        ["2.2.7.2–2.2.7.7", "板格压屈和剪屈，纵骨柱、扭转、腹板及面板屈曲", 695],
        ["2.3、2.4", "外板、舷顶列板、强力甲板和平台板", 700],
        ["2.6.2–2.6.15、8.2.1", "双层底、箱桁、底纵骨及舭板", 711],
        ["2.7.5、2.8.1、2.8.5", "舷侧和甲板纵骨，露天甲板压头", 719],
        ["2.13.2、2.13.7–2.13.8、2.23.3", "液压板厚和骨材、抓斗卸货加强", 737],
        ["8.6.2–8.6.4", "顶边舱板材、纵骨和横向支承", 1057],
        ["8.11.4、8.11.6", "围板设计压力、净厚与腐蚀余量", 1080],
        ["8.14.2–8.14.6", "双舷侧净宽、最小厚度和内壳压载", 1089],
        ["GB/T 9945—2012 表 1", "球扁钢尺寸、面积、形心和惯性矩", 4],
    ]

    def __init__(self, m, data):
        self.m = m
        self.l, self.d = data["L"], data["d"]
        self.xl = m.x / self.l
        if not 0.30 <= self.xl <= 0.70:
            raise ValueError(f"Fr122 位于 x/L={self.xl:.4f}，本设计按船中 0.4L 固定剖面适用。")
        if not 0 < self.d < m.depth:
            raise ValueError("结构吃水须小于固定型深 14.60 m。")
        self.c = 10.75 - ((300 - self.l) / 100)**1.5 if self.l <= 300 else 10.75
        self.h1 = min(0.26 * self.c, 0.20 * self.d)
        self.h2 = min(0.50 * self.c, 0.36 * self.d)
        self.s_standard = min(0.0016 * self.l + 0.5, 0.7)
        self.h_deck = max(0.14 * m.deck_load + np.clip(
            1.20 + 0.002 * ((100 + 3 * self.l) / (m.depth - self.d) - 150), 1.2, 1.5) - 1.2,
                          22.6 * min(200, self.l) / (1780 - min(200, self.l)))
        self.h_double_bottom = max(760, 25 * m.b + 42 * self.d + 300)
        self.clear_min = 800.0 if self.l >= 150 else 0.0
        self.sigma_allow, self.tau_allow = 175 / m.k, 110 / m.k
        self.w_min = self.c * self.l**2 * m.b * (m.cb + 0.7) * m.k / 1e6
        self.i_min = 3 * self.w_min * self.l / m.k / 100
        self.m_static = np.array([data["Msh"], data["Mss"]])
        self.f_static = np.array([data["Nsh"], data["Nss"]])
        self.factor_m = np.interp(self.xl, [0, .4, .65, 1], [0, 1, 1, 0])
        ratio = 190 * m.cb / (110 * (m.cb + .7))
        self.factor_f = np.array([
            np.interp(self.xl, [0,.2,.3,.4,.6,.7,.85,1], [0,.92*ratio,.92*ratio,.7,.7,1,1,0]),
            np.interp(self.xl, [0,.2,.3,.4,.6,.7,.85,1], [0,.92,.92,.7,.7,ratio,ratio,0]),
        ])
        self.m_wave = self.factor_m * self.c * self.l**2 * m.b * 1e-3 * np.array(
            [190*m.cb, -110*(m.cb+0.7)])
        self.f_wave = 30 * self.factor_f * self.c * self.l * m.b * (m.cb + 0.7) * 1e-2 * np.array([1,-1])
        self.m_total = self.m_static + self.m_wave
        self.f_total = self.f_static + self.f_wave
        self.t_min, self.plate_clause = self.plate_requirements()
        self.w_ref, self.i_ref, self.bone_clause = self._bone_fixed_requirements()
        self.box_w = 22 * m.frame * self.d * m.box_width**2 * m.k
        self.assumptions = [
            "计算以 CCS 2022 第 2 篇第 1、2、8 章为课程口径，采用 AH32 强度参数，Fd=Fb=1，不使用规格容差。8.15.3 暂不计。",
            "Fr0 为尾端基准。Fr122 的型线、骨材分组和支承以本课程第 01 步为准。WL5、WL6 以每两档肋距有效肘板取 1.60 m。",
            "顶边舱与侧压载舱按连通试算，舱顶 14.77391 m、溢流管顶 15.53391 m。第 3 货舱压载按独立场景。按 20 t 抓斗、无认可木铺板试算。",
            "HC-01、HC-02、GR-04、GR-05、GS4-1、GS4-2 按纵向连续计入用钢量和总纵有效截面。围板按有效支承试算，支承间距取 0.80 m。",
            "GR-02～04 扣除与 Fr122 相交的 600 mm 高孔段。甲板侧按 2.2.4.4 比较强力甲板边线力臂与有效围板折算力臂。",
            "截面剪切按 2.2.6 类型 2 双壳合并厚度，在各板列厚度分段内检查剪应力。10.60 m 以上按外板承受剪切作上包络。",
            "箱桁宽 2.40 m、围板支承、GR 腹板开孔及端部连接按详图和适用直接计算核定。程序给出当前课程口径下的约束判定。",
            "双壳净宽校核以输入 L 代替载重线船长判断 150 m 门槛，净宽按成对纵骨端部与板中面估算。",
            "局部厚度、带板及船体梁几何用实选总厚。屈曲按表 2.2.7.4 减薄，球扁钢柱屈曲用保留原面积、形心和惯性矩的等效分解。",
            "板材列出表 1.3.2.2 对应的材料级别及 315 MPa 等强度钢级。围板材料级别待接续长度确认。",
            "球扁钢扭屈曲的扇形惯性矩按 2.2.7.5 原式 bf³ 计算。旧项目写作 bf²，纵骨屈曲结果因公式修正会变化。",
            "按 CCS 1.2.1.5 确定板厚起算档，关联尺寸向上取到 0.5 mm。候选均用实选档，减幅以本工况的独立基准计算。",
        ]
        gap_limit = 3.6 if self.l <= 100 else 0.006 * self.l + 3.0
        if 4.0 > gap_limit:
            self.assumptions.append(f"8.6.4.5 顶边舱横向支承一般限值 {gap_limit:.3f} m，课程布置为 4.000 m，较大间距按直接计算评估。")
        if self.l < 150:
            self.assumptions.append("2.6.3.1 箱桁一般宽度 2.00 m。当前 2.40 m 固定布置且 L＜150 m，课程尺寸结果需注明该布置条件。")
        keel_need = min(1800,900 + 3.5*self.l)
        if 1700 < keel_need:
            self.assumptions.append(f"2.3.2.1 平板龙骨宽度要求 {keel_need:.1f} mm，固定图纸宽度为 1700 mm。")
        if getattr(m,"layout",None):
            self.assumptions.insert(0,"自定义构件布置按原构件编号沿用局部规则。板格间距、带板宽度和跨距取输入值，双壳净宽按仍启用的基准配对估算。支承连续性、水密边界和布置适用性需结合修改后的图纸核定。")

    def head(self, z):
        return np.maximum(0, np.maximum(self.m.zt - z, (self.m.zo - z) / 2))

    def wing_head(self, y, z):
        return np.maximum(self.head(z), (self.m.zt - z) * sqrt(3)/2 +
                          0.5 * np.maximum(abs(y - 10.0), abs(y - self.m.b/2)))

    def plate_requirements(self):
        m, l, k = self.m, self.l, self.m.k
        pid = m.pi
        values = np.zeros(len(m.plates))
        clauses = [""] * len(m.plates)

        def put(idx, *branches):
            i = pid[idx] if isinstance(idx, str) else int(idx)
            c, t = max(branches, key=lambda branch: branch[1])
            values[i], clauses[i] = t, c

        def deck(s):
            s = max(s, self.s_standard)
            return 0.06*s*(min(l,200)+110)/sqrt(k), 0.9*s*sqrt((l+75)*k)

        for i in m.plate_indices("DK"):
            t1, t2 = deck(m.s[i])
            put(i, ("2.4.2.1(2) 第一式",t1), ("2.4.2.1(2) 第二式",t2), ("2.4.2.3",6))
        coam_t = 1.5 + max(9.5, 14.9*m.span[pid["HC-01"]]*sqrt(1.15*220/(0.95*m.ey)))
        put("HC-01", ("8.11.4.2、8.11.6.2",coam_t))
        put("HC-02", ("8.11.4.3；悬伸/净厚≤15 试算",400/15+1.5))
        put("TS-01", ("8.6.2.2 纵骨间距",18*m.s[pid["TS-01"]]))
        for index, add in [("TS-02",0),("TS-03",1)]:
            i = pid[index]
            y = m.y2[i] if m.z2[i] < m.z1[i] else m.y1[i]
            s = m.s[i]
            h = self.wing_head(y,m.z_lo[i])
            put(i, ("8.6.2.1 液压",4*s*sqrt(h*k)+2.5+add),
                ("8.6.2.1 间距",12*s/sqrt(k)+add), ("8.6.2.1 下限",8))
        put("TS-02", (clauses[pid["TS-02"]],values[pid["TS-02"]]),
            ("8.6.2.2 纵骨间距",18*m.s[pid["TS-02"]]))
        shell_min = (0.035*l+6)*sqrt(k)
        for i in m.outer[:-1]:
            s = max(m.s[i],self.s_standard)
            low, high = 5.4*s*sqrt((self.d+self.h1)*k),4.2*s*sqrt((self.d+self.h2)*k)
            hydraulic = max(np.interp([m.z_lo[i],m.z_hi[i]],[m.depth/4,m.depth/2],[low,high]))
            put(i, ("2.3.4.3 基本式",0.06*s*(min(l,190)+110)/sqrt(k)),
                ("2.3.4.3 水压",hydraulic), ("2.3.4.5",shell_min))
        a,b = deck(m.s[pid["SS-06"]])
        put("SS-06", ("2.3.5.3 第一式",a), ("2.3.5.3 第二式",b), ("2.3.4.5",shell_min))
        double_min = min(7.5 + 0.015*l,11)
        top_grab = m.bottom_height + 1.5
        for i in m.inner:
            h = self.head(m.z_lo[i])
            s = m.s[i]
            grab = 0.28*(m.grab+42)*sqrt(s*k)+3.5 if m.z_lo[i] < top_grab else 0
            put(i,("8.14.3.1",double_min),
                ("8.14.4.2 侧舱压载",4*s*sqrt(h*k)+2.5+(i==m.inner[0])),
                ("2.13.2.1 货舱压载",3.95*s*sqrt(m.rho*h*k)+2.5),
                ("2.23.3.2 抓斗",grab))
        for i in m.plate_indices("SF"):
            h, s = self.head(m.z_lo[i]),m.s[i]
            put(i, ("8.14.3.1",double_min),
                ("2.13.8.1 单侧受压",3.95*s*sqrt(m.rho*h*k)+3.5),
                ("2.4.5.2 平台",10*s*sqrt(k)))
        for i in m.plate_indices("OB"):
            s = max(m.s[i], self.s_standard)
            add = 2 if i == pid["OB-01"] else int(i == pid["OB-02"])
            label = "2.3.2.2 龙骨增厚" if add==2 else "2.6.3.1 箱桁区试算增厚"
            bot = max(0.043*s*(min(l,190)+230)/sqrt(k),5.6*s*sqrt((self.d+self.h1)*k),shell_min)
            put(i, (label if add else "2.3.1.3、2.3.1.5",bot+add))
        for i in m.bg:
            t_bilge = 1000*m.radius/(165*k)
            t_span = (2400*m.depth*(1000*m.radius)**1.5/8e6)**0.4
            put(i, ("2.3.3.2",t_bilge), ("2.6.15.5 支承间距反算",t_span))
        for i in m.plate_indices("IB"):
            s = m.s[i]
            h = self.head(m.z_lo[i])
            if i == pid["IB-08"]:
                put(i, ("2.13.8.1 双舷侧单侧受压",3.95*s*sqrt(m.rho*h*k)+3.5))
            else:
                branch = max(((0.04*min(l,400)+5*s+2.1)*sqrt(k)-1+5,"2.6.9.2、2.6.13.1"),
                             (0.28*(m.grab+50)*sqrt(s*k)+5,"2.23.3.1 抓斗"),
                             (3.95*s*sqrt(m.rho*h*k)+3.5,"2.13.8.1 货舱压载"))
                add = int(i in [pid["IB-01"],pid["IB-02"]])
                put(i, (branch[1] + ("；2.6.3.1 箱桁区试算增厚" if add else ""),branch[0]+add))
        girder = (0.0077*self.h_double_bottom+1)*sqrt(k)
        for i in m.plate_indices("GR"):
            put(i, ("2.6.10.2、2.6.4.1",max(6,girder)))
        floor = max(0.6*sqrt(min(l,300))+3,12) if l >= 150 else min(1.1*girder,15)
        put("GR-01", ("2.6.3.1、2.6.6.1、8.2.1.3",min(floor+2,15)),
            ("2.13.2.1 深舱试算",3.95*m.frame*sqrt(m.rho*max(0,self.head(0))*k)+2.5))
        return values, clauses

    def apply_plate_links(self, trial):
        m = self.m
        p = m.pi
        rounded = plate_allowance(self.t_min)
        firm = [p[key] for key in ("HC-02","TS-01","TS-02")]
        rounded[firm] = roundup(self.t_min[firm])
        t = roundup(np.maximum(trial, rounded))
        need = self.t_min.copy()
        clauses = self.plate_clause.copy()

        def link(key, value, clause):
            n = p[key]
            if m.active[n] and value > need[n]:
                need[n], clauses[n] = value, clause
            t[n] = max(t[n], roundup(value).item())

        active_t = t*m.active
        link("DK-02", active_t[p["DK-01"]], "2.4.3.1 甲板边板")
        deck_edge = t[p["DK-02"]]*m.active[p["DK-02"]]
        for key in ["TS-01","TS-02"]:
            link(key, .6*deck_edge, "8.6.2.2 甲板厚度关联")
        link("SS-06", active_t[p["SS-05"]], "2.3.5.4 相邻舷侧外板")
        link("SS-06", .8*deck_edge, "2.3.5.4 甲板边板厚度关联")
        link("OB-01", active_t[p["OB-02"]], "2.3.2.2 相邻船底板")
        for key in ["BG-01", "BG-02"]:
            link(key, active_t[p["OB-06"]], "2.3.3.2 相邻船底板")
        ib7, ib8 = p["IB-07"], p["IB-08"]
        if m.active[[ib7,ib8]].all():
            link("IB-07", rounded[ib8], "IB-08 同列")
            link("IB-08", rounded[ib7], "IB-07 同列")
            t[[ib7,ib8]] = max(t[ib7], t[ib8])
        t[~m.active] = roundup(self.t_min[~m.active])
        return t, need, clauses

    def _bone_fixed_requirements(self):
        m = self.m
        s, l, z, y, k = m.bs, m.bl, m.bz, m.by, m.k
        h, top = self.head(z), np.maximum(1.5,self.wing_head(y,z))
        w_ref = np.zeros_like(s)
        i_ref = np.zeros_like(s)
        clauses = [""] * len(s)

        def put(idx, *checks):
            for i in idx:
                c, w, _ = max(checks,key=lambda row:row[1][i])
                w_ref[i], clauses[i] = w[i], c
                i_ref[i] = max(j[i] for _,_,j in checks)

        zero = np.zeros_like(s)
        deep_w = 8*s*m.rho*h*l**2*k
        platform_w = 8.8*s*m.rho*h*l**2*k
        top_w = 10*s*top*l**2*k
        w_bottom = 8.5*(self.d+self.h1)*s*np.maximum(l,1.5)**2*k/.73
        put(m.bone_indices("DL"),
            ("2.8.5.1 露天甲板",10.5*s*self.h_deck*np.maximum(l,2)**2*k,zero),
            ("8.6.3.1 顶边舱压载",top_w,zero),
            ("2.13.8.2 深舱甲板",platform_w,2.3*platform_w*l/k))
        wl = m.bone_indices("WL1","WL2","WL3","WL4")
        deep = ("2.13.2.3 深舱",deep_w,2.3*deep_w*l/k)
        put(wl,("8.6.3.1 顶边舱压载",top_w,zero),deep)
        put(m.bone_indices("WL5","WL6"),deep)
        lower = [i for i in m.sl if int(m.bones[i]["id"][2:]) <= 9]
        upper = [i for i in m.sl if int(m.bones[i]["id"][2:]) > 9]
        put(lower,("2.13.7.1 深舱舷侧",platform_w,zero))
        put(upper,("8.6.3.1 顶边舱压载",top_w,zero))
        w_inner = 8.2*s*h*l**2*k
        put(m.hl,("8.14.4.6 双舷侧压载",w_inner,2.3*w_inner*l/k),deep)
        put(m.bone_indices("BL"),("2.6.12.2 船底纵骨",w_bottom,zero))
        put(m.bone_indices("IL"),("2.6.12.3 内底纵骨",.85*w_bottom,zero),
            ("2.13.8.2 货舱压载",platform_w,2.3*platform_w*l/k))
        put(m.bone_indices("BX"),deep)
        mid = m.bone_indices("CL")
        put(mid,("2.6.3.2(3)、2.6.12.2",w_bottom,zero))
        return w_ref, i_ref, clauses

    def bone_requirements(self, neutral_axis):
        m = self.m
        sl = m.sl
        z = m.bz[sl]
        dz = np.where(z >= neutral_axis,(z-neutral_axis)/(m.depth-neutral_axis),
                      (neutral_axis-z)/neutral_axis)
        f = np.minimum(1.077,1.73-dz)
        h = .26*self.c+self.d-z/m.depth*(.06*self.c+self.d)
        side = 8.5*h*m.bs[sl]*m.bl[sl]**2*m.k/f
        bottom_cap = 8.5*(self.d+self.h1)*m.bs[sl]*2.4**2*m.k/.73
        side = np.minimum(side,bottom_cap)
        need = self.w_ref.copy()
        clauses = self.bone_clause.copy()
        for i, w in zip(sl, side):
            if w > need[i]:
                need[i], clauses[i] = w, "2.7.5.1、2.7.5.6 舷侧外压"
        return need, self.i_ref, clauses

    def report_loads(self):
        return dict(xl=self.xl, c=self.c, h1=self.h1, h2=self.h2,
                    h_deck=float(self.h_deck), h_db=self.h_double_bottom,
                    factor_m=float(self.factor_m), factor_f=self.factor_f.tolist(),
                    wave_m=self.m_wave.tolist(), wave_f=self.f_wave.tolist(),
                    m=self.m_total.tolist(), f=self.f_total.tolist(),
                    w_min=self.w_min, i_min=self.i_min, sigma=self.sigma_allow,
                    tau=self.tau_allow, clear_min=self.clear_min)
