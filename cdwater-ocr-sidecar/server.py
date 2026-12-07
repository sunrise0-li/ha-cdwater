"""成都水费验证码 OCR sidecar：HTTP 包装 ddddocr，给 HA cdwater 集成调用.

POST /ocr    body=验证码图片字节 → {"text": "西木"}
GET  /health → {"status": "ok"}
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ddddocr

PORT = 18420

_ocr = ddddocr.DdddOcr(show_ad=False, beta=True)
_lock = threading.Lock()  # onnxruntime 推理非线程安全，串行执行


class Handler(BaseHTTPRequestHandler):
    def _reply(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._reply(200, {"status": "ok"})
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/ocr":
            self._reply(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", 0))
        img = self.rfile.read(length)
        try:
            with _lock:
                text = _ocr.classification(img)
            self._reply(200, {"text": text})
        except Exception as err:  # noqa: BLE001
            self._reply(500, {"error": str(err)})

    def log_message(self, fmt, *args):  # 安静模式，只记错误
        pass


if __name__ == "__main__":
    print(f"cdwater-ocr listening on :{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
