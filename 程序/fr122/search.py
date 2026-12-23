"""尺寸初选、独立基准和离散面积搜索。"""

from itertools import combinations, product

import numpy as np

from .evaluate import Scantlings, Section, attached, bone_buckling, check, compression, deck_lever
from .model import fitted_profile, installed_profiles, tee_profile
from .rules import material_grade, net_thickness


PLATE_LIMIT = 60.0
MAX_ROUNDS = 36
TOL = 1e-12
LABELS = dict(plate="局部板厚", local="纵骨局部 W/I", coaming="围板上缘扶强材",
          aux='围板支撑和水密侧板加强筋', transverse="箱桁横骨材", section="最小 W/I", bend="总纵弯曲",
              shear="总纵剪切", plate_buck="板格压屈", shear_buck="板格剪屈",
              bone_buck="纵骨屈曲", clearance="双壳净宽", adjacent='邻近实腹区验算')


def matching_plate(rules, trial):
    return rules.apply_plate_links(trial)[0]


def above_limit(c):
    return [key for key,value in c["ratios"].items() if value > 1+TOL]


def local_catalog(model, group, profiles, t, need_w, need_i):
    """每个型号逐根带板验算，同规格组选取批量通过的型号。"""
    idx = model.members[group]
    if model.groups[group] in ('GS-T','BX-T'):
        results=[attached(tuple(fitted_profile(model.bones[j],p,t[model.host[j]]) for p in profiles),
                          model.be[j],t[model.host[j]]) for j in idx]
        w,i=np.array(results).transpose(1,0,2)
    else:
        w,i = attached(profiles,model.be[idx,None],t[model.host[idx],None])
    ratio = np.maximum(need_w[idx,None]/w,need_i[idx,None]/i).max(axis=0)
    return ratio


def initial_design(m,r, trace=None):
    t = matching_plate(r,np.zeros_like(r.t_min))
    start_tees = {"IL-T":tee_profile(230,10,100,12),"BL-T":tee_profile(240,10,100,12)}
    transverse = [tee_profile(310,10,100,14),tee_profile(290,10,100,16)]
    profiles = []
    z = m.depth/2
    for step in range(1,5):
        need_w,need_i,_ = r.bone_requirements(z)
        new = []
        for g,group in enumerate(m.groups):
            catalog = m.catalogs[g]
            if m.profile_types[group] == "T" and group in start_tees and local_catalog(m,g,(start_tees[group],),t,need_w,need_i)[0] <= 1:
                new.append(start_tees[group])
                continue
            ratio = local_catalog(m,g,catalog,t,need_w,need_i)
            passes = np.flatnonzero(ratio<=1)
            new.append(catalog[passes[0] if passes.size else int(np.argmin(ratio))])
        for a,b in m.clear_pairs:
            ga,gb = m.gid[[a,b]]
            if clear_ok(m,r,ga,new[ga],t,new):
                continue
            options = []
            for g in (ga,gb):
                catalog = m.catalogs[g]
                ratios = local_catalog(m,g,catalog,t,need_w,need_i)
                for j in np.flatnonzero(ratios<=1):
                    candidate = catalog[j]
                    if clear_ok(m,r,g,candidate,t,new):
                        delta = (candidate.area-new[g].area)*m.bn[m.members[g]].sum()
                        options.append((delta,g,candidate))
                        break
            if options:
                _,g,candidate = min(options,key=lambda x:x[0])
                new[g] = candidate
        next_z = Section(m,t,installed_profiles(m,t,new)).zn
        if trace is not None:
            trace.append(dict(轮次=step,输入中和轴_m=z,复算中和轴_m=next_z,
                              同规格组选型={g:p.name for g,p in zip(m.groups,new)}))
        z=next_z
        if new == profiles:
            break
        profiles = new
    update_transverse(m,r,t,transverse)
    return Scantlings(t,tuple(profiles),tuple(transverse))


def update_transverse(m,r,t,transverse):
    for j,key in enumerate(("OB-02","IB-02")):
        if not m.active[m.pi[key]]:
            continue
        w,_ = attached((transverse[j],),m.frame,t[m.pi[key]])
        if w[0] < r.box_w:
            w,_ = attached(m.tees,m.frame,t[m.pi[key]])
            eligible = np.flatnonzero(w>=r.box_w)
            transverse[j] = m.tees[eligible[0] if eligible.size else int(np.argmax(w))]


def clear_ok(m,r,g,p,t,profiles):
    """只比较换型组涉及的配对，允许算法继续处理其他超限组。"""
    if r.clear_min == 0:
        return True
    for (a,b),width in zip(m.clear_pairs,m.clear_width):
        ga,gb = m.gid[[a,b]]
        if g in (ga,gb):
            ha = p.depth if ga==g else profiles[ga].depth
            hb = p.depth if gb==g else profiles[gb].depth
            if width-ha-hb-(t[m.host[a]]+t[m.host[b]])/2 < r.clear_min:
                return False
    return True


def grow_base(m,r,sc,ev):
    """按超限的物理模式调整；每轮统一重算截面与各约束。"""
    t = sc.t.copy()
    profiles = list(sc.profiles)
    ratio = ev["ratios"]
    p = m.pi
    mr = max(ratio["bend"], ratio["section"])
    if mr>1:
        for j in m.plate_indices("DK"):
            t[j] += np.clip(0.7*sc.t[j]*(mr-1),0.6,7.0)
        if ev["section"].wb < ev["section"].wd:
            t[m.plate_indices("OB")] += np.clip(3*(mr-1),0.5,5.0)

    pressure = ev["ratio_p"].max(axis=1)
    for j in np.flatnonzero(pressure>1+TOL):
        t[j] = max(t[j],sc.t[j]+np.clip(0.85*ev["t_net"][j]*(np.sqrt(pressure[j])-1),.2,7.0))
    shear = ev["plate_shear"].max(axis=1)
    for j in np.flatnonzero(shear>1+TOL):
        t[j] = max(t[j],sc.t[j]+np.clip(0.65*sc.t[j]*(shear[j]-1),.2,4.0))

    if ratio["shear"] > 1:
        for pid in ev["na_names"]:
            if pid in p:
                j = p[pid]
                t[j] = max(t[j],sc.t[j]+np.clip(0.65*sc.t[j]*(ratio["shear"]-1),.3,4.0))
    t = matching_plate(r,np.minimum(t,PLATE_LIMIT))
    trial_sec = Section(m,t,installed_profiles(m,t,profiles))
    need_w,need_i,_ = r.bone_requirements(trial_sec.zn)
    net = net_thickness(t,m.plate_cat)
    _,sigma = compression(m,r,trial_sec,m.bz)
    support = .9*m.e*8.4/2.1*(net[m.host,None]/(1000*m.bs[:,None]))**2
    for g, idx in enumerate(m.members):
        current = profiles[g]
        local = local_catalog(m,g,(current,),t,need_w,need_i).item()
        current_fitted=tuple(fitted_profile(m.bones[i],current,t[m.host[i]]) for i in idx)
        buck,_,flange,_ = bone_buckling(m,current_fitted,idx,net[m.host[idx]],sigma[idx],support[idx])
        current_ratio = max(local,buck.max(),flange.max())
        clearance = clear_ok(m,r,g,current,t,profiles)
        if current_ratio <= 1+TOL and clearance:
            continue
        catalog = m.catalogs[g]
        local = local_catalog(m,g,catalog,t,need_w,need_i)
        eligible = [j for j in np.flatnonzero(local<=1) if clear_ok(m,r,g,catalog[j],t,profiles)]
        if m.profile_types[m.groups[g]] == "T" and len(eligible)>90:
            # 保留小面积规格及横跨尺寸范围的候选，避免逐一搜索全部焊接组合。
            eligible = eligible[:60]+eligible[60::max(1,(len(eligible)-60)//30)]
        passing = None
        best_ratio = current_ratio if clearance else float("inf")
        best = current
        for j in eligible:
            candidate = catalog[j]
            fitted=tuple(fitted_profile(m.bones[i],candidate,t[m.host[i]]) for i in idx)
            b,_,f,_ = bone_buckling(m,fitted,idx,net[m.host[idx]],sigma[idx],support[idx])
            v = float(max(b.max(),f.max()))
            if v<=1+TOL:
                passing = candidate
                break
            if v < best_ratio-1e-5:
                best_ratio,best = v,candidate
        profiles[g] = passing or best
        if passing is None and current_ratio>1:
            for j in np.unique(m.host[idx]):
                t[j] += np.clip(1.6*(current_ratio-1),.2,2.5)
    t = matching_plate(r,np.minimum(t,PLATE_LIMIT))
    transverse = list(sc.transverse)
    update_transverse(m,r,t,transverse)
    return Scantlings(t,tuple(profiles),tuple(transverse))


def brief(m,ev):
    section = ev["section"].report()
    return dict(section=section,ratios=ev["ratios"],controls=ev["controls"],adjacent=ev.get('adjacent_result'),
                failed=above_limit(ev),accept=ev["passed"])


def changes(m,before,after):
    comps = [f'{row["id"]} {before.t[i]:.1f}→{after.t[i]:.1f} mm'
             for i,row in enumerate(m.plates) if before.t[i]!=after.t[i]]
    comps.extend(f"{g} {p_old.name}→{p_new.name}"
                 for g,p_old,p_new in zip(m.groups,before.profiles,after.profiles) if p_old!=p_new)
    comps.extend(f"{label} {p_old.name}→{p_new.name}"
                 for label,p_old,p_new in zip(("箱桁船底横骨","箱桁内底横骨"),before.transverse,after.transverse)
                 if p_old!=p_new)
    return "；".join(comps) or "原尺寸"


def detailed(m,r,sc,ev):
    result = brief(m,ev)
    sec = ev["section"]
    result.update(
        shear_balance=sec.shear_balance,
        plate=[dict(id=m.plates[i]['id'],t=float(t),min=float(n),raw=float(r.t_min[i]),net=float(net),rule=clause,
                    grade=material_grade(m.plates[i]["id"],t,r.l),
                    area=float(sec.pb[i]),z=float(sec.pz[i]),inertia=float(sec.pi[i]),direct_shear=ev["shear_stress"][i].tolist(),
                    compress=ev["sigma_p"][i].tolist(),cr=ev["sig_crit"][i].tolist(),
                    buck=ev["ratio_p"][i].tolist(),shear=ev["plate_shear"][i].tolist(),
                    tau_crit=float(ev["shear_crit"][i]) if np.isfinite(ev["shear_crit"][i]) else None,shear_band=int(ev["shear_ties"][i]))
               for i,(t,n,net,clause) in enumerate(zip(sc.t,ev["t_min"],ev["t_net"],ev["t_clause"])) if m.active[i]],
        bone=[dict(id=m.bones[i]['id'],group=m.bones[i]['group'],spec=profile.name,depth=float(profile.depth),width=float(profile.bf),
                   bare=float(profile.area),area=float(sec.bb[i]),z=float(sec.bz[i]),inertia=float(sec.bi[i]),rule=ev["b_clause"][i],
                   w=float(ev["w"][i]),w_min=float(ev["w_need"][i]),i=float(ev["i"][i]),i_min=float(ev["i_need"][i]),
                   compress=ev["sig_bone"][i].tolist(),buck=ev["buck"][i].tolist(),
                   limits=ev["buck_limits"][i].tolist(),flange=float(ev["flange"][i]))
              for i,profile in enumerate(ev['profiles'])],
        bands=[dict(lo=lo,hi=hi,z=float(ev["band_z"][i]),s=float(ev["band_s"][i]),
                    outer=m.plates[outer]["id"] if outer is not None else "—",
                    inner=m.plates[inner]["id"] if inner is not None else "—",
                    tau=ev["band_tau"][i].tolist())
               for i,(lo,hi,outer,inner) in enumerate(m.shear_bands)],
        clearance=[dict(outer=m.bones[a]["id"],inner=m.bones[b]["id"],width=float(x))
                   for (a,b),x in zip(m.clear_pairs,ev["clear"])],
        m_static=ev["m_static"].tolist(),f_static=ev["f_static"].tolist(),
        sigma_d=ev["sigma_d"].tolist(),sigma_b=ev["sigma_b"].tolist(),
        tau_na=ev["tau_na"].tolist(),na_names=ev["na_names"],delta=float(ev["delta"]),
        coaming=[float(x) for x in ev["coaming"]] if ev["coaming"] else None,
        transverse=[dict(name=label,spec=profile.name,w=float(w),need=r.box_w,ends=1.5*profile.depth)
                    for label,profile,w,key in zip(("船底横骨材","内底横骨材"),sc.transverse,ev["trans_w"],("OB-02","IB-02"))
                    if m.active[m.pi[key]]],
        aux=ev["aux"])
    return result


def assessment(m,r,size,adjacent,current=None):
    ev=check(m,r,size) if current is None else current
    if ev['passed'] and adjacent:
        neighbor,rule=adjacent
        other=check(neighbor,rule,size)
        mechanical=('section','bend','shear','plate_buck','shear_buck','bone_buck')
        key=max(mechanical,key=other['ratios'].get)
        ev['ratios']['adjacent']=other['ratios'][key]
        ev['adjacent_result']=dict(check=LABELS[key],ratio=other['ratios'][key],controls=other['controls'])
        ev['adjacent_evaluation']=other
        ev['passed']=other['passed']
    return ev


def shift_plate(m, thickness, index, delta):
    result = thickness.copy()
    inner_bottom = [m.pi["IB-07"], m.pi["IB-08"]]
    indices = inner_bottom if index in inner_bottom and m.active[inner_bottom].all() else [index]
    result[indices] += delta
    return result


def coupled_trials(m, r, state, required_w, area_limit):
    """在固定布置中比较共同承剪板列，以及甲板板厚与 DL 规格。"""
    p = m.pi
    increments = np.arange(-2.0, 2.5, 0.5)
    offsets = list(product(increments, repeat=2))
    pairs = [(a, b) for _, _, a, b in m.shear_bands if a is not None and b is not None]
    pairs.extend((p[a], p[b]) for a, b in (
        ("TS-02", "TS-03"), ("GR-01", "GR-02"), ("GR-02", "GR-03"), ("GR-03", "GR-04"),
        ("OB-02", "IB-02"), ("OB-03", "IB-03"), ("OB-04", "IB-04"), ("OB-05", "IB-05"),
    ))
    for a, b in dict.fromkeys(pairs):
        if not m.active[[a, b]].all():
            continue
        for da, db in offsets:
            if min(da, db) >= 0:
                continue
            t = state.t.copy()
            t[[a, b]] += [da, db]
            yield matching_plate(r, t), state.profiles, "板列联动细搜"

    deck = [p["DK-01"], p["DK-02"]]
    if not m.active[deck].any():
        return
    related = [p["TS-01"], p["TS-02"], p["SS-06"]]
    deck_group = m.gi.get("DL")
    if deck_group is None:
        profile_deltas = np.zeros((1, 4))
        deck_options = [state.profiles]
    else:
        current = state.profiles[deck_group]
        catalog = (current, *(profile for profile in m.catalogs[deck_group] if profile != current))
        members = m.members[deck_group]
        count = m.bn[members] * m.bone_effective[members]
        bare, centroid, inertia = np.array([(p.area/1e6, p.cg/1000, p.ix/1e12) for p in catalog]).T
        z = m.bz[members] + centroid[:, None] * m.cz[members]
        # 按共同基线计算 DL 的面积、静矩和惯性矩增量，批量预筛总纵弯曲。
        moments = np.column_stack((
            bare * (m.bn[members] @ m.bone_objective[members]),
            bare * count.sum(),
            bare * (z @ count),
            bare * (z**2 @ count) + inertia * (m.cz[members]**2 @ count),
        ))
        profile_deltas = moments - moments[0]
        deck_options = []
        for profile in catalog:
            specs = list(state.profiles)
            specs[deck_group] = profile
            deck_options.append(tuple(specs))

    gross_delta, effective_delta, static_delta, inertia_delta = profile_deltas.T
    seen_thickness = set()
    for da, db in offsets:
        trial = state.t.copy()
        trial[deck] += [da, db]
        for release in (False, True):
            t = trial.copy()
            if release:
                t[related] = 0  # 关联板可以减到重新计算的局部下限。
            t = matching_plate(r, t)
            key = tuple(t)
            if key in seen_thickness:
                continue
            seen_thickness.add(key)
            sec = Section(m, t, installed_profiles(m, t, state.profiles))
            area = sec.area + effective_delta
            zn = (sec.area * sec.zn + static_delta) / area
            inertia = sec.inert + sec.area * sec.zn**2 + inertia_delta - area * zn**2
            eligible = np.flatnonzero(
                (sec.gross + gross_delta < area_limit)
                & (inertia * (1+2*TOL) >= r.i_min)
                & (inertia * (1+2*TOL) >= required_w * np.maximum(deck_lever(m, zn), zn))
            )
            for j in eligible:
                specs = deck_options[j]
                stage = "甲板板列联动" if specs == state.profiles else "甲板与 DL 联动"
                yield t, specs, stage


def sensitivity_trials(m, r, state, adjacent, objective):
    """用半毫米扰动估计利用比变化，优先试算能互相补偿的板列。"""
    def ratios(t):
        trial = Scantlings(t, state.profiles, state.transverse)
        values = list(check(m, r, trial)["ratios"].values())
        if adjacent:
            neighbor, rule = adjacent
            values.extend(check(neighbor, rule, trial)["ratios"].values())
        return np.array(values)

    reference = ratios(state.t)
    area = objective(state.t, state.profiles)
    samples = []
    for i in np.flatnonzero(m.active):
        if i == m.pi["IB-08"] and m.active[m.pi["IB-07"]]:
            continue
        for step in (-0.5, 0.5):
            test = matching_plate(r, shift_plate(m, state.t, i, step))
            if np.array_equal(test, state.t):
                continue
            samples.append((i, step, objective(test, state.profiles) - area, ratios(test) - reference))

    # 叠加一阶差分仅用于候选排序，接纳时对组合后的实选尺寸重新校核。
    options = []
    for (i, di, ai, ui), (j, dj, aj, uj) in combinations(samples, 2):
        if i == j or ai + aj >= -1e-10:
            continue
        excess = np.maximum(reference + ui + uj - 1, 0)
        options.append((float(excess.max()), ai + aj, i, j, di, dj))
    for _, _, i, j, di, dj in sorted(options)[:64]:
        test = shift_plate(m, state.t, i, di)
        test = shift_plate(m, test, j, dj)
        yield matching_plate(r, test), state.profiles, "板厚灵敏度联动"


def optimize(m,r,base,base_ev,record,adjacent=None):
    """从单项减薄出发，按实选面积比较多变量组合。"""
    best,best_ev = base,base_ev
    candidates = []
    seen = set()
    calls = 0
    accepted_id = 0
    effective_length = m.a_per_mm - m.open_count * (m.hole_hi-m.hole_lo) / 1000
    bone_count = m.bn * m.bone_objective
    maximum = np.maximum(PLATE_LIMIT, base.t)
    plate_order = [i for i in np.argsort(-m.a_per_mm, kind="stable") if m.active[i]]
    tol_area = 1e-10

    def objective(t, profiles):
        bare_areas = np.array([p.area for p in installed_profiles(m, t, profiles)])
        return float(effective_length @ t + bare_areas @ bone_count / 1e6)

    def trial(t,profiles,stage,section=None):
        nonlocal best,best_ev,calls,accepted_id
        state = Scantlings(t,tuple(profiles),base.transverse)
        signature = (tuple(t),state.profiles)
        if signature in seen or (np.array_equal(best.t,t) and state.profiles==best.profiles):
            return False
        seen.add(signature)
        area = section.gross if section is not None else objective(t, state.profiles)
        if area >= best_ev["section"].gross-tol_area:
            return False
        calls += 1
        current = check(m, r, state, section) if section is not None else None
        ev = assessment(m,r,state,adjacent,current)
        entry = brief(m,ev)
        entry.update(id=calls,start=accepted_id,stage=stage,changes=changes(m,best,state))
        candidates.append(entry)
        record(entry,state,ev)
        if ev["passed"]:
            best,best_ev = state,ev
            accepted_id = calls
        return ev["passed"]

    def lighter_profiles(state, section, g):
        w_need,i_need,_ = r.bone_requirements(section.zn)
        catalog = m.catalogs[g]
        eligible = np.flatnonzero(local_catalog(m,g,catalog,state.t,w_need,i_need)<=1)
        for j in eligible:
            if catalog[j].area >= state.profiles[g].area:
                break
            test = list(state.profiles)
            test[g] = catalog[j]
            yield tuple(test)

    def thinner_plate(i, step):
        origin = best
        floor = matching_plate(r, shift_plate(m, origin.t, i, -origin.t[i]))[i]
        limit = int((origin.t[i] - floor) / step)
        if limit < 1:
            return

        def probe(distance):
            test = shift_plate(m, origin.t, i, -distance * step)
            return trial(matching_plate(r, test), origin.profiles, "单列减薄")

        # 先试相邻档，逐步扩大减量，在通过档与超限档之间折半。
        passed, distance = 0, 1
        while probe(distance):
            passed = distance
            if passed == limit:
                return
            distance = min(2 * passed, limit)
        while distance - passed > 1:
            middle = (passed + distance) // 2
            if probe(middle):
                passed = middle
            else:
                distance = middle

    for step in (1.0,.5,.5):
        for i in plate_order:
            thinner_plate(i, step)
        # 逐组更新后再按当前中和轴和带板尺寸预选下一组。
        for g in range(len(m.groups)):
            for profiles in lighter_profiles(best, best_ev["section"], g):
                if trial(best.t, profiles, "型材换型"):
                    break
        for keys in [("DK-01","DK-02"),("SS-02","IS-02"),("SS-03","IS-03"),
                     ("TS-02","TS-03"),("GR-01","GR-02")]:
            a,b = (m.pi[k] for k in keys)
            for delta1,delta2 in [(-step,-step),(-2*step,step),(step,-2*step)]:
                test = best.t.copy()
                test[[a,b]] += [delta1,delta2]
                if keys[0] == "DK-01" and delta1 < 0 and delta2 < 0:
                    test[m.plate_indices("TS")[:2]] += .6*delta2
                    test[m.pi["SS-06"]] += .8*delta2
                trial(matching_plate(r, test),best.profiles,"两列联动")

    # 两项总纵条件作为面积排序后的精确截面预筛。
    required_w = max(r.w_min, np.max(abs(r.m_total))/(1000*r.sigma_allow))
    for _ in range(12):
        center = best
        options = {}

        def add(t, profiles, stage):
            key = (tuple(t), profiles)
            if key in seen or key in options:
                return
            area = objective(t, profiles)
            if area < best_ev["section"].gross-tol_area and np.all(t <= maximum):
                options[key] = (area, t, profiles, stage)

        for i in plate_order:
            t = matching_plate(r, shift_plate(m, center.t, i, -0.5))
            add(t, center.profiles, "联动后板厚复扫")
        for g in range(len(m.groups)):
            for profiles in lighter_profiles(center, best_ev["section"], g):
                add(center.t, profiles, "联动后型材复扫")
        for t, profiles, stage in coupled_trials(m, r, center, required_w, best_ev["section"].gross):
            add(t, profiles, stage)
        for t, profiles, stage in sensitivity_trials(m, r, center, adjacent, objective):
            add(t, profiles, stage)

        for _, t, profiles, stage in sorted(options.values(), key=lambda option: option[0]):
            section = Section(m, t, installed_profiles(m, t, profiles))
            if min(section.wd, section.wb)*(1+2*TOL) < required_w or section.inert*(1+2*TOL) < r.i_min:
                seen.add((tuple(t), profiles))
                continue
            if trial(t, profiles, stage, section):
                break
        if best is center:
            break
    return best,best_ev,candidates


def grow_until_pass(m,r,start,start_check,adjacent=None):
    cur,ev=start,assessment(m,r,start,adjacent,start_check)
    yield 0,'局部初选',cur,ev
    for number in range(1,MAX_ROUNDS+1):
        if ev["passed"]:
            break
        nxt = grow_base(m,r,cur,ev.get('adjacent_evaluation',ev))
        if changes(m,cur,nxt) == "原尺寸":
            break
        ev = assessment(m,r,nxt,adjacent)
        yield number,changes(m,cur,nxt),nxt,ev
        cur = nxt
