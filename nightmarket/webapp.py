"""夜市街口的图形入口：标准库 HTTP 服务 + 浏览器界面。

启动后自动打开浏览器（若无桌面环境则打印地址），打开的就是
“夜市街口”存档。服务端把引擎操作暴露为 JSON API：
  POST /api/advance      逐时推进（事件重放）
  POST /api/jump         直接跳到目标时刻
  POST /api/clock-drag   世界时钟拖动日照进度（只预览，不改状态）
  POST /api/visit        访问摊位
  POST /api/save         写回存档
  GET  /api/state        当前快照（含目标进度与时钟描述）
"""

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .objective import Objective
from .saveio import load, save

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DEFAULT_SAVE = str(ROOT / "saves" / "night-market.json")


class GameSession:
    """一次图形会话对应的存档与引擎，状态保存在内存里，显式保存才落盘。"""

    def __init__(self, save_path: str):
        self.save_path = save_path
        self.raw, self.model, self.engine, self.objective, self.meta = load(save_path)
        self.lock = threading.Lock()

    def full_state(self) -> dict:
        state = self.engine.snapshot()
        state["save_path"] = self.save_path
        state["save_name"] = self.meta.get("name", "")
        state["clock"] = self.model.describe_clock(self.engine.now)
        state["objective"] = self.objective.progress(self.engine)
        state["exceptions"] = [
            {"id": e.id, "reason": e.reason, "start_abs": e.start_abs,
             "end_abs": e.end_abs, "stall_ids": e.stall_ids}
            for e in self.model.exceptions
        ]
        state["stall_defs"] = [
            {"id": s.id, "name": s.name, "open_min": s.open_min,
             "close_min": s.close_min, "spans_midnight": s.spans_midnight,
             "capacity": s.capacity, "restock_qty": s.restock_qty}
            for s in self.model.stalls
        ]
        return state

    def write_back(self):
        save(self.save_path, self.raw, self.engine, self.objective, self.meta)


class Handler(BaseHTTPRequestHandler):
    session = None  # 由 main 注入

    def log_message(self, fmt, *args):
        pass  # 图形入口保持控制台安静

    def _send_json(self, payload, code=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._serve_file(WEB / "index.html", "text/html; charset=utf-8")
        if self.path == "/app.js":
            return self._serve_file(WEB / "app.js", "application/javascript; charset=utf-8")
        if self.path == "/styles.css":
            return self._serve_file(WEB / "styles.css", "text/css; charset=utf-8")
        if self.path == "/api/state":
            with self.session.lock:
                return self._send_json(self.session.full_state())
        self._send_json({"error": "not found"}, 404)

    def _serve_file(self, path: Path, content_type: str):
        if not path.exists():
            return self._send_json({"error": f"缺少 {path.name}"}, 404)
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            data = self._read_json()
            with self.session.lock:
                if self.path == "/api/advance":
                    hours = int(data.get("hours", 1))
                    target = self.session.engine.now + hours * 60
                    events = self.session.engine.replay_to(target)
                elif self.path == "/api/jump":
                    target = int(data["target"])
                    events = self.session.engine.jump_to(target)
                elif self.path == "/api/clock-drag":
                    # 拖动只做预览：给出目标时刻的开门摊位，不改动引擎
                    target = int(data["target"])
                    preview = self.session.model.describe_clock(target)
                    return self._send_json({"preview": preview})
                elif self.path == "/api/visit":
                    visit = self.session.engine.visit(data["stall_id"])
                    return self._send_json({"visit": visit, **self.session.full_state()})
                elif self.path == "/api/save":
                    self.session.write_back()
                    return self._send_json({"saved": True, **self.session.full_state()})
                else:
                    return self._send_json({"error": "not found"}, 404)
                return self._send_json({
                    "applied": [{"at": e.at, "kind": e.kind, "stall_id": e.stall_id}
                                for e in events],
                    **self.session.full_state(),
                })
        except (ValueError, KeyError) as exc:
            self._send_json({"error": str(exc)}, 400)


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="夜市街口昼夜营业图形入口")
    parser.add_argument("--save", default=DEFAULT_SAVE, help="存档 JSON 路径")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args(argv)

    session = GameSession(args.save)
    Handler.session = session
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"夜市街口已载入存档：{session.meta.get('name', args.save)}")
    print(f"图形入口：{url} （Ctrl+C 退出）")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
