"""尺寸初选、独立基准和离散面积搜索。"""

import numpy as np

from .evaluate import Scantlings, Section, attached, bone_buckling, check, compression
from .model import tee_profile
from .rules import material_grade, net_thickness


PLATE_LIMIT = 60.0
MAX_ROUNDS = 36
TOL = 1e-12
LABELS = dict(plate="局部板厚", local="纵骨局部 W/I", coaming="围板上缘扶强材",
              transverse="箱桁横骨材", section="最小 W/I", bend="总纵弯曲",
              shear="总纵剪切", plate_buck="板格压屈", shear_buck="板格剪屈",
              bone_buck="纵骨屈曲", clearance="双壳净宽")


def matching_plate(rules, trial):
    return rules.apply_plate_links(trial)[0]


def above_limit(c):
    return [key for key,value in c["ratios"].items() if value > 1+TOL]


def local_catalog(model, group, profiles, t, need_w, need_i):
    """每个型号逐根带板验算，同规格组选取批量通过的型号。"""
    idx = model.members[group]
    w,i = attached(profiles,model.be[idx,None],t[model.host[idx],None])
    ratio = np.maximum(need_w[idx,None]/w,need_i[idx,None]/i).max(axis=0)
    return ratio


def initial_design(m,r):
    t = matching_plate(r,r.t_min)
    start_tees = {"IL-T":tee_profile(230,10,100,12),"BL-T":tee_profile(240,10,100,12)}
    transverse = [tee_profile(310,10,100,14),tee_profile(290,10,100,16)]
    profiles = []
    z = m.depth/2
    for _ in range(4):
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
        z = Section(m,t,tuple(new[i] for i in m.gid)).zn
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
    trial_sec = Section(m,t,tuple(profiles[i] for i in m.gid))
    need_w,need_i,_ = r.bone_requirements(trial_sec.zn)
    net = net_thickness(t,m.plate_cat)
    _,sigma = compression(m,r,trial_sec,m.bz)
    support = .9*m.e*8.4/2.1*(net[m.host,None]/(1000*m.bs[:,None]))**2
    for g, idx in enumerate(m.members):
        current = profiles[g]
        local = local_catalog(m,g,(current,),t,need_w,need_i).item()
        buck,_,flange,_ = bone_buckling(m,(current,)*len(idx),idx,net[m.host[idx]],sigma[idx],support[idx])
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
            b,_,f,_ = bone_buckling(m,(candidate,)*len(idx),idx,net[m.host[idx]],sigma[idx],support[idx])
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
    return dict(section=section,ratios=ev["ratios"],controls=ev["controls"],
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
        plate=[dict(t=float(t),min=float(n),net=float(net),rule=clause,
                    grade=material_grade(m.plates[i]["id"],t,r.l),
                    area=float(sec.pb[i]),z=float(sec.pz[i]),inertia=float(sec.pi[i]),
                    compress=ev["sigma_p"][i].tolist(),cr=ev["sig_crit"][i].tolist(),
                    buck=ev["ratio_p"][i].tolist(),shear=ev["plate_shear"][i].tolist(),
                    tau_crit=float(ev["shear_crit"][i]),shear_band=int(ev["shear_ties"][i]))
               for i,(t,n,net,clause) in enumerate(zip(sc.t,ev["t_min"],ev["t_net"],ev["t_clause"])) if m.active[i]],
        bone=[dict(spec=sc.profiles[g].name,depth=float(sc.profiles[g].depth),width=float(sc.profiles[g].bf),
                   bare=float(sc.profiles[g].area),area=float(sec.bb[i]),z=float(sec.bz[i]),rule=ev["b_clause"][i],
                   w=float(ev["w"][i]),w_min=float(ev["w_need"][i]),i=float(ev["i"][i]),i_min=float(ev["i_need"][i]),
                   compress=ev["sig_bone"][i].tolist(),buck=ev["buck"][i].tolist(),
                   limits=ev["buck_limits"][i].tolist(),flange=float(ev["flange"][i]))
              for i,g in enumerate(m.gid)],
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
                    if m.active[m.pi[key]]])
    return result


def optimize(m,r,base,base_ev):
    """两轮粗细减薄，再比较受力关联板列的联动。"""
    best,best_ev = base,base_ev
    candidates = []
    seen = set()
    calls = 0
    accepted_id = 0

    def trial(t,profiles,stage):
        nonlocal best,best_ev,calls,accepted_id
        t = matching_plate(r,t)
        state = Scantlings(t,tuple(profiles),base.transverse)
        signature = (tuple(t),state.profiles)
        if signature in seen or (np.array_equal(best.t,t) and state.profiles==best.profiles):
            return
        seen.add(signature)
        pa = m.a_per_mm @ t + sum(sc.area*m.bn[m.members[i]].sum()/1e6
                                  for i,sc in enumerate(state.profiles))
        if pa >= best_ev["section"].gross-1e-10:
            return
        calls += 1
        ev = check(m,r,state)
        entry = brief(m,ev)
        entry.update(id=calls,start=accepted_id,stage=stage,changes=changes(m,best,state))
        candidates.append(entry)
        if ev["passed"]:
            best,best_ev = state,ev
            accepted_id = calls

    plate_order = [i for i in np.argsort(-m.a_per_mm, kind="stable") if m.active[i]]
    for step in (1.0,.1):
        for i in plate_order:
            start = best.t[i]
            lower = np.ceil(max(r.t_min[i],start-1 if step<1 else 0)*10-1e-9)/10
            for val in np.arange(lower,start-.05,step):
                test = best.t.copy()
                test[i] = val
                if m.plates[i]["id"] in ("IB-07","IB-08") and m.active[[m.pi["IB-07"],m.pi["IB-08"]]].all():
                    test[[m.pi["IB-07"],m.pi["IB-08"]]] = val
                trial(test,best.profiles,"板厚扫描")
                if best.t[i] < start-.05:
                    break
        for g,group in enumerate(m.groups):
            w_need,i_need,_ = r.bone_requirements(best_ev["section"].zn)
            catalog = m.catalogs[g]
            eligible = np.flatnonzero(local_catalog(m,g,catalog,best.t,w_need,i_need)<=1)
            for j in eligible:
                if catalog[j].area >= best.profiles[g].area:
                    break
                test = list(best.profiles)
                test[g] = catalog[j]
                trial(best.t,test,"型材换型")
        for keys in [("DK-01","DK-02"),("SS-02","IS-02"),("SS-03","IS-03"),
                     ("TS-02","TS-03"),("GR-01","GR-02")]:
            a,b = (m.pi[k] for k in keys)
            for delta1,delta2 in [(-step,-step),(-2*step,step),(step,-2*step)]:
                test = best.t.copy()
                test[[a,b]] += [delta1,delta2]
                if keys[0] == "DK-01" and delta1 < 0 and delta2 < 0:
                    test[m.plate_indices("TS")[:2]] += .6*delta2
                    test[m.pi["SS-06"]] += .8*delta2
                trial(test,best.profiles,"两列联动")
    return best,best_ev,candidates


def design(m,r):
    start = initial_design(m,r)
    cur = start
    ev = check(m,r,cur)
    initial = detailed(m,r,cur,ev)
    rounds = [dict(round=0,change="局部初选",data=initial)]
    baseline = final = None
    for number in range(1,MAX_ROUNDS+1):
        if ev["passed"]:
            break
        nxt = grow_base(m,r,cur,ev)
        if changes(m,cur,nxt) == "原尺寸":
            break
        ev = check(m,r,nxt)
        rounds.append(dict(round=number,change=changes(m,cur,nxt),data=detailed(m,r,nxt,ev)))
        cur = nxt
    candidates = []
    improvement = None
    if ev["passed"]:
        baseline = detailed(m,r,cur,ev)
        opt, _,candidates = optimize(m,r,cur,ev)
        checked = check(m,r,opt)
        final = detailed(m,r,opt,checked)
        improvement = (baseline["section"]["gross"]-final["section"]["gross"])/baseline["section"]["gross"]
        status = "自定义构件布置尺寸试算通过" if getattr(m,"layout",None) else "当前课程计算约束通过"
    else:
        status = "本次搜索未取得可行方案"
    return dict(status_text=status,initial=initial,rounds=rounds,baseline=baseline,final=final,
                candidates=candidates,improvement=improvement,labels=LABELS,
                search_limits=dict(plate_mm=PLATE_LIMIT,rounds=MAX_ROUNDS))
