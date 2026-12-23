"""把每一步的输入、尺寸和校核值写入同一次运行的目录。"""

import csv
import json
from datetime import datetime
from pathlib import Path
from threading import Lock
from time import sleep
from uuid import uuid4

from .rules import material_grade, net_thickness
from .search import LABELS


STAGES = (
    ('00', '任务输入', '保存船长、吃水、两套静水载荷及既有构件的位置和启停状态。'),
    ('01', '图纸与载荷', '确定 Fr122 对称布置、支承、孔口、压头及静水与波浪的同向组合。'),
    ('02', '局部尺寸初选', '按规范公式和实选联动下限选板厚，以实际带板比较纵骨 W、I。'),
    ('03', '初选剖面', '逐件累加有效面积、一次矩和惯性矩，得到中和轴、模数及静矩。'),
    ('04', '初选总纵校核', '两套载荷使用同一初选剖面，分别保存弯剪、稳定和超限项。'),
    ('05', '独立基准', '按控制项调整实选规格，逐轮重算，取首次通过的尺寸为各自基准。'),
    ('06', '面积优化', '分别从各自基准比较减薄、换型及关联板列。仅接纳面积下降且验算通过的候选。'),
    ('07', '最终复核', '重算选定方案，比较邻近实腹区的板格稳定性，并按独立基准计算面积减幅。'),
    ('08', '有限元校核', '显示本次优化截面的 Q1 和 GLL5 应力云图。原图截面的结果在对照表中查看。'),
)
SECTION = {'gross':'目标面积_m²','effective':'有效面积_m²','zn':'中和轴_m','i':'惯性矩_m⁴',
           'wd':'甲板侧模数_m³','wb':'船底模数_m³','s':'静矩_m³'}
DIRECTIONS = ('中拱／正剪','中垂／负剪')
MANIFEST_LOCK = Lock()
LOAD_TERMS = {'xl':'相对计算位置','c':'波浪系数','factor_m':'弯矩分布系数','h1':'船底附加压头_m',
              'h2':'舷侧附加压头_m','h_deck':'露天甲板压头_m','h_db':'双层底计算高度_mm',
              'w_min':'最小剖面模数_m³','i_min':'最小惯性矩_m⁴','sigma':'许用弯曲应力_MPa',
              'tau':'许用剪应力_MPa','clear_min':'双舷侧最小构造净宽_mm'}


def json_text(data):
    return json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False,
                      default=lambda value:value.tolist())+'\n'


def run_progress(manifest):
    active = manifest['active']
    stage = next(stage for stage in manifest['stages'] if stage['id'] == active)
    cases = [dict(label=label, status=branch.get('status'),
                  rounds=len(branch['rounds']), candidates=len(branch['candidates']))
             for label,branch in stage['cases'].items()]
    return dict(group=manifest['group'], status=manifest['status'], active=active, cases=cases,
                fem_check=manifest.get('fem_check', False))


class Archive:
    def __init__(self,parent,inputs,name=None):
        self.id = name or f"计算_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:6]}"
        self.path = Path(parent)/self.id
        self.path.mkdir(parents=True,exist_ok=False)
        fem_check = inputs.get('fem_check', False)
        self.stages = {n:dict(id=n,title=title,description=desc,files=[],cases={})
                       for n,title,desc in STAGES if n!='08' or fem_check}
        self.manifest = dict(run=self.id,group=inputs['group'],status='计算中',active='00',
                             stages=list(self.stages.values()),summary=[],fem_check=fem_check)
        self.publish()

    def publish(self):
        temporary=self.path/'manifest.tmp'
        temporary.write_text(json_text(self.manifest),encoding='utf-8')
        target=self.path/'manifest.json'
        # Windows 的读取句柄可能在替换瞬间锁住目录清单。
        for attempt in range(5):
            try:
                with MANIFEST_LOCK:
                    temporary.replace(target)
                self.publish_progress()
                return
            except PermissionError:
                if attempt==4:
                    raise
                sleep(.03)

    def publish_progress(self):
        self.progress = run_progress(self.manifest)

    def start(self,number):
        stage=self.stages[number]
        self.manifest['active']=number
        folder=f"{number}_{stage['title']}"
        self.publish()
        return folder,stage

    def write(self,folder,files,name,content):
        dest=self.path/folder/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.suffix=='.csv':
            header,rows=content
            with dest.open('w',encoding='utf-8-sig',newline='') as stream:
                writer=csv.writer(stream)
                writer.writerow(header)
                writer.writerows(rows)
        elif isinstance(content,bytes):
            dest.write_bytes(content)
        else:
            dest.write_text(json_text(content) if dest.suffix=='.json' else content,encoding='utf-8')
        item=dict(name=name,path=dest.relative_to(self.path).as_posix(),type=dest.suffix[1:])
        files.append(item)
        return item

    def case(self,number,label):
        stage=self.stages[number]
        branch=stage['cases'].setdefault(label,dict(files=[],rounds=[],candidates=[]))
        self.publish_progress()
        return f"{number}_{stage['title']}/{label}",branch


def case_load_rows(rules):
    for label,r in rules.items():
        for i,direction in enumerate(DIRECTIONS):
            yield [label,direction,r.m_static[i],r.m_wave[i],r.m_total[i],r.f_static[i],r.f_wave[i],r.f_total[i],r.factor_f[i]]


def section_table(summary):
    return list(SECTION.values()),[[summary[key] for key in SECTION]]


def geometry_tables(m):
    plates=(('编号','名称','件数','纳入计算','y1_m','z1_m','y2_m','z2_m','展开长_m','孔高_m','间距_m','跨距_m','总纵有效','图纸依据'),
            ([p['id'],p['name'],p['count'],'是' if m.active[i] else '否',p['y1'],p['z1'],p['y2'],p['z2'],p['length'],
              m.hole_hi[i]-m.hole_lo[i] if m.open_count[i] else 0,m.s[i],m.span[i],int(m.effective[i]),p['source']]
             for i,p in enumerate(m.plates)))
    bones=(('编号','规格组','宿主板','根数','y_m','z_m','纵骨间距_m','带板宽_m','跨距_m','目标面积','总纵有效','图纸依据','方向余弦y','方向余弦z'),
           ([b['id'],b['group'],b['plate'],b['count'],b['y'],b['z'],m.bs[i],m.be[i],b['span'],
             int(m.bone_objective[i]),int(m.bone_effective[i]),b['source'],m.cy[i],m.cz[i]] for i,b in enumerate(m.bones)))
    return plates,bones


def local_tables(m,r,design,local,profiles):
    net=net_thickness(design.t,m.plate_cat)
    board=(('编号','名称','控制条款','公式值_mm','联动要求_mm','应选最小档_mm','实选_mm','屈曲净厚_mm','钢级','判定'),
           ([p['id'],p['name'],local['t_clause'][i],r.t_min[i],local['t_min'][i],local['want_t'][i],design.t[i],
             net[i],material_grade(p['id'],design.t[i],r.l),
             '通过' if design.t[i]>=local['want_t'][i] else '超限'] for i,p in enumerate(m.plates) if m.active[i]))
    members=(('编号','规格组','宿主板','控制条款','带板宽_m','实选规格','要求W_cm³','实有W_cm³','要求I_cm⁴','实有I_cm⁴','判定'),
             ([b['id'],b['group'],b['plate'],local['b_clause'][i],m.be[i],profiles[i].name,
               local['w_need'][i],local['w'][i],local['i_need'][i],local['i'][i],
               '通过' if max(local['local_w'][i],local['local_i'][i])<=1+1e-12 else '超限'] for i,b in enumerate(m.bones)))
    return board,members


def sizes_table(m,snapshot):
    return ('编号','种类','板段或宿主板','实选规格','件数或根数'),[
        *[[p['id'],'板材',m.plates[m.pi[p['id']]]['name'],p['t'],m.plates[m.pi[p['id']]]['count']] for p in snapshot['plate']],
        *[[b['id'],'骨材',m.bones[i]['plate'],b['spec'],m.bones[i]['count']] for i,b in enumerate(snapshot['bone'])],
    ]


def contribution_table(m,sec):
    rows=[]
    for i,p in enumerate(m.plates):
        if not m.active[i]:
            continue
        effective=sec.pb[i] if m.effective[i] else 0
        rows.append([p['id'],'板材',sec.pb[i],effective,sec.pz[i],effective*sec.pz[i],
                     sec.pi[i] if effective else 0,effective*(sec.pz[i]-sec.zn)**2,sec.hole[i]])
    for i,b in enumerate(m.bones):
        rows.append([b['id'],'纵骨',sec.bb[i]*m.bone_objective[i],sec.b_effective[i],sec.bz[i],
                     sec.b_effective[i]*sec.bz[i],sec.bi[i]*m.bone_effective[i],sec.b_effective[i]*(sec.bz[i]-sec.zn)**2,0])
    return ('编号','种类','目标面积_m²','有效面积_m²','形心z_m','有效一次矩_m³','有效自身惯性矩_m⁴',
            '平行轴项_m⁴','扣孔面积_m²'),rows


def auxiliary_table(m,r,design,support):
    a=support['aux']
    rows=[]
    if support['coaming']:
        rows.append(('围板上缘扶强','净模数',*support['coaming'],'cm³','8.11.4.3'))
    if m.active[m.pi['HC-01']]:
        rows.extend([('围板支撑根部','净模数',a['hc_need'],a['hc_w'],'cm³','8.11.4.4'),
                     ('围板支撑根部','净腹板厚度',a['hc_t_need'],16.5,'mm','8.11.4.4')])
    if m.active[m.pi['GR-01']]:
        rows.append(('水密箱桁垂向筋',f"{a['gr_depth']}×{a['gr_t']:g} 带板模数",a['gr_need'],a['gr_w'],'cm³','2.6.6.2'))
    for i,(key,label) in enumerate((('OB-02','箱桁船底横骨'),('IB-02','箱桁内底横骨'))):
        if m.active[m.pi[key]]:
            rows.append((label,design.transverse[i].name,r.box_w,support['trans_w'][i],'cm³','2.6.3.2'))
    return ('构造','规格或校核量','要求','实有','单位','条款'),rows


DETAIL_CHECKS = ('clearance','coaming','aux','transverse')


def write_checks(archive,folder,files,record,full=True,intermediate=False):
    controls=dict(plate_buck='plate',shear_buck='shear',bone_buck='bone')
    archive.write(folder,files,'校核汇总.csv',(('校核项目','利用比','控制构件','判定'),
        ([LABELS[key],value,record['controls'].get(controls.get(key),'—'),
          '超限' if key in record['failed'] else '通过'] for key,value in record['ratios'].items()
         if not intermediate or key not in DETAIL_CHECKS or key in record['failed'])))
    archive.write(folder,files,'总纵弯剪.csv',(('方向','甲板应力_MPa','船底应力_MPa','中和轴剪应力_MPa',
        '许用静水弯矩_kN·m','许用静水剪力_kN','中和轴承剪合计厚_mm'),
        ([d,record['sigma_d'][i],record['sigma_b'][i],record['tau_na'][i],record['m_static'][i],record['f_static'][i],record['delta']]
         for i,d in enumerate(DIRECTIONS))))
    if not intermediate or 'clearance' in record['failed']:
        archive.write(folder,files,'双壳净宽.csv',(('外侧纵骨','内侧纵骨','净宽_mm'),
            ([b['outer'],b['inner'],b['width']] for b in record['clearance'])))
    if not full:
        return
    archive.write(folder,files,'板格稳定.csv',(('板段','净厚_mm','中拱压应力_MPa','中垂压应力_MPa','中拱临界应力_MPa',
        '中垂临界应力_MPa','中拱压屈比','中垂压屈比','正薄壁剪应力_MPa','负薄壁剪应力幅值_MPa','剪屈临界_MPa','正剪屈比','负剪屈比'),
        ([p['id'],p['net'],*p['compress'],*p['cr'],*p['buck'],*p['direct_shear'],p['tau_crit'],*p['shear']] for p in record['plate'])))
    archive.write(folder,files,'纵骨稳定.csv',(('纵骨','实选规格','中拱压应力_MPa','中垂压应力_MPa','中拱柱屈比','中拱扭屈比','中拱腹板比',
        '中垂柱屈比','中垂扭屈比','中垂腹板比','T面板利用比','中拱柱限值_MPa','中拱扭限值_MPa','中拱腹板限值_MPa','中垂柱限值_MPa','中垂扭限值_MPa','中垂腹板限值_MPa'),
        ([b['id'],b['spec'],*b['compress'],*b['buck'][0],*b['buck'][1],b['flange'],*b['limits'][0],*b['limits'][1]] for b in record['bone'])))
    archive.write(folder,files,'剪切分段.csv',(('区段下界_m','区段上界_m','取值高程_m','静矩_m³','外壳板段','内壳板段','正剪应力_MPa','负剪应力_MPa'),
        ([b['lo'],b['hi'],b['z'],b['s'],b['outer'],b['inner'],*b['tau']] for b in record['bands'])))
