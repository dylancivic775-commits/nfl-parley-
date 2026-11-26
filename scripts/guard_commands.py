#!/usr/bin/env python3
"""PreToolUse hook for Bash: blocks commands that spend paid API credits, publish to main, merge, or expose secrets.

Applies to the main session AND every subagent (implementer, reviewer). Exit 2 blocks the command and tells the agent
why; exit 0 allows it. It cannot be bypassed by an agent's instructions, only by the user editing settings.

Blocked:
* MoneyLine / Odds API pulls: nflbet CLI ``rundown`` (unless --no-pull or --dry-run), ``ingest-odds``,
  ``pull-history``, ``autopilot``; direct calls to mlapi.bet / the-odds-api.com.
* ``git push`` to main/master, ``git push --force``, ``gh pr merge``, ``git merge`` while on main.
* Printing secret files (.env, *secrets*.toml).
Budget: the user can allow paid calls for one command by prefixing it with ``REVIEW_BUDGET_OK=1`` AFTER approving the
stated cost in chat; agents are instructed never to add it themselves.
"""
import json
import re
import subprocess
import sys

RULES = [
    (r"nflbet\.cli\b[^|;&]*\brundown\b(?![^|;&]*--(no-pull|dry-run))", "rundown pulls MoneyLine odds (paid credits)"),
    (r"nflbet\.cli\b[^|;&]*\b(ingest-odds|pull-history|autopilot)\b", "this command spends MoneyLine credits"),
    (r"(mlapi\.bet|the-odds-api\.com)", "direct paid odds API call"),
    (r"\bgit\s+push\b[^|;&]*\b(main|master)\b", "pushing to main requires the user's approval"),
    (r"\bgit\s+push\b[^|;&]*(--force\b|\s-f\b)", "force-push is not allowed"),
    (r"\bgh\s+pr\s+merge\b", "merging PRs requires the user's approval"),
    (r"\b(cat|less|more|head|tail|type)\b[^|;&]*(\.env\b|secrets?\.toml)", "would print a secrets file"),
    (r"(^|[;&|]\s*)(printenv|env|set|export\s+-p|declare\s+-x)\s*($|[;&|>])", "would dump environment variables (secrets)"),
    (r"\$\{?(ANTHROPIC_API_KEY|CLAUDE_CODE_OAUTH_TOKEN|GH_TOKEN|GITHUB_TOKEN|ODDS_API_KEY|THE_ODDS_API_KEY|MONEYLINE_API_KEY|SPORTRADAR_API_KEY|DISCORD_WEBHOOK)", "would expose a credential variable"),
    (r"/proc/[^ ]*/environ", "would read process environment (secrets)"),
]


def check(command: str, branch: str = "") -> str:
    if "REVIEW_BUDGET_OK=1" in command and re.search(r"(rundown|ingest-odds|pull-history|mlapi|the-odds-api)", command):
        return ""
    for pat, why in RULES:
        if re.search(pat, command):
            return why
    if re.search(r"\bgit\s+merge\b", command) and branch in ("main", "master"):
        return "merging into main requires the user's approval"
    return ""


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    cmd = (data.get("tool_input") or {}).get("command", "")
    try:
        branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True,
                                timeout=10).stdout.strip()
    except Exception:
        branch = ""
    why = check(cmd, branch)
    if why:
        print(f"Blocked by repository guard: {why}. Ask the user (with the cost) instead.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
