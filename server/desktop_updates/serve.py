"""Read-only local release catalog. Run with the standard Python library."""
import argparse
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import socket


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        match = re.fullmatch(r"/v1/(preview|lab)/(release\.json|model-[0-9a-f]{64}\.zip|[0-9a-f]{64}\.zip|[0-9a-f]{64}-[0-9a-f]{64}\.delta)", self.path)
        if not match:
            self.send_error(404)
            return
        channel, name = match.groups()
        folder = self.server.catalog/channel
        try:
            if name == "release.json":
                path = folder/"release.json"
            elif channel == "lab" and name.startswith("model-"):
                path = folder / name
            else:
                manifest = json.loads((folder/"release.json").read_bytes())
                release = json.loads(base64.b64decode(manifest["payload"],validate=True))
                if channel == "lab" and name.endswith(".delta") and name[:64] == release["sha256"]:
                    path = folder / name
                elif name == release["sha256"] + ".zip":
                    path = folder / "package.zip"
                else:
                    self.send_error(404)
                    return
            with path.open("rb") as file:
                file.seek(0,2)
                size = file.tell()
                file.seek(0)
                self.send_response(200)
                self.send_header("Content-Length",str(size))
                self.send_header("Content-Type","application/json" if name=="release.json" else "application/zip")
                self.end_headers()
                shutil.copyfileobj(file,self.wfile,256*1024)
        except (BrokenPipeError,ConnectionResetError):
            return
        except (OSError,ValueError,TypeError,KeyError):
            self.send_error(404)

    def log_message(self, fmt, *args):
        pass


class CatalogServer(ThreadingHTTPServer):
    def server_bind(self):
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()

    def get_request(self):
        client, address = super().get_request()
        client.settimeout(8)
        return client, address


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, default=Path(__file__).parent/"catalog")
    args=parser.parse_args()
    with CatalogServer(("127.0.0.1",38742),Handler) as server:
        server.catalog=args.catalog.resolve(strict=True)
        print("SkynetVS updates • 127.0.0.1:38742",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
