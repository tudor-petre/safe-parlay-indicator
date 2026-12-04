"""Turn real Statz NBA responses into the synthetic fixtures in tests/fixtures/statz/.

Statz's terms don't allow redistributing its data, so the committed fixtures keep only the JSON
structure and keys of real responses. Kept: dates, matchups, team abbreviations/names, game ids,
statuses, positions, return dates and DNP blanks (the tests line up with the Polymarket fixtures on
these). Invented: player names/slugs, every box-score number, final scores, projections, win chances,
injury notes, headshot URLs and tool descriptions. A fixed seed makes the output reproducible.

    python3 -I scripts/synth_statz.py <dir of real responses> tests/fixtures/statz

Real responses come from scripts/spike/statz_spike.py (gitignored, writes to scripts/spike/out/).
Prints the real -> invented name map as JSON, for renaming players in other fixtures.
"""
import hashlib, json, random, re, sys, unicodedata
from pathlib import Path
from statistics import mean

SRC, DST = Path(sys.argv[1]), Path(sys.argv[2])
R = random.Random(20261204)
UTM = "?utm_source=chatgpt&utm_medium=app&utm_campaign=statz-chatgpt"

# Invented names for the players the tests use, keyed by hkey(real name) so no real name is listed here.
FIXED = {
    "93c972618389": "Marcus Hale",
    "66712b8f9790": "Dorian Pike",
    "25c2287b87a9": "Theo Barnett",
    "e82ffb71c48f": "Tomas Vidovic",
    "d82972e3bd50": "Bastien Oyelaran",
    "8c596cd51981": "Kofi Ansah",
    "2dfad428d705": "Rory Vance",
    "5c24e285f0b3": "Domas Kavaliūnas",
    "1917432e9a7b": "Élie Bamba",
}
FIRST = "Aldo Bram Cael Dax Emeric Fintan Galen Hollis Ivo Jory Keon Lazar Marek Nilo Orrin Pax Quill Remy Soren Tavi Ulric Vito Wynn Xan Yorick Zev Ansel Briar Cosmo Dorian Eben Fenn Gideon Hart Idris Jaro Kellan Linus Milo Nash Otis Perrin Rafe Silas Tobin Upton Vance Wilder Yates".split()
LAST = "Ashgrove Bellweather Corbin Dunmore Elkhart Fairbanks Galloway Hartigan Ingram Jessop Kettering Lowell Marlow Northcote Oakley Pemberton Quarrie Redfern Stroud Thackery Underhill Varga Whitlock Yardley Zeller Abernethy Blackwood Calloway Delacroix Ellery Farrow Grantham Holloway Ivers Jarrow Kimbrough Larkin Merriman Novak Orwell Prescott Quimby Rowntree Sallow Tremaine Uxley Vickery Westbrook Yarrow Zane".split()
names: dict[str, str] = {}


def hkey(real):
    return hashlib.sha256(real.encode()).hexdigest()[:12]


def slugify(n):
    n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", n.replace("'", "")).strip("-")


def fake(real):
    if real not in names:
        if hkey(real) in FIXED:
            names[real] = FIXED[hkey(real)]
        else:
            used = set(names.values())
            while (n := f"{R.choice(FIRST)} {R.choice(LAST)}") in used:
                pass
            names[real] = n
    return names[real]


def player_url(slug, tail=""):
    return f"https://statz.ai/nba/players/{slug}{tail}{UTM}"


def headshot(slug):
    return f"https://example.com/synthetic-headshots/{slug}.png"


def load(n):
    return json.loads((SRC / n).read_text())


def save(n, d):
    (DST / n).write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")


def fmt(x):
    return f"{x:g}" if isinstance(x, float) else str(x)


def text(sc, row_line, extra=None):
    """Statz's text rendering: header, first 5 rows, row count, note, link."""
    p = sc["panels"][0]
    head = f"{sc['title']} - {sc['subtitle']}" if sc.get("subtitle") else sc["title"]
    sub = f" ({p['subtitle']})" if p.get("subtitle") else ""
    lines = [head, "", f"{p['title']}{sub}:"] + extra if extra else [head, "", f"{p['title']}{sub}:"] + [f"{i}. {row_line(r)}" for i, r in enumerate(p["rows"][:5], 1)]
    if not extra and len(p["rows"]) > 5:
        lines.append(f"({len(p['rows'])} rows in full in the structured result)")
    if sc.get("note"):
        lines += ["", sc["note"]]
    lines += ["", f"{sc['link']['label']}: {sc['link']['url']}"]
    return "\n".join(lines)


# ---- one invented score per game, shared by logs, the team grid and the schedule ----
scores: dict = {}


def score(day, team, opp):
    key = (day, *sorted((team, opp)))
    if key not in scores:
        a, b = R.randint(92, 128), R.randint(92, 128)
        scores[key] = (a, b if b != a else b + 3)
    a, b = scores[key]
    return (a, b) if team == key[1] else (b, a)


# ---- game logs ----
def box(pts, fg3m=None, mins=None, reb=None, ast=None):
    fg3m = R.randint(0, min(4, pts // 3)) if fg3m is None else fg3m
    ftm = R.randint(0, min(8, pts - 3 * fg3m))
    if (pts - ftm - 3 * fg3m) % 2:
        ftm += 1 if ftm < pts - 3 * fg3m else -1
    fgm = (pts - ftm - 3 * fg3m) // 2 + fg3m
    return {"min": mins if mins is not None else R.randint(25, 38), "pts": pts,
            "reb": R.randint(2, 13) if reb is None else reb, "ast": R.randint(1, 9) if ast is None else ast,
            "fg3m": fg3m, "stl": R.randint(0, 3), "blk": R.randint(0, 3), "tov": R.randint(0, 5),
            "fgm": fgm, "fga": fgm + R.randint(3, 11), "ftm": ftm, "fta": ftm + R.randint(0, 2)}


# Hale: >= 6 in all 16; 10+ in the first 8, 8 in the 9th, 10+ after (15/16); 15+ in 11/16, not in game 1.
HALE_PTS = [12, 18, 24, 15, 31, 22, 11, 17, 8, 19, 27, 13, 21, 16, 25, 10]
HALE_FIRST = [dict(fg3m=0, mins=34, reb=9, ast=7), dict(fg3m=2, reb=13), dict(fg3m=1, reb=8), dict(fg3m=0), dict(fg3m=1)]
# hkey(real player) -> (output file, points for row i, row overrides). Barnett's newest game: 16 min, 6 pts (early exit).
LOGS = {
    "93c972618389": ("game_log_marcus_hale.json", lambda i: HALE_PTS[i], HALE_FIRST),
    "66712b8f9790": ("game_log_dorian_pike.json", lambda i: R.randint(11, 33), []),  # 10+ in all 18
    "25c2287b87a9": ("game_log_theo_barnett.json", lambda i: 6 if i == 0 else R.randint(11, 32), [dict(mins=16)]),
    "e82ffb71c48f": ("game_log_tomas_vidovic.json", lambda i: R.randint(18, 44), []),
}
LOG_FILES = {hkey(json.loads(f.read_text())["structuredContent"]["title"].split(" - Game log")[0]): f.name
             for f in SRC.glob("game_log_*.json") if json.loads(f.read_text())["structuredContent"]}
log_minutes: dict[str, dict[str, int]] = {}  # slug -> {date: minutes}, so the PHI grid agrees with the logs

for who, (new, pts_rule, first) in LOGS.items():
    d = load(LOG_FILES[who]); sc = d["structuredContent"]
    real = sc["title"].split(" - Game log")[0]
    name = fake(real); slug = slugify(name); team = sc["badge"].rsplit("/", 1)[1][:3]
    rows = sc["panels"][0]["rows"]
    for i, r in enumerate(rows):
        pts = pts_rule(i)
        r.update(box(pts, **(first[i] if i < len(first) else {})))
        a, b = score(r["date"], team, r["opponent"])
        r["result"] = f"{'W' if a > b else 'L'} {a}-{b}"
        r["value"] = r["pts"]
        r["detail"] = f"{r['result']} · {r['reb']} reb · {r['ast']} ast · {r['fg3m']} 3PM · {r['min']} min"
    log_minutes[slug] = {r["date"]: r["min"] for r in rows}
    avg = lambda k: round(mean(r[k] for r in rows), 1)
    sc["title"] = f"{name} - Game log"
    sc["note"] = f"Averages over these {len(rows)} games: {avg('pts')} pts, {avg('reb')} reb, {avg('ast')} ast, {avg('fg3m')} 3PM, {avg('min')} min."
    sc["link"] = {"label": f"{name}'s full game log on Statz", "url": player_url(slug, "/game-log")}
    sc["image"] = headshot(slug)
    d["content"][0]["text"] = text(sc, lambda r: f"{r['name']} - {r['value']} ({r['detail']})")
    save(new, d)

save("game_log_unknown_player.json", load("game_log_unknown_player.json"))  # already invented ('Not A Real Player Zzz')

# ---- PHI minutes grid (DNP blanks kept exactly; minutes invented, matching the logs) ----
d = load("team_game_by_game_phi_minutes.json"); sc = d["structuredContent"]; p = sc["panels"][0]
for c in p["columns"]:
    a, b = score(c["date"], "PHI", c["sub"])
    c["result"], c["score"] = ("W" if a > b else "L"), f"{a}-{b}"
for r in p["rows"]:
    name = fake(r["name"]); slug = slugify(name)
    r["name"], r["url"], r["image"] = name, player_url(slug), headshot(slug)
    base = R.randint(8, 34)
    for c, cell in zip(p["columns"], r["cells"]):
        if cell:
            cell["v"] = log_minutes.get(slug, {}).get(c["date"], max(1, base + R.randint(-6, 6)))
    played = [c["v"] for c in r["cells"] if c]
    r["games"], r["avg"] = len(played), round(mean(played))
    r["detail"] = re.sub(r"\d+ games", f"{len(played)} games", r["detail"])
hidden = [(fake(f"hidden{i}"), pos, [None] * 15) for i, pos in enumerate(("G-F", "G"))]
for _, _, cells in hidden:
    for j in R.sample(range(15), 3):
        cells[j] = R.randint(2, 26)
cell = lambda v: "-" if v is None else str(v)
avg_txt = lambda vals: f"{round(mean(vals), 1):g}"
games_line = " | ".join(f"{c['label']} {'v' if c['venue'] == 'H' else 'at'} {c['sub']} ({c['venue']}) {c['result']} {c['score']}" for c in p["columns"])
extra = [f"Games, newest first: {games_line}",
         'Each player: average per game played, then the figure in each game in that order ("-" = did not play).']
extra += [f"{r['name']} ({r['detail']}): avg {avg_txt([c['v'] for c in r['cells'] if c])} | " + ", ".join(cell(c["v"] if c else None) for c in r["cells"]) for r in p["rows"]]
extra += [f"Not drawn on the board ({len(hidden)} players with fewer than 5 games not shown):"]
extra += [f"{n} ({pos} · 3 games): avg {avg_txt([v for v in cs if v])} | " + ", ".join(cell(v) for v in cs) for n, pos, cs in hidden]
d["content"][0]["text"] = text(sc, None, extra)
save("team_game_by_game_phi_minutes.json", d)

# ---- schedules: invented projections, win chances and final scores ----
GAME_FIX = {("2026-12-04", "PHI"): (110.4, 112.9, 47.6), ("2026-12-04", "SAS"): (117.0, 108.3, 71.8),
            ("2026-12-02", "MEM"): (106.8, 111.2, 41.6)}  # (away pts, home pts, away win %)
for n in ("games_2026-11-25.json", "games_2026-12-01.json", "games_2026-12-02.json", "games_2026-12-04.json"):
    d = load(n); sc = d["structuredContent"]
    for r in sc["panels"][0]["rows"]:
        aw, hm = r["away"], r["home"]
        ap, hp, awp = GAME_FIX.get((r["date"], aw["abbr"]), (round(R.uniform(104, 121), 1), round(R.uniform(104, 121), 1), round(R.uniform(22, 78), 1)))
        aw["statz_projected_points"], hm["statz_projected_points"] = ap, hp
        aw["statz_win_probability"], hm["statz_win_probability"] = awp, round(100 - awp, 1)
        fav = aw if awp > 50 else hm
        r["value"], r["sub"] = fav["statz_win_probability"], f"{fav['abbr']} win chance"
        if aw["score"] is not None:
            aw["score"], hm["score"] = score(r["date"], aw["abbr"], hm["abbr"])
            r["detail"] = f"Final: {aw['abbr']} {aw['score']}, {hm['abbr']} {hm['score']}"
        else:
            r["detail"] = f"Statz projection: {aw['abbr']} {ap:g}, {hm['abbr']} {hp:g}"
    d["content"][0]["text"] = text(sc, lambda r: f"{r['name']} - {r['value']:g}% ({r['detail']})")
    save(n, d)

# ---- injuries: statuses, positions and return dates kept; names and notes invented ----
INJ = ["Ankle Sprain", "Hamstring Strain", "Knee Soreness", "Back Spasms", "Calf Strain", "Wrist Sprain",
       "Illness", "Hip Contusion", "Achilles Tendinopathy", "Shoulder Sprain"]
for n in ("injuries.json", "injuries_atl.json", "injuries_lal.json"):
    d = load(n); sc = d["structuredContent"]
    for r in sc["panels"][0]["rows"]:
        name = fake(r["name"]); slug = slugify(name)
        what = "Left Foot Fracture" if name == "Kofi Ansah" else R.choice(INJ)
        r.update(name=name, slug=slug, image=headshot(slug), url=player_url(slug),
                 note=f"Injury/Illness - {what}. Synthetic test note: listed {r['status']}"
                      + (f", expected back {r['return_date']}." if r.get("return_date") else ", no return date given."))
    d["content"][0]["text"] = text(sc, lambda r: f"{r['name']} - - ({r['detail']})")
    save(n, d)

# ---- projections: invented numbers, re-ranked like Statz does ----
for n, key, show in (("projections_points_2026-12-04.json", "pts", ("reb", "ast")),
                     ("projections_threes_atl_2026-12-04.json", "fg3m", ("pts", "reb", "ast"))):
    d = load(n); sc = d["structuredContent"]; rows = sc["panels"][0]["rows"]
    for r in rows:
        name = fake(r["name"]); slug = slugify(name)
        r.update(name=name, slug=slug, image=headshot(slug), url=player_url(slug))
        pr = r["statz_projected"]
        pr.update(pts=round(R.uniform(5, 25), 1), reb=round(R.uniform(1.5, 10), 1), ast=round(R.uniform(0.8, 7), 1),
                  fg3m=round(R.uniform(0.2, 2.9), 1), stl=round(R.uniform(0.3, 1.8), 1), blk=round(R.uniform(0.1, 1.6), 1))
        if name == "Bastien Oyelaran":
            pr.update(pts=26.4, reb=11.8, ast=3.9, fg3m=1.7, stl=1.2, blk=2.9)
    rows.sort(key=lambda r: -r["statz_projected"][key])
    for i, r in enumerate(rows, 1):
        pr = r["statz_projected"]
        venue = r["detail"].split(" · ")[0]
        r["rank"], r["value"] = i, pr[key]
        r["detail"] = " · ".join([venue] + [f"{pr[k]:g} {k}" for k in show])
    d["content"][0]["text"] = text(sc, lambda r: f"{r['name']} - {r['value']:g} ({r['detail']})")
    save(n, d)

# ---- search ----
d = load(next(SRC.glob("search_*.json")).name)
pl = d["structuredContent"]["players"][0]
pl.update(name="Tomas Vidovic", slug="tomas-vidovic", url=player_url("tomas-vidovic"))
d["content"][0]["text"] = "Player: Tomas Vidovic, LAL (slug tomas-vidovic)"
save("search_vidovic.json", d)

# ---- tool list: names and input schemas kept (the API contract); prose and icons replaced ----
tools = load("tools.json")
for t in tools:
    t["description"] = f"Synthetic description of the {t['name']} tool (fixture placeholder)."
    for k, v in t.get("input_schema", {}).get("properties", {}).items():
        if "description" in v:
            v["description"] = f"The {k} argument."
    for ic in t.get("icons", []):
        ic["src"] = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciLz4="  # <svg/>
    for k in list(t.get("meta", {})):
        t["meta"][k] = "Working…" if k.endswith("invoking") else "Done"
save("tools.json", tools)
print(json.dumps({k: v for k, v in names.items() if not k.startswith("hidden")}, ensure_ascii=False, indent=1))
