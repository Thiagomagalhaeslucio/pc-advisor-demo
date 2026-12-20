import re

from fastapi.testclient import TestClient

from pc_advisor.api.app import create_app
from pc_advisor.models import BoardInfo, CpuInfo, GpuInfo, HardwareProfile, MemoryInfo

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


def test_index_has_scenario_select_and_no_inline_or_external():
    r = client().get("/")
    assert r.status_code == 200
    html = r.text
    assert '<select id="scenario"' in html
    assert 'id="psu-watts"' in html
    assert 'src="/app.js"' in html and 'href="/style.css"' in html
    assert re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.DOTALL) == [""]
    assert "<style" not in html
    assert not re.search(r"\son\w+=", html)
    assert not re.search(r"(?:src|href)=[\"'](?:https?:)?//", html)


def test_static_assets_served_with_security_headers():
    c = client()
    js = c.get("/app.js")
    css = c.get("/style.css")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert css.status_code == 200 and "text/css" in css.headers["content-type"]
    for r in (js, css):
        assert r.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"
        assert r.headers["x-content-type-options"] == "nosniff"


def test_static_assets_reject_foreign_host():
    r = TestClient(create_app(profile_provider=make_profile)).get(
        "/app.js", headers={"Host": "evil.example"}
    )
    assert r.status_code == 403


def test_app_js_never_uses_innerhtml_or_eval():
    js = client().get("/app.js").text
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert banned not in js
    assert "textContent" in js
    assert "/api/report" in js


def test_psu_input_accepts_any_integer_and_js_cancels_stale_requests():
    html = client().get("/").text
    tag = re.search(r'<input id="psu-watts"[^>]*>', html).group(0)
    assert "step=" not in tag
    assert 'min="200"' in tag and 'max="2000"' in tag
    js = client().get("/app.js").text
    assert "AbortController" in js
    assert "catch (err)" not in js


def test_empty_dependencies_text_does_not_overclaim_compatibility():
    js = client().get("/app.js").text
    assert "Nenhuma dependência conhecida na base." in js
    assert "encaixa no seu PC" not in js


def test_app_js_labels_missing_keys_and_shows_suggestions():
    js = client().get("/app.js").text
    assert '"memory.modules": "pentes de memória (requer root)"' in js
    assert "Potência da fonte não informada." in js
    # psu_watts is an optional input, not an unreadable part.
    assert "key !== PSU_KEY" in js
    assert "Sugestão: " in js
    assert "innerHTML" not in js


def test_filter_controls_exist_and_are_wired_without_innerhtml():
    html = client().get("/").text
    assert '<select id="max-tier"' in html
    assert '<select id="gpu-vendor"' in html
    assert '<input id="only-compatible" type="checkbox"' in html
    js = client().get("/app.js").text
    for param in ("max_tier", "gpu_vendor", "only_compatible"):
        assert param in js
    for ident in ("max-tier", "gpu-vendor", "only-compatible"):
        assert ident in js
    assert "innerHTML" not in js


def test_3d_viewer_assets_are_local_and_make_no_network_calls():
    c = client()
    viewer = c.get("/pc3d.js")
    lib = c.get("/three.module.min.js")
    assert viewer.status_code == 200 and "javascript" in viewer.headers["content-type"]
    assert lib.status_code == 200 and "javascript" in lib.headers["content-type"]
    assert viewer.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"
    code = viewer.text
    for banned in (
        "fetch(",
        "XMLHttpRequest",
        "WebSocket",
        "innerHTML",
        "eval(",
        "http://",
        "https://",
    ):
        assert banned not in code
    assert 'from "/three.module.min.js"' in code
    # the page still has a single, external script tag (CSP forbids inline code)
    html = c.get("/").text
    assert len(re.findall(r"<script\b", html)) == 1


def test_model_route_only_serves_allowlisted_files():
    c = client()
    ok = c.get("/models/gpu.glb")
    assert ok.status_code == 200 and ok.headers["content-type"] == "model/gltf-binary"
    assert ok.content[:4] == b"glTF"
    for bad in ("../app.py", "..%2Fapp.py", "evil.glb", "gpu.glb/../../app.py"):
        assert c.get("/models/" + bad).status_code == 404
