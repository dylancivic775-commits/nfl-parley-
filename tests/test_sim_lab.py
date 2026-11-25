"""Simulation Lab: fictional-only, chronological, hidden outcomes, isolated from live code and data."""
import json
from pathlib import Path

import pandas as pd
import pytest

from nflbet.models.team_strength import LeakageError
from nflbet.sim import lab as L

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    out = tmp_path_factory.mktemp("sim") / "r"
    return out, L.run(out, seed=3, n_seasons=3)


def test_fictional_names_never_collide_with_real_teams():
    from nflbet.teams import ALL
    real = {str(x).lower() for x in ALL}
    assert len(set(L.FICTIONAL_TEAMS)) == 32
    assert not any(n.lower() in real or n.split()[-1].lower() in {"chiefs", "bills", "eagles"} for n in L.FICTIONAL_TEAMS)


def _imports_sim(path: Path) -> bool:
    import ast
    tree = ast.parse(path.read_text())
    for n in ast.walk(tree):
        if isinstance(n, ast.Import) and any(a.name.startswith("nflbet.sim") for a in n.names):
            return True
        if isinstance(n, ast.ImportFrom):
            mod = n.module or ""
            if mod.startswith("nflbet.sim") or (n.level and mod.split(".")[0] == "sim"):
                return True
            if (mod == "nflbet" or (n.level and not mod)) and any(a.name == "sim" for a in n.names):
                return True
    return False


def test_live_modules_never_import_the_simulator():
    for f in (ROOT / "nflbet").rglob("*.py"):
        if f.relative_to(ROOT / "nflbet").parts[0] == "sim":
            continue
        assert not _imports_sim(f), f


@pytest.mark.parametrize("src", ["from . import sim", "from ..sim import lab", "from nflbet import sim",
                                 "import nflbet.sim.lab", "from .sim.lab import run"])
def test_import_detector_catches_every_form(tmp_path, src):
    f = tmp_path / "m.py"; f.write_text(src + "\n")
    assert _imports_sim(f)


def test_run_refuses_live_folder():
    with pytest.raises(ValueError, match="live folder"):
        L.run(ROOT / "data" / "sim_should_not_exist", seed=1, n_seasons=2)
    assert not (ROOT / "data" / "sim_should_not_exist").exists()


def test_run_leaves_repository_untouched(tmp_path):
    import subprocess
    before = subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=ROOT, capture_output=True,
                            text=True).stdout
    L.run(tmp_path / "iso", seed=2, n_seasons=2)
    after = subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=ROOT, capture_output=True,
                           text=True).stdout
    assert before == after


def test_outputs_contain_no_real_team_codes(run):
    import re
    from nflbet.models.team_strength import TEAMS
    out, _ = run
    pat = re.compile(r"(?<![A-Za-z])(" + "|".join(TEAMS) + r")(?![A-Za-z])")
    for name in ("predictions.csv", "settled_tickets.csv", "tickets.jsonl", "evaluation.json"):
        hits = pat.findall((out / name).read_text())
        assert not hits, (name, hits[:5])


@pytest.mark.parametrize("bad", ["data/sim", "reports", "config/x"])
def test_output_refuses_live_folders(bad):
    with pytest.raises(ValueError, match="live folder"):
        L.safe_out(ROOT / bad)


def test_vault_refuses_early_reveal():
    v = L.Vault({"g": {"home_score": 1}})
    t = pd.Timestamp("2041-01-01", tz="UTC")
    with pytest.raises(LeakageError):
        v.reveal("g", t, t + pd.Timedelta(minutes=1))
    assert v.reveal("g", t, t) == {"home_score": 1} and v.verify()


def test_end_to_end_chronology_and_outputs(run):
    out, s = run
    assert s["fictional"] and s["vault_verified"]
    commit = json.loads((out / "commitment.json").read_text())
    assert commit["vault_sha256"] == s["vault_sha256"] and commit["rule"] == L.RULE
    prev = "genesis"
    for line in (out / "tickets.jsonl").read_text().splitlines():
        rec = json.loads(line)
        assert rec["prev"] == prev and rec["revealed_before_write"] == []
        body = {k: v for k, v in rec.items() if k != "sha256"}
        assert L.sha(body) == rec["sha256"]          # hash chain intact: tickets not edited after the fact
        prev = rec["sha256"]
        assert rec["season"] > 1                       # warm-up season produces no tickets
    pr = pd.read_csv(out / "predictions.csv")
    pg = pr.merge(pd.read_csv(out / "settled_tickets.csv")[["game_id"]].drop_duplicates(), on="game_id")
    assert set(pr.market) == {"moneyline", "passing_yards"} and pr.model_p.between(0, 1).all()
    assert set(s) >= {"development", "held_out"} and len(pg) > 0


def test_settlement_math():
    res = pd.DataFrame([{"game_id": "g", "home_score": 20, "away_score": 17}]).set_index("game_id")
    win = L.settle({"game_id": "g", "market": "moneyline", "side": "home", "price": 150}, res, {})
    loss = L.settle({"game_id": "g", "market": "moneyline", "side": "away", "price": -200}, res, {})
    over = L.settle({"game_id": "g", "market": "passing_yards", "player_id": "q", "side": "over", "line": 250.5,
                     "price": -110}, res, {("g", "q"): 251})
    assert (win["result"], win["pnl"]) == ("win", 1.5) and (loss["result"], loss["pnl"]) == ("loss", -1.0)
    assert over["result"] == "win" and abs(over["pnl"] - 100 / 110) < 1e-9


def test_deterministic(tmp_path):
    a = L.run(tmp_path / "a", seed=5, n_seasons=2)
    b = L.run(tmp_path / "b", seed=5, n_seasons=2)
    assert a == b
