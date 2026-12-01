"""Find CC0-licensed photos on iNaturalist for a taxon.
Usage: python3 inat_search.py "<scientific name>" out.json"""
import json, subprocess, sys, urllib.parse
name, out = sys.argv[1], sys.argv[2]
res = []
for page in (1, 2):
    q = urllib.parse.urlencode({"taxon_name": name, "photo_license": "cc0", "per_page": 100,
                                "page": page, "order_by": "votes", "photos": "true"})
    url = "https://api.inaturalist.org/v1/observations?" + q
    data = json.loads(subprocess.run(["curl", "-sSfL", "-A", "animals-archive-student-project/1.0", url],
                                     capture_output=True, check=True).stdout)
    for o in data["results"]:
        for ph in o.get("photos", [])[:1]:
            if ph.get("license_code") != "cc0": continue
            res.append({"obs": o["id"], "uri": o.get("uri"), "photo_id": ph["id"],
                        "thumb": ph["url"].replace("square", "small"),
                        "medium": ph["url"].replace("square", "large"),
                        "license": ph["license_code"], "attribution": ph.get("attribution", ""),
                        "taxon": (o.get("taxon") or {}).get("name")})
json.dump(res, open(out, "w"), indent=1)
print(name, "->", len(res))
