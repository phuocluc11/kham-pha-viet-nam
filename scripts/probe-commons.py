import json
import urllib.parse
import urllib.request

params = {
    "action": "query",
    "generator": "search",
    "gsrsearch": "Ha Long Bay",
    "gsrnamespace": 6,
    "gsrlimit": 5,
    "prop": "imageinfo",
    "iiprop": "url|extmetadata",
    "iiurlwidth": 800,
    "format": "json",
}
url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
request = urllib.request.Request(
    url,
    headers={"User-Agent": "KhamPhaVietNamSTEM/1.0 (educational static-site image fetcher)"},
)
with urllib.request.urlopen(request, timeout=15) as response:
    print("HTTP", response.status, response.headers.get_content_type())
    payload = json.load(response)

pages = payload.get("query", {}).get("pages", {})
pages = pages.values() if isinstance(pages, dict) else pages
pages = list(pages)
print("pages", len(pages))
for page in pages:
    info = (page.get("imageinfo") or [{}])[0]
    print(page.get("title"), info.get("mime"), bool(info.get("thumburl")))
