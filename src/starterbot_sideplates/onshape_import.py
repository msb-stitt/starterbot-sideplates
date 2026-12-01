"""Import a STEP into a private Onshape document, through the agent's signed-in browser.

    python -m starterbot_sideplates.onshape_import STEP "DOCUMENT NAME" REPORT.json [--flatten]

The document is found by name or created, private, as the browser's signed-in user. The STEP
goes to `POST /api/translations/d/{did}/w/{wid}` as Onshape's Import & Export guide gives it,
read 2026-12-01 at https://onshape-public.github.io/docs/api-adv/translation/, with its assembly
kept: `flattenAssemblies=false` and `storeInDocument=true`. `--flatten` sends
`flattenAssemblies=true` instead, which makes one Part Studio holding every part where the
assembly places it, for parts to be designed against the robot. The file reaches the page through a
file input added to it, set by `DOM.setFileInputFiles`, so the browser reads it from disk, and
the upload is a `fetch` from inside the page, as `stickbot.onshape_session` makes every call. The
translation is polled until `requestState` is `DONE` or `FAILED`, within `POLL_LIMIT_S`. The
report holds the document, the translation's last response, the workspace's elements and how long
each stage took.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

from stickbot import onshape_session as osn

log = logging.getLogger("starterbot_sideplates.onshape_import")

POLL_S = 10
POLL_LIMIT_S = 60 * 60
INPUT_ID = "starterbot-sideplates-upload"


def find_or_create(page: Page, name: str) -> tuple[str, str, bool]:
    """The document's id and workspace id, and whether it was created.

    The newest documents are listed rather than searched, since a search did not find one made
    30 s before it."""
    res = osn.api(
        page, "GET", "/api/documents?filter=0&limit=20&sortColumn=createdAt&sortOrder=desc"
    )
    if not res["ok"]:
        # A refused listing once made a new document on every run, each with the same name.
        raise RuntimeError(f"could not list the documents: {res['status']} {res['body']}")
    for item in res["body"].get("items", []):
        if item["name"] == name:
            return item["id"], item["defaultWorkspace"]["id"], False
    res = osn.api(page, "POST", "/api/documents", {"name": name, "isPublic": False})
    if not res["ok"]:
        raise RuntimeError(f"could not create the document {name!r}: {res['status']}")
    return res["body"]["id"], res["body"]["defaultWorkspace"]["id"], True


def upload(page: Page, did: str, wid: str, step: Path, flatten: bool) -> dict[str, Any]:
    """Post the STEP for translation; Onshape's first response."""
    page.evaluate(
        """(id) => {
            let el = document.getElementById(id);
            if (!el) {
                el = document.createElement('input');
                el.type = 'file';
                el.id = id;
                el.style.display = 'none';
                document.body.appendChild(el);
            }
        }""",
        INPUT_ID,
    )
    # Playwright passes no file over 50 MB to a browser it reached over CDP; the browser runs on
    # this computer, so it is given the path and reads the file itself.
    cdp = page.context.new_cdp_session(page)
    root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
    node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": f"#{INPUT_ID}"})["nodeId"]
    cdp.send("DOM.setFileInputFiles", {"nodeId": node, "files": [str(step.resolve())]})
    size = page.evaluate("(id) => document.getElementById(id).files[0].size", INPUT_ID)
    if size != step.stat().st_size:
        raise RuntimeError(f"the browser holds {size} bytes of {step.stat().st_size}")
    res: dict[str, Any] = page.evaluate(
        """async ([id, path, flatten]) => {
            const form = new FormData();
            form.append('file', document.getElementById(id).files[0]);
            form.append('storeInDocument', 'true');
            form.append('flattenAssemblies', flatten ? 'true' : 'false');
            const headers = {Accept: 'application/json;charset=UTF-8; qs=0.09'};
            const xsrf = document.cookie.match(/(?:^|;\\s*)XSRF-TOKEN=([^;]+)/);
            if (xsrf) headers['X-XSRF-TOKEN'] = decodeURIComponent(xsrf[1]);
            const r = await fetch(path, {
                method: 'POST', headers, body: form, credentials: 'include',
            });
            const text = await r.text();
            let body;
            try { body = JSON.parse(text); } catch { body = text.slice(0, 800); }
            return {status: r.status, ok: r.ok, body};
        }""",
        [INPUT_ID, f"/api/translations/d/{did}/w/{wid}", flatten],
    )
    return res


def poll(page: Page, tid: str) -> dict[str, Any]:
    """The translation's response once it is no longer `ACTIVE`."""
    start = time.monotonic()
    while True:
        res = osn.api(page, "GET", f"/api/translations/{tid}")
        body: dict[str, Any] = res["body"] if isinstance(res["body"], dict) else {}
        state = body.get("requestState")
        log.info("translation %s: %s after %.0f s", tid, state, time.monotonic() - start)
        if state in ("DONE", "FAILED"):
            return body
        if time.monotonic() - start > POLL_LIMIT_S:
            raise TimeoutError(f"translation {tid} still {state} after {POLL_LIMIT_S} s")
        time.sleep(POLL_S)


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    flatten = "--flatten" in argv
    argv = [a for a in argv if a != "--flatten"]
    if len(argv) != 3:
        log.critical(
            "usage: python -m starterbot_sideplates.onshape_import STEP NAME REPORT [--flatten]"
        )
        return 2
    step, name, report = Path(argv[0]), argv[1], Path(argv[2])
    if not step.is_file():
        log.critical("no STEP at %s", step)
        return 2
    with sync_playwright() as pw:
        _, _, page = osn.connect(pw)
        user = osn.require_signed_in(page)
        did, wid, created = find_or_create(page, name)
        log.info("%s document %s, %s, as %s", "created" if created else "found", did, name, user)
        t0 = time.monotonic()
        first = upload(page, did, wid, step, flatten)
        t_upload = time.monotonic() - t0
        if not first["ok"]:
            log.error("upload refused: %s %s", first["status"], first["body"])
            return 1
        log.info("uploaded %s in %.0f s", step.name, t_upload)
        done = poll(page, first["body"]["id"])
        t_all = time.monotonic() - t0
        elements = osn.api(page, "GET", f"/api/documents/d/{did}/w/{wid}/elements")["body"]
    out = {
        "user": user,
        "document": {"name": name, "id": did, "workspace": wid, "created": created},
        "step": {"file": step.name, "bytes": step.stat().st_size},
        "upload_seconds": round(t_upload),
        "translation_seconds": round(t_all),
        "translation": done,
        "elements": [
            {"id": e["id"], "name": e["name"], "type": e["elementType"]} for e in elements
        ],
    }
    report.write_text(json.dumps(out, indent=2) + "\n")
    log.info("%s after %.0f s; report in %s", done.get("requestState"), t_all, report)
    return 0 if done.get("requestState") == "DONE" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
