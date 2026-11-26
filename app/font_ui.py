"""Local interactive preview for the same Penpad adapter used by the CLI."""
import base64
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .font_render import make_notebook
from .font_editor import FontEditor


def serve(font_path, port=8766):
    editor = FontEditor(font_path)
    class Handler(BaseHTTPRequestHandler):
        def send(self, status, body, mime='application/json'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == '/':
                return self.send(200, (Path(__file__).parent/'static/font.html').read_bytes(), 'text/html; charset=utf-8')
            if self.path == '/info':
                return self.send(200, editor.info())
            if self.path.split('?')[0] == '/font.ttf':
                with editor.lock:
                    return self.send(200, editor.current.read_bytes(), 'font/ttf')
            self.send(404, {'error':'不存在'})

        def do_POST(self):
            if self.path not in ('/preview','/edit'):
                return self.send(404, {'error':'不存在'})
            origin = self.headers.get('Origin')
            if origin and origin != f'http://127.0.0.1:{port}':
                return self.send(403, {'error':'仅允许本地页面访问'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 600000:
                    raise ValueError('请求过大或为空')
                body = json.loads(self.rfile.read(length))
                if self.path == '/edit':
                    return self.send(200, editor.update(body))
                text = body['text']
                if not isinstance(text, str) or len(text) > 1000:
                    raise ValueError('预览最多支持 1000 字符')
                with editor.lock:
                    current = editor.current
                nb, _ = make_notebook(current, text, sidebearing_factor=float(body['factor']))
                pages = []
                for im in nb.render(dpi=120):
                    stream = io.BytesIO(); im.save(stream, format='PNG')
                    pages.append('data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode())
                self.send(200, {'pages':pages})
            except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
                self.send(400, {'error':str(e)})

    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    print(f'个人字体编辑：http://127.0.0.1:{port}', flush=True)
    server.serve_forever()
