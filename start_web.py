"""启动 Fr122 离线前端的本地静态文件服务。"""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import webbrowser


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765, help="端口，默认 8765，设为 0 可自动选择")
    parser.add_argument("--no-browser", action="store_true", help="只启动服务")
    # 兼容此前桌面版的启动命令。
    parser.add_argument("--dashboard", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    handler = partial(SimpleHTTPRequestHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        entry = "dashboard.html" if args.dashboard else ""
        url = f"http://127.0.0.1:{server.server_port}/web/{entry}"
        print(url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
