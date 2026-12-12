#!/usr/bin/env python3
"""Sync newly built hashed files under backend/app/frontend/assets/ to Guangzhou COS CDN.

Runs on the server (stdlib only, reads TENCENT_SECRET_ID / TENCENT_SES_SECRET_ID from
/opt/tiros/tiros.env). Lists existing objects under assets/ first so unchanged emoji/font
files are skipped and incremental deploys finish in ~1-2 seconds.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import hmac
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from xml.etree import ElementTree

ENV_FILE = "/opt/tiros/tiros.env"
COS_BUCKET = "tiros-static-1512287954"
COS_REGION = "ap-guangzhou"
HOST = f"{COS_BUCKET}.cos.{COS_REGION}.myqcloud.com"
TIMEOUT = 20

MIME_MAP = {
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".woff2": "font/woff2",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def load_creds() -> tuple[str, str]:
    env: dict[str, str] = {}
    with open(ENV_FILE, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, _, v = s.partition("=")
            env[k.strip()] = v.strip().strip("'\"")
    sid = env.get("TENCENT_SECRET_ID") or env.get("TENCENT_SES_SECRET_ID") or ""
    key = env.get("TENCENT_SECRET_KEY") or env.get("TENCENT_SES_SECRET_KEY") or ""
    if not (sid and key):
        raise RuntimeError("Missing Tencent COS credentials in tiros.env")
    return sid, key


def cos_auth(
    sid: str, key: str, method: str, path: str, params: dict[str, str]
) -> str:
    t = int(time.time())
    kt = f"{t - 60};{t + 600}"
    sign_key = hmac.new(key.encode(), kt.encode(), hashlib.sha1).hexdigest()
    q = lambda s: urllib.parse.quote(s, safe="-_.~")  # noqa: E731
    pk = sorted(params)
    pstr = "&".join(f"{q(k.lower())}={q(params[k])}" for k in pk)
    http_str = f"{method.lower()}\n{path}\n{pstr}\nhost={q(HOST)}\n"
    sts = f"sha1\n{kt}\n{hashlib.sha1(http_str.encode()).hexdigest()}\n"
    sig = hmac.new(sign_key.encode(), sts.encode(), hashlib.sha1).hexdigest()
    return (
        f"q-sign-algorithm=sha1&q-ak={sid}&q-sign-time={kt}&q-key-time={kt}"
        f"&q-header-list=host&q-url-param-list={';'.join(k.lower() for k in pk)}"
        f"&q-signature={sig}"
    )


def existing_keys(sid: str, key: str) -> set[str]:
    found: set[str] = set()
    marker = ""
    for _ in range(50):
        params = {"prefix": "assets/", "max-keys": "1000", "marker": marker}
        url = f"https://{HOST}/?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(
            url, headers={"Authorization": cos_auth(sid, key, "GET", "/", params)}
        )
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            root = ElementTree.fromstring(resp.read())
        ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
        for c in root.iter(f"{ns}Contents"):
            k = c.findtext(f"{ns}Key") or ""
            if k:
                found.add(k)
                marker = k
        if (root.findtext(f"{ns}IsTruncated") or "false") != "true":
            break
        marker = root.findtext(f"{ns}NextMarker") or marker
    return found


def upload_one(sid: str, key: str, root: Path, file_path: Path) -> str:
    rel = file_path.relative_to(root).as_posix()
    obj_key = f"assets/{rel}"
    url_path = f"/{urllib.parse.quote(obj_key, safe='/~_.-')}"
    body = file_path.read_bytes()
    ctype = (
        MIME_MAP.get(file_path.suffix.lower())
        or mimetypes.guess_type(file_path.name)[0]
        or "application/octet-stream"
    )
    req = urllib.request.Request(
        f"https://{HOST}{url_path}",
        data=body,
        method="PUT",
        headers={
            "Authorization": cos_auth(sid, key, "PUT", f"/{obj_key}", {}),
            "Content-Type": ctype,
            "Content-Length": str(len(body)),
            "Cache-Control": "public, max-age=31536000, immutable",
        },
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        if resp.status not in (200, 201, 204):
            raise RuntimeError(f"COS PUT {obj_key} returned HTTP {resp.status}")
    return obj_key


def main() -> int:
    assets_dir = Path(
        sys.argv[1]
        if len(sys.argv) > 1
        else "/opt/tiros/release.new/backend/app/frontend/assets"
    )
    if not assets_dir.is_dir():
        print(f"cos_sync: no assets directory at {assets_dir}, skipping")
        return 0
    sid, key = load_creds()
    have = existing_keys(sid, key)
    files = [p for p in assets_dir.rglob("*") if p.is_file()]
    todo = [
        p
        for p in files
        if f"assets/{p.relative_to(assets_dir).as_posix()}" not in have
    ]
    if not todo:
        print(f"cos_sync: all {len(files)} assets already in COS")
        return 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(upload_one, sid, key, assets_dir, p) for p in todo]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()
    print(f"cos_sync: uploaded {len(todo)} new assets to {HOST} (total {len(files)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
