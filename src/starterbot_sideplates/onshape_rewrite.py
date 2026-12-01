"""Rewrite features of the Onshape document in place, by their ids.

    python -m starterbot_sideplates.onshape_rewrite holder

**Status: controlling** for the changes it makes, written 2026-12-01 when `/features` had spent
its daily quota for writing a new feature; updating and deleting a feature by its id answer from
a quota of their own. `onshape_build` makes the parts; this rewrites what the Developer changed
after it ran.

`holder`: the sign holder as the Developer changed it on 2026-12-01. The sign sits against the
plate, in a slot open at the plate side and at the top, the holder a U round it and a 2.5 mm
back; its bottom slot is closed, and a finger hole is cut in the top of its back. The old slot
cut down from the holder's top was deleted the same day.
"""

from __future__ import annotations

import argparse
import logging
import sys

from playwright.sync_api import Page, sync_playwright

from starterbot_sideplates import fsq
from starterbot_sideplates import onshape_build as B
from stickbot import onshape_session as osn

log = logging.getLogger("starterbot_sideplates.onshape_rewrite")

# Feature ids written by onshape_build on 2026-12-01.
OUTLINE_SKETCH = "FxXC1LyrknL9gA5_321"  # sign holder outline
HOLDER = "F1PiTOoC4svKU3J_321"  # sign holder
WINDOW_SKETCH = "FthWaJlZ8dMCpu3_322"  # sign window, now the sign slot
WINDOW_CUT = "FZwpyM3UqQ95oAS_322"  # cut the sign window, now cut the sign slot
BACK_CUT_SKETCH = "FUDCZFMvFj77snk_322"  # sign back cut, now the finger hole
BACK_CUT = "Fx3d9xr9WUOcg1P_322"  # cut the sign back cut, now cut the finger hole
PLATE = "JKD"
HOLDER_PART = "JXD"
PLANE = "JGC"  # the battery side plate's outer face

HOLDER_DEPTH = "7.5 mm"  # the slot, 5 mm, and the back, 2.5 mm
SLOT_LENGTH = "186.8 mm"
SLOT_HEIGHT = "88.7 mm"  # from the floor to the holder's top
BACK = "2.5 mm"


def update(page: Page, fid: str, feature: B.J) -> None:
    feature["message"]["featureId"] = fid
    res = osn.api(
        page,
        "POST",
        f"/api/partstudios/{B.DOC.path}/features/featureid/{fid}",
        {"feature": feature},
    )
    if not res["ok"]:
        raise RuntimeError(f"{fid} refused: {res['status']} {str(res['body'])[:400]}")
    state = res["body"].get("featureState", {}).get("message", {}).get("featureStatus", "missing")
    log.info("rewrote %s, %s: %s", feature["message"]["name"], fid, state)
    osn.pace(page)
    if state not in ("OK", "INFO"):
        raise RuntimeError(f"{feature['message']['name']} ({fid}) regenerates {state}")


def entities(page: Page, part: str) -> list[fsq.Entity]:
    res = osn.api(page, "GET", f"/api/parts/{B.DOC.path}/partid/{part}/bodydetails")
    return fsq.from_details(res["body"]["bodies"][0])


def holder(page: Page) -> None:
    pes = entities(page, PLATE)
    plo, _ = fsq.box(pes)
    inner = B.one(
        [
            e
            for e in pes
            if e.kind == "plane" and B.near(e.lo[0], plo[0]) and B.near(e.hi[0], plo[0])
        ],
        "the plate's inner face",
    )
    hes = entities(page, HOLDER_PART)
    hlo, _ = fsq.box(hes)
    face = B.holder_face_edges(hes, plo[0])
    back = B.one(
        [
            e
            for e in hes
            if e.kind == "plane" and B.near(e.lo[0], hlo[0]) and B.near(e.hi[0], hlo[0])
        ],
        "the holder's back",
    )
    fr = B.PLATE_FRAME
    update(
        page,
        HOLDER,
        B.extrude_from("sign holder", OUTLINE_SKETCH, "NEW", inner.id, HOLDER_DEPTH, toward=False),
    )
    update(
        page, WINDOW_SKETCH, B.holder_cut("sign slot", fr, PLANE, face, SLOT_LENGTH, SLOT_HEIGHT)
    )
    update(
        page,
        WINDOW_CUT,
        B.extrude_from(
            "cut the sign slot",
            WINDOW_SKETCH,
            "REMOVE",
            inner.id,
            B.HOLDER_SLOT,
            toward=False,
            scope=[HOLDER_PART],
        ),
    )
    update(page, BACK_CUT_SKETCH, B.finger_hole(fr, PLANE, face))
    update(
        page,
        BACK_CUT,
        B.extrude_from(
            "cut the finger hole",
            BACK_CUT_SKETCH,
            "REMOVE",
            back.id,
            BACK,
            toward=True,
            scope=[HOLDER_PART],
        ),
    )


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("change", choices=["holder"])
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with sync_playwright() as pw:
        _, _, page = osn.connect(pw)
        osn.require_signed_in(page)
        if args.change == "holder":
            holder(page)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
