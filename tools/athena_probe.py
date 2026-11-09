"""One-off: look at how an Athena Sports game page stores its numbers."""
import re, urllib.request
URL = "https://athena-sports.vercel.app/nfl/games/2026_09_CIN_ATL"
req = urllib.request.Request(URL, headers={"User-Agent": "nfl-parlay-bot/4.0 (personal research; weekly)"})
html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
print("length", len(html))
print("__NEXT_DATA__:", "__NEXT_DATA__" in html, "| next_f pushes:", html.count("self.__next_f.push"))
print("script ids:", re.findall(r'<script[^>]*id="([^"]+)"', html)[:10])
for name in ["Chase Brown", "Burrow", "49.5", "Projected", "receiving"]:
    i = html.find(name)
    print(f"\n=== {name} at {i}")
    if i >= 0:
        print(html[max(0, i - 600): i + 900])
