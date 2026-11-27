"""Serve the local Creator diagnostics workbench on loopback."""

import argparse
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


STATIC = Path(__file__).with_name("workbench")
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}


def run_tool(root, data):
    def get(key, default=""):
        value = data.get(key, default)
        if not isinstance(value, str) or len(value) > 1024 or any(ord(char) < 32 for char in value):
            raise ValueError(f"字段格式无效：{key}")
        return value.strip()

    def path(value):
        if not value:
            raise ValueError("请填写本地路径")
        resolved = (root / value).resolve()
        if not resolved.is_relative_to(root):
            raise ValueError("所填路径必须位于工作区内")
        return resolved

    tool = get("tool")
    if tool not in {"compatibility", "normalize", "bitmap-font"}:
        raise ValueError("未知功能")
    folder = root / "inspector-output" / "workbench" / uuid4().hex
    if not folder.resolve().is_relative_to(root):
        raise ValueError("输出目录超出工作区")
    report = folder / "report.json"
    reports = [report]
    project = get("project")

    def project_path():
        result = path(project)
        for name in ("assets", "package.json"):
            if not (result / name).resolve().is_relative_to(root):
                raise ValueError("Creator 工程包含指向工作区外的路径")
        return str(result)

    if tool == "compatibility":
        args = ["cocos_project_generator.compatibility"]
        if get("sourceMode") == "structure":
            args += ["--input", str(path(get("input")))]
        elif get("sourceMode") == "manifest":
            args += ["--manifest", str(path(get("manifest")))]
        if get("sourceEngine"):
            args += ["--source-engine", get("sourceEngine")]
        if get("targetMode") == "project":
            args += ["--project", project_path()]
        else:
            args += ["--target-editor", get("targetEditor")]
    else:
        args = ["cocos_project_generator.resource_mapping", tool, "--project", project_path(),
                "--resource-root", get("resourceRoot", ".") or "."]
        if tool == "normalize":
            args += ["--mapping", str(path(get("mapping"))), "--report", str(report)]
            if get("input"):
                args += ["--input", str(path(get("input")))]
            reports.append(folder / "normalized.json")
        else:
            args += ["--asset", get("asset")]
    args += ["--out", str(reports[-1])]
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", *args], cwd=root,
                            capture_output=True, encoding="utf-8", errors="replace", timeout=45)
    files = []
    for file in reports:
        if file.is_file():
            files.append({"path": file.relative_to(root).as_posix(), "data": json.loads(file.read_text(encoding="utf-8"))})
    display = [str(arg).replace(str(root) + "\\", "").replace(str(root) + "/", "") for arg in args]
    return {"exitCode": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
            "command": subprocess.list2cmdline(["python", "-m", *display]), "files": files}


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, root, **kwargs):
        self.root = root
        super().__init__(*args, **kwargs)

    def reply(self, code, content, mime="application/json"):
        if not isinstance(content, bytes):
            content = json.dumps(content, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def local(self):
        port = self.server.server_address[1]
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if self.local() and self.path in FILES:
            name, mime = FILES[self.path]
            self.reply(200, (STATIC / name).read_bytes(), mime)
        else:
            self.reply(404, {"error": "页面不存在"})

    def do_POST(self):
        if (not self.local() or self.path != "/api/run" or
                self.headers.get("Origin") != "http://" + self.headers.get("Host", "") or
                self.headers.get_content_type() != "application/json"):
            self.reply(403, {"error": "仅接受本地页面发起的请求"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16_384:
                raise ValueError("请求大小无效")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("参数必须是 JSON 对象")
            self.reply(200, run_tool(self.root, data))
        except ValueError as exc:
            self.reply(400, {"error": str(exc)})
        except subprocess.TimeoutExpired:
            self.reply(504, {"error": "命令执行超过 45 秒"})
        except OSError as exc:
            self.reply(500, {"error": str(exc)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    with ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, root=root)) as server:
        print(f"http://127.0.0.1:{server.server_address[1]}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
