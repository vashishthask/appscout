import sqlite3, json
c = sqlite3.connect('data/evidence.db'); c.row_factory = sqlite3.Row
seen = set()
for r in c.execute("SELECT * FROM evidence WHERE kind='app_listing'"):
    p = json.loads(r['payload_json'])
    if p['appId'] in seen: continue
    seen.add(p['appId'])
    print(f"{p.get('title','')}\t{p.get('score','')}\t{p.get('reviews','')}\t{p.get('updated','')}\t{p.get('installs','')}\t{p.get('offersIAP','')}")
