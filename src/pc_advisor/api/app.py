"""Read-only local API. Only GET routes; nothing accepts paths or commands."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from pc_advisor.api.security import LocalOnlyMiddleware
from pc_advisor.collect import collect_profile
from pc_advisor.data.loader import DEFAULT_DATA_DIR, load_database
from pc_advisor.engine.recommend import GpuVendor, Report, Scenario, Tier, build_report
from pc_advisor.models import HardwareProfile

STATIC_DIR = Path(__file__).with_name("static")
INDEX_HTML = STATIC_DIR / "index.html"
PROFILE_TTL_SECONDS = 30.0
MODEL_FILES = frozenset(
    {"gpu.glb", "ram.glb", "ssd.glb"}
)  # fixed allowlist: no user-controlled paths


def _cached(provider: Callable[[], HardwareProfile], ttl: float) -> Callable[[], HardwareProfile]:
    """Reuse the last profile for ``ttl`` seconds so repeated requests don't re-run the commands."""
    lock = threading.Lock()
    state: dict[str, object] = {}

    def get() -> HardwareProfile:
        with lock:
            now = time.monotonic()
            expires = state.get("expires")
            if isinstance(expires, float) and now < expires:
                profile = state["profile"]
                assert isinstance(profile, HardwareProfile)
                return profile
            profile = provider()
            state["profile"] = profile
            state["expires"] = now + ttl
            return profile

    return get


def create_app(
    profile_provider: Callable[[], HardwareProfile] = collect_profile,
    data_dir: Path = DEFAULT_DATA_DIR,
) -> FastAPI:
    db = load_database(data_dir)
    get_profile = _cached(profile_provider, PROFILE_TTL_SECONDS)
    app = FastAPI(title="PC Advisor", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(LocalOnlyMiddleware)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/report")
    def report(
        scenario: Scenario = "gaming",
        psu_watts: int | None = Query(default=None, ge=200, le=2000),
        max_tier: Tier | None = None,
        gpu_vendor: GpuVendor | None = None,
        only_compatible: bool = False,
    ) -> Report:
        return build_report(
            get_profile(),
            db,
            scenario,
            psu_watts,
            max_tier=max_tier,
            gpu_vendor=gpu_vendor,
            only_compatible=only_compatible,
        )

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return INDEX_HTML.read_text(encoding="utf-8")

    @app.get("/app.js", include_in_schema=False)
    def app_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "app.js", media_type="text/javascript")

    @app.get("/style.css", include_in_schema=False)
    def style_css() -> FileResponse:
        return FileResponse(STATIC_DIR / "style.css", media_type="text/css")

    @app.get("/inter.woff2", include_in_schema=False)
    def inter_font() -> FileResponse:
        return FileResponse(STATIC_DIR / "inter.woff2", media_type="font/woff2")

    @app.get("/pc3d.js", include_in_schema=False)
    def pc3d_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "pc3d.js", media_type="text/javascript")

    @app.get("/three.module.min.js", include_in_schema=False)
    def three_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "three.module.min.js", media_type="text/javascript")

    @app.get("/GLTFLoader.js", include_in_schema=False)
    def gltf_loader_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "GLTFLoader.js", media_type="text/javascript")

    @app.get("/BufferGeometryUtils.js", include_in_schema=False)
    def buffer_utils_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "BufferGeometryUtils.js", media_type="text/javascript")

    @app.get("/models/{name}", include_in_schema=False)
    def model(name: str) -> FileResponse:
        if name not in MODEL_FILES:
            raise HTTPException(status_code=404)
        return FileResponse(STATIC_DIR / "models" / name, media_type="model/gltf-binary")

    return app
