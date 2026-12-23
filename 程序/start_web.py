"""启动 Fr122 本地前端和计算服务。"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import logging
import re
from urllib.parse import unquote, urlsplit
import webbrowser

from fr122.archive import Archive, DETAIL_CHECKS, MANIFEST_LOCK, STAGES, json_text, run_progress
from fr122.layout import HOLE_HIGH, HOLE_LOW, course_geometry
from fr122.model import load_model
from fr122.pipeline import calculate, read_design
from fr122.search import LABELS
from run import DATA, PROGRAM, RESULTS


WEB = PROGRAM/'web'
GUIDES = PROGRAM/'guides'
STATIC = {'/':'index.html','/style.css':'style.css','/drawing.js':'drawing.js','/app.js':'app.js'}
MIME = {'.html':'text/html','.css':'text/css','.js':'text/javascript',
        '.json':'application/json','.csv':'text/csv','.md':'text/plain','.png':'image/png'}


def settings():
    model=course_geometry(load_model(DATA),include_optional=True)
    presets=json.loads((DATA/'presets.json').read_text(encoding='utf-8-sig'))['groups']
    return dict(presets=presets,geometry=model.report_geometry(),cases=['工况一','工况二'],
                steps=[dict(id=number,title=title) for number,title,_ in STAGES],
                hole_girders=[p['id'] for i,p in enumerate(model.plates) if model.open_count[i]],
                hole_edges=[HOLE_LOW,HOLE_HIGH],
                check_labels=list(LABELS.values()),detail_checks=[LABELS[key] for key in DETAIL_CHECKS])


class Handler(BaseHTTPRequestHandler):
    def send(self,body,kind,status=200):
        self.send_response(status)
        self.send_header('Content-Type',kind if kind.startswith('image/') else kind+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(body)

    def reply(self,data,status=200):
        self.send(json_text(data).encode('utf-8'),'application/json',status)

    def do_GET(self):
        path=unquote(urlsplit(self.path).path)
        if path=='/api/settings':
            self.reply(self.server.settings)
            return
        if path=='/api/runs':
            runs=[]
            for manifest in sorted(RESULTS.glob('*/manifest.json'),key=lambda p:p.stat().st_mtime,reverse=True):
                with MANIFEST_LOCK:
                    data=json.loads(manifest.read_text(encoding='utf-8'))
                runs.append({key:data[key] for key in ('run','group','status')})
            self.reply(runs)
            return
        progress = re.fullmatch(r'/api/runs/([\w-]{1,60})/progress',path)
        if progress:
            run = progress[1]
            archive = self.server.running.get(run)
            if archive is not None:
                self.reply(archive.progress)
            else:
                manifest = RESULTS/run/'manifest.json'
                if not manifest.is_file():
                    self.reply({'error':'运行记录不存在。'},404)
                    return
                with MANIFEST_LOCK:
                    data = json.loads(manifest.read_text(encoding='utf-8'))
                self.reply(run_progress(data))
            return
        if path in STATIC:
            target=WEB/STATIC[path]
        elif path.startswith('/guides/') and path.removeprefix('/guides/') in {
            *(f'{i:02d}.md' for i in range(9)), '02-clauses.md',
        }:
            target=GUIDES/path.removeprefix('/guides/')
        elif path.startswith('/files/'):
            target=(RESULTS/path.removeprefix('/files/')).resolve()
            if not target.is_relative_to(RESULTS.resolve()) or not target.is_file():
                self.reply({'error':'过程文件不存在。'},404)
                return
        else:
            self.reply({'error':'页面不存在。'},404)
            return
        kind=MIME.get(target.suffix)
        if kind:
            if target.name=='manifest.json':
                with MANIFEST_LOCK:
                    body=target.read_bytes()
            else:
                body=target.read_bytes()
            self.send(body,kind)
        else:
            self.reply({'error':'文件格式不可预览。'},404)

    def do_POST(self):
        if self.path!='/api/runs':
            self.reply({'error':'接口不存在。'},404)
            return
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=65536:
                raise ValueError('输入文件大小超出本项目的任务参数范围。')
            data=read_design(json.loads(self.rfile.read(length)))
        except (ValueError,UnicodeError) as error:
            self.reply({'error':str(error)},400)
            return
        archive=Archive(RESULTS,data)
        self.server.running[archive.id]=archive
        self.server.executor.submit(self.server.run_calculation,archive,data)
        self.reply({'run':archive.id},202)


class CourseServer(ThreadingHTTPServer):
    def __init__(self,address):
        super().__init__(address,Handler)
        self.settings=settings()
        self.executor=ThreadPoolExecutor(max_workers=1)
        self.running={}

    def run_calculation(self,archive,data):
        try:
            calculate(archive,data,DATA)
        except Exception as error:
            logging.exception('运行 %s 计算中断',archive.id)
            archive.manifest.update(status='计算中断',error=str(error))
            archive.publish()
        finally:
            self.running.pop(archive.id,None)

    def server_close(self):
        super().server_close()
        self.executor.shutdown(wait=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8766,help='本地端口，0 为自动选择')
    parser.add_argument('--no-browser',action='store_true',help='仅启动服务')
    args=parser.parse_args()
    with CourseServer(('127.0.0.1',args.port)) as server:
        address=f'http://127.0.0.1:{server.server_port}/'
        print(address,flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__=='__main__':
    main()
