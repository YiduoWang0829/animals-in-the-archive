"""Search Wikimedia Commons for public-domain / CC0 animal photos.
Usage: python3 commons_search.py "<query>" out.json [limit]"""
import json, subprocess, sys, urllib.parse
q, out = sys.argv[1], sys.argv[2]
limit = int(sys.argv[3]) if len(sys.argv) > 3 else 60
params = {
    "action": "query", "format": "json", "generator": "search", "gsrnamespace": "6",
    "gsrsearch": q + " filetype:bitmap", "gsrlimit": str(min(limit, 500)),
    "prop": "imageinfo", "iiprop": "url|size|extmetadata|mime", "iiurlwidth": "640",
}
url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
data = json.loads(subprocess.run(["curl", "-sSfL", "-A", "animals-archive-student-project/1.0", url],
                                 capture_output=True, check=True).stdout)
res = []
for p in (data.get("query", {}).get("pages", {}) or {}).values():
    ii = p["imageinfo"][0]; md = ii.get("extmetadata", {})
    lic = md.get("LicenseShortName", {}).get("value", "")
    if not any(k in lic.lower() for k in ("public domain", "cc0", "pd")): continue
    if ii["mime"] not in ("image/jpeg", "image/png"): continue
    res.append({"title": p["title"], "page": ii["descriptionurl"], "thumb": ii.get("thumburl"),
                "full": ii["url"], "w": ii["width"], "h": ii["height"], "license": lic,
                "artist": md.get("Artist", {}).get("value", "")[:200]})
json.dump(res, open(out, "w"), indent=1)
print(q, "->", len(res), "PD/CC0 results")
