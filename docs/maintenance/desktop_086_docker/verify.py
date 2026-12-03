"""Verify the accepted handler in a disposable, updates-only Compose project on Windows."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
from http.client import HTTPConnection
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from uuid import uuid4

from nacl.signing import SigningKey

ROOT = Path(__file__).resolve().parents[3]
CHECKPOINT = "ae4f957bb81f999aebc146da477d8614bdb5e705"
OLD_TREE = "405be21adb418b9707b4a98c861a13e6357c329f"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def output(*args):
    return subprocess.check_output(args, text=True, encoding="utf8").strip()


def at_checkpoint(path):
    return subprocess.check_output(["git", "-C", ROOT, "show", f"{CHECKPOINT}:{path}"])


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def same_file(path, digest, size):
    assert path.stat().st_size == size and sha(path) == digest, path.name


def run(args):
    work = args.work.resolve(strict=True)
    assert work.parent == Path("D:/SkynetVS-Lab") and work.name.startswith("updates-086-")
    assert Path(os.environ["LOCALAPPDATA"]).resolve().is_relative_to(work)
    if shutil.disk_usage(work).free < 2 * 1024**3:
        raise ValueError("Need at least 2 GiB free on the lab drive")
    catalog = work / "catalog"
    lane = catalog / "lab"
    lane.mkdir(parents=True, exist_ok=False)
    context = work / "context"
    for path in ("server/local/Dockerfile", "server/local/Dockerfile.dockerignore", "server/local/listen.py",
                 "server/local/compose.yaml", "server/desktop_updates/serve.py"):
        target = context / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(at_checkpoint(path))
    meta = json.loads(at_checkpoint("docs/maintenance/desktop_086/delivery.json"))
    old = json.loads(at_checkpoint("docs/maintenance/desktop_085/delivery.json"))
    target = args.candidate / meta["zip"]
    model = meta["small_model"]
    same_file(target, meta["sha256"], meta["bytes"])
    same_file(args.prior, old["sha256"], old["bytes"])
    same_file(args.candidate/model["name"], model["sha256"], model["bytes"])
    shutil.copyfile(target, lane/"package.zip")
    shutil.copyfile(args.candidate/model["name"], lane/model["name"])
    generator = work/"make_delta.py"
    generator.write_bytes(at_checkpoint("server/desktop_updates/make_delta.py"))
    delta_name = f"{meta['sha256']}-{old['sha256']}.delta"
    reused = module("encoder", generator).generate(args.prior, target, lane/delta_name)
    key = SigningKey.generate()
    now = int(time.time())
    release = dict(schema=1, product="SkynetVS-Desktop", status="accepted", channel="lab", platform="windows-x64",
                   format="onedir-zip", version=meta["version"], tree=meta["source_tree"], size=meta["bytes"],
                   sha256=meta["sha256"], issued=now-20, expires=now+3600)
    payload = json.dumps(release).encode()
    envelope = json.dumps(dict(payload=base64.b64encode(payload).decode(),signature=key.sign(payload).signature.hex())).encode()
    (lane/"release.json").write_bytes(envelope)
    project = "sky086qa" + uuid4().hex[:12]
    config = work/"compose.json"
    compose = ["docker", "compose", "-p", project, "-f", str(config)]
    os.environ["SKYNETVS_CATALOG"] = str(catalog)
    accepted = json.loads(output("docker","compose","-p",project,"-f",context/"server/local/compose.yaml",
                                 "config","--format","json"))
    service = accepted["services"]["updates"]
    port_spec, = service["ports"]
    assert port_spec["host_ip"] == "127.0.0.1" and port_spec["target"] == 8080
    port_spec.pop("published")  # Docker allocates an unused host port on loopback.
    image = project + ":tested"
    service["image"] = image
    service["pull_policy"] = "never"
    network = accepted["networks"]["updates"]
    config.write_text(json.dumps(dict(services={"updates":service}, networks={"updates":network})), "utf8")
    result = dict(checkpoint=CHECKPOINT, project=project, utc=datetime.now(timezone.utc).isoformat(),
                  engine=output("docker","version","--format","{{.Server.Version}}"), fixture_public_key=key.verify_key.encode().hex())
    try:
        subprocess.run([*compose,"build","updates"],check=True)
        subprocess.run([*compose,"up","--no-deps","--no-build","--wait","--wait-timeout","60","-d","updates"],check=True)
        cid = output(*compose,"ps","-q","updates")
        obj, = json.loads(output("docker","inspect",cid))
        host = obj["HostConfig"]
        net_name, = obj["NetworkSettings"]["Networks"]
        net, = json.loads(output("docker","network","inspect",net_name))
        assert net_name == project + "_updates" and net["Driver"] == "bridge"
        assert set(net["Containers"]) == {obj["Id"]}
        assert all(net["Options"]["com.docker.network.bridge."+k]=="false" for k in ("enable_icc","enable_ip_masquerade"))
        ports = obj["NetworkSettings"]["Ports"]
        mapping, = ports["8080/tcp"]
        port = int(mapping["HostPort"])
        assert len(ports)==1 and mapping["HostIp"]=="127.0.0.1" and port not in (38741,38742)
        mount, = obj["Mounts"]
        assert mount["Destination"]=="/catalog" and not mount["RW"] and mount["Type"]=="bind"
        assert Path(mount["Source"]).resolve()==catalog
        assert obj["Config"]["User"]=="65534:65534" and host["ReadonlyRootfs"] and not host["Privileged"]
        assert host["CapDrop"]==["ALL"] and "no-new-privileges:true" in host["SecurityOpt"]
        assert host["Init"] and obj["State"]["Health"]["Status"]=="healthy"
        code = ("import hashlib,json,pathlib;print(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() "
                "for p in pathlib.Path('/app').iterdir() if p.is_file()}))")
        files = json.loads(output("docker","exec",cid,"python","-IBc",code))
        assert files == {Path(p).name:hashlib.sha256(at_checkpoint(p)).hexdigest() for p in
                         ("server/local/listen.py","server/desktop_updates/serve.py")}
        result["container"] = dict(image=obj["Image"], health="healthy", port=mapping, net_options=net["Options"],
                                   uid=obj["Config"]["User"], cap_drop=host["CapDrop"], security=host["SecurityOpt"],
                                   read_only_root=True, mounts=["public test catalog, read-only"], files=files)

        def fetch(name, expected_status=200, destination=None):
            conn = HTTPConnection("127.0.0.1",port,timeout=15)
            try:
                conn.request("GET", "/v1/lab/"+name)
                with conn.getresponse() as r:
                    assert r.status==expected_status,(name,r.status)
                    length = int(r.getheader("Content-Length"))
                    digest = hashlib.sha256()
                    with (destination or Path(os.devnull)).open("wb") as out:
                        received = 0
                        while chunk := r.read(256*1024):
                            out.write(chunk)
                            received += len(chunk)
                            digest.update(chunk)
                    assert length==received
                    return dict(status=r.status, bytes=received, sha256=digest.hexdigest())
            finally:
                conn.close()

        result["http"] = {}
        delta_path = work/"received.delta"
        for name, local, dest in (("release.json",lane/"release.json",None),(meta["sha256"]+".zip",target,None),
                                  (delta_name,lane/delta_name,delta_path),(model["name"],lane/model["name"],None)):
            row = fetch(name, destination=dest)
            same_file(local,row["sha256"],row["bytes"])
            result["http"][name] = row
        result["absent_delta_status"] = fetch(meta["sha256"]+"-"+"0"*64+".delta",404)["status"]
        # Import only the two accepted Desktop implementations needed for these checks.
        assert output("git","-C",args.old_src,"rev-parse","HEAD^{tree}")==OLD_TREE
        assert not output("git","-C",args.old_src,"status","--porcelain","--","modules")
        assert output("git","-C",args.new_src,"rev-parse","HEAD^{tree}")==meta["source_tree"]
        assert not output("git","-C",args.new_src,"status","--porcelain","--","modules/desktop_delta.py")
        sys.path.insert(0,str(args.old_src.resolve()))
        from modules import desktop_updates as legacy
        assert legacy.VERSION=="0.8.5" and legacy.CHANNEL=="lab"
        legacy.PORT = port
        client = legacy.Client("lab",work/"profile",work/"installation")
        try:
            client.check()
        except legacy.Refused:
            pass
        else:
            raise AssertionError("shipping key trusted a fixture signature")
        legacy.KEYS["lab"] = key.verify_key.encode().hex()
        offered = client.check()
        assert offered.digest==meta["sha256"] and offered.version=="0.8.6"
        downloaded = client.download(offered)
        same_file(downloaded,meta["sha256"],meta["bytes"])
        result["legacy"] = dict(version=legacy.VERSION, offer=offered.version, bytes=offered.size,
                                sha256=offered.digest, rejected_fixture_before_test_key=True)
        rebuilt = work/"reconstructed.zip"
        decoder = module("decoder",args.new_src/"modules/desktop_delta.py")
        with args.prior.open("rb") as base, delta_path.open("rb") as incoming, rebuilt.open("xb") as out:
            decoder.reconstruct(base,incoming,delta_path.stat().st_size,out,offered,None,lambda:None)
        same_file(rebuilt,meta["sha256"],meta["bytes"])
        result["reconstructed"] = dict(sha256=sha(rebuilt), reused=reused, base=old["sha256"])
        # Test from an unprivileged peer on the same bridge, accessing only this test server.
        peer_test = """import http.client,sys
c=http.client.HTTPConnection(sys.argv[1],8080,timeout=3)
try:
    c.request('GET','/v1/lab/release.json')
    response=c.getresponse()
except OSError as exc:
    print(type(exc).__name__)
else:
    raise SystemExit('peer received HTTP '+str(response.status))
"""
        ip = obj["NetworkSettings"]["Networks"][net_name]["IPAddress"]
        result["same_bridge_peer"] = output("docker","run","--rm","--network",net_name,"--read-only",
                    "--cap-drop","ALL","--security-opt","no-new-privileges:true",image,"python","-IBc",peer_test,ip)
        # A connection from the service's own non-loopback IP reaches the listener
        # without traversing the bridge. It still must not receive an HTTP response.
        result["listener_non_gateway"] = output("docker","exec",cid,"python","-IBc",peer_test,ip)
        peer_net = output("docker","network","create","--driver","bridge",
                          "--opt","com.docker.network.bridge.enable_ip_masquerade=false",project+"_peer")
        try:
            result["other_bridge_peer"] = output("docker","run","--rm","--network",peer_net,
                "--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
                image,"python","-IBc",peer_test,ip)
        finally:
            output("docker","network","rm",peer_net)
        result["passed"]=True
    finally:
        subprocess.run([*compose,"down","--timeout","5"],check=True)
        # Keep the verified image for the owner's decision. No permanent service references it.
        assert not output("docker","ps","-aq","--filter","label=com.docker.compose.project="+project)
        assert not output("docker","network","ls","-q","--filter","label=com.docker.compose.project="+project)
        result["test_runtime_removed"]=True
        result["test_image_tag"]=image
        (work/"result.json").write_text(json.dumps(result,indent=2)+"\n","utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("work","candidate","prior","old-src","new-src"):
        parser.add_argument("--"+name,type=Path,required=True)
    run(parser.parse_args())
