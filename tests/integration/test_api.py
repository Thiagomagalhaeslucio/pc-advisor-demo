from fastapi.testclient import TestClient

from pc_advisor import __main__ as entry
from pc_advisor.api.app import create_app
from pc_advisor.engine.recommend import Report
from pc_advisor.models import BoardInfo, CpuInfo, GpuInfo, HardwareProfile, MemoryInfo

CSP = "default-src 'self'; frame-ancestors 'none'"
HOST = {"Host": "127.0.0.1:8000"}


def make_profile() -> HardwareProfile:
    return HardwareProfile(
        cpu=CpuInfo(model="AMD Ryzen 5 3600", cores=6, threads=12),
        gpus=[GpuInfo(vendor="nvidia", model="GeForce GTX 1060 6GB")],
        memory=MemoryInfo(total_gb=16.0),
        storage=[],
        board=BoardInfo(vendor="ASRock", model="B450M Pro4"),
        missing=[],
    )


def client() -> TestClient:
    return TestClient(create_app(profile_provider=make_profile), headers=HOST)


def test_report_ok_and_schema():
    r = client().get("/api/report?scenario=gaming&psu_watts=550")
    assert r.status_code == 200
    Report.model_validate(r.json())
    assert r.headers["content-security-policy"] == CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"


def test_defaults_and_health_and_index():
    c = client()
    assert c.get("/api/report").status_code == 200
    assert c.get("/api/health").json() == {"status": "ok"}
    page = c.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert page.headers["content-security-policy"] == CSP


def test_bad_host_403():
    c = TestClient(create_app(profile_provider=make_profile))
    for host in ("evil.com", "127.0.0.1.evil.com", "testserver", "localhost:abc"):
        assert c.get("/api/health", headers={"Host": host}).status_code == 403
    assert c.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200


def test_foreign_origin_403_without_cors():
    r = client().get("/api/health", headers={"Origin": "https://evil.com"})
    assert r.status_code == 403
    assert "access-control-allow-origin" not in r.headers
    own = client().get("/api/health", headers={"Origin": "http://127.0.0.1:8000"})
    assert own.status_code == 200
    assert "access-control-allow-origin" not in own.headers


def test_invalid_params_422():
    c = client()
    for q in (
        "scenario=rm -rf",
        "scenario=" + "a" * 10_000,
        "scenario=",
        "psu_watts=-5",
        "psu_watts=abc",
        "psu_watts=199",
        "psu_watts=2001",
        "max_tier=$$$$",
        "max_tier=",
        "gpu_vendor=intel",
        "gpu_vendor=" + "a" * 10_000,
        "only_compatible=maybe",
    ):
        assert c.get("/api/report?" + q).status_code == 422, q


def test_write_methods_405():
    c = client()
    for path in ("/", "/api/health", "/api/report"):
        for method in ("post", "put", "delete", "patch"):
            assert getattr(c, method)(path).status_code == 405, (method, path)


def test_no_personal_data_in_response():
    import socket

    body = client().get("/api/report").text
    assert "/home" not in body
    assert socket.gethostname() not in body


def test_only_expected_routes():
    app = create_app(profile_provider=make_profile)
    assert {r.path for r in app.routes} == {
        "/",
        "/app.js",
        "/style.css",
        "/inter.woff2",
        "/pc3d.js",
        "/three.module.min.js",
        "/GLTFLoader.js",
        "/BufferGeometryUtils.js",
        "/models/{name}",
        "/api/health",
        "/api/report",
    }


def test_main_binds_localhost(monkeypatch):
    calls = {}
    monkeypatch.setattr(entry.uvicorn, "run", lambda app, **kw: calls.update(kw))
    entry.main()
    assert calls["host"] == "127.0.0.1"


def _assert_hardened(r):
    assert r.headers["content-security-policy"] == CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-frame-options"] == "DENY"


def test_all_security_headers_on_ok_403_and_404():
    c = client()
    _assert_hardened(c.get("/api/health"))
    _assert_hardened(c.get("/api/nope"))  # 404
    assert c.get("/api/nope").status_code == 404
    bad = c.get("/api/health", headers={"Host": "evil.com"})
    assert bad.status_code == 403
    _assert_hardened(bad)


def test_ipv6_loopback_host_rejected():
    c = TestClient(create_app(profile_provider=make_profile))
    assert c.get("/api/health", headers={"Host": "[::1]:8000"}).status_code == 403


def test_missing_or_empty_host_rejected():
    c = TestClient(create_app(profile_provider=make_profile))
    assert c.get("/api/health", headers={"Host": ""}).status_code == 403


def test_origin_null_rejected():
    r = client().get("/api/health", headers={"Origin": "null"})
    assert r.status_code == 403


def test_origin_port_mismatch_rejected():
    r = client().get("/api/health", headers={"Origin": "http://127.0.0.1:9999"})
    assert r.status_code == 403


def test_host_regex_only_ascii_digits():
    from pc_advisor.api.security import _HOST_RE

    assert _HOST_RE.fullmatch("127.0.0.1:8000")
    assert not _HOST_RE.fullmatch("127.0.0.1:٨٠")


def test_no_personal_data_with_profile_built_from_real_fixtures(monkeypatch, tmp_path):
    import getpass
    import re
    import socket
    from pathlib import Path

    from pc_advisor import collect as collect_pkg
    from pc_advisor.runner import ALLOWED_COMMANDS

    def fx(name: str) -> str:
        return (Path(__file__).parent.parent / "fixtures" / name).read_text()

    outs = {
        "lscpu": fx("lscpu_sample.txt"),
        "lspci": fx("lspci_sample.txt"),
        "lsblk": fx("lsblk_sample.json"),
        "dmidecode_memory": fx("dmidecode_memory_sample.txt"),
    }

    def fake_run(key, timeout=5.0):
        assert key in ALLOWED_COMMANDS
        return outs.get(key)

    meminfo = tmp_path / "meminfo"
    meminfo.write_text(fx("meminfo_sample.txt"))
    dmi = tmp_path / "dmi"
    dmi.mkdir()
    (dmi / "board_vendor").write_text("ASRock\n")
    (dmi / "board_name").write_text("B450M-HDV R4.0\n")
    (dmi / "board_serial").write_text("SERIAL-XYZ-999\n")
    (dmi / "product_uuid").write_text("11111111-2222-3333-4444-555555555555\n")
    monkeypatch.setattr(collect_pkg, "run_allowed", fake_run)
    monkeypatch.setattr(collect_pkg, "MEMINFO_PATH", meminfo)
    monkeypatch.setattr(collect_pkg, "DMI_DIR", dmi)

    c = TestClient(create_app(profile_provider=collect_pkg.collect_profile), headers=HOST)
    r = c.get("/api/report")
    assert r.status_code == 200
    low = r.text.lower()
    assert "serial" not in low and "xyz-999" not in low and "11111111" not in low
    assert socket.gethostname().lower() not in low
    assert getpass.getuser().lower() not in low
    assert "/home" not in low
    assert not re.search(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", low)
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", low)


def test_profile_is_cached_for_ttl_then_refreshed(monkeypatch):
    from pc_advisor.api import app as app_mod

    calls = []

    def provider():
        calls.append(1)
        return make_profile()

    clock = [1000.0]
    monkeypatch.setattr(app_mod.time, "monotonic", lambda: clock[0])
    c = TestClient(create_app(profile_provider=provider), headers=HOST)
    c.get("/api/report")
    c.get("/api/report?scenario=work")
    assert len(calls) == 1
    clock[0] += app_mod.PROFILE_TTL_SECONDS + 1
    c.get("/api/report")
    assert len(calls) == 2


def test_report_accepts_option_filters():
    c = client()
    r = c.get("/api/report?max_tier=%24&gpu_vendor=nvidia&only_compatible=true")
    assert r.status_code == 200
    rep = Report.model_validate(r.json())
    for rec in rep.recommendations:
        for o in [rec.best_now, rec.longevity, *rec.alternatives]:
            assert o is None or o.price_tier == "$"
