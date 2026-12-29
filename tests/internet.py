"""The pretend internet: any website, which sends as many bytes as the address asks for, and the family filter over HTTPS."""
import ssl, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Web(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        n = int(self.path.strip("/") or 0); self.send_response(200); self.send_header("Content-Length", str(n)); self.end_headers(); self.wfile.write(b"x" * n)
    def do_POST(self):
        q = self.rfile.read(int(self.headers["Content-Length"])); e = 12
        while q[e]: e += q[e] + 1
        a = q[:2] + b"\x81\x80\0\1\0\1" + bytes(4) + q[12:e+5] + b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4" + (bytes(4) if b"testcategory" in q else b"\5\5\5\5")
        self.send_response(200); self.send_header("Content-Length", str(len(a))); self.end_headers(); self.wfile.write(a)

tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); tls.load_cert_chain(sys.argv[1], sys.argv[2])
for ip in ("5.5.5.5", "1.1.1.3", "1.0.0.3"):
    s = ThreadingHTTPServer((ip, 443), Web); s.daemon_threads = True
    s.socket = tls.wrap_socket(s.socket, server_side=True, do_handshake_on_connect=False); threading.Thread(target=s.serve_forever).start()
