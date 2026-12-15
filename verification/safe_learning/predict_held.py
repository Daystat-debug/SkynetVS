"""Generate and freeze the two streams. No marks or expected answers."""
import json
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pack import encode, save, write_gz
import language

PINS = {
    "events": "945ba334b819daccc526950e2004127cead7d0432eb15f331d4db0b8233e0cf2",
    "structures": "e78c50f5fe44f2551680cd1ffa4b30550a215ca3b0d0776d09a9430409b6c8fe",
}


def run(folder, dest):
    dest.mkdir()
    pins = []
    for mode, pin in PINS.items():
        data = (folder / ("held-"+mode+".json")).read_bytes().replace(b"\r\n", b"\n")
        if sha256(data).hexdigest() != pin:
            raise ValueError("input drift")
        output = {k: language.run(iter(rows), structured=mode == "structures")
                  for k, rows in json.loads(data).items()}
        record = write_gz(dest / ("held-"+mode+".json.gz"), encode(output))
        print(mode, record["raw_sha256"], flush=True)
        pins.append(record)
    save(dest / "held-pins.json", pins)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
