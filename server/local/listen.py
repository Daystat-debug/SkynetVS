"""Linux container adapter for the two existing local HTTP handlers."""
from pathlib import Path
import socket
import sys


def bridge_gateway():
    routes = [line.split() for line in Path("/proc/net/route").read_text().splitlines()[1:]]
    gateways = {row[2] for row in routes if row[1] == "00000000" and int(row[3], 16) & 3 == 3}
    if len(gateways) != 1:
        raise RuntimeError("Expected one private bridge gateway")
    return socket.inet_ntoa(bytes.fromhex(gateways.pop())[::-1])


def serve(service):
    if service == "diagnostics":
        from http.server import ThreadingHTTPServer as Server
        from receiver import Receiver as Handler, initialize
        initialize()
    elif service == "updates":
        from serve import CatalogServer as Server, Handler
    else:
        raise ValueError("Unknown service")
    # Docker Desktop forwards the host's localhost connection from this gateway.
    # A directly routed peer retains its container address. Reject before parsing HTTP.
    allowed = {"127.0.0.1", bridge_gateway()}

    class LocalServer(Server):
        def verify_request(self, request, client_address):
            return client_address[0] in allowed and super().verify_request(request, client_address)

    with LocalServer(("0.0.0.0", 8080), Handler) as server:
        if service == "updates":
            server.catalog = Path("/catalog").resolve(strict=True)
        server.serve_forever()


if __name__ == "__main__":
    serve(sys.argv[1])
