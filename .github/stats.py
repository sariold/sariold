"""Refresh @sariold's aggregate stats using only public GitHub API endpoints."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import os

OWNER = "sariold"
ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc


def query(path):
    headers = {"Accept":"application/vnd.github+json", "User-Agent":"sariolfetch"}
    if os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    page = 1
    while True:
        sep = "&" if "?" in path else "?"
        url = f"https://api.github.com/{path}{sep}per_page=100&page={page}"
        try:
            with urlopen(Request(url, headers=headers), timeout=30) as response:
                data = json.load(response)
                more = 'rel="next"' in response.headers.get("Link", "")
        except HTTPError as error:
            if error.code == 409 and "/commits?" in path and b"empty" in error.read().lower():
                return
            raise
        if not isinstance(data, list):
            raise ValueError("Expected a list from GitHub")
        yield from data
        if not more:
            return
        page += 1


def stamp(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def collect(now):
    since = now - timedelta(days=30)
    repos = [r for r in query(f"users/{OWNER}/repos?type=owner")
             if r["owner"]["login"] == OWNER and r["visibility"] == "public"
             and not r["private"] and not r["fork"]]
    if not repos:
        raise RuntimeError("No public repos returned")
    commits, events = {}, {}
    capped = False
    for repo in repos:
        base = f"repos/{OWNER}/{repo['name']}"
        for c in query(base + "/commits?author=" + OWNER):
            commits[c["sha"]] = stamp(c["commit"]["committer"]["date"])
        feed = list(query(base + "/events"))
        if len(feed) >= 300 and min(stamp(e["created_at"]) for e in feed) > since:
            capped = True
        for e in feed:
            if e["public"] and e["actor"]["login"] == OWNER and since <= stamp(e["created_at"]) <= now:
                events[e["id"]] = e
    daily = [0] * 30
    for dt in commits.values():
        if since <= dt <= now:
            daily[max(0,29 - (now-dt).days)] += 1
    return dict(repos=len(repos), stars=sum(r["stargazers_count"] for r in repos),
                forks=sum(r["forks_count"] for r in repos), commits=len(commits),
                daily=daily, pushes=sum(e["type"] == "PushEvent" for e in events.values()),
                prs=sum(e["type"] == "PullRequestEvent" and e["payload"]["action"] == "opened"
                        for e in events.values()),
                capped=capped, updated=now.strftime("%Y-%m-%d %H:%M UTC"))


def render(s):
    """All counts are aggregates. No commit messages or repository names go in the image."""
    days = s["daily"]
    recent = sum(days)
    peak = max(max(days), 1)
    note = "Available events (minimum counts)" if s["capped"] else "Last 30 days"
    bars = []
    for i, count in enumerate(days):
        h = max(4, round(count * 69 / peak))
        fill = "#60f7c8" if count else "#31505e"
        bars.append(f'<rect x="{34+24*i}" y="{342-h}" width="16" height="{h}" rx="2" fill="{fill}"/>')
    values = []
    for x, key, value, color in [
        (34, 'COMMITS', recent, '#63ffce'),
        (283, 'PUSHES', s["pushes"], '#6bd5ff'),
        (533, 'PRs OPENED', s["prs"], '#ffbf66')
    ]:
        suffix = "+" if s["capped"] and key != "COMMITS" else ""
        values.append(f'<text x="{x}" y="183" font-size="22" fill="#b6cdd7">{key}</text>')
        values.append(f'<text x="{x}" y="238" font-size="52" font-weight="bold" fill="{color}">{value:,}{suffix}</text>')
    warning = '<text x="747" y="137" text-anchor="end" fill="#ffbf66" font-size="19">Pushes and PRs are minimum counts</text>' if s['capped'] else ''
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="780" height="464" viewBox="0 0 780 464" role="img" aria-labelledby="title desc">
<title id="title">@sariold · GitHub activity</title>
<desc id="desc">{s["commits"]} authored commits on default branches in {s["repos"]} owned public repositories, {s["stars"]} stars, {s["forks"]} forks. Last 30 days: {recent} commits. {note}: {s["pushes"]} push events and {s["prs"]} pull requests opened. Updated {s["updated"]}.</desc>
<rect width="780" height="464" rx="12" fill="#081118"/>
<g font-family="Menlo,Consolas,monospace" fill="#e2f3f5">
<text x="34" y="45" fill="#63ffce" font-size="25" font-weight="bold">@sariold</text>
<text x="747" y="45" text-anchor="end" font-size="20" fill="#a8c2cd">{s["updated"]}</text>
<text x="34" y="88" font-size="22">{s["repos"]} repos · {s["commits"]:,} commits · {s["stars"]} stars · {s["forks"]} forks</text>
<path d="M34 108H746M34 402H746" stroke="#25434f" stroke-width="2"/>
<text x="34" y="138" font-size="20" fill="#91b2c1">LAST 30 DAYS</text>{warning}
{''.join(values)}
<path d="M34 273H746M34 307H746" stroke="#1d3844" stroke-dasharray="4 6"/>
{''.join(bars)}
<g font-size="20" fill="#a8c2cd">
<text x="34" y="378">30d ago</text><text x="390" y="378" text-anchor="middle" fill="#63ffce">commits / day</text><text x="746" y="378" text-anchor="end">now</text>
<text x="34" y="439">Public repos · My default-branch commits</text>
</g>
</g>
</svg>
'''


if __name__ == "__main__":
    try:
        stats = collect(datetime.now(UTC))
        output = ROOT / "assets" / "stats.svg"
        temp = output.with_suffix(".tmp")
        temp.write_text(render(stats), encoding="utf-8")
        temp.replace(output)
    except Exception:
        raise SystemExit("No update. Check read access and API availability.") from None
