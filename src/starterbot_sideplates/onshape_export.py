"""Export the new parts from the Onshape document into `build/export/`.

    python -m starterbot_sideplates.onshape_export

**Status: controlling**, written 2026-12-01. Each part named in `onshape_rewrite.NAMES` that is
cut or printed is exported as Onshape's STEP, by `POST .../translations`; each printed part as
Onshape's STL, in millimetres; and each plate's DXF made from its STEP by `plate_dxf`. The
hex shafts are cut from stock and are not exported. `report.json` holds each file's SHA-256,
each part's box from Onshape, and what each DXF's check found.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

from starterbot_sideplates import onshape_build as B
from starterbot_sideplates import plate_dxf
from starterbot_sideplates.onshape_rewrite import NAMES
from stickbot import onshape_session as osn

log = logging.getLogger("starterbot_sideplates.onshape_export")

OUT = Path("build/export")
# A plate's id, and the sign of y as the plate is seen from outside: +x looks along -x with
# +y to its right, and -x the other way.
PLATES = {"JKD": 1.0, "RGBD": -1.0}
PRINTED = ["JRD", "RGBH", "JRH", "RGBL", "JUD", "RGBP", "JXD", "RGBT"]
END_MILL_RADIUS = 0.0625 * 25.4  # mm, a 1/8 in end mill
POLL_LIMIT_S = 300


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def download(page: Page, url: str) -> bytes:
    """A file, through the browser context's request client, which carries its cookies and
    follows the STL endpoint's redirect to another host, as a page's fetch does not."""
    res = page.request.get(url, timeout=120000)
    if res.status != 200:
        raise RuntimeError(f"{url} answered {res.status}")
    return res.body()


def step(page: Page, pid: str) -> bytes:
    d = B.DOC
    body = {"formatName": "STEP", "partIds": pid, "storeInDocument": False}
    res = osn.api(page, "POST", f"/api/partstudios/{d.path}/translations", body)
    if not res["ok"]:
        raise RuntimeError(f"STEP of {pid} refused: {res['status']} {res['body']}")
    tid = res["body"]["id"]
    start = time.monotonic()
    while True:
        time.sleep(3)
        t = osn.api(page, "GET", f"/api/translations/{tid}")["body"]
        if t["requestState"] == "DONE":
            break
        if t["requestState"] == "FAILED":
            raise RuntimeError(f"STEP of {pid} failed: {t.get('failureReason')}")
        if time.monotonic() - start > POLL_LIMIT_S:
            raise TimeoutError(f"STEP of {pid} still {t['requestState']} after {POLL_LIMIT_S} s")
    fid = t["resultExternalDataIds"][0]
    return download(page, f"https://cad.onshape.com/api/documents/d/{d.did}/externaldata/{fid}")


def stl(page: Page, pid: str) -> bytes:
    d = B.DOC
    return download(
        page,
        f"https://cad.onshape.com/api/parts/{d.path}/partid/{pid}/stl"
        "?mode=binary&units=millimeter&grouping=true",
    )


def box(page: Page, pid: str) -> list[float]:
    b = osn.api(page, "GET", f"/api/parts/{B.DOC.path}/partid/{pid}/boundingboxes")["body"]
    return [round(b[k] * 1000, 3) for k in ("lowX", "highX", "lowY", "highY", "lowZ", "highZ")]


def save(path: Path, data: bytes) -> dict[str, Any]:
    path.write_bytes(data)
    log.info("wrote %s, %d bytes", path, len(data))
    return {"file": path.name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def dxf(step_path: Path, out: Path, b: list[float], u_sign: float) -> dict[str, Any]:
    """The plate's DXF, its loops shifted so its lowest corner is at (0, 0), and its check."""
    inner_x = b[0] if abs(b[0]) < abs(b[1]) else b[1]
    outer_x = b[1] if inner_x == b[0] else b[0]
    cut = plate_dxf.face_loops(step_path, inner_x, u_sign)
    outer = plate_dxf.face_loops(step_path, outer_x, u_sign)
    fillet = [o for o in outer if not any(plate_dxf.same_loop(o, c) for c in cut)]
    u0, v0, _, _ = plate_dxf.bounds(cut)
    layers = {
        "CUT": plate_dxf.shift(cut, -u0, -v0),
        "FILLET_EDGE": plate_dxf.shift(fillet, -u0, -v0),
    }
    plate_dxf.write(out, layers)
    back = plate_dxf.read(out, "CUT")
    found = plate_dxf.corners(back)
    tight = plate_dxf.inside_corners(back, END_MILL_RADIUS)
    u0, v0, u1, v1 = plate_dxf.bounds(back)
    return {
        "size_mm": [round(u1 - u0, 3), round(v1 - v0, 3)],
        "cut_loops": len(back),
        "fillet_edge_loops": len(plate_dxf.read(out, "FILLET_EDGE")),
        "least_inside_radius_mm": round(min(r for _, r in found), 4),
        "inside_corners_tighter_than_end_mill": [
            [round(p[0], 3), round(p[1], 3), round(r, 4)] for p, r in tight
        ],
    }


def export(page: Page) -> dict[str, Any]:
    OUT.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"document": B.DOC.path, "parts": {}}
    for pid in [*PLATES, *PRINTED]:
        name = NAMES[pid][0]
        entry: dict[str, Any] = {"name": name, "box_mm": box(page, pid), "files": []}
        sp = OUT / f"{slug(name)}.step"
        entry["files"].append(save(sp, step(page, pid)))
        osn.pace(page)
        if pid in PLATES:
            dp = OUT / f"{slug(name)}.dxf"
            entry["dxf"] = dxf(sp, dp, entry["box_mm"], PLATES[pid])
            entry["files"].append(save(dp, dp.read_bytes()))
        else:
            entry["files"].append(save(OUT / f"{slug(name)}.stl", stl(page, pid)))
            osn.pace(page)
        report["parts"][pid] = entry
    return report


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("ezdxf").setLevel(logging.WARNING)
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    with sync_playwright() as pw:
        _, _, page = osn.connect(pw)
        report = export(page)
    (OUT / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    bad = {
        pid: e["dxf"]["inside_corners_tighter_than_end_mill"]
        for pid, e in report["parts"].items()
        if e.get("dxf", {}).get("inside_corners_tighter_than_end_mill")
    }
    if bad:
        log.error("inside corners tighter than the end mill: %s", bad)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
