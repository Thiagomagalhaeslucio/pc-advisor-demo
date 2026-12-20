"""``python -m pc_advisor``: serve the local API on 127.0.0.1 only (not configurable).

``--demo`` uses a made-up PC instead of reading the real one (useful for screenshots).
"""

import sys

import uvicorn

from pc_advisor.api.app import create_app
from pc_advisor.collect import collect_profile
from pc_advisor.demo import demo_profile

HOST = "127.0.0.1"
PORT = 8000


def main() -> None:
    provider = demo_profile if "--demo" in sys.argv[1:] else collect_profile
    uvicorn.run(create_app(profile_provider=provider), host=HOST, port=PORT)


if __name__ == "__main__":
    main()
