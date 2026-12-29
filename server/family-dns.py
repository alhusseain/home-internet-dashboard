"""Passes name lookups to Cloudflare Family over HTTPS, which keeps working when plain DNS goes silent, as it does on some lines.
Nothing that is looked up is stored or logged. Installed by: whole-house.sh family on"""
import http.client, queue, socket, ssl, sys
from concurrent.futures import ThreadPoolExecutor

HOST, FILTERS, PORT = "family.cloudflare-dns.com", ("1.1.1.3", "1.0.0.3"), 5053
TLS = ssl.create_default_context()
idle = {ip: queue.LifoQueue(8) for ip in FILTERS}   # connections kept open, so a lookup needs one trip

class Link(http.client.HTTPSConnection):
    def __init__(self, ip): super().__init__(HOST, timeout=2, context=TLS); self.ip = ip
    def connect(self):
        self.sock = TLS.wrap_socket(socket.create_connection((self.ip, 443), 2), server_hostname=HOST)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

def ask(link, question):
    link.request("POST", "/dns-query", question, {"Content-Type": "application/dns-message", "Accept": "application/dns-message"})
    r = link.getresponse(); answer = r.read(65536)
    if r.status != 200 or len(answer) < 12: raise OSError("bad reply")
    try: idle[link.ip].put_nowait(link)
    except queue.Full: link.close()
    return answer

def resolve(question):
    for ip in FILTERS:
        # A kept connection may have been closed by the other side: then try the next one, and at last a new one
        while True:
            try: link, fresh = idle[ip].get_nowait(), False
            except queue.Empty: link, fresh = Link(ip), True
            try: return ask(link, question)
            except TimeoutError: link.close(); break
            except (OSError, http.client.HTTPException):
                link.close()
                if fresh: break
    return None

def room(q):
    """Largest answer the asker accepts: 512 bytes, or what its EDNS record says."""
    try:
        i = 12
        while q[i]: i += q[i] + 1
        i += 5
        return max(512, int.from_bytes(q[i+3:i+5], "big")) if q[11] and q[i:i+3] == b"\0\0\x29" else 512
    except IndexError: return 512

def serve(sock, q, who):
    try:
        if len(q) < 17 or q[2] & 0x80: return
        a = resolve(b"\0\0" + q[2:])
        if a is None: return                        # stay silent: the plain route may still answer
        if len(a) > room(q):                        # too long for one packet: say so, and the asker uses TCP
            end = 12
            while a[end]: end += a[end] + 1
            a = a[:2] + bytes([a[2] | 2]) + a[3:6] + bytes(6) + a[12:end+5]
        sock.sendto(q[:2] + a[2:], who)
    except Exception as e: print("lookup failed:", type(e).__name__, file=sys.stderr, flush=True)

if __name__ == "__main__":
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", PORT))
    with ThreadPoolExecutor(48) as pool:
        while True:
            q, who = s.recvfrom(4096); pool.submit(serve, s, q, who)
