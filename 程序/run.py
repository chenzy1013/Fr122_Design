"""按任务 JSON 执行 Fr122 课程计算。"""

import argparse
import json
from pathlib import Path
import re
import sys

from fr122.archive import Archive
from fr122.pipeline import calculate, read_design


PROGRAM = Path(__file__).resolve().parent
DATA = PROGRAM/'data'
RESULTS = PROGRAM.parent/'计算结果'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path,help='任务输入 JSON，例如 输入/D组课程算例.json')
    parser.add_argument('--name',help='本次运行的目录名')
    parser.add_argument('--fem',action='store_true',help='完成最终复核后进行二维有限元校核')
    args=parser.parse_args()
    if args.name and not re.fullmatch(r'[\w-]{1,60}',args.name):
        parser.error('目录名只使用字母、汉字、数字、短横线或下划线。')
    try:
        data=read_design(json.loads(args.input.read_text(encoding='utf-8-sig')))
        if args.fem:
            data['fem_check']=True
        archive=Archive(RESULTS,data,args.name)
    except (OSError,ValueError) as error:
        print(str(error),file=sys.stderr)
        return 2
    result=calculate(archive,data,DATA)
    print(f"{result['status']}  {archive.path}")
    if result.get('error'):
        print(result['error'],file=sys.stderr)
    for case in result['summary']:
        text=f"　{case['area']:.6f} m^2，减幅 {case['saving']:.3%}" if 'area' in case else ''
        print(f"{case['case']}　{case['status']}{text}")
    fem_status=result.get('fem_status')
    if fem_status:
        print(fem_status)
    return 0 if result['status']=='计算完成' and fem_status in (None,'有限元对照完成','有限元对照发现超限') else 1


if __name__=='__main__':
    sys.exit(main())
