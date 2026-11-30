"""Real Chrome clipboard check with synthetic values on loopback only."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright, expect

HTML = (Path(__file__).resolve().parents[1] / "components/credential_copy/index.html").read_bytes()
VALUES = {"password": "fixture </script> λ ' \" &\npassword", "username": "fixture-user"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        if self.path == "/":
            self.wfile.write(b'<iframe src="/api/os/credentials/instagram/copy" allow="clipboard-write; clipboard-read" sandbox="allow-scripts allow-same-origin" style="width:600px;height:150px"></iframe>')
        else:
            self.wfile.write(HTML)

    def do_POST(self):
        field = self.path.rsplit("/", 1)[-1]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"value": VALUES[field]}).encode())


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            context = browser.new_context(permissions=["clipboard-read", "clipboard-write"])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            frame = page.frame_locator("iframe")
            for field in ("password", "username", "password"):
                frame.get_by_role("button", name=f"Copy {field}").click()
                expect(frame.get_by_role("status")).to_have_text(f"{field.capitalize()} copied to clipboard")
                assert page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n") == VALUES[field]
            page.route("**/copy/password", lambda route: route.fulfill(status=403, json={"error": "Access revoked"}))
            frame.get_by_role("button", name="Copy password").click()
            expect(frame.get_by_role("status")).to_have_text("Access revoked")
            assert page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n") == VALUES["password"]
            page.unroute("**/copy/password")
            frame.locator("body").evaluate("""() => {
                navigator.clipboard.write = () => Promise.reject(new Error('Permission denied'));
            }""")
            frame.get_by_role("button", name="Copy username").click()
            expect(frame.get_by_role("status")).to_contain_text("Copy failed")
            assert page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n") == VALUES["password"]
            assert not errors, errors
            browser.close()
            print("Real Chrome: exact password/username/repeated copies, rejected access, clipboard denial, no false success or browser errors passed.")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
