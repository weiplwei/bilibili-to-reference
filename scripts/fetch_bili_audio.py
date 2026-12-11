#!/usr/bin/env python3
"""Resolve Bilibili video links/BV IDs, fetch metadata anonymously, and download DASH audio."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BASE_HEADERS = {
    "User-Agent": USER_AGENT,
    "Referer": "https://www.bilibili.com/",
}
AUDIO_HEADERS = {
    **BASE_HEADERS,
    "Accept": "audio/mp4,audio/*;q=0.9,application/octet-stream;q=0.5",
}

B23_RE = re.compile(r"https?://b23\.tv/[0-9A-Za-z]+")
BILI_URL_RE = re.compile(r"https?://(?:www\.|m\.)?bilibili\.com/video/(BV[0-9A-Za-z]+)[^\s\]\"'<>]*")
BVID_RE = re.compile(r"\b(BV[0-9A-Za-z]{10})\b")
ILLEGAL_WIN_CHARS = re.compile(r'[\\/:*?"<>|]')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def safe_filename(title: str) -> str:
    cleaned = ILLEGAL_WIN_CHARS.sub("_", title).strip().rstrip(".")
    return cleaned or "bilibili_video"


def format_pubdate_utc8(ts: int | float | None) -> str:
    if not ts:
        return ""
    tz = dt.timezone(dt.timedelta(hours=8))
    return dt.datetime.fromtimestamp(int(ts), tz=tz).strftime("%Y-%m-%d %H:%M")


def format_duration(seconds: int | float | None) -> str:
    total = max(0, int(round(seconds or 0)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}小时{m:02d}分{s:02d}秒"
    return f"{m}分{s:02d}秒"


def parse_tokens(raw_texts: list[str]) -> list[str]:
    tokens: list[str] = []
    combined = "\n".join(raw_texts)
    for line in combined.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        found = False
        for m in B23_RE.finditer(line):
            tokens.append(m.group(0))
            found = True
        for m in BILI_URL_RE.finditer(line):
            tokens.append(m.group(0))
            found = True
        if not found:
            for m in BVID_RE.finditer(line):
                tokens.append(m.group(1))
    return tokens


def resolve_token(token: str) -> tuple[str, int, str]:
    opener = urllib.request.build_opener(_NoRedirect)
    target_url = token
    if B23_RE.fullmatch(token):
        req = urllib.request.Request(token, method="HEAD", headers={"User-Agent": USER_AGENT})
        try:
            resp = opener.open(req, timeout=15)
            target_url = resp.headers.get("Location", token)
        except urllib.error.HTTPError as exc:
            target_url = exc.headers.get("Location", token)

    m = re.search(r"(BV[0-9A-Za-z]{10})", target_url)
    if not m:
        raise ValueError(f"Could not extract BV ID from: {token} -> {target_url}")
    bvid = m.group(1)
    query = urllib.parse.parse_qs(urllib.parse.urlparse(target_url).query)
    try:
        page = max(1, int(query.get("p", ["1"])[0]))
    except ValueError:
        page = 1
    return bvid, page, token


def fetch_buvid_cookie() -> str:
    req = urllib.request.Request("https://api.bilibili.com/x/frontend/finger/spi", headers=BASE_HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("code") != 0:
        raise RuntimeError(f"finger/spi failed: {payload}")
    data = payload["data"]
    return f"buvid3={data['b_3']}; buvid4={data['b_4']}"


def fetch_view_metadata(bvid: str, page: int, cookie: str) -> dict:
    url = f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}"
    headers = {**BASE_HEADERS, "Cookie": cookie}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("code") != 0:
        raise RuntimeError(f"view API failed for {bvid}: code={payload.get('code')} msg={payload.get('message')}")
    data = payload["data"]
    pages = data.get("pages") or []
    matched_page = None
    for entry in pages:
        if entry.get("page") == page:
            matched_page = entry
            break
    if matched_page is None:
        if 1 <= page <= len(pages):
            matched_page = pages[page - 1]
        else:
            raise ValueError(f"Requested page={page} out of range (total_pages={len(pages)}) for {bvid}")

    return {
        "bvid": data.get("bvid", bvid),
        "title": data.get("title", bvid),
        "author": (data.get("owner") or {}).get("name", ""),
        "pubdate_timestamp": data.get("pubdate"),
        "pubdate_local": format_pubdate_utc8(data.get("pubdate")),
        "page": page,
        "total_pages": len(pages),
        "cid": matched_page["cid"],
        "page_title": matched_page.get("part", data.get("title", "")),
        "duration": matched_page.get("duration") or data.get("duration") or 0,
        "duration_text": format_duration(matched_page.get("duration") or data.get("duration") or 0),
        "video_url": f"https://www.bilibili.com/video/{bvid}" + (f"?p={page}" if page > 1 else ""),
        "safe_filename": f"{safe_filename(data.get('title', bvid))}.md",
    }


def download_dash_audio(bvid: str, cid: int, dest: Path, force: bool = False) -> tuple[int, str]:
    if not force and dest.exists() and dest.stat().st_size > 100_000:
        return dest.stat().st_size, "cached"

    api_url = f"https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}&fnval=16&fnver=0"
    req = urllib.request.Request(api_url, headers=AUDIO_HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("code") != 0:
        raise RuntimeError(f"playurl failed: code={payload.get('code')} msg={payload.get('message')}")

    audio_list = (payload.get("data") or {}).get("dash", {}).get("audio", [])
    supported = [
        entry
        for entry in audio_list
        if (entry.get("mimeType") or entry.get("mime_type")) in ("audio/mp4", "audio/m4a")
    ]
    if not supported:
        raise RuntimeError("No audio/mp4 or audio/m4a stream found in DASH audio list")

    supported.sort(key=lambda x: (x.get("bandwidth", 10**12), x.get("id", 0)))
    tmp_path = dest.with_suffix(".m4a.part")
    last_err: Exception | None = None

    for stream in supported:
        urls: list[str] = []
        base_url = stream.get("baseUrl") or stream.get("base_url")
        if base_url:
            urls.append(base_url)
        urls.extend(stream.get("backupUrl") or stream.get("backup_url") or [])

        for url in urls:
            try:
                areq = urllib.request.Request(url, headers={**AUDIO_HEADERS, "Range": "bytes=0-"})
                total_len: int | None = None
                written = 0
                with urllib.request.urlopen(areq, timeout=120) as aresp, open(tmp_path, "wb") as fh:
                    status = getattr(aresp, "status", 200)
                    if status not in (200, 206):
                        raise RuntimeError(f"Unexpected HTTP {status}")
                    cr = aresp.headers.get("Content-Range")
                    if cr and "/" in cr:
                        try:
                            total_len = int(cr.split("/")[-1])
                        except ValueError:
                            total_len = None
                    while True:
                        chunk = aresp.read(65536)
                        if not chunk:
                            break
                        fh.write(chunk)
                        written += len(chunk)
                    while total_len is not None and written < total_len:
                        end = min(written + 2 * 1024 * 1024 - 1, total_len - 1)
                        creq = urllib.request.Request(
                            url,
                            headers={**AUDIO_HEADERS, "Range": f"bytes={written}-{end}"},
                        )
                        with urllib.request.urlopen(creq, timeout=120) as cresp:
                            cstatus = getattr(cresp, "status", 200)
                            if cstatus not in (200, 206):
                                raise RuntimeError(f"Chunk HTTP {cstatus}")
                            while True:
                                chunk = cresp.read(65536)
                                if not chunk:
                                    break
                                fh.write(chunk)
                                written += len(chunk)

                size = tmp_path.stat().st_size
                if size <= 100_000 or (total_len is not None and size != total_len):
                    raise RuntimeError(f"Incomplete audio file: {size}/{total_len} bytes")
                tmp_path.replace(dest)
                return size, "downloaded"
            except Exception as exc:
                last_err = exc
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)

    raise RuntimeError(f"All DASH audio candidates failed: {last_err}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Bilibili metadata and DASH audio without login cookies.")
    parser.add_argument("inputs", nargs="*", help="Bilibili URLs, b23.tv short links, BV IDs, or pasted share text.")
    parser.add_argument("--urls-file", type=Path, help="Optional UTF-8 file containing Bilibili links or share text.")
    parser.add_argument("--out-dir", type=Path, required=True, help="Working directory for manifest.json and audio/.")
    parser.add_argument("--delay", type=float, default=0.8, help="Delay in seconds between videos (default: 0.8).")
    parser.add_argument("--skip-download", action="store_true", help="Only resolve links and fetch metadata.")
    parser.add_argument("--force", action="store_true", help="Re-download audio even if already cached.")
    args = parser.parse_args()

    raw_texts = list(args.inputs)
    if args.urls_file:
        raw_texts.append(args.urls_file.read_text(encoding="utf-8"))

    tokens = parse_tokens(raw_texts)
    if not tokens:
        raise SystemExit("No Bilibili links or BV IDs found in inputs.")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = args.out_dir / "audio"
    if not args.skip_download:
        audio_dir.mkdir(parents=True, exist_ok=True)

    resolved: list[tuple[str, int, str]] = []
    seen: set[tuple[str, int]] = set()
    for token in tokens:
        bvid, page, orig = resolve_token(token)
        if (bvid, page) not in seen:
            seen.add((bvid, page))
            resolved.append((bvid, page, orig))

    cookie = fetch_buvid_cookie()
    manifest: list[dict] = []
    total = len(resolved)
    succeeded = 0

    for idx, (bvid, page, orig) in enumerate(resolved, 1):
        if idx > 1 and args.delay > 0:
            time.sleep(args.delay)

        item = fetch_view_metadata(bvid, page, cookie)
        item["index"] = idx
        item["source_input"] = orig

        if args.skip_download:
            item["audio_path"] = None
            item["audio_bytes"] = 0
            item["download_status"] = "skipped"
            succeeded += 1
            print(
                f"[{idx}/{total}] META {bvid} (p{page}, {item['duration_text']}) - {item['title']}",
                flush=True,
            )
        else:
            suffix = f"_p{page}" if page > 1 or item["total_pages"] > 1 else ""
            dest = audio_dir / f"{bvid}{suffix}.m4a"
            try:
                size, status = download_dash_audio(bvid, item["cid"], dest, force=args.force)
                item["audio_path"] = str(dest.resolve())
                item["audio_bytes"] = size
                item["download_status"] = status
                succeeded += 1
                print(
                    f"[{idx}/{total}] OK {bvid} ({size / (1024 * 1024):.2f} MB, {status}, {item['duration_text']}) - {item['title']}",
                    flush=True,
                )
            except Exception as exc:
                item["audio_path"] = None
                item["audio_bytes"] = 0
                item["download_status"] = f"failed: {exc}"
                print(f"[{idx}/{total}] FAIL {bvid} - {exc}", flush=True)

        manifest.append(item)

    manifest_path = args.out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Summary: {succeeded}/{total} processed | manifest={manifest_path.resolve()}", flush=True)
    return 0 if succeeded == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
