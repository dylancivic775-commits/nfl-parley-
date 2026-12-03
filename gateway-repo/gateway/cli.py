"""Gateway repo CLI (workflow use): ``actions-run`` and ``code-hash``. Run as ``python -m gateway.cli``."""
import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HASH_FILES = ["config/moneyline_authorization.toml", ".github/workflows/moneyline-gateway.yml", "requirements.txt"]


def code_files(root: Path = ROOT):
    files = [root / f for f in HASH_FILES]
    files += [p for p in (root / "gateway").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def code_hash(root: Path = ROOT) -> str:
    """sha256 over the sorted file list (CRLF normalised). Optional integrity check: the repo itself is the control."""
    h = hashlib.sha256()
    for p in code_files(root):
        data = p.read_bytes().replace(b"\r\n", b"\n")        # a missing file raises: fail closed
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + str(len(data)).encode() + b"\0" + data + b"\0")
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("code-hash")
    p = sub.add_parser("actions-run")
    p.add_argument("--game", required=True); p.add_argument("--request-id", required=True)
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--expand-reason", default="")
    p.add_argument("--mode", default="rundown"); p.add_argument("--event-id", default="")
    p.add_argument("--ledger-dir", default="ledger"); p.add_argument("--precheck", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "code-hash":
        print(code_hash())
        return 0
    from . import runner
    return runner.run(a.game, a.request_id, a.dry_run, a.ledger_dir, a.mode, a.expand_reason, a.event_id, precheck=a.precheck)


if __name__ == "__main__":
    sys.exit(main())
