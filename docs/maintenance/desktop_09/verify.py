"""Read checkpoint evidence offline. This verifier never starts Desktop or contacts Lab."""

import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
EVIDENCE = HERE / "evidence"


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


def main():
    listed = set()
    for line in (HERE / "SHA256SUMS").read_text("ascii").splitlines():
        expected, relative = line.split("  ", 1)
        path = (HERE / relative).resolve()
        assert path.is_relative_to(EVIDENCE.resolve())
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, relative
        assert path not in listed
        listed.add(path)
    assert listed == {p.resolve() for p in EVIDENCE.iterdir() if p.is_file()}

    receipt = json.loads((HERE.parent / "desktop_088/final_delivery/delivery.json").read_bytes())
    identity = read("identity.json")
    assert (identity["zip"], identity["exe"], identity["validated_members"]) == (
        receipt["sha256"], receipt["exe_sha256"], receipt["files"]
    )
    classes = read("nlu-classes.json")
    routes = read("route-map.json")
    assert classes["total"] == 132 and not classes["failures"]
    assert len(routes) == 51 and set(routes) == set(classes["by_class"])
    assert all(row["examples"] for row in routes.values())
    assert read("learning.json")["historical_retraining"] == receipt["model_sha256"]
    assert read("integration.json")["passed"] and read("server.json")["passed"]

    for version, delta_status in (("086", 404), ("087", 200)):
        transfer = read(f"transport{version}.json")
        downloaded = [r for r in transfer["http"] if r["path"].endswith((".delta", ".zip"))]
        assert downloaded[0] == {
            "path": f"/v1/lab/{receipt['sha256']}-{transfer['prior']}.delta",
            "status": delta_status,
        }
        assert bool([r for r in downloaded if r["path"].endswith(".zip")]) == (version == "086")
        assert transfer["target"] == receipt["sha256"] and transfer["before"] == transfer["after"]
        route = read(f"exactroute{version}.json")
        previous, target = transfer["prior"], receipt["sha256"]
        assert route["passed"] and route["manager_exit"] == 0
        assert route["before"] == route["after_rollback"]
        assert all(point["unchanged"] for point in route["checkpoints"])
        assert [point["state"] for point in route["checkpoints"]] == [
            {"active": previous, "previous": "base"},
            {"active": target, "previous": previous},
            {"active": previous, "previous": None},
        ]
        assert route["checkpoints"][1]["exe_sha256"] == receipt["exe_sha256"]
        assert route["download"] == {"bytes": receipt["bytes"], "sha256": target}
        assert [entry["slot"] for entry in route["manager_events"] if entry["event"] == "runtime_ready"] == [
            previous, target, previous
        ]
    assert [r["version"] for r in read("readback.json")] == ["0.8.8", "0.8.7", "0.8.8"]
    resource = read("resource.json")
    media = read("media.json")["videos"]
    assert resource["duration"] >= 1800 and len(media) == 11
    assert all(v["decoded_to_eof"] and v["h264"] and not v["audio"] for v in media)
    assert resource["command_entered"] == resource["command_returned"] == resource["tts_completed"] == 21
    assert not resource["surviving_test_binary_pids"] and resource["last_driver_event"]["exit"] == 0
    assert resource["warm_to_last_MiB"] <= 100
    assert any(event["reason"] == "tray_exit" for event in resource["shutdown"])
    assert read("dictation.json")["passed"] and read("tray.json")["same_worker"]
    large = read("large.json")
    assert large["first_state"] == "small:low_memory" and large["low_memory_fallback"]
    assert not large["large_cycle"] and large["final_settings"] == large["saved_settings"]
    assert len(large["commands"]) == 2 and all(r["slot"] == "small" for r in large["commands"])
    print("Сверены контрольные суммы и протоколы обеих установок, откатов, голоса и ресурсов.")
    print("Это протоколы исходного checkpoint 3c4bc51. Дополнительные результаты — в closure/README.md.")


if __name__ == "__main__":
    main()
