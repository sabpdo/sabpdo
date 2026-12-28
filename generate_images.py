#!/usr/bin/env python3
"""Generate GitHub profile stat cards as self-hosted SVGs.

Replaces the old jstrieb/github-stats setup (which needed a personal access
token) and the external streak-stats service. Uses only the standard library
and, when available, the workflow's built-in GITHUB_TOKEN. No PAT required.

Writes:
  generated/overview.svg   - repos, stars, followers, contributions
  generated/languages.svg  - top languages by bytes across owned repos
  generated/streak.svg     - current/longest contribution streak (last year)
"""

import json
import os
import re
import urllib.request
from datetime import date, timedelta
from html import escape

USER = os.environ.get("GITHUB_USER", "sabpdo")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("ACCESS_TOKEN")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "generated")

LANG_COLORS = {
    "Python": "#3572A5", "TypeScript": "#3178c6", "JavaScript": "#f1e05a",
    "Java": "#b07219", "C++": "#f34b7d", "C": "#555555", "CSS": "#663399",
    "HTML": "#e34c26", "Swift": "#F05138", "Hack": "#878787",
    "Jupyter Notebook": "#DA5B0B", "Shell": "#89e051", "Go": "#00ADD8",
    "Rust": "#dea584", "PHP": "#4F5D95", "Ruby": "#701516",
    "Kotlin": "#A97BFF", "Dart": "#00B4AB", "C#": "#178600",
}


def fetch(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": "sabpdo-profile-stats",
        "Accept": "application/vnd.github+json",
        **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}),
        **(headers or {}),
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_json(url):
    return json.loads(fetch(url))


def graphql(query):
    body = json.dumps({"query": query}).encode()
    out = json.loads(fetch("https://api.github.com/graphql", data=body,
                           headers={"Content-Type": "application/json"}))
    if out.get("errors"):
        raise RuntimeError(out["errors"][0].get("message", "graphql error"))
    return out["data"]


def contribution_days():
    """Return (total_last_year, [(date, count), ...]) sorted by date."""
    if TOKEN:
        try:
            data = graphql(
                'query { user(login: "%s") { contributionsCollection {'
                " contributionCalendar { totalContributions weeks {"
                " contributionDays { date contributionCount } } } } } }" % USER)
            cal = data["user"]["contributionsCollection"]["contributionCalendar"]
            days = [(date.fromisoformat(d["date"]), d["contributionCount"])
                    for w in cal["weeks"] for d in w["contributionDays"]]
            return cal["totalContributions"], sorted(days)
        except Exception as exc:  # fall through to public page
            print(f"GraphQL contributions failed ({exc}); using public page")
    # Public fallback: parse the contributions calendar page.
    html = fetch(f"https://github.com/users/{USER}/contributions")
    total_match = re.search(r"([\d,]+)\s+contributions?\s+in the last year", html)
    total = int(total_match.group(1).replace(",", "")) if total_match else 0
    days = []
    for m in re.finditer(r'data-date="([\d-]+)"[^>]*data-level="(\d)"', html):
        days.append((date.fromisoformat(m.group(1)), int(m.group(2))))
    # data-level > 0 means at least one contribution that day.
    return total, sorted(set(days))


def streaks(days):
    active = {d for d, c in days if c > 0}
    longest = run = 0
    prev = None
    for d in sorted(active):
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        longest = max(longest, run)
        prev = d
    today = date.today()
    cursor = today if today in active else today - timedelta(days=1)
    current = 0
    while cursor in active:
        current += 1
        cursor -= timedelta(days=1)
    return current, longest


def card(width, height, title, body):
    return f'''<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{escape(title)}">
<style>
  .bg {{ fill: #ffffff; stroke: #d8dee4; }}
  .title {{ font: 600 15px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: #1f6f43; }}
  .label {{ font: 12px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: #57606a; }}
  .value {{ font: 600 12px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: #1f2328; }}
  .big {{ font: 700 30px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: #1f2328; }}
  @media (prefers-color-scheme: dark) {{
    .bg {{ fill: #0d1117; stroke: #30363d; }}
    .title {{ fill: #3fb950; }}
    .label {{ fill: #8b949e; }}
    .value, .big {{ fill: #e6edf3; }}
  }}
</style>
<rect class="bg" x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8"/>
<text class="title" x="20" y="32">{escape(title)}</text>
{body}
</svg>
'''


def write(name, content):
    with open(os.path.join(OUT, name), "w") as fh:
        fh.write(content)
    print(f"wrote generated/{name}")


def main():
    user = fetch_json(f"https://api.github.com/users/{USER}")
    repos, page = [], 1
    while True:
        batch = fetch_json(
            f"https://api.github.com/users/{USER}/repos?per_page=100&type=owner&page={page}")
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    owned = [r for r in repos if not r.get("fork")]
    stars = sum(r.get("stargazers_count", 0) for r in owned)

    lang_bytes = {}
    for repo in owned:
        try:
            for lang, count in fetch_json(repo["languages_url"]).items():
                lang_bytes[lang] = lang_bytes.get(lang, 0) + count
        except Exception as exc:
            print(f"languages failed for {repo['name']}: {exc}")
    total_bytes = sum(lang_bytes.values()) or 1
    top_langs = sorted(lang_bytes.items(), key=lambda kv: -kv[1])[:6]

    total_contrib, days = contribution_days()
    current, longest = streaks(days)

    os.makedirs(OUT, exist_ok=True)

    rows = [
        ("Public repositories", user.get("public_repos", len(owned))),
        ("Total stars earned", stars),
        ("Followers", user.get("followers", 0)),
        ("Contributions (last year)", total_contrib),
        ("Current streak", f"{current} day{'s' if current != 1 else ''}"),
        ("Longest streak (last year)", f"{longest} day{'s' if longest != 1 else ''}"),
    ]
    body = "\n".join(
        f'<text class="label" x="20" y="{62 + i * 24}">{escape(label)}</text>'
        f'<text class="value" x="340" y="{62 + i * 24}" text-anchor="end">{escape(str(value))}</text>'
        for i, (label, value) in enumerate(rows))
    write("overview.svg", card(360, 210, "Sabrina Do's GitHub Statistics", body))

    x, bar = 20.0, []
    for lang, count in top_langs:
        w = 320 * count / total_bytes
        if w > 0.5:
            bar.append(f'<rect x="{x:.1f}" y="50" width="{w:.1f}" height="9" '
                       f'fill="{LANG_COLORS.get(lang, "#8b949e")}"/>')
        x += w
    legend = []
    for i, (lang, count) in enumerate(top_langs):
        lx, ly = 20 + (i % 2) * 165, 88 + (i // 2) * 26
        pct = 100 * count / total_bytes
        legend.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="5" fill="{LANG_COLORS.get(lang, "#8b949e")}"/>'
            f'<text class="label" x="{lx + 16}" y="{ly}">{escape(lang)} '
            f'<tspan class="value">{pct:.1f}%</tspan></text>')
    body = "\n".join(bar + legend)
    write("languages.svg", card(360, 180, "Most Used Languages", body))

    body = f'''<text class="big" x="90" y="92" text-anchor="middle">{current}</text>
<text class="label" x="90" y="114" text-anchor="middle">Current streak (days)</text>
<line x1="180" y1="52" x2="180" y2="128" stroke="#d8dee4"/>
<text class="big" x="270" y="92" text-anchor="middle">{longest}</text>
<text class="label" x="270" y="114" text-anchor="middle">Longest streak (days)</text>
<text class="label" x="180" y="152" text-anchor="middle">{total_contrib} contributions in the last year</text>'''
    write("streak.svg", card(360, 170, "Contribution Streak", body))

    print(f"repos={len(owned)} stars={stars} followers={user.get('followers')} "
          f"contributions={total_contrib} streak={current}/{longest} "
          f"langs={[l for l, _ in top_langs]}")


if __name__ == "__main__":
    main()
