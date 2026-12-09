import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from urllib.parse import urlparse
import bot
rows = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "morning.json"), encoding="utf-8"))
items = []
for r in rows:
    link = r["link"]; host = urlparse(link if "://" in link else "https://" + link).netloc
    items.append(({"id": r["id"], "title": r["title"], "desc": "", "domain": host, "source": r["source"], "link": link, "ts": 0, "official": False}, {bot.CAMBO_TAG}))
held = []
kept, rej = bot.drop_irrelevant(items, held)
K = {i["id"] for i, _ in kept}; H = {i["id"] for i, _ in held}
for r in rows:
    print("REPLAY", "GUI   " if r["id"] in K else ("REVIEW " if r["id"] in H else "BO    "), r["source"][:14].ljust(14), r["title"][:70])
print("REPLAY TONG gui", len(K), "review", len(H), "bo", len(rows) - len(K) - len(H))
