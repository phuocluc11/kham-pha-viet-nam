import concurrent.futures
import json
import mimetypes
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HTML_PATH = ROOT / "index.html"
USER_AGENT = "KhamPhaVietNamSTEM/1.0 (educational static-site image fetcher)"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": USER_AGENT}
STOP_WORDS = {"va", "cua", "noi", "cac", "khu", "di", "tich", "danh", "thang"}


def slug(value):
    value = value.replace("đ", "d").replace("Đ", "D")
    value = unicodedata.normalize("NFD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "dia-danh"


def normalize_words(value):
    return {
        word for word in slug(value).split("-")
        if len(word) > 1 and word not in STOP_WORDS
    }


def read_targets():
    source = HTML_PATH.read_text(encoding="utf-8")
    province_matches = re.findall(
        r'id:\s*"([^"]+)"\s*,\s*name:\s*"([^"]+)"', source
    )
    place_titles = set(re.findall(r'\{\s*title:\s*"([^"]+)"', source))

    targets = []
    for province_id, name in province_matches:
        targets.append((f"images/provinces/{province_id}.jpg", name))
    for title in place_titles:
        targets.append((f"images/landmarks/{slug(title)}.jpg", title))
    return targets


def commons_candidates(title):
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": title,
        "gsrnamespace": 6,
        "gsrlimit": 8,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1200,
        "format": "json",
    }
    url = f"{COMMONS_API}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers=HEADERS)
    with open_with_retries(request, timeout=12) as response:
        payload = json.load(response)

    pages = payload.get("query", {}).get("pages", {})
    pages = pages.values() if isinstance(pages, dict) else pages
    query_words = normalize_words(title)
    candidates = []
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        if not info.get("thumburl") or info.get("mime") not in {
            "image/jpeg", "image/png", "image/webp"
        }:
            continue
        page_title = re.sub(r"^File:", "", page.get("title", ""))
        page_words = normalize_words(page_title)
        overlap = len(query_words & page_words)
        score = overlap / max(1, len(query_words))
        if score < 0.25:
            continue
        candidates.append((score, page_title, info))

    candidates.sort(key=lambda item: (item[0], -len(item[1])), reverse=True)
    return candidates


def open_with_retries(request, timeout):
    for attempt in range(3):
        try:
            return urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise
            time.sleep(1 + attempt)
        except urllib.error.URLError:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def fetch_target(target):
    path, title = target
    destination = ROOT / path
    try:
        candidates = commons_candidates(title)
        if not candidates:
            return path, title, None, "no matching Commons files"

        score, file_title, info = candidates[0]
        request = urllib.request.Request(info["thumburl"], headers=HEADERS)
        with open_with_retries(request, timeout=20) as response:
            image_data = response.read()
            content_type = response.headers.get_content_type()
        if content_type not in {"image/jpeg", "image/png", "image/webp"}:
            return path, title, None, f"unexpected image type: {content_type}"
        if len(image_data) < 5000:
            return path, title, None, f"image too small: {len(image_data)} bytes"

        extension = mimetypes.guess_extension(content_type) or ".jpg"
        actual_path = destination.with_suffix(extension)
        destination.parent.mkdir(parents=True, exist_ok=True)
        actual_path.write_bytes(image_data)
        metadata = info.get("extmetadata", {})
        page_url = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(
            "File:" + file_title.replace(" ", "_")
        )
        credit = {
            "title": title,
            "file": file_title,
            "source": page_url,
            "artist": metadata.get("Artist", {}).get("value", "Unknown"),
            "license": metadata.get("LicenseShortName", {}).get("value", "See source"),
            "path": str(actual_path.relative_to(ROOT)),
        }
        return path, title, (credit, str(actual_path.relative_to(ROOT))), None
    except Exception as error:
        reason = f"{type(error).__name__}: {getattr(error, 'code', '')} {getattr(error, 'reason', '')}".strip()
        return path, title, None, reason


def main():
    targets = read_targets()
    credits = {}
    photo_files = {}
    failures = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(fetch_target, target) for target in targets]
        for index, future in enumerate(concurrent.futures.as_completed(futures), 1):
            path, title, result, reason = future.result()
            credit = None
            if result:
                credit, actual_path = result
                photo_files[path] = actual_path
            if credit:
                credits[actual_path] = credit
            elif reason:
                failures[reason] = failures.get(reason, 0) + 1
            if index % 10 == 0 or index == len(targets):
                print(f"Processed {index}/{len(targets)} images; real photos: {len(credits)}")
            time.sleep(0.02)

    credits_output = ROOT / "images" / "photo-credits.js"
    credits_output.write_text(
        "window.photoCredits = " + json.dumps(credits, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )
    files_output = ROOT / "images" / "photo-files.js"
    files_output.write_text(
        "window.photoFiles = " + json.dumps(photo_files, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )
    coverage = len(credits) / max(1, len(targets))
    print(f"Downloaded {len(credits)}/{len(targets)} real photos ({coverage:.0%})")
    print(f"Fetch failure reasons: {failures}")
    if coverage < 0.85:
        raise SystemExit("Too few real photos were downloaded; refusing to publish a mostly-illustrated site.")


if __name__ == "__main__":
    main()
