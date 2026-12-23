"""按课程顺序依次计算、存档和公布结果。"""

from .archive import (Archive, DETAIL_CHECKS, LOAD_TERMS, SECTION, auxiliary_table, case_load_rows, contribution_table,
                      geometry_tables, local_tables, section_table, sizes_table, write_checks)
from .evaluate import Section, check, local_dimensions, local_support
from .layout import HOLE_GIRDERS, course_geometry, solid_section
from .model import installed_profiles, load_model
from .rules import CcsRules, validate_input
from .search import LABELS, MAX_ROUNDS, PLATE_LIMIT, assessment, detailed, grow_until_pass, initial_design, optimize


CASE_NAMES = ('工况一','工况二')
INDEX_SECTION = ('gross','zn','wd','wb')
INDEX_CHECKS = tuple(key for key in LABELS if key not in DETAIL_CHECKS)


def comparison_rows(records, identifiers):
    keys = [key for key in INDEX_CHECKS if any(key in entry['ratios'] for entry in records)]
    headings = (*identifiers, '判定','超限项目',*[SECTION[key] for key in INDEX_SECTION],*[LABELS[key] for key in keys])
    rows = ([entry['id'],*([entry['start']] if 'start' in entry else []),entry['change'],entry['status'],
             '、'.join(entry['failed']),*[entry['section'][key] for key in INDEX_SECTION],
             *[entry['ratios'].get(key) for key in keys]] for entry in records)
    return headings,rows


def read_design(inputs):
    if not isinstance(inputs,dict):
        raise ValueError('任务输入应为 JSON 对象。')
    cases=inputs.get('cases')
    if cases is None:
        cases=[{key:inputs[key] for key in ('Msh','Mss','Nsh','Nss') if key in inputs}]
    if not isinstance(cases,list) or not 1<=len(cases)<=2 or any(not isinstance(case,dict) for case in cases):
        raise ValueError('cases 应提供一套或两套静水载荷。')
    group=inputs.get('group','自定义')
    if not isinstance(group,str) or not group.strip() or len(group)>40:
        raise ValueError('组别须为 1～40 字的名称。')
    if not isinstance(inputs.get('layout',{}),dict):
        raise ValueError('layout 应按既有板段和纵骨编号填写。')
    fem_check=inputs.get('fem_check',False)
    if type(fem_check) is not bool:
        raise ValueError('有限元校核选项须为 true 或 false。')
    validated=[validate_input(dict(L=inputs.get('L'),d=inputs.get('d'),**{
        key:case.get(key) for key in ('Msh','Mss','Nsh','Nss')})) for case in cases]
    return dict(group=group.strip(),L=validated[0]['L'],d=validated[0]['d'],cases=validated,
                layout=inputs.get('layout',{}),fem_check=fem_check)


def stage_input(a,inputs):
    folder,stage=a.start('00')
    files=stage['files']
    a.write(folder,files,'任务输入.json',inputs)
    a.write(folder,files,'给定参数.csv',(('工况','L_m','d_m','中拱静水弯矩_kN·m','中垂静水弯矩_kN·m','正静水剪力_kN','负静水剪力_kN'),
        ([label,*[case[key] for key in ('L','d','Msh','Mss','Nsh','Nss')]] for label,case in zip(CASE_NAMES,inputs['cases']))))


def stage_loads(a,m,rules):
    folder,stage=a.start('01')
    files=stage['files']
    a.write(folder,files,'总纵载荷.csv',(('工况','方向','静水弯矩_kN·m','波浪弯矩_kN·m','合成弯矩_kN·m',
        '静水剪力_kN','波浪剪力_kN','合成剪力_kN','剪力分布系数'),case_load_rows(rules)))
    a.write(folder,files,'载荷系数与压头.csv',(('工况','参数','数值'),
        ([label,title,r.report_loads()[key]] for label,r in rules.items() for key,title in LOAD_TERMS.items())))
    plates,bones=geometry_tables(m)
    a.write(folder,files,'板段布置.csv',plates)
    a.write(folder,files,'纵骨布置.csv',bones)
    r=next(iter(rules.values()))
    a.write(folder,files,'计算条件.md','# 计算条件\n\n'+'\n'.join('- '+line for line in r.assumptions)+'\n')
    a.publish()


def stage_local(a,m,r):
    folder,stage=a.start('02')
    files=stage['files']
    trace=[]
    initial=initial_design(m,r,trace)
    profiles=installed_profiles(m,initial.t,initial.profiles)
    local=local_dimensions(m,r,initial.t,profiles,trace[-1]['复算中和轴_m'])
    board,members=local_tables(m,r,initial,local,profiles)
    a.write(folder,files,'板材初选.csv',board)
    a.write(folder,files,'纵骨初选.csv',members)
    support=local_support(m,r,initial)
    a.write(folder,files,'箱桁与围板.csv',auxiliary_table(m,r,initial,support))
    a.write(folder,files,'带板选型过程.json',trace)
    a.write(folder,files,'板格布置.csv',(('板段','边缘一z_m','边缘二z_m','短边_m','长边_m','支承分支'),
        ([m.plates[int(i)]['id'],lo,hi,s,l,('纵向扶强','横向扶强','边缘条带')[int(mode)]]
         for i,lo,hi,s,l,mode in m.panels)))
    a.publish()
    return initial,profiles


def stage_section(a,m,initial,profiles):
    folder,stage=a.start('03')
    sec=Section(m,initial.t,profiles)
    a.write(folder,stage['files'],'剖面特性.csv',section_table(sec.report()))
    a.write(folder,stage['files'],'剖面分项.csv',contribution_table(m,sec))
    a.publish()
    return sec


def stage_initial_check(a,m,rules,initial,section):
    a.start('04')
    evaluations={}
    for label,r in rules.items():
        folder,branch=a.case('04',label)
        evaluation=check(m,r,initial,section)
        evaluations[label]=evaluation
        record=detailed(m,r,initial,evaluation)
        write_checks(a,folder,branch['files'],record,intermediate=True)
        branch['status']='通过' if record['accept'] else '初选有超限'
        a.publish_progress()
    a.publish()
    return evaluations


def stage_baseline(a,m,rules,initial,evaluations,neighbors):
    a.start('05')
    accepted={}
    for label,r in rules.items():
        folder,branch=a.case('05',label)
        for number,change,size,evaluation in grow_until_pass(m,r,initial,evaluations[label],neighbors.get(label)):
            record=detailed(m,r,size,evaluation)
            round_dir=f'{folder}/第{number:02d}轮'
            entry=dict(id=number,title=f'第 {number:02d} 轮',status='通过' if record['accept'] else '有超限',
                       change=change.replace('；','、'),section=record['section'],ratios=record['ratios'],
                       failed=[LABELS[k] for k in record['failed']],files=[])
            files=entry['files']
            a.write(round_dir,files,'本轮实选尺寸.csv',sizes_table(m,record))
            a.write(round_dir,files,'剖面特性.csv',section_table(record['section']))
            write_checks(a,round_dir,files,record,full=False,intermediate=True)
            changes = '\n'.join(f'- {item}' for item in change.split('；'))
            failed_items = '\n'.join(f'- {item}' for item in entry['failed'])
            outcome = '本轮通过。' if record['accept'] else '## 超限项目\n\n' + failed_items
            a.write(round_dir,files,'本轮说明.md',f"# {label}第 {number:02d} 轮\n\n## 本轮改动\n\n{changes}\n\n{outcome}\n")
            branch['rounds'].append(entry)
            a.publish()
        a.write(folder,branch['files'],'基准逐轮索引.csv',comparison_rows(branch['rounds'],('轮次','改动')))
        if evaluation['passed']:
            accepted[label]=(size,evaluation)
            branch['status']='独立基准已取得'
            a.write(folder,branch['files'],'基准实选尺寸.csv',sizes_table(m,record))
            a.write(folder,branch['files'],'基准剖面特性.csv',section_table(record['section']))
            write_checks(a,folder,branch['files'],record,intermediate=True)
        else:
            branch['status']='未取得独立基准'
            reason='达到最大轮数' if number>=MAX_ROUNDS else '实选尺寸未再变化'
            a.write(folder,branch['files'],'停止条件.md',f'# 基准迭代停止\n\n{reason}。板厚搜索上限为 {PLATE_LIMIT:g} mm。'
                f'\n\n## 末轮超限项目\n\n{failed_items}\n')
        a.publish()
    return accepted


def stage_optimize(a,m,rules,baselines,neighbors):
    a.start('06')
    chosen={}
    for label,r in rules.items():
        folder,branch=a.case('06',label)
        if label not in baselines:
            branch['status']='基准未通过，未进入优化'
            a.publish_progress()
            continue
        size,base_eval=baselines[label]

        def record_candidate(entry,state,evaluation):
            brief={**entry,'changes':entry['changes'].replace('；','、'),'failed':[LABELS[k] for k in entry['failed']],
                   'plate':{p['id']:state.t[i] for i,p in enumerate(m.plates) if m.active[i]},
                   'bone':{b['id']:p.name for b,p in zip(m.bones,evaluation['profiles'])}}
            file=a.write(f'{folder}/候选',[],f"候选_{entry['id']:03d}.json",brief)
            branch['candidates'].append(dict(id=entry['id'],start=entry['start'],title=f"候选 {entry['id']:03d}",
                status='接纳' if entry['accept'] else '淘汰',change=brief['changes'],section=entry['section'],
                ratios=entry['ratios'],failed=brief['failed'],files=[file]))
            a.publish_progress()

        best,best_eval,_=optimize(m,r,size,base_eval,record_candidate,neighbors.get(label))
        candidates=branch['candidates']
        accepted=[e for e in candidates if e['status']=='接纳']
        a.write(folder,branch['files'],'优化候选索引.csv',comparison_rows(candidates,('编号','起点','改动')))
        record=detailed(m,r,best,best_eval)
        a.write(folder,branch['files'],'选定实选尺寸.csv',sizes_table(m,record))
        a.write(folder,branch['files'],'选定剖面特性.csv',section_table(record['section']))
        branch.update(status='已选定' if accepted else '沿用独立基准',
                      selection=accepted[-1]['id'] if accepted else 0,candidate_count=len(candidates),accepted_count=len(accepted))
        chosen[label]=best
        a.publish()
    return chosen


def stage_final(a,m,rules,baselines,chosen,inputs,neighbors):
    folder,stage=a.start('07')
    final={}
    intact=solid_section(m,False) if neighbors else None
    para=dict(zip(CASE_NAMES,inputs['cases']))
    for label,r in rules.items():
        case_dir,branch=a.case('07',label)
        if label not in chosen:
            branch['status']='基准未通过，未生成最终方案'
            a.manifest['summary'].append(dict(case=label,status=branch['status']))
            a.publish_progress()
            continue
        size=chosen[label]
        result=assessment(m,r,size,neighbors.get(label))
        final[label]=result
        record=detailed(m,r,size,result)
        status='课程计算项通过' if record['accept'] else '最终方案有超限'
        ai=baselines[label][1]['section'].gross
        af=record['section']['gross']
        summary=dict(case=label,status=status,baseline=ai,area=af,saving=1-af/ai,
                     bend=record['ratios']['bend'],shear=record['ratios']['shear'],
                     rounds=a.stages['05']['cases'][label]['rounds'][-1]['id'])
        files=branch['files']
        a.write(case_dir,files,'最终实选尺寸.csv',sizes_table(m,record))
        a.write(case_dir,files,'剖面特性.csv',section_table(record['section']))
        a.write(case_dir,files,'截面分项.csv',contribution_table(m,result['section']))
        board,bones=local_tables(m,r,size,result,result['profiles'])
        a.write(case_dir,files,'板厚复核.csv',board)
        a.write(case_dir,files,'纵骨带板复核.csv',bones)
        a.write(case_dir,files,'箱桁与围板.csv',auxiliary_table(m,r,size,result))
        write_checks(a,case_dir,files,record)
        if intact is not None:
            selected_girders=[key for key in HOLE_GIRDERS if m.active[m.pi[key]]]
            variants=[('Fr122 人孔截面',m,result)]
            for name,solid in zip(('邻近实腹原支承','邻近实腹加一道局部扶强'),(intact,neighbors[label][0])):
                variants.append((name,solid,check(solid,CcsRules(solid,para[label]),size)))
            rows=([name,e['section'].gross,e['ratios']['plate_buck'],e['controls']['plate'],
                   *[float(max(e['ratio_p'][variant.pi[k]])) for k in selected_girders],
                   '通过' if e['passed'] else '超限'] for name,variant,e in variants)
            a.write(case_dir,files,'实腹板格复核.csv',(('剖面对照','面积_m²','最大压屈比','控制板段',
                *[k+'压屈比' for k in selected_girders],'判定'),rows))
            summary['solid_supported']=bool(variants[-1][2]['passed'])
        a.manifest['summary'].append(summary)
        branch['status']=status
        a.publish_progress()
    a.write(folder,stage['files'],'两工况最终结果.csv',(('工况','判定','基准面积_m²','最终面积_m²','面积减幅','弯曲比','中和轴剪切比'),
        ([e['case'],e['status'],e.get('baseline'),e.get('area'),e.get('saving'),e.get('bend'),e.get('shear')]
         for e in a.manifest['summary'])))
    a.publish()
    return final


def stage_fem(a,rules,final,data_path):
    folder,stage=a.start('08')
    try:
        from .fem_check import METHODS, check_loads, plot_limits, prepare_section, stress_image
        from .fem_sections import original_design
        from shapely.errors import ShapelyError
    except ImportError as error:
        a.manifest['fem_status']='有限元校核缺少依赖'
        a.write(folder,stage['files'],'计算说明.md',
                f'请安装程序 requirements.txt 中的依赖后重试。\n\n{error}\n')
        return

    errors=(ValueError, ArithmeticError, ShapelyError, ImportError, KeyError, OSError)
    original=None
    try:
        original=prepare_section(original_design(data_path))
    except errors as error:
        a.write(folder,stage['files'],'计算说明.md',f'原图截面未完成：{error}\n')

    statuses=[]
    for label,r in rules.items():
        case_dir,branch=a.case('08',label)
        files=branch['files']
        if label not in final:
            branch['status']='缺少第 07 步最终尺寸'
        else:
            try:
                optimized=prepare_section(final[label])
                sections={'原图截面':original,'优化截面':optimized} if original is not None else {'优化截面':optimized}
                limits=plot_limits(list(sections.values()),r)
                checks={}
                compare,panels,properties,sensitivity=[],[],[],[]
                for name,prepared in sections.items():
                    results=check_loads(prepared,r)
                    for table,rows in zip((compare,panels,properties,sensitivity),results[:4]):
                        table.extend((name,*row) for row in rows)
                    checks[name]=results[4]
                a.write(case_dir,files,'弯剪应力对照.csv',(
                    ('截面','方向','方法','对照量','分项公式_MPa','对照值_MPa','差值_MPa','课程限值_MPa','利用比','判定'),compare))
                a.write(case_dir,files,'承剪板平均应力.csv',(
                    ('截面','方向','方法','板段','双舷切线宽度_mm','平均剪应力_MPa'),panels))
                a.write(case_dir,files,'剖面特性对照.csv',(
                    ('截面','方法','项目','分项截面','重建截面','差值'),properties))
                a.write(case_dir,files,'重建几何弯曲复算.csv',(
                    ('截面','方向','方法','位置','分项公式_MPa','重建几何_MPa','差值_MPa','课程限值_MPa','复算结果'),sensitivity))
                a.write(case_dir,files,'数值检查.json',checks)
                for method,_,_ in METHODS:
                    a.write(case_dir,files,f'优化截面_{method}_应力分布.png',stress_image(optimized,r,method,limits))
                files.sort(key=lambda item:item['type']!='png')
                if original is None:
                    branch['status']='优化截面已完成，原图截面未完成'
                else:
                    over=any(row[-1]=='超过限值' for row in compare)
                    branch['status']='对照完成，存在超过课程限值的结果' if over else '对照完成'
            except errors as error:
                branch['status']='有限元校核未完成'
                a.write(case_dir,files,'计算说明.md',str(error)+'\n')
        statuses.append(branch['status'])
        a.publish()
    if any(not status.startswith('对照完成') for status in statuses):
        a.manifest['fem_status']='有限元校核有未完成项'
    elif any('超过课程限值' in status for status in statuses):
        a.manifest['fem_status']='有限元对照发现超限'
    else:
        a.manifest['fem_status']='有限元对照完成'


def calculate(archive,inputs,data_path):
    try:
        stage_input(archive,inputs)
        m=course_geometry(load_model(data_path),inputs['layout'])
        rules={label:CcsRules(m,case) for label,case in zip(CASE_NAMES,inputs['cases'])}
        stage_loads(archive,m,rules)
        initial,shapes=stage_local(archive,m,next(iter(rules.values())))
        section=stage_section(archive,m,initial,shapes)
        evaluations=stage_initial_check(archive,m,rules,initial,section)
        neighbors={}
        if m.open_count.any():
            solid=solid_section(m,True)
            neighbors={label:(solid,CcsRules(solid,case)) for label,case in zip(CASE_NAMES,inputs['cases'])}
        baselines=stage_baseline(archive,m,rules,initial,evaluations,neighbors)
        chosen=stage_optimize(archive,m,rules,baselines,neighbors)
        final=stage_final(archive,m,rules,baselines,chosen,inputs,neighbors)
        if inputs.get('fem_check',False):
            stage_fem(archive,rules,final,data_path)
        all_pass=all(e['status']=='课程计算项通过' and e.get('solid_supported',True)
                     for e in archive.manifest['summary'])
        archive.manifest['status']='计算完成' if all_pass else '计算完成，存在未通过项'
        archive.publish()
    except (ValueError,ArithmeticError) as error:
        archive.manifest.update(status='试算停止',error=str(error))
        archive.publish()
    return archive.manifest
