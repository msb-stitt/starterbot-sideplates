"""Render the Onshape document's Part Studio and new parts into `docs/renders/`.

    python -m starterbot_sideplates.onshape_render

**Status: controlling**, written 2026-12-01, from a probe of the same day. Each render is
Onshape's shaded view, `.../shadedviews`, at the named version `VERSION`.
"""

from __future__ import annotations

import base64
import logging
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from starterbot_sideplates import onshape_build as B
from stickbot import onshape_session as osn

log = logging.getLogger("starterbot_sideplates.onshape_render")

OUT = Path("docs/renders")
VERSION = "7a192937672a341f4dc187d8"  # "Side plates, standoffs, sign holders and hex shafts"
# Rows of Onshape's 3 × 4 view matrix.
ISO = "0.7071,0.7071,0,0,-0.4082,0.4082,0.8165,0,0.5774,-0.5774,0.5774,0"
FROM_PLUS_X = "0,1,0,0,0,0,1,0,1,0,0,0"
FROM_MINUS_X = "0,-1,0,0,0,0,1,0,-1,0,0,0"
# (file, part id or None for the whole Part Studio, view)
RENDERS = [
    ("assembly-iso.png", None, ISO),
    ("assembly-battery-side.png", None, FROM_PLUS_X),
    ("battery-side-plate.png", "JKD", FROM_PLUS_X),
    ("other-side-plate.png", "J6D", FROM_MINUS_X),
    ("sign-holder.png", "JXD", ISO),
    ("upper-rail-to-the-rear-upright.png", "JUD", ISO),
]


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    OUT.mkdir(parents=True, exist_ok=True)
    d = B.DOC
    path = f"d/{d.did}/v/{VERSION}/e/{d.eid}"
    with sync_playwright() as pw:
        _, _, page = osn.connect(pw)
        for name, pid, view in RENDERS:
            base = f"/api/partstudios/{path}" if pid is None else f"/api/parts/{path}/partid/{pid}"
            res = osn.api(
                page,
                "GET",
                f"{base}/shadedviews?viewMatrix={view}&outputHeight=800&outputWidth=1000"
                "&pixelSize=0&edges=show",
            )
            if not res["ok"]:
                raise RuntimeError(f"{name}: {res['status']} {str(res['body'])[:300]}")
            (OUT / name).write_bytes(base64.b64decode(res["body"]["images"][0]))
            log.info("wrote %s", OUT / name)
            osn.pace(page)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
