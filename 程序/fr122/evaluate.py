"""剖面几何、局部选型和总纵强度验算。"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .model import Profile, installed_profiles, tee_profile
from .rules import critical, net_thickness, section_with_plate, tee_limits


@dataclass
class Scantlings:
    t: np.ndarray
    profiles: tuple[Profile, ...]
    transverse: tuple[Profile, Profile]


def profile_properties(profiles):
    return tuple(np.array([getattr(p,key) for p in profiles])
                 for key in ("area","cg","ix","depth","height","web","bf","tf","tee"))


def attached(profiles, be, thickness):
    a,cg,ix,depth,h,tw,bf,tf,tee = profile_properties(profiles)
    w,i = section_with_plate(a,cg,ix,depth,be,thickness)
    w_simple,i_simple = tee_limits(h,tw,bf,tf,be,thickness)
    return np.where(tee,np.minimum(w,w_simple),w), np.where(tee,np.minimum(i,i_simple),i)


@lru_cache(maxsize=None)
def equivalent_bulb(profile):
    """用等效腹板与球头保留目录的面积、一次矩和二次矩。"""
    h,tw,a,cg,ix = profile.height,profile.web,profile.area,profile.cg,profile.ix
    hw = h
    while True:
        aw = hw*tw
        ab = a-aw
        zb = (a*cg-aw*hw/2)/ab
        ib = ix+a*cg**2-aw*hw**2/3-ab*zb**2
        if ib >= 0:
            return hw,ab,zb,ib
        hw -= 0.01*h


@lru_cache(maxsize=None)
def net_profile(profile, web_cat, flange_cat):
    tw = float(net_thickness(profile.web,web_cat))
    tf = float(net_thickness(profile.tf,flange_cat))
    h,bf = profile.height,profile.bf
    if profile.tee:
        aw,ab = h*tw,bf*tf
        zw,zb = h/2,h+tf/2
        iw,ib = aw*h**2/12,ab*tf**2/12
    else:
        hw,gross_ab,zb,gross_ib = equivalent_bulb(profile)
        bulb_net = float(net_thickness(gross_ab/bf,flange_cat))
        aw,ab = hw*tw,bf*bulb_net
        zw = hw/2
        iw,ib = aw*hw**2/12,gross_ib*ab/gross_ab
    area = aw+ab
    cg = (aw*zw+ab*zb)/area
    ix = iw+ib+aw*(zw-cg)**2+ab*(zb-cg)**2
    return area,cg,ix,tw,tf


def deck_lever(m, neutral_axis):
    """按 CCS 2.2.4.4 取甲板侧校核力臂，比较甲板边线与有效围板。"""
    side = m.pi["SS-06"]
    arm = max(m.depth, m.z_hi[side] if m.active[side] else m.depth)-neutral_axis
    for key in ("HC-01", "HC-02"):
        i = m.pi[key]
        if m.effective[i]:
            # 等高的面板端点中取距中线较远的一端。
            y = max(m.y1[i] if m.z1[i] == m.z_hi[i] else 0,
                    m.y2[i] if m.z2[i] == m.z_hi[i] else 0)
            coaming_arm = (m.z_hi[i]-neutral_axis)*(0.9+0.2*y/m.b)
            arm = np.maximum(arm, coaming_arm)
    return arm


class Section:
    """全剖面属性按 m 单位。板材为总厚，骨材只计裸型材。"""

    def __init__(self, m, t, profiles):
        a,cg,ix,depth,*_ = profile_properties(profiles)
        self.m, self.t = m,t
        self.pb = m.a_per_mm*t
        self.pz = (m.z1+m.z2)/2
        self.pi = self.pb/12*((m.z2-m.z1)**2 +
                             (t/1000*(m.y2-m.y1)/m.length)**2)
        self.bb = m.bn*a/1e6
        self.bz = m.bz+m.cz*cg/1000
        self.bi = m.bn*ix*m.cz**2/1e12

        # 两段舭列板按圆环扇段积分，再叠加水平或竖直直段。
        self.arcs = []
        for j,p in enumerate(m.bg):
            r = m.radius
            th0,th1 = [(0,1.1/r),(1.1/r,np.pi/2)][j]
            r0,r1 = r-t[p]/2000,r+t[p]/2000
            d2,d3,d4 = (r1**2-r0**2)/2,(r1**3-r0**3)/3,(r1**4-r0**4)/4
            aa = (th1-th0)*d2
            ac = (np.sin(th1)-np.sin(th0))*d3
            acc = ((th1-th0)/2+(np.sin(2*th1)-np.sin(2*th0))/4)*d4
            base,zs,dz = [(0.70,0,t[p]/1000),(0.25,r+0.125,0.25)][j]
            ab = base*t[p]/1000
            n = m.count[p]
            self.pb[p] = n*(aa+ab)
            self.pz[p] = (r*aa-ac+ab*zs)/(aa+ab)
            self.pi[p] = n*(r*r*aa-2*r*ac+acc+ab*(zs**2+dz**2/12)) - self.pb[p]*self.pz[p]**2
            self.arcs.append((th0,th1,r0,r1,ab,zs,dz,n))

        hole_height = m.hole_hi-m.hole_lo
        self.hole = m.open_count*hole_height*t/1000
        self.pb -= self.hole
        self.pi -= self.hole*hole_height**2/12
        ap = self.pb*m.effective
        self.b_effective = self.bb*m.bone_effective
        area = float(ap.sum()+self.b_effective.sum())
        if area <= 0:
            raise ValueError("当前布置没有可计算的总纵有效面积。")
        zn = float((ap@self.pz+self.b_effective@self.bz)/area)
        inert = float((self.pi+ap*(self.pz-zn)**2)[m.effective].sum() +
                      ((self.bi+self.bb*(self.bz-zn)**2)*m.bone_effective).sum())
        self.zn = zn
        self.inert = inert
        self.gross = float(self.pb.sum()+self.bb@m.bone_objective)
        self.area = area
        if inert <= 0 or not 0 < zn < m.z_hi[m.pi["SS-06"]]:
            raise ValueError("当前布置无法建立原 Fr122 型线的船体梁剖面模数。")
        self.wd = inert/float(deck_lever(m, zn))
        self.wb = inert/zn
        self.s = float(self.static_moment([zn])[0])

    def static_moment(self, levels):
        m = self.m
        z = np.array(levels)[:,None]
        low, high = m.z_lo[None,:],m.z_hi[None,:]
        dz = high-low
        fraction = np.clip((high-z)/np.where(dz==0,1,dz),0,1)
        first = (self.pb+self.hole) * fraction*((high+np.maximum(z,low))/2-self.zn)
        flat = dz[0] == 0
        first[:,flat] = (z <= high[:,flat])*self.pb[flat]*(self.pz[flat]-self.zn)
        chord = np.clip((m.hole_hi-z)/(m.hole_hi-m.hole_lo),0,1)
        first -= self.hole*chord*((m.hole_hi+np.maximum(z,m.hole_lo))/2-self.zn)
        first[:,~m.effective] = 0
        first[:,m.bg] = 0
        # 低位截面以径向积分求被切的弧段静矩。
        cut = z[:,0] < m.z_hi[m.bg[-1]] + 0.03
        if cut.any():
            for j, (th0,th1,r0,r1,ab,zs,dz_s,n) in enumerate(self.arcs):
                rad = (np.arange(8)+0.5)*(r1-r0)/8+r0
                th = np.clip(np.arccos(np.clip((m.radius-z[cut])/rad,-1,1)),th0,th1)
                aq = ((m.radius-self.zn)*(th1-th)*rad
                      -(np.sin(th1)-np.sin(th))*rad**2).sum(axis=1)*(r1-r0)/8
                if j == 0:
                    q_flat = ab*(zs-self.zn)*(z[cut,0]<=0)
                else:
                    start = np.clip(z[cut,0],zs-dz_s/2,zs+dz_s/2)
                    q_flat = ab*(zs+dz_s/2-start)/dz_s*((zs+dz_s/2+start)/2-self.zn)
                first[cut,m.bg[j]] = n*(aq+q_flat)
        q_bone = ((z <= self.bz)*self.b_effective*(self.bz-self.zn)).sum(axis=1)
        return first.sum(axis=1)+q_bone

    def report(self):
        return dict(gross=self.gross,effective=self.area,zn=self.zn,i=self.inert,
                    wd=self.wd,wb=self.wb,s=self.s)


def bone_buckling(m, profiles, indices, net_t, sig, sigma_ep):
    """CCS 2.2.7.5：球扁钢 Iw 的分子使用 bf³。"""
    _,_,_,_,h,_,bf,_,tee = profile_properties(profiles)
    net = np.array([net_profile(p,int(m.web_cat[i]),int(m.flange_cat[i]))
                    for p,i in zip(profiles,indices)]).reshape(-1,5)
    area,cg,ix,tw,tf = net.T
    be,s,l = m.be[indices],m.bs[indices],m.bl[indices]
    _,ia = section_with_plate(area,cg,ix,h+tf,be,net_t)
    aa = (area+1000*be*net_t)/100
    elastic_col = 1e-3*m.e*ia/(aa*l**2)
    elastic_web = 3.8*m.e*(tw/h)**2
    it = (h*tw**3+bf*tf**3*(1-.63*tf/bf))/3e4
    ip = (h**3*tw/3+h*h*bf*tf)/1e4
    iw_tee = tf*bf**3*h*h/12e6
    iw_bulb = bf**3*h*h*(tf*(bf*bf+2*bf*h+4*h*h)+3*tw*bf*h)/(12e6*(bf+h)**2)
    iw = np.where(tee,iw_tee,iw_bulb)
    kp = np.maximum(.1,1-sig/sigma_ep)
    cs = kp*m.e*net_t[:,None]**3/(3000*s[:,None]*(1+1.33*kp*h[:,None]*
                             net_t[:,None]**3/(1000*s[:,None]*tw[:,None]**3)))
    kb = cs*l[:,None]**4*1e6/(np.pi**4*m.e*iw[:,None])
    n = np.maximum(1,np.ceil((np.sqrt(1+4*np.sqrt(kb))-1)/2))
    elastic_torsion = (np.pi**2*m.e*iw/(1e4*ip*l**2))[:,None]*(n*n+kb/n**2) + (0.385*m.e*it/ip)[:,None]
    limits = np.stack((critical(elastic_col,m.ey)[:,None]*np.ones((1,2))/1.1,
                       critical(elastic_torsion,m.ey)/1.1,
                       critical(elastic_web,m.ey)[:,None]*np.ones((1,2))),axis=2)
    ratios = sig[:,:,None]/limits
    flange = np.where(tee,bf/(30*tf),0)
    return ratios,limits,flange,sig


def compression(m, r, sec, z):
    raw = (sec.zn-np.asarray(z)[...,None])*r.m_total/(1000*sec.inert)
    return raw, np.where(raw>0,np.maximum(raw,30/m.k),0)


def local_dimensions(m,r,t,profiles,neutral_axis):
    want_t,t_min,t_clause = r.apply_plate_links(t)
    need_w,need_i,b_clause = r.bone_requirements(neutral_axis)
    use_w,use_i = attached(profiles,m.be,t[m.host])
    return dict(want_t=want_t,t_min=t_min,t_clause=t_clause,w_need=need_w,i_need=need_i,b_clause=b_clause,
                w=use_w,i=use_i,local_w=need_w/use_w,local_i=need_i/use_i)


def local_support(m,r,design):
    p,t=m.pi,design.t
    coaming_tp = t[p["HC-01"]]-1.5
    coaming_tf = t[p["HC-02"]]-1.5
    coaming_w_min = 1000*1.15*m.span[p["HC-01"]]**2*(m.z_hi[p["HC-01"]]-m.z_lo[p["HC-01"]])*220/(16*1.16*.95*m.ey)
    ap,af = 40*coaming_tp**2,700*coaming_tf
    cy = af*50/(ap+af)
    coaming_i = ap*(coaming_tp**2/12+cy**2)+af*(700**2/12+(50-cy)**2)
    coaming_w = coaming_i/max(400-cy,cy+300)/1000
    coaming_active = m.active[[p["HC-01"],p["HC-02"]]].all()
    trans_host = [p["OB-02"],p["IB-02"]]
    trans_w, _ = attached(design.transverse,np.full(2,m.frame),t[trans_host])
    gr_w_need = 5.5*.8*(m.zo-1.75)*1.75**2*m.k
    gr_t = t[p["GR-01"]]
    # 水密侧板垂向筋，按 SO 小型加强筋组合几何验算。
    gr_depth = next(h for h in range(150,451,10)
                    if section_with_plate(h*gr_t,h/2,gr_t*h**3/12,h,.8,gr_t)[0] >= gr_w_need)
    gr_w = section_with_plate(gr_depth*gr_t,gr_depth/2,gr_t*gr_depth**3/12,gr_depth,.8,gr_t)[0]
    hc_h = m.z_hi[p["HC-01"]]-m.z_lo[p["HC-01"]]
    hc_spacing = m.span[p["HC-01"]]
    hc_react = hc_h*hc_spacing*220
    hc_root = 600
    hc_need = 1000*hc_react*hc_h/(2*.95*m.ey)
    hc_t_need = 1000*hc_react/(hc_root*.50*m.ey)
    hc_profile = tee_profile(hc_root,18-1.5,180,20-1.5)
    hc_w = hc_profile.ix/max(hc_profile.cg,hc_profile.depth-hc_profile.cg)/1000
    aux=dict(gr_depth=gr_depth,gr_t=gr_t,gr_w=gr_w,gr_need=gr_w_need,hc_need=hc_need,hc_w=hc_w,
             hc_t_need=hc_t_need,hc_react=hc_react)
    aux_ratio=max(gr_w_need/gr_w if m.active[p['GR-01']] else 0,
                  hc_need/hc_w if m.active[p['HC-01']] else 0,
                  hc_t_need/hc_profile.web if m.active[p['HC-01']] else 0)
    return dict(coaming=(coaming_w_min,coaming_w) if coaming_active else None,
                trans_w=trans_w,aux=aux,aux_ratio=aux_ratio)


def check(m,r,design,section=None):
    p,t=m.pi,design.t
    profiles=installed_profiles(m,t,design.profiles)
    sec=section if section is not None else Section(m,t,profiles)
    local=local_dimensions(m,r,t,profiles,sec.zn)
    support=local_support(m,r,design)
    pairs = m.clear_pairs
    depth = np.array([profile.depth for profile in profiles])
    clear = m.clear_width-depth[pairs].sum(axis=1)-t[m.host[pairs]].sum(axis=1)/2

    tb = net_thickness(t,m.plate_cat)
    # 板格按相邻支持构件分段。连续板格跨钢板板缝时，各板段保留自身净厚。
    panel = m.panels
    ix,z0,z1,s_short,l_long,mode = panel.T
    ix = ix.astype(int)
    edge0,_ = compression(m,r,sec,z0)
    edge1,_ = compression(m,r,sec,z1)
    raw_max = np.maximum(edge0,edge1)
    press = np.where(raw_max>0,np.maximum(raw_max,30/m.k),0)
    psi = np.clip(np.minimum(edge0,edge1)/np.maximum(1e-30,raw_max),0,1)
    kc = np.where(mode==0,8.4,np.where(mode==1,1.3*(1+(s_short/l_long)**2)**2*2.1, .43*2.1))
    elastic = .9*m.e*kc[:,None]/(psi+1.1)*(tb[ix,None]/(1000*s_short[:,None]))**2
    limit = critical(elastic,m.ey)
    utilization = press/limit
    sigma_p = np.zeros((len(t),2))
    sig_crit = np.zeros_like(sigma_p)
    ratio_p = np.zeros_like(sigma_p)
    for j,i in enumerate(ix):
        gov = utilization[j]>ratio_p[i]
        sigma_p[i,gov], sig_crit[i,gov] = press[j,gov],limit[j,gov]
        ratio_p[i] = np.maximum(ratio_p[i],utilization[j])

    if not m.shear_bands:
        raise ValueError("当前布置没有可用于总纵剪切的壳板。")
    a = np.array(m.shear_bands,dtype=object)
    lo,hi = a[:,0].astype(float),a[:,1].astype(float)
    z = np.clip(sec.zn,lo,hi)
    oi = np.array([v if v is not None else -1 for v in a[:,2]],dtype=int)
    ii = np.array([v if v is not None else -1 for v in a[:,3]],dtype=int)
    pair_t = np.where(oi>=0,t[oi],0)+np.where(ii>=0,t[ii],0)
    s_band = sec.static_moment(z)
    tau = (s_band/(2*sec.inert*pair_t))[:,None]*r.f_total
    shear_el = .9*m.e*(5.34+4*(s_short/l_long)**2)*(tb[ix]/(1000*s_short))**2
    panel_tau_c = critical(shear_el,m.ey/np.sqrt(3))
    shear_crit = np.full(len(t),np.inf)
    np.minimum.at(shear_crit,ix[mode!=2],panel_tau_c[mode!=2])
    plate_shear = np.zeros_like(ratio_p)
    shear_ties = np.full(len(m.plates),-1,dtype=int)
    shear_stress = m.shear_flow(sec,r.f_total)
    structure = np.array([i for i,row in enumerate(m.plates) if row["id"].startswith(("SS","IS"))])
    for j,(outer,inner) in enumerate(zip(oi,ii)):
        for i in (outer,inner):
            if i in structure:
                u = abs(tau[j])/shear_crit[i]
                if u.max() > plate_shear[i].max():
                    plate_shear[i],shear_ties[i] = u,j
    plate_shear = np.maximum(plate_shear,shear_stress/shear_crit[:,None])

    na_band = int(np.clip(np.searchsorted(hi,sec.zn,side="right"),0,len(hi)-1))
    if getattr(m,"layout",None) and not lo[na_band] <= sec.zn <= hi[na_band]:
        raise ValueError("当前布置在中和轴高程缺少承剪壳板。")
    delta = 2*pair_t[na_band]
    tau_na = r.f_total*sec.s/(sec.inert*delta)
    f_allow = r.tau_allow*sec.inert*delta/sec.s
    f_static = np.array([f_allow,-f_allow])-r.f_wave
    sigma_d = r.m_total/(1000*sec.wd)
    sigma_b = -r.m_total/(1000*sec.wb)
    bending = max(abs(sigma_d).max(),abs(sigma_b).max())/r.sigma_allow
    m_allow = 1000*r.sigma_allow*min(sec.wd,sec.wb)
    m_static = np.array([m_allow,-m_allow])-r.m_wave

    _,sig_bone = compression(m,r,sec,m.bz)
    sigma_ep = .9*m.e*8.4/2.1*(tb[m.host,None]/(1000*m.bs[:,None]))**2
    buck,limits,flange,_ = bone_buckling(m,profiles,range(len(profiles)),tb[m.host],sig_bone,sigma_ep)
    bone_max = np.maximum(buck.max(axis=(1,2)),flange)
    min_section = max(r.w_min/min(sec.wd,sec.wb),r.i_min/sec.inert)
    trans_host=[p['OB-02'],p['IB-02']]
    ratio = dict(plate=float(np.max((local['want_t']/t)[m.active],initial=0)),
                 local=float(max(local['local_w'].max(initial=0),local['local_i'].max(initial=0))),
                 coaming=float(support['coaming'][0]/support['coaming'][1]) if support['coaming'] else 0.,
                 aux=float(support['aux_ratio']),
                 transverse=float(np.max((r.box_w/support['trans_w'])[m.active[trans_host]],initial=0)),
                 section=float(min_section),bend=float(bending),shear=float(max(abs(tau_na))/r.tau_allow),
                 plate_buck=float(ratio_p.max()),shear_buck=float(plate_shear.max()),
                 bone_buck=float(bone_max.max(initial=0)),
                 clearance=float(r.clear_min/max(1,clear.min())) if clear.size else 0.)
    controls = dict(plate=m.plates[int(np.argmax(ratio_p.max(axis=1)))]["id"] if ratio["plate_buck"] else "—",
                    shear=m.plates[int(np.argmax(plate_shear.max(axis=1)))]["id"] if ratio["shear_buck"] else "—",
                    bone=m.bones[int(np.argmax(bone_max))]["id"] if bone_max.size else "—")
    return dict(section=sec, profiles=profiles, ratios=ratio, controls=controls, passed=all(v<=1+1e-12 for v in ratio.values()),
                t_net=tb, **local, **support,
                clear=clear, na_names=[m.plates[i]["id"] if i>=0 else "—" for i in (oi[na_band],ii[na_band])],
                delta=delta,tau_na=tau_na,f_static=f_static,m_static=m_static,
                sigma_d=sigma_d,sigma_b=sigma_b,sigma_p=sigma_p,sig_crit=sig_crit,
                ratio_p=ratio_p,plate_shear=plate_shear,shear_crit=shear_crit,
                shear_stress=shear_stress,shear_ties=shear_ties,band_outer=oi,band_inner=ii,band_z=z,band_tau=tau,band_s=s_band,
                sig_bone=sig_bone,sigma_ep=sigma_ep,buck=buck,buck_limits=limits,
                flange=flange,bone_max=bone_max)
