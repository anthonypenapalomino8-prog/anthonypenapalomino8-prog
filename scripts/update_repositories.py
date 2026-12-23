#!/usr/bin/env python3
"""Regenerate the project cards, stats and activity graph of a GitHub profile.

Standard library only. Everything is rendered in memory first, so an API error
never leaves the profile half-updated.
"""
import datetime as dt
import hashlib
import html
import json
import os
import re
import sys
import textwrap
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER = os.environ.get("PROFILE_USER", "anthonypenapalomino8-prog")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
API = "https://api.github.com"
README = ROOT / "README.md"
CONFIG = ROOT / "scripts" / "projects.json"
OUT = ROOT / "assets" / "generated"

BG, BORDER, TITLE, TEXT, MUTED, CYAN, BLUE = (
    "#07111f", "#17324f", "#f1f7ff", "#b4c6dc", "#7891ad", "#22d3ee", "#2f81f7")
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"


def request(url, payload=None, attempts=3):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-updater",
               "X-GitHub-Api-Version": "2022-11-28"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    body = json.dumps(payload).encode() if payload else None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as res:
                return json.load(res)
        except urllib.error.HTTPError as err:
            if err.code < 500 or attempt == attempts:
                raise RuntimeError(f"GitHub API {err.code} on {url}: {err.read()[:300]!r}") from err
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            if attempt == attempts:
                raise RuntimeError(f"GitHub API unreachable ({url}): {err}") from err
        time.sleep(2 * attempt)


def fetch_repos():
    repos, page = [], 1
    while True:
        batch = request(f"{API}/users/{USER}/repos?type=owner&per_page=100&page={page}")
        if not isinstance(batch, list):
            raise RuntimeError(f"Unexpected API response: {batch}")
        repos.extend(batch)
        if len(batch) < 100:
            return repos
        page += 1


def select(repos, config):
    hidden = {n.lower() for n in config.get("hidden", [])} | {USER.lower()}
    unique = {r["id"]: r for r in repos}.values()  # pagination can repeat entries
    return [r for r in unique
            if not r.get("private") and not r.get("fork")
            and r["name"].lower() not in hidden
            and (r.get("size", 0) > 0 or r.get("language"))]  # skip empty repositories


def rank(repos, config):
    """Pinned (projects.json) first, then stars, then most recent push."""
    pinned = [n.lower() for n in config.get("featured", [])]
    ordered = sorted(repos, key=lambda r: r.get("pushed_at") or "", reverse=True)
    ordered.sort(key=lambda r: r.get("stargazers_count", 0), reverse=True)
    ordered.sort(key=lambda r: pinned.index(r["name"].lower())
                 if r["name"].lower() in pinned else len(pinned))
    limit = config.get("featured_limit", 3)
    return ordered[:limit], ordered[limit:]


def describe(repo, config):
    custom = config.get("descriptions", {}).get(repo["name"])
    return " ".join((custom or repo.get("description") or "No description provided yet.").split())


def clip(text, size):
    return text if len(text) <= size else text[: size - 1].rstrip() + "…"


def esc(text):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(text))
    return html.escape(text, quote=True)


def txt(x, y, value, size=16, fill=TEXT, weight=400, anchor="start"):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{esc(value)}</text>')


def svg(width, height, label, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}" role="img" aria-label="{esc(label)}" '
            f'font-family="{FONT}">\n<rect x="1" y="1" width="{width-2}" height="{height-2}" '
            f'rx="14" fill="{BG}" stroke="{BORDER}" stroke-width="2"/>\n{body}\n</svg>\n')


def project_card(repo, config):
    name, desc = repo["name"], describe(repo, config)
    lines = textwrap.wrap(desc, 62)
    if len(lines) > 3:
        lines = lines[:2] + [clip(" ".join(lines[2:]), 62)]
    body = [f'<rect x="28" y="30" width="5" height="28" rx="2" fill="{CYAN}"/>',
            txt(46, 53, clip(name, 40), 25, TITLE, 700)]
    body += [txt(28, 94 + i * 25, line, 17) for i, line in enumerate(lines)]
    body += [f'<circle cx="34" cy="187" r="6" fill="{BLUE}"/>',
             txt(48, 193, repo.get("language") or "Not specified", 15, MUTED),
             txt(572, 193, f'★ {repo.get("stargazers_count", 0)}', 15, MUTED, anchor="end")]
    return svg(600, 220, f"{name}: {desc}", "\n".join(body))


def render_projects(repos, config):
    """Return (markdown, {filename: svg})."""
    if not repos:
        return "<p align=\"center\"><em>New public projects will appear here.</em></p>", {}
    featured, others = rank(repos, config)
    files, parts = {}, ["<p align=\"center\">"]
    for repo in featured:
        card = project_card(repo, config)
        slug = re.sub(r"[^a-z0-9._-]+", "-", repo["name"].lower())
        name = f"project-{slug}.svg"
        files[name] = card
        version = hashlib.sha1(card.encode()).hexdigest()[:8]  # busts GitHub's image cache
        alt = f'{repo["name"]}: {describe(repo, config)}'
        parts.append(f'  <a href="{esc(repo["html_url"])}"><img src="assets/generated/{name}?v={version}" '
                     f'width="420" alt="{esc(alt)}"></a>')
    parts.append("</p>")
    if others:
        parts += ["", "<details>", f"<summary><b>More projects ({len(others)})</b></summary>", "<ul>"]
        for r in others:
            parts.append(f'<li><a href="{esc(r["html_url"])}"><b>{esc(r["name"])}</b></a>: '
                         f'{esc(clip(describe(r, config), 160))} '
                         f'<sub>{esc(r.get("language") or "Not specified")}, ★ {r.get("stargazers_count", 0)}</sub></li>')
        parts += ["</ul>", "</details>"]
    return "\n".join(parts), files


def stats_card(profile, repos):
    totals = {}
    for repo in repos:
        for lang, size in request(f"{API}/repos/{USER}/{repo['name']}/languages").items():
            totals[lang] = totals.get(lang, 0) + size
    figures = [("Public projects", len(repos)),
               ("Stars earned", sum(r.get("stargazers_count", 0) for r in repos)),
               ("Followers", profile.get("followers", 0))]
    body = []
    for i, (label, value) in enumerate(figures):
        x = 140 + i * 260
        body += [txt(x, 70, value, 38, TITLE, 700, "middle"), txt(x, 98, label, 15, MUTED, anchor="middle")]
    body.append(txt(30, 145, "Languages by code size", 17, TITLE, 600))
    top = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:5]
    total = sum(totals.values())
    colors = [CYAN, BLUE, "#7dd3fc", "#1d4ed8", "#0e7490"]
    for i, (lang, size) in enumerate(top):
        y, pct = 178 + i * 32, 100 * size / total
        body += [txt(30, y, clip(lang, 18), 15),
                 f'<rect x="190" y="{y-11}" width="490" height="10" rx="5" fill="{BORDER}"/>',
                 f'<rect x="190" y="{y-11}" width="{max(4, 4.9*pct):.1f}" height="10" rx="5" fill="{colors[i]}"/>',
                 txt(770, y, f"{pct:.1f}%", 15, MUTED, anchor="end")]
    if not top:
        body.append(txt(30, 178, "No language data yet.", 15, MUTED))
    label = ", ".join(f"{k} {v}" for k, v in figures)
    return svg(800, 180 + max(1, len(top)) * 32, f"Repository statistics. {label}", "\n".join(body))


def streaks(days):
    longest = run = 0
    for _, count in days:
        run = run + 1 if count else 0
        longest = max(longest, run)
    # A day without contributions yet (today) does not break the current streak.
    tail = days[:-1] if days and not days[-1][1] else days
    current = 0
    for _, count in reversed(tail):
        if not count:
            break
        current += 1
    return current, longest


def activity_card():
    query = """query($login:String!){user(login:$login){contributionsCollection{
      contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}}}}"""
    data = request(f"{API}/graphql", {"query": query, "variables": {"login": USER}})
    if data.get("errors") or not data.get("data", {}).get("user"):
        raise RuntimeError(f"GraphQL error: {data.get('errors')}")
    cal = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    weeks = [[(d["date"], d["contributionCount"]) for d in w["contributionDays"]] for w in cal["weeks"]]
    days = [d for w in weeks for d in w]
    current, longest = streaks(days)
    body = []
    for x, value, label in ((140, cal["totalContributions"], "Contributions, past year"),
                            (400, current, "Current streak (days)"),
                            (660, longest, "Longest streak this year")):
        body += [txt(x, 62, value, 34, CYAN, 700, "middle"), txt(x, 88, label, 14, MUTED, anchor="middle")]
    sums = [sum(c for _, c in w) for w in weeks] or [0]
    peak = max(sums) or 1
    step = 740 / max(1, len(sums) - 1)
    points = " ".join(f"{30+i*step:.1f},{230-110*v/peak:.1f}" for i, v in enumerate(sums))
    body += [f'<polygon points="30,230 {points} {30+step*(len(sums)-1):.1f},230" fill="{BLUE}" opacity=".18"/>',
             f'<polyline points="{points}" fill="none" stroke="{CYAN}" stroke-width="2.5" stroke-linejoin="round"/>',
             txt(30, 258, "Weekly contributions over the past year", 13, MUTED),
             txt(770, 258, f"Peak week: {max(sums)}", 13, MUTED, anchor="end")]
    return svg(800, 280, f'{cal["totalContributions"]} contributions in the past year', "\n".join(body))


def replace_block(text, name, content):
    start, end = f"<!-- {name}:START -->", f"<!-- {name}:END -->"
    if text.count(start) != 1 or text.count(end) != 1 or text.index(start) > text.index(end):
        raise RuntimeError(f"README.md needs exactly one {start} ... {end} pair")
    head, rest = text.split(start)
    return f"{head}{start}\n{content}\n{end}{rest.split(end)[1]}"


def write_if_changed(path, content):
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")
        print(f"updated {path.relative_to(ROOT)}")


def main():
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    repos = select(fetch_repos(), config)
    markdown, files = render_projects(repos, config)
    readme = replace_block(README.read_text(encoding="utf-8"), "PROJECTS", markdown)
    files["stats.svg"] = stats_card(request(f"{API}/users/{USER}"), repos)
    if TOKEN:
        try:
            files["activity.svg"] = activity_card()
        except RuntimeError as err:  # keep the previous graph
            print(f"::warning::{err}")
    else:
        print("::warning::GITHUB_TOKEN not set; activity graph skipped")
    OUT.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        write_if_changed(OUT / name, content)
    for old in OUT.glob("project-*.svg"):
        if old.name not in files:
            old.unlink()
    write_if_changed(README, readme)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError) as error:
        sys.exit(f"::error::{error}")
