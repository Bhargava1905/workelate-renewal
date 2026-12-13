"""Serve the local, read-only renewal replay."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def make_handler(service):
    """Bind the replay service to the explicit local demo routes."""
    assets = {
        route: ((STATIC / filename).read_bytes(), content_type)
        for route, (filename, content_type) in ASSETS.items()
    }

    class ReplayHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            host = self.headers.get("Host", "").casefold()
            allowed = {"localhost", "127.0.0.1"}
            allowed.update({f"localhost:{self.server.server_port}", f"127.0.0.1:{self.server.server_port}"})
            if host not in allowed:
                self.send_json(HTTPStatus.FORBIDDEN, {"error": "Open the demo on localhost."})
                return
            if len(self.path) > 1024:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "The replay request is too long."})
                return
            try:
                url = urlsplit(self.path)
            except ValueError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "The replay request is invalid."})
                return
            if url.path in assets:
                body, content_type = assets[url.path]
                self.send_content(HTTPStatus.OK, body, content_type)
            elif url.path in {"/api/replay", "/api/duplicate"}:
                self.send_replay(url.path, url.query)
            else:
                self.send_json(HTTPStatus.NOT_FOUND, {"error": "This page was not found."})

        def send_replay(self, path, query):
            try:
                parameters = parse_qs(query, keep_blank_values=True, max_num_fields=2)
                if path == "/api/replay":
                    if set(parameters) - {"at", "compare_to"}:
                        raise ValueError("Unexpected replay parameter")
                    if any(len(values) != 1 or not values[0] for values in parameters.values()):
                        raise ValueError("Invalid replay parameter")
                    state = service.state(
                        at=parameters.get("at", [None])[0],
                        compare_to=parameters.get("compare_to", [None])[0],
                    )
                else:
                    if set(parameters) != {"at"} or len(parameters["at"]) != 1 or not parameters["at"][0]:
                        raise ValueError("Choose a replay time for the duplicate check")
                    state = service.duplicate_check(at=parameters["at"][0])
                self.send_json(HTTPStatus.OK, state)
            except ValueError:
                message = "Choose a valid time on the case date in IST."
                if path == "/api/duplicate":
                    message = "Choose a time with a visible accepted handoff to run the duplicate check."
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": message})
            except Exception:
                self.send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": "The replay could not be evaluated."},
                )

        def send_json(self, status, value):
            body = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_content(status, body, "application/json; charset=utf-8")

        def send_content(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'",
            )
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, format, *args):
            # Keep evidence and replay parameters out of HTTP request logs.
            pass

    return ReplayHandler


def serve(service, host="127.0.0.1", port=8000):
    """Run the demo on an IPv4 loopback socket until interrupted."""
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("The demo can only bind to loopback.")
    # The decision engine may hold one SQLite connection on this process's main
    # thread. Request reads run serially on the same thread as the CLI setup.
    with HTTPServer((host, port), make_handler(service)) as server:
        print(f"Renewal replay is available at http://{host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
