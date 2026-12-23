from copy import copy
from math import atan2, hypot, sin, cos, pi
import numpy as np

from .model import Geometry, tee_profile


HOLE_LOW = .575
HOLE_HIGH = 1.175
HOLE_GIRDERS = ('GR-02', 'GR-03', 'GR-04')


def course_geometry(base, layout=None, *, include_optional=False):
    plates = [p.copy() for p in base.plates]
    bones = [b.copy() for b in base.bones]
    for key in ("SF-01","SF-02","IB-08"):
        # 横向加筋，局部尺寸按纵向横梁间距。
        plates[base.pi[key]]["s"] = 2.4
    for p in plates:
        if p["id"]=="GR-01":
            p["s"] = .7
        if p["id"] in ("GR-02","GR-03","GR-04"):
            p["s"] = .525
        if p["id"] == "GR-05":
            p["s"] = 1.2
    for b in bones:
        if b["id"] in ("WL5","WL6"):
            # 采用每两档肋距的有效肘板为设计条件。
            b["span"] = 1.6
    def add(name,group,plate,y,z,s,span,count,cz,direction,effective,objective,source,*,default_enabled=True):
        bones.append(dict(id=name,group=group,plate=plate,y=y,z=z,s=s,be=s,
                          span=span,count=count,cz=cz,direction=direction,effective=effective,
                          objective=objective,source=source,name=name,default_enabled=default_enabled))
    for gid,y in enumerate([1.2,3.6,6.8,10],1):
        for n,z in enumerate([.525,1.225],1):
            if gid == 1:
                source = "001 / DFS 410B3、410B6" if n == 1 else "001 / DFS 410B2、410B5"
            else:
                source = f"001 / 40E{54+2*(gid-2)+2-n:d}"
            add(f"{'BX' if gid==1 else 'GS'}{gid}-{n}","BX-T" if gid==1 else "GS-T",
                f"GR-{gid:02}",y,z,.7 if gid==1 else .525,2.4,2,0,"向外舷" if gid==1 else "向内舷",
                bool(plates[base.pi[f"GR-{gid:02}"]]["effective"]),True,source)
    add("CL-BL","CL-HP","OB-01",0,0,.4,.8,1,1,"向上",False,False,"新增 / CCS 2.6.3.2(3)",default_enabled=False)
    has_edits = layout and any(layout.values())
    if not include_optional and not has_edits:
        bones = [bone for bone in bones if bone.get("default_enabled", True)]
    m = Geometry(plates,bones,base.hp,base.tees)
    if has_edits:
        m = m.with_layout(layout)
    if not m.bones:
        raise ValueError('当前剖面没有参与计算的纵向骨材，无法按课程纵骨架式计算。')
    m.open_count = np.array([m.count[i] if row['id'] in HOLE_GIRDERS else 0
                             for i,row in enumerate(m.plates)])
    m.hole_lo = m.z_lo + HOLE_LOW
    m.hole_hi = m.z_lo + HOLE_HIGH
    m.box_width = 2*m.y1[m.pi['GR-01']]
    if m.box_width <= 0:
        raise ValueError('两道箱桁侧板之间须有正净距。')
    for bone in m.bones:
        i=m.pi[bone['plate']]
        if m.open_count[i] and m.hole_lo[i] <= bone['z'] <= m.hole_hi[i]:
            raise ValueError(f"{bone['id']} 移入人孔范围，请把扶强材放在孔上方或下方。")
    m.web_cat[m.bone_indices("BX")] = 1
    m.flange_cat[m.bone_indices("BX")] = 1
    m.web_cat[m.bone_indices("GS")] = 2
    m.flange_cat[m.bone_indices("GS")] = 1
    m.bone_effective = np.array([row.get('effective', True) for row in m.bones])
    m.bone_objective = np.array([row.get('objective', True) for row in m.bones])
    if 'GS-T' in m.gi:
        m.catalogs[m.gi['GS-T']] = (tee_profile(150,10.5,80,10),)
    if 'BX-T' in m.gi:
        m.catalogs[m.gi['BX-T']] = tuple(p for p in m.tees if p.web==14 and 150<=p.height<=330)
    if 'WL-C' in m.gi:
        m.catalogs[m.gi['WL-C']] = tuple(p for p in m.hp if 160<=p.height<=240)
    m.panels = plate_panels(m)
    m.shear_flow = shear_flow(m)
    return m


def plate_panels(m, solid=False, solid_support=False):
    # 同一连续板格跨不同板列时以支持线两端算应力，各板列保留自身厚度。
    result = []
    def panel(key,z0,z1,s,l,mode=0):
        i=m.pi[key]
        if m.active[i] and s > 1e-7:
            result.append((i,z0,z1,min(s,l),max(s,l),mode))

    def run(keys,bones,axis,ends,span,internal=()):
        coords = m.by if axis=="y" else m.bz
        ids = [m.pi[k] for k in keys]
        a1,a2 = (m.y1,m.y2) if axis=="y" else (m.z1,m.z2)
        ends=list(ends)
        supports=sorted(set(ends+list(internal)+[coords[m.bi[k]] for k in bones if ends[0]<coords[m.bi[k]]<ends[1]]))
        if getattr(m, 'layout', None) and any(k in m.layout['bones'] for k in m.standard_bones
                                             if m.standard_bones[k]['plate'] in keys):
            for i in ids:
                p0,p1=sorted((a1[i],a2[i]))
                touching = [hi-lo for lo,hi in zip(supports,supports[1:]) if max(lo,p0)<min(hi,p1)-1e-7]
                if touching:
                    m.s[i]=max(touching)
            for k in bones:
                i=m.bi[k]
                u=coords[i]
                if ends[0]<u<ends[1]:
                    j=supports.index(u)
                    left,right=u-supports[j-1],supports[j+1]-u
                    m.bs[i]=(left+right)/2
                    m.be[i]=m.bs[i]
        for lo,hi in zip(supports,supports[1:]):
            if hi <= ends[0] or lo >= ends[1]:
                continue
            for j in ids:
                s0,s1 = sorted([a1[j],a2[j]])
                if max(lo,s0,ends[0]) >= min(hi,s1,ends[1])-1e-7:
                    continue
                if axis=="y":
                    gradient = (m.z2[j]-m.z1[j])/(m.y2[j]-m.y1[j])
                    z0,z1=(m.z1[j]+gradient*(pos-m.y1[j]) for pos in (lo,hi))
                    s=(hi-lo)*hypot(1,gradient)
                else:
                    z0,z1,s=lo,hi,hi-lo
                panel(m.plates[j]["id"],z0,z1,s,span)
    def names(prefix,first,last):
        return [f"{prefix}{i}" for i in range(first,last+1) if f"{prefix}{i}" in m.bi]
    def plate_names(prefix,start,end):
        return [f"{prefix}-{j:02}" for j in range(start,end+1)]
    run(plate_names("DK",1,2),names("DL",1,5),"y",(10,14.4),4)
    run(plate_names("TS",2,3),names("WL",1,4),"y",(10,13.1),4)
    run(["TS-01"],names("WL",5,6),"z",(12.67391,14.77391),1.6)
    platforms=[m.z_lo[m.pi['SF-02']]] if m.active[m.pi['SF-02']] else []
    girders=[m.y1[m.pi[key]] for key in ('GR-01',*HOLE_GIRDERS) if m.active[m.pi[key]]]
    run(plate_names("SS",1,5),names("SL",1,9),"z",(1.75,10.6),2.4,internal=platforms)
    run(plate_names("SS",5,6),names("SL",10,13),"z",(10.6,14.6),4)
    panel("SS-06",14.6,14.7,.1,4,2)
    run(plate_names("IS",1,5),names("HL",1,9),"z",(1.75,10.6),2.4,internal=platforms)
    run(plate_names("OB",1,6),names("BL",1,16),"y",(0,12.7),2.4,internal=girders)
    panel("BG-01",0,0,.75,2.4)
    panel("BG-02",1.7,2.55,.85,2.4)
    run(plate_names("IB",1,7),names("IL",1,16),"y",(0,13.1),2.4,internal=[-.4,*girders])
    for key in ('SF-01','SF-02','IB-08'):
        z=m.z_lo[m.pi[key]]
        panel(key,z,z,1.3,2.4,1)
    for key in ('GR-01',*HOLE_GIRDERS):
        i=m.pi[key]
        lo,hi=m.z_lo[i],m.z_hi[i]
        stiff=sorted(b['z'] for b in m.bones if b['plate']==key)
        if m.open_count[i] and not solid:
            lower=[lo,*[z for z in stiff if z<m.hole_lo[i]],m.hole_lo[i]]
            upper=[m.hole_hi[i],*[z for z in stiff if z>m.hole_hi[i]],hi]
            for j,(a,b) in enumerate(zip(lower,lower[1:])):
                panel(key,a,b,b-a,2.4,2 if j==len(lower)-2 else 0)
            for j,(a,b) in enumerate(zip(upper,upper[1:])):
                panel(key,a,b,b-a,2.4,2 if j==0 else 0)
        else:
            if solid_support and key in HOLE_GIRDERS:
                stiff=sorted(set([*stiff,(lo+hi)/2]))
            bounds=[lo,*stiff,hi]
            for a,b in zip(bounds,bounds[1:]):
                panel(key,a,b,b-a,2.4)
    panel("GR-05",.04773,1.75,1.2,1.70227,1)
    if not result:
        raise ValueError('现有布置未形成可校核的纵向板格。')
    return np.array(result)


def solid_section(m, supported):
    solid=copy(m)
    solid.panels=plate_panels(solid,solid=True,solid_support=supported)
    solid.open_count=np.zeros_like(m.open_count)
    solid.shear_flow=shear_flow(solid)
    return solid


def shear_flow(m):
    """薄壁半剖面，闭室零扭率，水平中线边界剪流为零。"""
    lines=[]
    def line(key,start,end,length=None):
        ell=hypot(end[0]-start[0],end[1]-start[1]) if length is None else length
        lines.append((key,np.array(start),np.array(end),ell))
    for i,p in enumerate(m.plates):
        k=p["id"]
        if not m.effective[i] or k.startswith("BG"):
            continue
        a,b = (p["y1"],p["z1"]),(p["y2"],p["z2"])
        if k in ("OB-01","IB-01"):
            a=(0,a[1])
        if k.startswith("GR") and m.open_count[i]:
            line(k,a,(a[0],m.hole_lo[i]))
            line(k,(b[0],m.hole_hi[i]),b)
            continue
        line(k,*sorted((a,b)))
    def arc(theta):
        return 12.7+1.7*sin(theta),1.7*(1-cos(theta))
    if m.effective[m.pi['BG-01']]:
        line('BG-01',(12,0),(12.7,0))
    end=1.1/1.7
    i=m.pi["GR-05"]
    dy,dz=m.y1[i]-12.7,1.7-m.z1[i]
    # 在内壳下方旁桁与圆弧的接点断开弧段，三个板段共用节点。
    girder_angle=atan2(dy,dz) if m.effective[i] and abs(hypot(dy,dz)-1.7)<1e-5 else None
    for key,begin,ending in [("BG-01",0,end),("BG-02",end,pi/2)]:
        if not m.effective[m.pi[key]]:
            continue
        angles=np.linspace(begin,ending,13)
        if girder_angle is not None and begin<girder_angle<ending:
            angles=np.unique(np.r_[angles,girder_angle])
        for a,b in zip(angles,angles[1:]):
            line(key,arc(a),arc(b),1.7*(b-a))
    if m.effective[m.pi['BG-02']]:
        line('BG-02',(14.4,1.7),(14.4,1.75))
        line('BG-02',(14.4,1.75),(14.4,1.95))
    if not lines:
        raise ValueError('剖面没有参与总纵剪流的板材。')

    plan=[[] for _ in lines]
    for i,b in enumerate(m.bones):
        if not m.bone_effective[i]:
            continue
        pos=np.array([b["y"],b["z"]])
        options=[]
        for j,(key,a,c,_) in enumerate(lines):
            if key!=b["plate"]:
                continue
            frac=np.clip((pos-a)@(c-a)/sum((c-a)**2),0,1)
            options.append((sum((pos-a-frac*(c-a))**2),j,float(frac)))
        if not options or min(options)[0] > .001**2:
            raise ValueError(f"{b['id']} 与参与总纵的宿主板未相接。")
        _,j,frac=min(options)
        plan[j].append((frac,i))
    nodes={}
    edges=[]
    lump=[]
    def vertex(loc):
        xy=tuple(round(float(v),5) for v in loc)
        return nodes.setdefault(xy,len(nodes))
    endpoints=np.array([point for _,a,b,_ in lines for point in (a,b)])
    for (key,a,b,length),attach in zip(lines,plan):
        by_f={}
        for f,i in attach:
            by_f.setdefault(round(f,10),[]).append(i)
        direction=b-a
        projections=(endpoints-a)@direction/(direction@direction)
        on_line=np.linalg.norm(endpoints-a-projections[:,None]*direction,axis=1)<1e-5
        cuts={round(f,10) for f in projections[on_line] if 1e-8 < f < 1-1e-8}
        fractions=sorted({0.,1.,*by_f.keys(),*cuts})
        pos=[vertex(a+f*(b-a)) for f in fractions]
        for f,j in zip(fractions,pos):
            for i in by_f.get(f,[]):
                lump.append((j,i))
        for j,(f,g) in enumerate(zip(fractions,fractions[1:])):
            if pos[j]!=pos[j+1]:
                edges.append((pos[j],pos[j+1],m.pi[key],length*(g-f)))
    coords=np.array(list(nodes))
    u,v,plates,length=np.array(edges).T
    u,v,plates=u.astype(int),v.astype(int),plates.astype(int)
    inc=np.zeros((len(nodes),len(edges)))
    inc[u,np.arange(len(edges))]=1
    inc[v,np.arange(len(edges))]=-1
    uu,sv,vv=np.linalg.svd(inc,full_matrices=True)
    keep=(sv>1e-11).sum()
    inverse=(vv[:keep].T/sv[:keep])@uu[:,:keep].T
    cycles=vv[keep:]
    if keep!=len(nodes)-1:
        raise ValueError('修改后的总纵有效板段未能连成同一条剪流通路，请核对板段端点或启停状态。')
    z0,z1=coords[u,1],coords[v,1]
    j,i=np.array(lump,dtype=int).reshape(-1,2).T

    def stresses(sec,forces):
        t=sec.t[plates]
        weighted=length/t
        lt=t/1000*length
        delta=-lt*((z0+z1)/2-sec.zn)
        avg_delta=-lt*((z0-sec.zn)/2+(z1-z0)/6)
        rhs=np.bincount(v,weights=delta,minlength=len(nodes))-np.bincount(
            j,weights=(sec.b_effective[i]/2)*(sec.bz[i]-sec.zn),minlength=len(nodes))
        flow=inverse@rhs
        circ=(cycles*weighted)@cycles.T
        flow+=cycles.T@np.linalg.solve(circ,-cycles@(weighted*(flow+avg_delta)))
        frac=np.divide(sec.zn-z0,z1-z0,out=np.zeros_like(z0),where=np.abs(z1-z0)>1e-10)
        frac=np.clip(frac,0,1)
        mid=flow-lt*((z0-sec.zn)*frac+(z1-z0)*frac**2/2)
        peak=np.maximum(np.maximum(abs(flow),abs(flow+delta)),abs(mid))
        stress=np.zeros(len(m.plates))
        np.maximum.at(stress,plates,peak/(sec.inert*t))
        sec.shear_balance=float(2*(flow+avg_delta)@(z1-z0)/sec.inert)
        return stress[:,None]*abs(forces)[None,:]
    return stresses

