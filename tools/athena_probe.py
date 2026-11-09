"""One-off: look at how an Athena Sports game page marks players."""
import re, urllib.request
URL = "https://athena-sports.vercel.app/nfl/games/2026_09_CIN_ATL"
req = urllib.request.Request(URL, headers={"User-Agent": "nfl-parlay-bot/4.0 (personal research; weekly)"})
html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
start = html.find('id="player-outlook"')
body = html[start:]
end = body.find("</section>")
sec = body[:end]
print("section length", len(sec))
print(sec[:3500])
print("\n=== tags used before tables:", sorted(set(re.findall(r"<(h[1-6]|summary|details|article|div class=\"[^\"]+\")", sec)))[:30])
print("\n=== headings:", re.findall(r"<h[2-6][^>]*>(.*?)</h[2-6]>", sec)[:40])
print("\n=== win block:", re.findall(r'<div class="stat-block"><span>(.*?)</span><strong>(.*?)</strong>', html)[:6])
print("\n=== other nfl links:", sorted(set(re.findall(r'href="(/nfl/games/[^"]+)"', html)))[:5])
