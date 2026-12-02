"""Read-only acceptance snapshot, limited to the two SkynetVS Compose project names."""
import argparse
from datetime import datetime, timezone
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, encoding="utf8").strip()


def http(port, path, digest=False):
    conn = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request("GET", path)
        with conn.getresponse() as r:
            return r.status, hashlib.file_digest(r, "sha256").hexdigest() if digest else r.read()
    finally:
        conn.close()


def snapshot(project, catalog):
    result = {}
    ips = {}
    ids = {}
    for service, port in (("diagnostics", 38741), ("updates", 38742)):
        cid = docker("ps", "--no-trunc", "-q", "--filter", "label=com.docker.compose.project=" + project,
                     "--filter", "label=com.docker.compose.service=" + service)
        obj, = json.loads(docker("inspect", cid))
        cfg, host = obj["Config"], obj["HostConfig"]
        state = obj["State"]
        assert state["Running"] and state["Health"]["Status"] == "healthy"
        assert cfg["User"] == "65534:65534" and host["ReadonlyRootfs"] and host["Init"]
        assert host["CapDrop"] == ["ALL"] and "no-new-privileges:true" in host["SecurityOpt"]
        assert host["RestartPolicy"]["Name"] == "unless-stopped" and not host["Privileged"]
        ports = obj["NetworkSettings"]["Ports"]
        assert ports == {"8080/tcp": [dict(HostIp="127.0.0.1", HostPort=str(port))]}
        network, = obj["NetworkSettings"]["Networks"]
        assert network == project + "_" + service
        net, = json.loads(docker("network", "inspect", network))
        assert set(net["Containers"]) == {cid}
        assert net["Options"]["com.docker.network.bridge.enable_icc"] == "false"
        assert net["Options"]["com.docker.network.bridge.enable_ip_masquerade"] == "false"
        mount, = obj["Mounts"]
        application_files = json.loads(docker("exec", cid, "python", "-IBc",
            "import json,pathlib; p=pathlib.Path('/app'); print(json.dumps(sorted(str(f.relative_to(p)) for f in p.rglob('*') if f.is_file())))"))
        if service == "diagnostics":
            assert application_files == ["listen.py", "modules/diagnostic_sync/__init__.py",
                                         "modules/diagnostic_sync/schema.py", "modules/runtime_observation_trace.py", "receiver.py"]
            assert mount["Type"] == "volume" and mount["RW"] and mount["Destination"] == "/store"
            assert mount["Name"] == project + "_events"
            vol, = json.loads(docker("volume", "inspect", mount["Name"]))
            assert vol["Labels"]["com.docker.compose.project"] == project
            storage = mount["Name"]
        else:
            assert application_files == ["listen.py", "serve.py"]
            assert mount["Type"] == "bind" and not mount["RW"] and mount["Destination"] == "/catalog"
            assert Path(mount["Source"]).resolve() == catalog.resolve()
            files = json.loads(docker("exec", cid, "python", "-IBc",
                "import json,pathlib; p=pathlib.Path('/catalog'); print(json.dumps(sorted(str(f.relative_to(p)) for f in p.rglob('*') if f.is_file())))"))
            assert files == ["lab/package.zip", "lab/release.json"]
            storage = "read-only public catalog"
        ids[service] = cid
        ips[service] = obj["NetworkSettings"]["Networks"][network]["IPAddress"]
        result[service] = dict(container=obj["Name"].lstrip("/"), id=cid, image=obj["Image"],
                               health=state["Health"]["Status"], network=network, storage=storage,
                               endpoint=f"127.0.0.1:{port}", restart=host["RestartPolicy"]["Name"],
                               application_files=application_files)
    for src, dst in (("diagnostics", "updates"), ("updates", "diagnostics")):
        path = "/v1/status" if dst == "diagnostics" else "/v1/lab/release.json"
        code = """import http.client, sys
c = http.client.HTTPConnection(sys.argv[1], 8080, timeout=2)
try:
    c.request("GET", sys.argv[2])
    reply = c.getresponse()
except (OSError, http.client.RemoteDisconnected):
    sys.exit(0)
raise SystemExit("Direct peer received HTTP " + str(reply.status))
"""
        docker("exec", ids[src], "python", "-IBc", code, ips[dst], path)
    status, counts = http(38741, "/v1/status")
    assert status == 200
    status, decision = http(38742, "/v1/lab/release.json")
    assert status == 200 and decision == (HERE.parent / "desktop_06_stability/feeds/lab.json").read_bytes()
    receipt = json.loads((HERE.parent / "desktop_06_stability/delivery.json").read_bytes())
    wanted = receipt["lab_package_sha256"]
    assert http(38742, "/v1/lab/" + wanted + ".zip", digest=True) == (200, wanted)
    assert http(38742, "/v1/preview/release.json")[0] == 404
    return dict(observed_utc=datetime.now(timezone.utc).isoformat(), project=project,
                docker=docker("version", "--format", "{{.Server.Version}}"), compose=docker("compose", "version", "--short"),
                services=result, diagnostics=json.loads(counts), preview_http=404,
                cross_service_http_responses=0, lab_zip_sha256=wanted)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("project", choices=("skynetvs", "skynetvs-qa07"))
    p.add_argument("catalog", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    if sys.flags.optimize:
        raise RuntimeError("Run acceptance checks without -O")
    args.output.write_text(json.dumps(snapshot(args.project, args.catalog), indent=2) + "\n", "utf8")
