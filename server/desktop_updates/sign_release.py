"""Offline release-owner operation on Windows. The HTTP server never imports this module."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import time
from zipfile import ZipFile

from nacl.signing import SigningKey


def dpapi(data, operation):
    if operation not in {"Protect", "Unprotect"}:
        raise ValueError("Invalid DPAPI operation")
    script = """
        $ErrorActionPreference = 'Stop'
        Add-Type -AssemblyName System.Security
        $data = [Convert]::FromBase64String([Console]::In.ReadToEnd())
        $out = [Security.Cryptography.ProtectedData]::OPERATION(
            $data, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
        [Console]::Write([Convert]::ToBase64String($out))
    """.replace("OPERATION", operation)
    import os
    shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([shell,"-NoProfile","-NonInteractive","-Command",script],
                            input=base64.b64encode(data), capture_output=True, check=True, timeout=15)
    return base64.b64decode(result.stdout, validate=True)


def generate(path):
    key = SigningKey.generate()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as file:
        file.write(dpapi(bytes(key), "Protect"))
    print(bytes(key.verify_key).hex())


def envelope(key, release):
    payload = json.dumps(release, sort_keys=True, separators=(",",":")).encode("ascii")
    sig = key.sign(payload).signature
    return json.dumps(dict(payload=base64.b64encode(payload).decode("ascii"),
                           signature=sig.hex()), indent=2).encode("ascii") + b"\n"


def describe(archive, expected, channel, version):
    with archive.open("rb") as file:
        digest = hashlib.file_digest(file,"sha256").hexdigest()
    if digest != expected:
        raise ValueError("Package digest differs from the operator-approved digest")
    with ZipFile(archive) as z:
        receipts = [name for name in z.namelist() if name.endswith("/_internal/desktop-build.json")]
        if len(receipts) != 1 or z.getinfo(receipts[0]).file_size > 65536:
            raise ValueError("Missing or ambiguous Desktop receipt")
        receipt = json.loads(z.read(receipts[0]))
    built = receipt["version"].removeprefix("Desktop Preview ").split(".")
    if len(built)==2:
        built.append("0")
    if ".".join(built) != version:
        raise ValueError("Release version differs from the package receipt")
    now = int(time.time())
    return dict(schema=1, product="SkynetVS-Desktop", channel=channel, status="accepted",
                platform="windows-x64", format="onedir-zip", version=version, tree=receipt["tree"],
                size=archive.stat().st_size, sha256=digest, issued=now, expires=now+30*86400)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action",required=True)
    sub.add_parser("keygen").add_argument("key",type=Path)
    sign = sub.add_parser("accept")
    sign.add_argument("key",type=Path)
    sign.add_argument("channel",choices=["preview","lab"])
    sign.add_argument("version")
    sign.add_argument("zip",type=Path)
    sign.add_argument("approved_sha256")
    sign.add_argument("output",type=Path)
    args = parser.parse_args()
    if args.action == "keygen":
        generate(args.key)
    else:
        release = describe(args.zip,args.approved_sha256,args.channel,args.version)
        key = SigningKey(dpapi(args.key.read_bytes(),"Unprotect"))
        with args.output.open("xb") as output:
            output.write(envelope(key,release))
