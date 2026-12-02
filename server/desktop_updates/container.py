"""Container-only listener. Compose publishes it on the Windows loopback interface."""
from pathlib import Path

from serve import CatalogServer, Handler

if __name__ == "__main__":
    with CatalogServer(("0.0.0.0", 8080), Handler) as server:
        server.catalog = Path("/catalog").resolve(strict=True)
        server.serve_forever()
