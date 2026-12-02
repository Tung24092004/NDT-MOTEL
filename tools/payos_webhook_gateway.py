import http.client
import re
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 8765

BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = 8000

WEBHOOK_PATH = "/webhooks/payos/"
MAX_BODY = 32 * 1024


class GatewayHandler(BaseHTTPRequestHandler):

    server_version = "NDTWebhookGateway"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def respond(self, status, body=b"", content_type="application/json"):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

        if body and self.command != "HEAD":
            self.wfile.write(body)

    def do_POST(self):

        if self.path != WEBHOOK_PATH:
            return self.respond(404)

        if self.headers.get("Transfer-Encoding"):
            return self.respond(400)

        lengths = self.headers.get_all("Content-Length", [])

        if len(lengths) != 1:
            return self.respond(400)

        try:
            length = int(lengths[0])
        except ValueError:
            return self.respond(400)

        if length <= 0:
            return self.respond(400)

        if length > MAX_BODY:
            return self.respond(413)

        content_type = self.headers.get("Content-Type", "")
        media_type = content_type.split(";", 1)[0].strip().lower()

        if media_type != "application/json":
            return self.respond(415)

        try:
            body = self.rfile.read(length)
        except OSError:
            return self.respond(408)

        if len(body) != length:
            return self.respond(400)

        backend = http.client.HTTPConnection(
            BACKEND_HOST,
            BACKEND_PORT,
            timeout=20,
        )

        try:
            backend.request(
                "POST",
                WEBHOOK_PATH,
                body=body,
                headers={
                    "Host": "127.0.0.1:8000",
                    "Content-Type": "application/json",
                    "Content-Length": str(len(body)),
                    "Connection": "close",
                },
            )

            response = backend.getresponse()
            status = response.status
            result = response.read(1025)

            if (
                status == 200
                and len(result) <= 1024
            ):
                return self.respond(200, result)

            if status in (400, 403, 404, 405, 413, 415, 429):
                return self.respond(status)

            return self.respond(503)

        except (OSError, http.client.HTTPException):
            return self.respond(503)

        finally:
            backend.close()

    def do_GET(self):
        if self.command == 'GET' and any(
            re.fullmatch(pattern, urlsplit(self.path).path)
            for pattern in ['/dat\\-phong\\-cua\\-toi/[0-9]+/thanh\\-toan\\-coc/', '/hoa\\-don\\-cua\\-toi/[0-9]+/thanh\\-toan/']
        ):
            page = (
                '<!DOCTYPE html><html lang="vi">'
                '<meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width">'
                '<title>NDT MOTEL</title>'
                '<body><h1>NDT MOTEL</h1>'
                '<p>Return to the original NDT MOTEL window.</p>'
                '<p>Payment status must be verified by the system.</p>'
                '</body></html>'
            )
            return self.respond(200, page.encode('utf-8'),
                                'text/html; charset=utf-8')

        return self.respond(
            405 if self.path == WEBHOOK_PATH else 404
        )

    do_HEAD = do_GET
    do_PUT = do_GET
    do_DELETE = do_GET
    do_PATCH = do_GET
    do_OPTIONS = do_GET
    do_CONNECT = do_GET
    do_TRACE = do_GET

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":

    server = ThreadingHTTPServer(
        (LISTEN_HOST, LISTEN_PORT),
        GatewayHandler,
    )

    print("NDT MOTEL PAYOS WEBHOOK GATEWAY")
    print(f"Listen: http://{LISTEN_HOST}:{LISTEN_PORT}")
    print(f"Allowed: POST {WEBHOOK_PATH}")
    print(f"Backend: http://{BACKEND_HOST}:{BACKEND_PORT}")
    print(f"Maximum request body: {MAX_BODY} bytes")
    print("GATEWAY STARTED")
    print("Press Ctrl+C to stop.", flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
