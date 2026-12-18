#!/usr/bin/env python3
"""
Generates dark and light GitHub Analytics SVG dashboards using GitHub's GraphQL API.
Uses only Python's standard library for fast, zero-dependency execution in GitHub Actions.
"""

import datetime as dt
import html
import json
import os
import urllib.request
from collections import Counter, OrderedDict


GRAPHQL_URL = "https://api.github.com/graphql"

LANG_COLORS_FALLBACK = {
    "Dart": "#00B4AB",
    "TypeScript": "#3178C6",
    "Python": "#3572A5",
    "JavaScript": "#F1E05A",
    "SQL": "#e38c00",
}

MONTH_ABBR = [
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


def graphql_request(token: str, query: str, variables: dict) -> dict:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "ImDaviMarques-Profile-Analytics-Generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if "errors" in body:
        raise RuntimeError(f"GraphQL error: {body['errors']}")
    return body["data"]


def fetch_profile_metrics(token: str, login: str) -> dict:
    base_query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        repositories(first: 100, privacy: PUBLIC, ownerAffiliations: OWNER, isFork: false) {
          totalCount
          nodes {
            name
            primaryLanguage {
              name
              color
            }
          }
        }
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    data = graphql_request(token, base_query, {"login": login})["user"]
    created_year = int(data["createdAt"][:4])
    now_utc = dt.datetime.now(dt.timezone.utc)
    current_year = now_utc.year

    # Collect full day-by-day history from created_year..current_year for all-time total & streaks
    year_query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    all_days_map = {}
    all_time_total = 0
    for yr in range(created_year, current_year + 1):
        start_iso = f"{yr}-01-01T00:00:00Z"
        end_iso = (
            now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            if yr == current_year
            else f"{yr}-12-31T23:59:59Z"
        )
        y_cal = graphql_request(
            token, year_query, {"login": login, "from": start_iso, "to": end_iso}
        )["user"]["contributionsCollection"]["contributionCalendar"]
        all_time_total += int(y_cal["totalContributions"])
        for wk in y_cal["weeks"]:
            for day in wk["contributionDays"]:
                all_days_map[day["date"]] = int(day["contributionCount"])

    # Rolling 12-month calendar
    rolling_cal = data["contributionsCollection"]["contributionCalendar"]
    rolling_total = int(rolling_cal["totalContributions"])
    rolling_days = []
    for wk in rolling_cal["weeks"]:
        for day in wk["contributionDays"]:
            rolling_days.append((day["date"], int(day["contributionCount"])))
            all_days_map.setdefault(day["date"], int(day["contributionCount"]))

    active_days_12m = sum(1 for _, c in rolling_days if c > 0)

    # Calculate all-time longest streak & current streak
    sorted_all_days = sorted(all_days_map.items(), key=lambda x: x[0])
    longest_streak = 0
    running = 0
    for _, count in sorted_all_days:
        if count > 0:
            running += 1
            if running > longest_streak:
                longest_streak = running
        else:
            running = 0

    today_str = now_utc.strftime("%Y-%m-%d")
    yesterday_str = (now_utc - dt.timedelta(days=1)).strftime("%Y-%m-%d")
    filtered_up_to_today = [(d, c) for d, c in sorted_all_days if d <= today_str]

    current_streak = 0
    if filtered_up_to_today:
        idx = len(filtered_up_to_today) - 1
        # If today has 0 so far, allow streak continuing from yesterday
        if (
            filtered_up_to_today[idx][0] == today_str
            and filtered_up_to_today[idx][1] == 0
        ):
            idx -= 1
        while idx >= 0 and filtered_up_to_today[idx][1] > 0:
            current_streak += 1
            idx -= 1
        # Ensure it touches today or yesterday
        if current_streak > 0:
            last_active_date = (
                today_str
                if all_days_map.get(today_str, 0) > 0
                else yesterday_str
            )
            if all_days_map.get(last_active_date, 0) == 0:
                current_streak = 0

    # Monthly aggregation for the last 12 months
    monthly = OrderedDict()
    for d_str, count in rolling_days:
        ym = d_str[:7]
        monthly[ym] = monthly.get(ym, 0) + count
    monthly_items = list(monthly.items())[-12:]

    # Public showcase languages breakdown
    lang_counter = Counter()
    lang_colors = dict(LANG_COLORS_FALLBACK)
    repos = data["repositories"]["nodes"]
    public_repo_count = int(data["repositories"]["totalCount"])
    for repo in repos:
        pl = repo.get("primaryLanguage")
        if pl and pl.get("name"):
            lname = pl["name"]
            lang_counter[lname] += 1
            if pl.get("color"):
                lang_colors[lname] = pl["color"]

    total_typed_repos = sum(lang_counter.values())
    languages = []
    for lname, cnt in lang_counter.most_common(5):
        pct = round((cnt / total_typed_repos) * 100) if total_typed_repos else 0
        languages.append(
            {
                "name": lname,
                "count": cnt,
                "percent": pct,
                "color": lang_colors.get(lname, "#2dd4bf"),
            }
        )

    return {
        "rolling_total": max(rolling_total, 0),
        "all_time_total": max(all_time_total, rolling_total),
        "active_days_12m": active_days_12m,
        "longest_streak": longest_streak,
        "current_streak": current_streak,
        "public_repo_count": public_repo_count,
        "monthly_items": monthly_items,
        "languages": languages,
        "updated_date": now_utc.strftime("%Y-%m-%d"),
    }


def render_svg(metrics: dict, dark: bool) -> str:
    if dark:
        bg_start, bg_end = "#0d1117", "#111927"
        card_bg = "#161b22"
        border = "#30363d"
        text_primary = "#f0f6fc"
        text_secondary = "#8b949e"
        text_muted = "#6e7681"
        accent_1 = "#38bdf8"
        accent_2 = "#2dd4bf"
        accent_3 = "#34d399"
        track_bg = "#21262d"
        grid_line = "#21262d"
    else:
        bg_start, bg_end = "#f8fafc", "#f1f5f9"
        card_bg = "#ffffff"
        border = "#cbd5e1"
        text_primary = "#0f172a"
        text_secondary = "#475569"
        text_muted = "#64748b"
        accent_1 = "#0284c7"
        accent_2 = "#0d9488"
        accent_3 = "#059669"
        track_bg = "#e2e8f0"
        grid_line = "#e2e8f0"

    # Build monthly sparkline coordinates inside chart box (x: 42..575, y: 150..242)
    m_items = metrics["monthly_items"] or [("2026-12", 0)]
    max_val = max(max(v for _, v in m_items), 10)
    chart_x0, chart_x1 = 50.0, 582.0
    chart_y0, chart_y1 = 152.0, 238.0
    n_pts = len(m_items)

    pts = []
    for i, (ym, val) in enumerate(m_items):
        x = (
            chart_x0
            if n_pts == 1
            else chart_x0 + (i / (n_pts - 1)) * (chart_x1 - chart_x0)
        )
        ratio = min(val / max_val, 1.0)
        y = chart_y1 - ratio * (chart_y1 - chart_y0)
        m_num = int(ym.split("-")[1])
        pts.append((x, y, MONTH_ABBR[m_num], val))

    polyline_pts = " ".join(f"{x:.1f},{y:.1f}" for x, y, _, _ in pts)
    area_pts = (
        f"{pts[0][0]:.1f},{chart_y1:.1f} "
        + polyline_pts
        + f" {pts[-1][0]:.1f},{chart_y1:.1f}"
    )

    dots_svg = []
    for x, y, m_lbl, val in pts:
        dots_svg.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{accent_2}" stroke="{card_bg}" stroke-width="1.5" />'
        )
        dots_svg.append(
            f'<text x="{x:.1f}" y="258" text-anchor="middle" class="axis-lbl">{html.escape(m_lbl)}</text>'
        )
        if val > 0 and (val == max(v for _, v in m_items) or x == pts[-1][0]):
            dots_svg.append(
                f'<text x="{x:.1f}" y="{max(y - 8, 140):.1f}" text-anchor="middle" class="pt-val">{val}</text>'
            )

    # Language progress bars inside right card (x: 646..956)
    langs = metrics["languages"]
    lang_rows_svg = []
    bar_x = 656
    bar_w = 296
    start_y = 104
    for idx, lang in enumerate(langs[:4]):
        ry = start_y + idx * 44
        fill_w = max(int(bar_w * (lang["percent"] / 100.0)), 10)
        lname = html.escape(lang["name"])
        lcolor = html.escape(lang["color"])
        pct = lang["percent"]
        cnt = lang["count"]
        repo_word = "repo" if cnt == 1 else "repos"
        lang_rows_svg.append(
            f"""
            <g transform="translate(0, {ry})">
              <circle cx="{bar_x + 6}" cy="0" r="5" fill="{lcolor}" />
              <text x="{bar_x + 18}" y="4" class="lang-name">{lname}</text>
              <text x="{bar_x + bar_w}" y="4" text-anchor="end" class="lang-pct">{pct}% ({cnt} {repo_word})</text>
              <rect x="{bar_x}" y="13" width="{bar_w}" height="8" rx="4" fill="{track_bg}" />
              <rect x="{bar_x}" y="13" width="{fill_w}" height="8" rx="4" fill="{lcolor}" />
            </g>
            """
        )

    if not lang_rows_svg:
        lang_rows_svg.append(
            f'<text x="{bar_x}" y="140" class="axis-lbl">Indexing repositories...</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 284" width="100%" height="284" role="img" aria-label="GitHub Analytics Dashboard for ImDaviMarques">
  <defs>
    <linearGradient id="outerBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{bg_start}" />
      <stop offset="100%" stop-color="{bg_end}" />
    </linearGradient>
    <linearGradient id="lineGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{accent_1}" />
      <stop offset="50%" stop-color="{accent_2}" />
      <stop offset="100%" stop-color="{accent_3}" />
    </linearGradient>
    <linearGradient id="areaGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{accent_2}" stop-opacity="0.32" />
      <stop offset="100%" stop-color="{accent_2}" stop-opacity="0.0" />
    </linearGradient>
    <style>
      .card-title {{
        font: 700 14px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        fill: {text_primary};
        letter-spacing: 0.3px;
      }}
      .kpi-val {{
        font: 800 26px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        fill: {text_primary};
      }}
      .kpi-accent {{
        font: 800 26px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        fill: url(#lineGrad);
      }}
      .kpi-lbl {{
        font: 500 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        fill: {text_secondary};
      }}
      .axis-lbl {{
        font: 500 10.5px 'SFMono-Regular', Consolas, monospace;
        fill: {text_muted};
      }}
      .pt-val {{
        font: 700 10.5px 'SFMono-Regular', Consolas, monospace;
        fill: {accent_3};
      }}
      .lang-name {{
        font: 600 13px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        fill: {text_primary};
      }}
      .lang-pct {{
        font: 600 12px 'SFMono-Regular', Consolas, monospace;
        fill: {text_secondary};
      }}
    </style>
  </defs>

  <!-- Outer Frame -->
  <rect width="1000" height="284" rx="16" fill="url(#outerBg)" />
  <rect x="0.75" y="0.75" width="998.5" height="282.5" rx="15.25" fill="none" stroke="{border}" stroke-width="1.5" />

  <!-- LEFT CARD: Contributions & Monthly Activity -->
  <rect x="20" y="18" width="596" height="248" rx="12" fill="{card_bg}" stroke="{border}" stroke-width="1" />
  <text x="42" y="46" class="card-title">CONTRIBUTION ACTIVITY &amp; STREAKS  •  ATIVIDADE &amp; CONSTÂNCIA</text>

  <!-- 4 KPI Metrics -->
  <g transform="translate(42, 82)">
    <text x="0" y="0" class="kpi-accent">{metrics["rolling_total"]}</text>
    <text x="0" y="18" class="kpi-lbl">Last 12 Months</text>
  </g>
  <g transform="translate(182, 82)">
    <text x="0" y="0" class="kpi-val">{metrics["all_time_total"]}</text>
    <text x="0" y="18" class="kpi-lbl">Total Contributions</text>
  </g>
  <g transform="translate(332, 82)">
    <text x="0" y="0" class="kpi-val">{metrics["active_days_12m"]}d</text>
    <text x="0" y="18" class="kpi-lbl">Active Days (12m)</text>
  </g>
  <g transform="translate(468, 82)">
    <text x="0" y="0" class="kpi-val">{metrics["longest_streak"]}d</text>
    <text x="0" y="18" class="kpi-lbl">Best Streak</text>
  </g>

  <!-- Subtle Chart Baselines -->
  <line x1="42" y1="152" x2="590" y2="152" stroke="{grid_line}" stroke-width="1" stroke-dasharray="3,3" />
  <line x1="42" y1="195" x2="590" y2="195" stroke="{grid_line}" stroke-width="1" stroke-dasharray="3,3" />
  <line x1="42" y1="238" x2="590" y2="238" stroke="{grid_line}" stroke-width="1" />

  <!-- Monthly Area + Line Sparkline -->
  <polygon points="{area_pts}" fill="url(#areaGrad)" />
  <polyline points="{polyline_pts}" fill="none" stroke="url(#lineGrad)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />
  {"".join(dots_svg)}

  <!-- RIGHT CARD: Showcase Languages Breakdown -->
  <rect x="632" y="18" width="348" height="248" rx="12" fill="{card_bg}" stroke="{border}" stroke-width="1" />
  <text x="656" y="46" class="card-title">SHOWCASE STACK  •  LINGUAGENS</text>
  <text x="656" y="66" class="kpi-lbl">{metrics["public_repo_count"]} Public Repositories  •  Auto-updated</text>

  {"".join(lang_rows_svg)}
</svg>
"""


def main() -> None:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "ImDaviMarques").strip()
    if not token:
        raise SystemExit("GITHUB_TOKEN environment variable is required.")

    metrics = fetch_profile_metrics(token, owner)
    os.makedirs("dist", exist_ok=True)

    with open("dist/analytics-dark.svg", "w", encoding="utf-8") as f:
        f.write(render_svg(metrics, dark=True))

    with open("dist/analytics-light.svg", "w", encoding="utf-8") as f:
        f.write(render_svg(metrics, dark=False))

    print(
        f"Generated analytics SVGs for {owner}: "
        f"12m={metrics['rolling_total']}, all_time={metrics['all_time_total']}, "
        f"repos={metrics['public_repo_count']}, langs={[l['name'] for l in metrics['languages']]}"
    )


if __name__ == "__main__":
    main()
