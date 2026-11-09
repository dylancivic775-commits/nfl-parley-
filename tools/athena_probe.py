"""One-off live check: Athena + research on real pages (no odds credits)."""
from datetime import datetime, timezone
from athena import Athena
from research import Research
A = Athena()
R = Research(2026, weather=False, athena=A)
T = lambda h, m=0: datetime(2026, 11, 8, h, m, tzinfo=timezone.utc)
for args in [("player_receptions", "Chase Brown", "Over", 3.5, "Atlanta Falcons", "Cincinnati Bengals", T(14, 30)),
             ("player_receptions", "Drew Sample", "Over", 0.5, "Atlanta Falcons", "Cincinnati Bengals", T(14, 30)),
             ("player_receptions", "Oronde Gadsden II", "Over", 1.5, "Los Angeles Chargers", "Houston Texans", T(21, 5)),
             ("player_receptions", "Kyle Williams", "Under", 1.5, "New England Patriots", "Green Bay Packers", T(21, 25)),
             ("h2h", "", "San Francisco 49ers", None, "San Francisco 49ers", "Las Vegas Raiders", T(21, 25)),
             ("h2h", "", "Los Angeles Rams", None, "Washington Commanders", "Los Angeles Rams", T(18))]:
    r = R.check(*args)
    print(f"{args[1] or args[2]:<22} {args[2] if args[1] else 'ML':<6} {args[3]!s:<5} ->",
          "SKIP" if r["prob"] is None else f"{r['prob']:.0%}", "| Athena",
          f"{r['athena']:.0%}" if r.get("athena") is not None else "-", "|", r["note"])
print("pages fetched:", len(A._cache), {k: (v is not None) for k, v in A._cache.items()})
