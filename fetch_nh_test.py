#!/usr/bin/env python3
"""Fetch a test manga page from the nhentai v2 API."""

import argparse
import os
from pathlib import Path
import requests

BASE_URL = "https://nhentai.net"
JAPANESE_TAG_ID = 6346  # Standard 'japanese' language tag ID on nhentai


def get_headers(api_key: str | None) -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": "manga-tl-test/1.0"}
    if api_key:
        headers["Authorization"] = f"Key {api_key}"
    return headers


def pick_japanese_gallery_id(headers: dict[str, str]) -> int:
    resp = requests.get(
        f"{BASE_URL}/api/v2/galleries/tagged",
        params={"tag_id": JAPANESE_TAG_ID, "page": 1, "sort": "popular"},
        headers=headers,
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()
    results = data.get("result") or data.get("results") or []
    if not results:
        raise RuntimeError(f"No galleries returned: {list(data.keys())}")
    return int(results[0]["id"])


def main() -> None:
    parser = argparse.ArgumentParser(description="Download a test manga page via nhentai v2 API")
    parser.add_argument("--gallery-id", type=int, default=None, help="Gallery ID (optional; defaults to a popular Japanese gallery)")
    parser.add_argument("--page", type=int, default=2, help="1-based page number to download (default: 2)")
    parser.add_argument("--out-dir", default="test_input", help="Output directory")
    parser.add_argument("--api-key", default=os.environ.get("NH_API_KEY"), help="nhentai v2 API key")
    args = parser.parse_args()

    headers = get_headers(args.api_key)

    cdn_resp = requests.get(f"{BASE_URL}/api/v2/cdn", headers=headers, timeout=20)
    cdn_resp.raise_for_status()
    image_servers = cdn_resp.json()["image_servers"]
    cdn_host = image_servers[0].rstrip("/")
    if not cdn_host.startswith("http"):
        cdn_host = f"https://{cdn_host}"

    gallery_id = args.gallery_id or pick_japanese_gallery_id(headers)
    gal_resp = requests.get(f"{BASE_URL}/api/v2/galleries/{gallery_id}", headers=headers, timeout=20)
    gal_resp.raise_for_status()
    gallery = gal_resp.json()

    pages = gallery.get("pages", [])
    if not pages:
        raise RuntimeError(f"Gallery {gallery_id} has no pages")

    idx = max(0, min(args.page - 1, len(pages) - 1))
    page = pages[idx]
    img_url = f"{cdn_host}/{page['path'].lstrip('/')}"

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(page["path"]).suffix or ".jpg"
    out_path = out_dir / f"nh_{gallery_id}_p{page['number']}{ext}"

    img_resp = requests.get(img_url, headers=headers, timeout=30)
    img_resp.raise_for_status()
    out_path.write_bytes(img_resp.content)

    title = gallery.get("title", {}).get("pretty") or gallery.get("title", {}).get("english") or str(gallery_id)
    print(f"Downloaded: {out_path} ({len(img_resp.content)} bytes) | Gallery {gallery_id}: {title}")


if __name__ == "__main__":
    main()
