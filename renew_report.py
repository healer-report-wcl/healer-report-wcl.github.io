#!/usr/bin/env python3
"""Healer report for a Warcraft Logs log: an interactive HTML page per healing class and a Renew PDF.

Usage:
    export WCL_API_KEY=your_v1_key          (Windows PowerShell: $env:WCL_API_KEY="...")
    python renew_report.py "https://vanilla.warcraftlogs.com/reports/cD6x7yMBpkPq1FLh?fight=4"
    python renew_report.py "https://vanilla.warcraftlogs.com/reports/cD6x7yMBpkPq1FLh"

With ?fight=N the report covers that one fight. Without it, it covers the
whole log: whole raid, bosses only, trash only, and each boss on its own.

Writes, next to where you run it:
    site/priest.html, site/paladin.html, site/druid.html   one page per healing
        class (healing, active time, every cast, ...); they link to each other
    site/index.html                         a copy of the priest page
    renew_report_<code>_<fightN|all>.pdf    Renew casts per priest
The site folder is ready to upload as is (for example to Netlify). To write the
pages somewhere else (say, to keep another log's pages): --out folder.
The HTML is built from report_template.html, which sits next to this script.

After a change to report_template.html alone (looks, wording, hover cards, page code):
    python renew_report.py --template            every log under site/
    python renew_report.py --template <code>...  just those logs
refills the built pages with the new template, keeping their data: no API key or requests,
a second per log. (With WCL_CLIENT_ID and WCL_CLIENT_SECRET set, it also looks up the guild of
logs built before guilds were shown: one v2 request per log.) A change to this script (what data is collected, or how) needs a full build.
Standard library only, no installs needed.

Raid composition: the groups are inferred from the log. To correct them, use
"Edit composition" in the HTML page and "Save composition file"; that writes
composition_<code>.json. On the next run the script uses it, looking in the
current folder, next to this script, then in your Downloads folder (newest
first). Or name a file: --comp path.json. To ignore any file: --no-comp.
The file is plain JSON, group number -> player names, and can be edited by hand.
"""
import base64
import datetime
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

# One page per healing class. Each profile names the spells it tracks; the
# functions below read the active profile's globals (set by use_profile()).
#   tracked:  casts columns in order: (name, short label, {spell id: rank}).
#             Each rank gets its own column. Spell ids are the Classic Era ones;
#             a cast with an id not listed still shows, under "?".
#   hot:      the HoT whose overwrites get their own section (None: no section)
#   hot_ms:   how long it lasts
#   cross:    single-target heals for Cross Healing
#   dispels:  dispel spells, shown as cast columns after the heals; their hover
#             card lists the players dispelled most. They stay out of the heatmap.
#   utility:  other spells that heal nothing (Fear Ward, Power Infusion, Inner Focus), shown as cast columns
#             after the dispels like a dispel, but left out of the Dispels section
#   clutch_hard / clutch_instant: heals that count as clutch heals; hard
#             casts are timed from when the cast starts, instants from the cast
PRIEST_TRACKED = [
    ("Flash Heal", "Flash Heal",
     {2061: 1, 9472: 2, 9473: 3, 9474: 4, 10915: 5, 10916: 6, 10917: 7}),
    ("Lesser Heal", "Lesser Heal", {2050: 1, 2052: 2, 2053: 3}),
    ("Heal", "Heal", {2054: 1, 2055: 2, 6063: 3, 6064: 4}),
    ("Greater Heal", "Greater Heal", {2060: 1, 10963: 2, 10964: 3, 10965: 4, 25314: 5}),
    ("Renew", "Renew",
     {139: 1, 6074: 2, 6075: 3, 6076: 4, 6077: 5, 6078: 6, 10927: 7, 10928: 8, 10929: 9, 25315: 10}),
    ("Prayer of Healing", "PoH", {596: 1, 996: 2, 10960: 3, 10961: 4, 25316: 5}),
    ("Power Word: Shield", "PW:S",
     {17: 1, 592: 2, 600: 3, 3747: 4, 6065: 5, 6066: 6, 10898: 7, 10899: 8, 10900: 9, 10901: 10}),
    ("Desperate Prayer", "Desp. Prayer",
     {13908: 1, 19236: 2, 19238: 3, 19240: 4, 19241: 5, 19242: 6, 19243: 7}),
]
PROFILES = {
    "Priest": {
        "tracked": PRIEST_TRACKED, "hot": "Renew", "hot_ms": 15000, "color": "#f2f2f2",
        "cross": ("Flash Heal", "Lesser Heal", "Heal", "Greater Heal", "Renew", "Power Word: Shield"),
        "clutch_hard": ("Flash Heal", "Heal", "Greater Heal", "Lesser Heal"),
        "clutch_instant": (),
        "clutch_special": {"Power Word: Shield": ("shield", "Clutch Shields", "Clutch shield")},
        "dispels": [
            ("Dispel Magic", "Dispel Magic", {527: 1, 988: 2}),
            ("Abolish Disease", "Abolish Disease", {552: 1}),
            ("Cure Disease", "Cure Disease", {528: 1}),
        ],
        # Dispel Magic cast on an enemy (to strip a buff) gets its own column.
        "offensive": {"Dispel Magic": "Offensive Dispel"},
        "utility": [
            ("Offensive Dispel", "Off. Dispel", {527: 1, 988: 2}),
            ("Fear Ward", "Fear Ward", {6346: 1}),
            ("Power Infusion", "PI", {10060: 1}),
            ("Inner Focus", "Inner Focus", {14751: 1}),
        ],
    },
    "Paladin": {
        "tracked": [
            ("Flash of Light", "Flash of Light", {19750: 1, 19939: 2, 19940: 3, 19941: 4, 19942: 5, 19943: 6}),
            ("Holy Light", "Holy Light",
             {635: 1, 639: 2, 647: 3, 1026: 4, 1042: 5, 3472: 6, 10328: 7, 10329: 8, 25292: 9}),
            ("Holy Shock", "Holy Shock", {20473: 1, 20929: 2, 20930: 3}),
            ("Lay on Hands", "LoH", {633: 1, 2800: 2, 10310: 3}),
            ("Blessing of Protection", "BoP", {1022: 1, 5599: 2, 10278: 3}),
        ],
        "hot": None, "hot_ms": 0, "color": "#F48CBA",
        "cross": ("Flash of Light", "Holy Light", "Holy Shock"),
        "clutch_hard": ("Flash of Light", "Holy Light"),
        "clutch_instant": ("Holy Shock", "Lay on Hands"),
        "clutch_special": {"Blessing of Protection": ("bop", "Clutch BoPs", "Clutch BoP")},
        "dispels": [
            ("Cleanse", "Cleanse", {4987: 1}),
            ("Purify", "Purify", {1152: 1}),
        ],
    },
    "Druid": {
        "tracked": [
            ("Rejuvenation", "Rejuvenation",
             {774: 1, 1058: 2, 1430: 3, 2090: 4, 2091: 5, 3627: 6, 8910: 7, 9839: 8, 9840: 9, 9841: 10, 25299: 11}),
            ("Regrowth", "Regrowth",
             {8936: 1, 8938: 2, 8939: 3, 8940: 4, 8941: 5, 9750: 6, 9856: 7, 9857: 8, 9858: 9}),
            ("Healing Touch", "Healing Touch",
             {5185: 1, 5186: 2, 5187: 3, 5188: 4, 5189: 5, 6778: 6, 8903: 7, 9758: 8, 9888: 9, 9889: 10, 25297: 11}),
            ("Swiftmend", "Swiftmend", {18562: 1}),
        ],
        "hot": "Rejuvenation", "hot_ms": 12000, "color": "#FF7C0A",
        "cross": ("Rejuvenation", "Regrowth", "Healing Touch", "Swiftmend"),
        "clutch_hard": ("Regrowth", "Healing Touch"),
        "clutch_instant": ("Swiftmend",),
        "clutch_special": {},
        "dispels": [
            ("Remove Curse", "Remove Curse", {2782: 1}),
            ("Cure Poison", "Cure Poison", {8946: 1}),
            ("Abolish Poison", "Abolish Poison", {2893: 1}),
        ],
    },
}


def use_profile(cls):
    """Point the module's class globals at one profile."""
    global CLASS, SPELL, TRACKED, TRACKED_INDEX, RANK_OF, RENEW_MS, CROSS_SPELLS, CLUTCH_HARD, CLUTCH_INSTANT, CLUTCH_SPECIAL
    global DISPELS, TARGET_ONLY, OFFENSIVE, DISPEL_TARGETS, SPELL_TARGETS, HARD_CASTS, HARD_DONE, ALL_CASTS
    p = PROFILES[cls]
    CLASS, SPELL, RENEW_MS = cls, p["hot"], p["hot_ms"]
    TRACKED = p["tracked"] + p.get("dispels", []) + p.get("utility", [])
    DISPELS = {name for name, _, _ in p.get("dispels", [])}
    # Columns whose hover card counts casts per target and which stay out of the heatmap.
    TARGET_ONLY = DISPELS | {name for name, _, _ in p.get("utility", [])}
    OFFENSIVE = p.get("offensive", {})  # dispel spell -> its column when cast on an enemy
    DISPEL_TARGETS = {}  # fight -> caster -> dispel column -> target -> casts, filled by collect()
    SPELL_TARGETS = {}   # fight -> caster -> target -> spell name -> casts (heatmap hover cards)
    HARD_CASTS = {}      # fight -> caster -> spell name -> [started, cancelled] (Overview's Cancelled column)
    HARD_DONE = {}       # caster -> [(begin, end, spell name)] of hard casts that landed (Trinket Usage)
    ALL_CASTS = {}       # caster -> [time] of every tracked spell cast in a pull (Trinket Usage)
    TRACKED_INDEX = {name: i for i, (name, _, _) in enumerate(TRACKED)}
    RANK_OF = {guid: rank for _, _, ranks in TRACKED for guid, rank in ranks.items()}
    CROSS_SPELLS, CLUTCH_HARD, CLUTCH_INSTANT = p["cross"], p["clutch_hard"], p["clutch_instant"]
    CLUTCH_SPECIAL = p["clutch_special"]


use_profile("Priest")
HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "report_template.html")
ICON_CACHE = os.path.join(HERE, "icon_cache")
SPELL_ICON_URL = "https://assets.rpglogs.com/img/warcraft/abilities/"
ACTOR_ICON_URL = "https://assets.rpglogs.com/img/warcraft/icons/large/"
BOSS_ICON_URL = "https://assets.rpglogs.com/img/warcraft/bosses/"
FACTION_CRESTS = {"Alliance": "achievement_pvp_a_a.jpg", "Horde": "achievement_pvp_h_h.jpg"}  # list of logs


# ---------------------------------------------------------------- fetching

def parse_report_url(url):
    u = urllib.parse.urlparse(url)
    parts = [p for p in u.path.split("/") if p]
    if "reports" not in parts or parts[-1] == "reports":
        sys.exit("That does not look like a Warcraft Logs report URL.")
    code = parts[parts.index("reports") + 1]
    q = urllib.parse.parse_qs(u.query)
    fight = q.get("fight", [None])[0]
    if fight is not None and not fight.isdigit():
        sys.exit("fight= must be a number, for example ?fight=4 (or leave it out for the whole log)")
    return u.netloc or "www.warcraftlogs.com", code, int(fight) if fight else None


_RESPONSES = {}             # (host, path, params) -> parsed response, for the length of one run
RESPONSE_CACHE_MAX = 3_000_000  # bytes: bigger responses (pages of every event) aren't kept
REQUESTS = [0]             # requests sent to Warcraft Logs this run


def get_json(host, path, key, **params):
    """One v1 API request. The same request twice in a run (each class page asks for the fight
    list, the gear, the dispels...) is sent once: responses up to RESPONSE_CACHE_MAX are kept.
    Callers must not change what they get back."""
    k = (host, path, tuple(sorted((a, str(b)) for a, b in params.items())))
    if k in _RESPONSES:
        return _RESPONSES[k]
    params["api_key"] = key
    url = "https://%s/v1/%s?%s" % (host, path, urllib.parse.urlencode(params))
    req = urllib.request.Request(url, headers={"User-Agent": "renew-report/1.0"})
    REQUESTS[0] += 1
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        sys.exit("Warcraft Logs returned HTTP %s for %s\n%s" % (e.code, path, body))
    data = json.loads(raw)
    if len(raw) <= RESPONSE_CACHE_MAX:
        _RESPONSES[k] = data
    return data


V2_TOKEN_URL = "https://www.warcraftlogs.com/oauth/token"
V2_API_HOSTS = ("vanilla.warcraftlogs.com", "classic.warcraftlogs.com", "www.warcraftlogs.com")
_GUILDS = {}


def report_guild(code):
    """The guild a log was uploaded to: {"name", "faction", "server"}, {} for a personal log,
    or None when it can't be told (no v2 credentials, or the API couldn't be reached).

    The v1 API doesn't say; the v2 (GraphQL) API does, with a client ID and secret from
    warcraftlogs.com/api/clients in WCL_CLIENT_ID and WCL_CLIENT_SECRET. Without them the
    list of logs shows no guild, and the faction comes from the raid's classes instead."""
    if code in _GUILDS:
        return _GUILDS[code]
    cid, secret = os.environ.get("WCL_CLIENT_ID"), os.environ.get("WCL_CLIENT_SECRET")
    if not cid or not secret:
        return None
    out = None
    try:
        if "token" not in _GUILDS:  # one access token per run
            auth = base64.b64encode(("%s:%s" % (cid, secret)).encode()).decode()
            req = urllib.request.Request(V2_TOKEN_URL, data=b"grant_type=client_credentials", headers={
                "Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "renew-report/1.0"})
            _GUILDS["token"] = json.load(urllib.request.urlopen(req, timeout=30))["access_token"]
        token = _GUILDS["token"]
        query = '{ reportData { report(code: "%s") { guild { name faction { name } server { name } } } } }' % code
        for host in V2_API_HOSTS:  # Classic Era logs live on vanilla.; try it first
            req = urllib.request.Request("https://%s/api/v2/client" % host, data=json.dumps({"query": query}).encode(),
                                         headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                                  "User-Agent": "renew-report/1.0"})
            try:
                d = json.load(urllib.request.urlopen(req, timeout=30))
            except urllib.error.HTTPError:
                continue
            report = ((d.get("data") or {}).get("reportData") or {}).get("report")
            if report is None:
                continue
            g = report.get("guild")
            out = {"name": g.get("name", ""), "faction": (g.get("faction") or {}).get("name", ""),
                   "server": (g.get("server") or {}).get("name", "")} if g else {}
            break
    except Exception as e:  # the guild is a nice-to-have: carry on without it
        print("  Guild: couldn't look it up (%s)" % e)
    _GUILDS[code] = out
    return out


def raid_faction(D):
    """Horde or Alliance from the classes in the raid: in Classic Era only Horde has shamans
    and only Alliance has paladins. None when the raid had neither."""
    classes = {p.get("class") for p in ((D.get("comp") or {}).get("roster") or {}).values()}
    if "Shaman" in classes:
        return "Horde"
    if "Paladin" in classes:
        return "Alliance"
    return None


def icon_data_uri(base_url, filename):
    """An icon from Warcraft Logs as a data: URI, so the HTML works offline.

    Icons are kept in icon_cache/ and only downloaded once. If the download
    fails, the plain web address is returned and the browser loads it instead.
    """
    url = base_url + filename
    if not filename or "/" in filename or "\\" in filename or filename.startswith("."):
        return ""
    path = os.path.join(ICON_CACHE, base_url.rstrip("/").rsplit("/", 1)[-1] + "_" + filename)
    if not os.path.exists(path):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "renew-report/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                if not r.headers.get("Content-Type", "").startswith("image/"):
                    return url
                blob = r.read()
        except (urllib.error.URLError, OSError):
            return url
        os.makedirs(ICON_CACHE, exist_ok=True)
        with open(path, "wb") as f:
            f.write(blob)
    with open(path, "rb") as f:
        blob = f.read()
    kind = "png" if filename.lower().endswith(".png") else "jpeg"
    return "data:image/%s;base64,%s" % (kind, base64.b64encode(blob).decode("ascii"))


# Talent trees in the order combatantinfo lists them, and which of them are healing specs.
HEAL_TREES = {"Priest": {0, 1}, "Paladin": {0}, "Druid": {2}}  # Disc / Holy; Holy; Restoration


def off_spec(host, code, key, start, end, players):
    """Players who were never in a healing spec: at no logged pull was their most-spent talent
    tree a healing one. Someone who respecs for a boss (shadow for Razuvious, healing the rest)
    stays in.

    combatantinfo lists points per tree in game order: druid Balance / Feral / Restoration,
    priest Discipline / Holy / Shadow, paladin Holy / Protection / Retribution. A player with
    no talents logged stays in.
    """
    votes = {}  # player -> {top tree: pulls}
    for ev in pull_events(host, code, key, "summary", start, end, filter='type="combatantinfo"'):
        pid, tal = ev.get("sourceID"), ev.get("talents") or []
        pts = [t.get("id") or 0 for t in tal[:3]]
        if pid in players and len(pts) == 3 and sum(pts):
            top = pts.index(max(pts))
            votes.setdefault(pid, {}).setdefault(top, 0)
            votes[pid][top] += 1
    heal = HEAL_TREES.get(CLASS, {0, 1, 2})
    return sorted(pid for pid, v in votes.items() if not set(v) & heal)


def collect(host, code, fight_id, key):
    """Priest casts of the TRACKED spells. Return (meta, fights, priests, casts, spells, targets).

    fights:  the selected fights, in log order
    priests: {actor id: name} for priests in any selected fight
    casts:   {fight id: {priest id: {column key: completed casts}}}
             one column key per spell rank, such as "Flash Heal|7"
    spells:  {column key: {name, short, rank, guid, icon, order}}
    targets: {fight id: {priest id: {target id: casts}}}, for the heatmaps
    """
    meta = get_json(host, "report/fights/" + code, key)
    all_fights = [f for f in meta.get("fights", []) if f["end_time"] > f["start_time"]]
    if fight_id is None:
        fights = all_fights
    else:
        fights = [f for f in all_fights if f.get("id") == fight_id]
        if not fights:
            sys.exit("Fight %d not found in report %s." % (fight_id, code))
    if not fights:
        sys.exit("Report %s has no fights." % code)
    wanted = {f["id"] for f in fights}

    priests, presence = {}, {f["id"]: set() for f in fights}
    for p in meta.get("friendlies", []):
        if p.get("type") != CLASS:
            continue
        for pf in p.get("fights", []):
            if pf.get("id") in wanted:
                priests[p["id"]] = p["name"]
                presence[pf["id"]].add(p["id"])
    # Players of this class never in a healing spec (feral druids, shadow priests, ret / prot
    # paladins) are left out of the whole page.
    for pid in off_spec(host, code, key, fights[0]["start_time"], fights[-1]["end_time"], priests):
        print("  Left out (not a healing spec): %s" % priests.pop(pid))
        for ids in presence.values():
            ids.discard(pid)

    casts = {f["id"]: {pid: {} for pid in presence[f["id"]]} for f in fights}
    targets = {f["id"]: {} for f in fights}  # fight -> priest -> target -> casts
    spells = {}
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    start, end = windows[0][0], windows[-1][1]
    # Cancelled casts: a "begincast" of a tracked spell with no "cast" of that spell after it.
    # It counts as cancelled when the caster starts another cast first, nothing lands
    # within 10 s, or the log ends.
    pending = {}  # caster -> (spell name, begin time, fight)

    def hard(fid, src, name, k):
        row = HARD_CASTS.setdefault(fid, {}).setdefault(src, {}).setdefault(name, [0, 0])
        row[k] += 1

    # This class's casts, filtered from the raid's casts (pulled once, shared with every page).
    for ev in class_casts(host, code, key, start, end):
        ability = ev.get("ability", {})
        name, src, ts = ability.get("name"), ev.get("sourceID"), ev.get("timestamp", -1)
        if src in pending and ts - pending[src][1] > 10000:
            n0, _, f0 = pending.pop(src)
            hard(f0, src, n0, 1)
        if ev.get("type") == "begincast":
            fid = next((i for s, e, i in windows if s <= ts <= e), None)
            if fid is None or name not in TRACKED_INDEX or name in TARGET_ONLY or src not in casts[fid]:
                continue
            if src in pending:  # started another cast before the last one landed
                n0, _, f0 = pending.pop(src)
                hard(f0, src, n0, 1)
            pending[src] = (name, ts, fid)
            hard(fid, src, name, 0)
            continue
        # "cast" = a completed cast (instant, or the end of a cast-time spell).
        if ev.get("type") != "cast":
            continue
        if src in pending and pending[src][0] == name:
            HARD_DONE.setdefault(src, []).append((pending[src][1], ts, name))
            del pending[src]
        # Casts between pulls belong to no fight and are not counted.
        fid = next((i for s, e, i in windows if s <= ts <= e), None)
        if fid is None or name not in TRACKED_INDEX or src not in casts[fid]:
            continue
        ALL_CASTS.setdefault(src, []).append(ts)
        if name in OFFENSIVE and ev.get("targetIsFriendly") is False:  # Dispel Magic on an enemy
            name = OFFENSIVE[name]
        guid = ability.get("guid")
        rank = RANK_OF.get(guid)
        col = "%s|%s" % (name, rank if rank else "id%s" % guid)
        mine = casts[fid][src]
        mine[col] = mine.get(col, 0) + 1
        tgt = ev.get("targetID")
        if name in TARGET_ONLY:  # dispels, Fear Ward: their own target counts, kept out of the heatmap
            if tgt is not None:
                d = DISPEL_TARGETS.setdefault(fid, {}).setdefault(src, {}).setdefault(col, {})
                d[tgt] = d.get(tgt, 0) + 1
        elif tgt is not None and ev.get("targetIsFriendly", True):
            tt = targets[fid].setdefault(src, {})
            tt[tgt] = tt.get(tgt, 0) + 1
            by_spell = SPELL_TARGETS.setdefault(fid, {}).setdefault(src, {}).setdefault(tgt, {})
            by_spell[name] = by_spell.get(name, 0) + 1
        if col not in spells:
            i = TRACKED_INDEX[name]
            spells[col] = {"name": name, "short": TRACKED[i][1], "rank": rank, "guid": guid,
                           "icon": ability.get("abilityIcon", ""),
                           "order": i * 1000 + (rank or 999)}
    for src, (n0, _, f0) in pending.items():  # still casting when the log ends
        hard(f0, src, n0, 1)

    return meta, fights, priests, casts, spells, targets


RENEW_STATS = ("renews", "overwroteOther", "overwroteOwn", "overwritten", "cutMs",
               "zero", "heal", "overheal", "ticks")


def pull_events(host, code, key, kind, start, end, **params):
    """Every event of one kind in [start, end], following the API's pages."""
    out = []
    while start is not None:
        page = get_json(host, "report/events/%s/%s" % (kind, code), key, start=start, end=end, **params)
        out += page.get("events", [])
        start = page.get("nextPageTimestamp")
    return out


def collect_renew(host, code, key, fights, priests):
    """Renew applications, overwrites and healing, per fight and priest.

    Renews from different priests do not stack: a new Renew on a target that
    already has one removes the old one, and the log shows the removal and the
    new application at the same millisecond. That is an overwrite. A priest
    recasting their own Renew shows up either the same way or as refreshbuff.

    Each tick (a heal event) belongs to the Renew its priest last put on that
    target. A Renew whose ticks heal for 0 in total (all overhealing, or no
    tick before it was overwritten) counts as a zero-heal Renew.

    Renews, overwrites and zero-heal Renews count in the fight the Renew was
    cast in; healing and overhealing count in the fight each tick lands in.

    Returns {fight id: {"players": {priest id: stats}, "matrix": {overwriter: {victim: n}}}}.
    """
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    first, last = windows[0][0], windows[-1][1]
    if not SPELL:  # this class has no HoT section
        return {f["id"]: {"players": {}, "matrix": {}, "events": []} for f in fights}

    def fight_at(ts):
        return next((i for s, e, i in windows if s <= ts <= e), None)

    flt = 'ability.name="%s"' % SPELL
    # Buffs from 15 s before the first pull, so a Renew cast just before it is known.
    buffs = pull_events(host, code, key, "buffs", max(0, first - RENEW_MS), last, filter=flt)
    heals = pull_events(host, code, key, "healing", first, last, filter=flt)

    out = {f["id"]: {"players": {}, "matrix": {}, "events": []} for f in fights}
    apps, active, removed = [], {}, {}  # removed: target -> (ts, app) of the last removal
    for ev in buffs:
        kind, src, tgt, ts = ev.get("type"), ev.get("sourceID"), ev.get("targetID"), ev.get("timestamp")
        if src not in priests:
            continue
        mine = active.setdefault(tgt, {})
        if kind == "removebuff":
            app = mine.pop(src, None)
            if app:
                app["end"] = ts
                removed[tgt] = (ts, app)
        elif kind in ("applybuff", "refreshbuff"):
            victim = None
            if kind == "refreshbuff":
                victim = mine.pop(src, None)
                if victim:
                    victim["end"] = ts
            else:
                rts, rapp = removed.get(tgt, (None, None))
                # Removed at this same moment and not simply run out: overwritten.
                if rts == ts and rapp["by"] is None and ts - rapp["start"] < RENEW_MS - 250:
                    victim = rapp
            app = {"src": src, "tgt": tgt, "start": ts, "end": None, "fight": fight_at(ts),
                   "by": None, "cut": 0, "overwrote": None, "heal": 0, "overheal": 0, "ticks": 0}
            # Every overwrite with how far into the old HoT it came, for the page's histogram
            # and grace slider (which recount the table and matrix live).
            if victim and app["fight"] is not None:
                out[app["fight"]]["events"].append([src, victim["src"], ts - victim["start"]])
            # Not counted: replacing a HoT in its first second (both cast at about the same
            # time, no chance to see the other one) or its last second (about to drop anyway).
            if victim and not OVERWRITE_GRACE_MS <= ts - victim["start"] <= RENEW_MS - OVERWRITE_GRACE_MS:
                victim = None
            if victim:
                victim["by"] = src
                victim["cut"] = max(0, RENEW_MS - (ts - victim["start"]))
                app["overwrote"] = victim
            mine[src] = app
            apps.append(app)

    # Ticks: the latest Renew this priest put on this target before the tick.
    by_pair = {}
    for app in apps:
        by_pair.setdefault((app["src"], app["tgt"]), []).append(app)

    def stats(fid, pid):
        return out[fid]["players"].setdefault(pid, dict.fromkeys(RENEW_STATS, 0))

    for ev in heals:
        if ev.get("type") != "heal" or ev.get("sourceID") not in priests:
            continue
        ts = ev.get("timestamp")
        # Healing and overhealing count in the fight the tick lands in (as Warcraft
        # Logs does), even for a Renew cast before the pull.
        fid = fight_at(ts)
        if fid is not None:
            me = stats(fid, ev["sourceID"])
            me["heal"] += ev.get("amount", 0)
            me["overheal"] += ev.get("overheal", 0)
            me["ticks"] += 1
        cands = [a for a in by_pair.get((ev.get("sourceID"), ev.get("targetID")), []) if a["start"] < ts]
        if not cands:
            continue  # put on before the first fight we look at
        app = cands[-1]
        if app["end"] is not None and ts > app["end"] + 100:
            continue
        app["heal"] += ev.get("amount", 0)
        app["overheal"] += ev.get("overheal", 0)
        app["ticks"] += 1

    for app in apps:
        fid = app["fight"]
        if fid is None:
            continue
        me = stats(fid, app["src"])
        me["renews"] += 1
        if app["heal"] == 0:
            me["zero"] += 1
        victim = app["overwrote"]
        if victim:
            me["overwroteOwn" if victim["src"] == app["src"] else "overwroteOther"] += 1
            me["cutMs"] += victim["cut"]
            if victim["src"] != app["src"]:
                stats(fid, victim["src"])["overwritten"] += 1
            row = out[fid]["matrix"].setdefault(str(app["src"]), {})
            row[str(victim["src"])] = row.get(str(victim["src"]), 0) + 1
    return out


OVERWRITE_GRACE_MS = 1000  # overwrites in a HoT's first or last second are not counted


def merge_renew(parts):
    """Add up renew stats (players and matrix) from several fights or views."""
    players, matrix, events = {}, {}, []
    for part in parts:
        events += part.get("events", [])
        for pid, st in part["players"].items():
            acc = players.setdefault(pid, dict.fromkeys(RENEW_STATS, 0))
            for k in RENEW_STATS:
                acc[k] += st[k]
        for ow, row in part["matrix"].items():
            acc = matrix.setdefault(ow, {})
            for victim, n in row.items():
                acc[victim] = acc.get(victim, 0) + n
    return {"players": players, "matrix": matrix, "events": events}


# Auras that only reach the caster's own party (5 players): if caster X's aura
# is seen on player Y, X and Y were in the same group. Pet auras (Blood Pact,
# Paranoia) count for the pet's owner. Totems are Horde only.
PARTY_AURAS = [
    "Battle Shout", "Trueshot Aura", "Blood Pact", "Paranoia", "Leader of the Pack", "Moonkin Aura",
    "Devotion Aura", "Retribution Aura", "Concentration Aura", "Sanctity Aura",
    "Shadow Resistance Aura", "Frost Resistance Aura", "Fire Resistance Aura",
    "Strength of Earth", "Grace of Air", "Windfury Totem", "Mana Spring", "Healing Stream",
    "Tranquil Air", "Nature Resistance", "Fire Resistance", "Frost Resistance",
]
GROUP_SIZE, GROUPS = 5, 8


TANK_FORMS = ("Defensive Stance", "Bear Form", "Dire Bear Form")
HEALER_CLASSES = ("Priest", "Paladin", "Shaman", "Druid")
DIRECT_HEALS = ("Flash Heal", "Heal", "Greater Heal", "Lesser Heal", "Renew", "Power Word: Shield")
NUMBER_TEMPERATURE = 0.5   # how fast certainty drops as a numbering's penalty rises
HEAL_DISTANCE_WEIGHT = 0.5  # priest healing is a weak tie-breaker, the rules lead


def player_roles(host, code, key, players, first, last):
    """tank / healer / melee / caster for each player, from the whole log."""
    tank_ms, since = {}, {}
    flt = "ability.name in (%s)" % ", ".join('"%s"' % n for n in TANK_FORMS)
    for ev in pull_events(host, code, key, "buffs", first, last, filter=flt):
        k = (ev.get("sourceID"), ev["ability"]["name"])
        if ev.get("type") == "applybuff":
            since[k] = ev["timestamp"]
        elif ev.get("type") == "removebuff" and k in since:
            tank_ms[k[0]] = tank_ms.get(k[0], 0) + ev["timestamp"] - since.pop(k)
    for k, t0 in since.items():
        tank_ms[k[0]] = tank_ms.get(k[0], 0) + last - t0
    healed = {e["id"]: e.get("total", 0) for e in
              get_json(host, "report/tables/healing/" + code, key, start=first, end=last).get("entries", [])}
    dealt = {e["id"]: e.get("total", 0) for e in
             get_json(host, "report/tables/damage-done/" + code, key, start=first, end=last).get("entries", [])}
    roles = {}
    for pid, p in players.items():
        c = p["type"]
        if c in ("Warrior", "Druid") and tank_ms.get(pid, 0) > 5 * 60000:
            roles[pid] = "tank"
        elif c in HEALER_CLASSES and healed.get(pid, 0) > dealt.get(pid, 0):
            roles[pid] = "healer"
        elif c in ("Warrior", "Rogue", "Paladin", "Shaman", "Druid"):
            roles[pid] = "melee"
        else:
            roles[pid] = "caster"
    return roles, tank_ms


PUMP_WEIGHT = 3.0  # a group with 33% more melee DPS numbered after a weaker one costs 1 step


def melee_dps(host, code, key, fights, players, roles):
    """DPS per player over boss fights (the whole log if there are none)."""
    bosses = [f for f in fights if f.get("boss")] or fights
    dmg, ms = {}, {}
    for f in bosses:
        t = get_json(host, "report/tables/damage-done/" + code, key, start=f["start_time"], end=f["end_time"])
        for e in t.get("entries", []):
            dmg[e["id"]] = dmg.get(e["id"], 0) + e.get("total", 0)
            ms[e["id"]] = ms.get(e["id"], 0) + f["end_time"] - f["start_time"]
    return {p: 1000.0 * dmg[p] / ms[p] for p in dmg if p in players and ms[p] > 0}


MT_WEIGHT = 1.0  # per step the main tank's group is from 1; up to 2x when one tank clearly led


def boss_aggro(host, code, key, fights, players, bosses):
    """Per player: share of each boss fight's boss melee hits they took, summed over fights."""
    out = {}
    for f in fights:
        if not f.get("boss"):
            continue
        hits = {}
        for ev in pull_events(host, code, key, "damage-taken", f["start_time"], f["end_time"],
                              hostility=0, filter='ability.name="Melee"'):
            if ev.get("sourceID") in bosses and ev.get("targetID") in players:
                hits[ev["targetID"]] = hits.get(ev["targetID"], 0) + 1
        n = sum(hits.values())
        for p, c in hits.items():
            out[p] = out.get(p, 0) + c / n
    return out


QUALITY_WEIGHT = {0: 0.5, 1: 0.6, 2: 0.8, 3: 0.9, 4: 1.0, 5: 1.1}  # poor .. legendary


def gear_score(gear):
    """Item level weighted by quality, summed over worn items (no shirt or tabard)."""
    return sum(it.get("itemLevel", 0) * QUALITY_WEIGHT.get(it.get("quality", 0), 0.5)
               for i, it in enumerate(gear or []) if it.get("id") and i not in (3, 18))


def number_groups(host, code, key, players, placed, first, last, fights, bosses=(), gear=None):
    """Guess which in-game group number (1-8) each inferred group had.

    Rules from how raids are usually set up, each a penalty per step away:
      - the group with the most mages (2+) is 8;
      - the two groups heaviest in tanks, warlocks and paladins are 1-2;
      - the main tank's group is 1: the player the bosses meleed most, a
        stronger rule the more clearly one tank led;
      - groups with a priest and melee are 3-6;
      - of the rest, the group with the most healers (then most casters) is 7;
      - melee groups go in order of their melee's boss DPS (pumpers first),
        and groups with a hunter take the first slots from 3.
    A weak tie-breaker: priests heal their own and nearby groups more.
    Every numbering of the groups is scored; certainty is each group's share
    of exp(-penalty / T) over all numberings, so close calls get low numbers.
    """
    import itertools, math
    n = len(placed)
    roles, tank_ms = player_roles(host, code, key, players, first, last)
    feats = []
    for g in placed:
        r = [roles[p] for p in g]
        c = [players[p]["type"] for p in g]
        feats.append({"mages": c.count("Mage"), "healers": r.count("healer"), "melee": r.count("melee"),
                      "casters": r.count("caster"),
                      "front": 2 * r.count("tank") + c.count("Warlock") + c.count("Paladin"),
                      "priest_melee": "Priest" in c and r.count("melee") > 0,
                      "mt": max([tank_ms.get(p, 0) for p in g] or [0])})
    G = range(n)
    why = {g: [] for g in G}
    top_mages = max(f["mages"] for f in feats)
    mage_g = [g for g in G if top_mages >= 2 and feats[g]["mages"] == top_mages]
    front_g = [g for g in sorted(G, key=lambda g: -feats[g]["front"])[:2] if feats[g]["front"] >= 3]
    # Main tank: who the bosses meleed most (share of each boss fight's boss
    # melee hits, summed). Falls back to longest in a tank stance/form.
    aggro = boss_aggro(host, code, key, fights, players, bosses)
    gof0 = {p: i for i, g in enumerate(placed) for p in g}
    if aggro:
        ranked = sorted(aggro, key=lambda p: -aggro[p])
        mt = ranked[0]
        second = aggro[ranked[1]] if len(ranked) > 1 else 0
        mt_strength = MT_WEIGHT * (1 + (aggro[mt] - second) / aggro[mt])
        mt_note = "main tank %s (boss melee share %.1f fights vs next %.1f): group 1" % (
            players[mt]["name"], aggro[mt], second)
    else:
        mt = max(tank_ms, key=tank_ms.get) if tank_ms else None
        mt_strength, mt_note = MT_WEIGHT, "main tank (longest in tank stance/form): group 1"
    mt_g = gof0.get(mt)
    mid_g = [g for g in G if feats[g]["priest_melee"] and g not in front_g and g not in mage_g]
    rest = [g for g in G if g not in mage_g and g not in front_g and placed[g]]
    heal_g = []
    if rest:
        hk = {g: (feats[g]["healers"], feats[g]["casters"] - feats[g]["melee"]) for g in rest}
        heal_g = [g for g in rest if hk[g] == max(hk.values())]
    # Melee groups (3-6) go from biggest pumpers to smallest, and hunters sit
    # with the pumpers: with H hunter groups they take 3 .. 2+H.
    dps = melee_dps(host, code, key, fights, players, roles)
    melee_g = [g for g in G if g not in front_g and g not in mage_g and g not in heal_g
               and feats[g]["melee"] >= 2]
    # Pumper score: the group's melee average boss DPS and gear score, each
    # relative to the melee groups' mean, averaged.
    def melee_avg(table, g):
        vals = [table[p] for p in placed[g] if roles[p] == "melee" and p in table]
        return sum(vals) / len(vals) if vals else None

    parts = {}
    for name, table in (("dps", dps), ("gear", gear or {})):
        raw = {g: melee_avg(table, g) for g in melee_g}
        raw = {g: v for g, v in raw.items() if v}
        if raw:
            mean = sum(raw.values()) / len(raw)
            parts[name] = {g: (raw[g], raw[g] / mean) for g in raw}
    pump = {}
    for g in melee_g:
        rel = [parts[nm][g][1] for nm in parts if g in parts[nm]]
        if rel:
            pump[g] = sum(rel) / len(rel)
    pump_mean = 1.0
    hunter_g = [g for g in melee_g if any(players[p]["type"] == "Hunter" for p in placed[g])]
    for g in sorted(pump, key=lambda g: -pump[g]):
        bits = []
        if g in parts.get("dps", {}):
            bits.append("boss DPS %d" % parts["dps"][g][0])
        if g in parts.get("gear", {}):
            bits.append("gear score %d" % parts["gear"][g][0])
        why[g].append("melee %s → pumper score %+.0f%% vs avg: higher = lower number"
                      % (", ".join(bits), 100 * (pump[g] - 1)))
    for g in hunter_g:
        why[g].append("has a hunter (%d hunter groups): groups 3-%d" % (len(hunter_g), 2 + len(hunter_g)))
    for g in mage_g:
        why[g].append("most mages (%d): group 8" % feats[g]["mages"])
    for g in front_g:
        why[g].append("tanks, warlocks, paladins: groups 1-2")
    if mt_g is not None:
        why[mt_g].append(mt_note)
    for g in mid_g:
        why[g].append("priest with melee: groups 3-6")
    for g in heal_g:
        why[g].append("most healers (%d): group 7" % feats[g]["healers"])

    # Share of each priest's direct heals going to each group.
    gof = {p: i for i, g in enumerate(placed) for p in g}
    flt = "ability.name in (%s)" % ", ".join('"%s"' % s for s in DIRECT_HEALS)
    heal = {}
    for ev in pull_events(host, code, key, "healing", first, last, sourceclass="Priest", filter=flt):
        s, t = ev.get("sourceID"), ev.get("targetID")
        if ev.get("type") == "heal" and s in gof and t in gof:
            row = heal.setdefault(s, [0.0] * n)
            row[gof[t]] += ev.get("amount", 0) + ev.get("overheal", 0)
    share = [(gof[s], [x / sum(row) for x in row]) for s, row in heal.items() if sum(row) > 0]

    def band(num, lo, hi):
        return lo - num if num < lo else (num - hi if num > hi else 0)

    def penalty(num):  # num[g] = group number 1..n
        c = sum(abs(num[g] - 8) for g in mage_g)
        c += sum(band(num[g], 1, 2) for g in front_g)
        c += mt_strength * (num[mt_g] - 1) if mt_g is not None else 0
        c += sum(band(num[g], 3, 6) for g in mid_g)
        c += min([abs(num[g] - 7) for g in heal_g] or [0])
        c += sum(band(num[g], 3, 2 + len(hunter_g)) for g in hunter_g)
        c += PUMP_WEIGHT * sum((pump[a] - pump[b]) / pump_mean for a in pump for b in pump
                               if pump[a] > pump[b] and num[a] > num[b])
        c += HEAL_DISTANCE_WEIGHT * sum(sh[g] * abs(num[own] - num[g]) for own, sh in share for g in G)
        return c

    scored = [(penalty(perm), perm) for perm in itertools.permutations(range(1, n + 1))]
    low = min(s for s, _ in scored)
    best = min(scored, key=lambda sp: sp[0])[1]
    prob = [[0.0] * (n + 1) for _ in G]
    total = 0.0
    for s, perm in scored:
        w = math.exp(-(s - low) / NUMBER_TEMPERATURE)
        total += w
        for g in G:
            prob[g][perm[g]] += w
    order = sorted(G, key=lambda g: best[g])
    numbers = []
    for g in order:
        p = [x / total for x in prob[g]]
        alt = sorted((k for k in range(1, n + 1) if k != best[g]), key=lambda k: -p[k])[:2]
        numbers.append({"number": best[g], "certainty": round(100 * p[best[g]]),
                        "alternatives": [{"number": k, "chance": round(100 * p[k])} for k in alt if p[k] >= 0.05],
                        "why": why[g] or ["no rule applies; placed by the others and priest healing"]})
    return {"order": order, "numbers": numbers, "roles": roles}


# Rows inside a group, bottom row first: the first of these classes in a group
# takes the bottom row, the next the row above it, and so on. Classes not listed
# go above all of these. Same class: raid roster order.
ROW_PRIORITY = ("Hunter", "Priest", "Mage", "Paladin", "Druid", "Rogue", "Warrior")


def row_key(cls, tie=0):
    """Sort key, top row first."""
    return (-ROW_PRIORITY.index(cls) if cls in ROW_PRIORITY else -len(ROW_PRIORITY), tie)


def collect_groups(host, code, key, meta, fights):
    """Infer the raid's party setup (8 groups of 5) from party-only effects.

    Evidence, per fight: a party-only aura from caster X on player Y, and
    everyone healed by one Prayer of Healing cast (the caster's party). Each
    pair of players seen together in a fight scores 1, so the setup used in
    most fights wins over short swaps. Groups are built by joining the
    strongest pairs first, never past 5 players.
    """
    present = {f["id"] for f in fights}
    players = {p["id"]: p for p in meta.get("friendlies", [])
               if p.get("type") not in ("Pet", "NPC")
               and any(pf.get("id") in present for pf in p.get("fights", []))}
    owner = {p["id"]: p.get("petOwner") for p in meta.get("friendlyPets", [])}
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    first, last = windows[0][0], windows[-1][1]

    def fight_at(ts):
        # Between pulls counts as its own bucket, still useful evidence.
        return next((i for s, e, i in windows if s <= ts <= e), "between")

    def who(actor):
        actor = owner.get(actor, actor)
        return actor if actor in players else None

    seen = {}   # (a, b) with a < b -> set of fights
    why = {}    # player -> {(ability, other player): count}

    def together(fid, a, b, ability):
        if a is None or b is None or a == b:
            return
        seen.setdefault((min(a, b), max(a, b)), set()).add(fid)
        for x, y in ((a, b), (b, a)):
            d = why.setdefault(x, {})
            d[(ability, y)] = d.get((ability, y), 0) + 1

    flt = "ability.name in (%s)" % ", ".join('"%s"' % n for n in PARTY_AURAS)
    for ev in pull_events(host, code, key, "buffs", first, last, filter=flt):
        if ev.get("type") in ("applybuff", "refreshbuff", "removebuff"):
            together(fight_at(ev["timestamp"]), who(ev.get("sourceID")), who(ev.get("targetID")),
                     ev["ability"]["name"])

    # Prayer of Healing: one cast heals the caster's party at the same moment.
    casts = {}
    for ev in pull_events(host, code, key, "healing", first, last, filter='ability.name="Prayer of Healing"'):
        src = who(ev.get("sourceID"))
        if src is None:
            continue
        lst = casts.setdefault(src, [])
        if lst and ev["timestamp"] - lst[-1]["ts"] <= 100:
            lst[-1]["targets"].add(who(ev.get("targetID")))
        else:
            lst.append({"ts": ev["timestamp"], "targets": {who(ev.get("targetID"))}})
    for src, lst in casts.items():
        for c in lst:
            members = sorted({src} | {t for t in c["targets"] if t is not None})
            fid = fight_at(c["ts"])
            for i, a in enumerate(members):
                for b in members[i + 1:]:
                    together(fid, a, b, "Prayer of Healing")

    weight = {pair: len(fs) for pair, fs in seen.items()}

    # Join strongest pairs first (Kruskal-style), capped at 5 per group.
    group = {pid: {pid} for pid in players}
    for (a, b), w in sorted(weight.items(), key=lambda kv: -kv[1]):
        ga, gb = group[a], group[b]
        if ga is gb or len(ga) + len(gb) > GROUP_SIZE:
            continue
        ga |= gb
        for pid in gb:
            group[pid] = ga
    groups = {id(g): g for g in group.values()}.values()
    placed = [sorted(g) for g in groups if len(g) > 1]
    lonely = sorted(pid for g in groups if len(g) == 1 for pid in g)

    def score(pid, members):
        return sum(weight.get((min(pid, o), max(pid, o)), 0) for o in members if o != pid)

    # Players with no evidence fill the free slots; they're marked as unknown.
    placed.sort(key=lambda g: -len(g))
    while len(placed) < GROUPS:
        placed.append([])
    unplaced = []
    for pid in lonely:
        slot = next((g for g in placed if len(g) < GROUP_SIZE), None)
        (slot if slot is not None else unplaced).append(pid)

    out_players = {}
    for gi, g in enumerate(placed):
        for pid in g:
            total = sum(w for (a, b), w in weight.items() if pid in (a, b))
            mine = score(pid, g)
            reasons = sorted(why.get(pid, {}).items(), key=lambda kv: -kv[1])
            out_players[str(pid)] = {
                "group": gi,
                "confidence": round(100.0 * mine / total) if total else None,
                "evidence": ["%s with %s" % (ab, players[o]["name"]) for (ab, o), _ in reasons
                             if o in g][:6],
                "against": ["%s with %s" % (ab, players[o]["name"]) for (ab, o), _ in reasons
                            if o not in g][:4],
                "fights": sum(1 for pf in players[pid].get("fights", []) if pf.get("id") in present),
            }
    # Group order and row order inside each group. At every boss pull the game
    # logs one combatantinfo event per raid member, walking the raid roster in
    # its internal order (raid1 ... raid40). That order is the same pull after
    # pull and only changes when someone leaves or joins, and the default raid
    # UI lists each group's members in it. So: the roster order used at the
    # most pulls, and each group sorted by it.
    roster_pos, roster_pulls = {}, 0
    sequences, gear = {}, {}
    for ev in pull_events(host, code, key, "summary", first, last, filter='type="combatantinfo"'):
        sequences.setdefault(ev.get("fight"), []).append(ev.get("sourceID"))
        gs = gear_score(ev.get("gear"))
        if gs:  # best gear seen at any pull
            gear[ev.get("sourceID")] = max(gear.get(ev.get("sourceID"), 0), gs)
    if sequences:
        tally = {}
        for seq in sequences.values():
            tally[tuple(seq)] = tally.get(tuple(seq), 0) + 1
        best, roster_pulls = max(tally.items(), key=lambda kv: kv[1])
        roster_pos = {pid: i for i, pid in enumerate(best)}

    def in_group_key(pid):
        # Players not in that roster order (a substitute) go after the rest.
        return (roster_pos.get(pid, 10 ** 6), players[pid]["type"], players[pid]["name"])

    # The game's group numbers aren't in the log: infer them from each group's
    # makeup (see number_groups). Start from roster order so exact ties are stable.
    placed.sort(key=lambda g: min([in_group_key(p) for p in g] or [(10 ** 7,)]))
    bosses = {e["id"] for e in meta.get("enemies", []) if e.get("type") == "Boss"}
    numbering = number_groups(host, code, key, players, placed, first, last, fights, bosses, gear)
    order = numbering["order"]
    for new, old in enumerate(order):
        for pid in placed[old]:
            out_players[str(pid)]["group"] = new
            out_players[str(pid)]["rosterPos"] = roster_pos.get(pid)
    # A player left over (a 41st player, a swap) goes with the group their
    # evidence points to; the member they shared the fewest fights with is
    # likely who they swapped with.
    def fights_of(pid):
        return {pf.get("id") for pf in players[pid].get("fights", []) if pf.get("id") in present}

    extra = []
    for pid in unplaced:
        best = max(range(len(placed)), key=lambda i: score(pid, placed[i]))
        info = {"id": str(pid), "fights": len(fights_of(pid)), "group": None, "swappedWith": None}
        if score(pid, placed[best]) > 0:
            info["group"] = order.index(best)
            mine = fights_of(pid)
            overlap = {o: len(mine & fights_of(o)) / max(1, len(mine)) for o in placed[best]}
            o = min(overlap, key=overlap.get)
            if overlap[o] < 0.25:
                info["swappedWith"] = str(o)
        extra.append(info)

    classes = sorted({p["type"] for p in players.values()})
    return {
        "groups": [[str(p) for p in sorted(placed[i], key=lambda p: row_key(players[p]["type"], in_group_key(p)))] for i in order],
        "rowPriority": list(ROW_PRIORITY),
        "numbers": numbering["numbers"],
        "roles": {str(p): r for p, r in numbering["roles"].items()},
        "orderKnown": bool(roster_pos),
        "orderPulls": roster_pulls,
        "orderSamples": len(sequences),
        "unplaced": extra,
        "players": out_players,
        "roster": {str(pid): {"name": p["name"], "class": p["type"]} for pid, p in players.items()},
        "classIcons": {c: icon_data_uri(ACTOR_ICON_URL, c + ".jpg") for c in classes},
        "totalFights": len(fights),
    }


HURT_PCT = 80        # a player under this much health counts as hurt
NEGLECT_GAP = 10     # own-group member at least this many points lower than the target healed
# CROSS_SPELLS (single-target heals) comes from the class profile.
CROSS_STATS = ("casts", "own", "cross", "crossTank", "crossHurt", "neglect", "neglectTank", "neglectHpSum",
               "crossKnown", "crossSlots")


_HP_EVENTS = {}


def hp_events(host, code, key, first, last):
    """(damage taken by friendlies, all healing) with health readings; pulled once per run."""
    k = (host, code, first, last)
    if k not in _HP_EVENTS:
        _HP_EVENTS[k] = tuple(pull_events(host, code, key, kind, first, last, includeResources="true", **extra)
                              for kind, extra in (("damage-taken", {"hostility": 0}), ("healing", {})))
    return _HP_EVENTS[k]


_ALL_CASTS = {}


def all_casts(host, code, key, first, last):
    """Every cast event in [first, last], everyone's, with health readings; pulled once per run.

    The class pages filter this (class_casts) instead of each asking for their own casts."""
    k = (host, code, first, last)
    if k not in _ALL_CASTS:
        _ALL_CASTS[k] = pull_events(host, code, key, "casts", first, last, includeResources="true")
    return _ALL_CASTS[k]


def class_casts(host, code, key, first, last, names=None, any_class=False):
    """Cast events of this page's class in [first, last] (what sourceclass=CLASS asks the API for),
    only of these spells when names is given; any_class: every player's, not just this class's."""
    meta = get_json(host, "report/fights/" + code, key)
    mine = {a["id"] for a in meta.get("friendlies", []) if any_class or a.get("type") == CLASS}
    names = set(names) if names is not None else None
    return [ev for ev in all_casts(host, code, key, first, last)
            if ev.get("sourceID") in mine and (names is None or ev.get("ability", {}).get("name") in names)]


_HEALTH = {}


def player_health(host, code, key, first, last, ids):
    """{player: (times, health %)}: every health reading logged for them.

    With includeResources each event carries one actor's health, and
    resourceActor says whose: 1 is the source, 2 the target. So a player's
    health shows up on damage they take and heals they get (as target), and on
    heals they give and every spell they cast (as source). All of those count.
    Pulled once per run.
    """
    k = (host, code, first, last)
    if k not in _HEALTH:
        dmg, heal = hp_events(host, code, key, first, last)
        casts = all_casts(host, code, key, first, last)
        series = {}
        for evs in (dmg, heal, casts):
            for ev in evs:
                ra, hp, mx = ev.get("resourceActor"), ev.get("hitPoints"), ev.get("maxHitPoints")
                if ra not in (1, 2) or hp is None or not mx:
                    continue
                who = ev.get("sourceID") if ra == 1 else ev.get("targetID")
                series.setdefault(who, []).append((ev["timestamp"], 100.0 * hp / mx))
        _HEALTH[k] = series
    out = {}
    for p, s in _HEALTH[k].items():
        if p in ids:
            s = sorted(s)
            out[p] = ([t for t, _ in s], [h for _, h in s])
    return out


def collect_cross(host, code, key, fights, priests, comp):
    """Cross healing: priests' single-target heals outside their own group.

    Health of every player over time comes from player_health() (every logged
    reading: damage, heals got and given, own casts); a player's last reading
    in the current pull holds until the next one. For each heal a priest
    started on someone outside their group, at the moment they started casting:
      crossHurt: someone alive in their own group was under HURT_PCT;
      neglect:   and that own-group member was NEGLECT_GAP points lower than
                 the target they chose (their own group needed it more).
    Returns {fight id: {"players": {priest: stats}, "dest": {priest: {group or "out": casts}}}}.
    """
    import bisect
    group_of = {int(p): v["group"] for p, v in comp["players"].items()}
    for u in comp.get("unplaced", []):
        if u.get("group") is not None:
            group_of[int(u["id"])] = u["group"]
    members = {}
    for p, g in group_of.items():
        members.setdefault(g, []).append(p)
    roles = {int(p): r for p, r in comp.get("roles", {}).items()}
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    first, last = windows[0][0], windows[-1][1]

    def fight_at(ts):
        return next((i for s, e, i in windows if s <= ts <= e), None)

    fstart = {i: s for s, e, i in windows}
    # Health timeline per player.
    health = player_health(host, code, key, first, last, set(group_of))
    times = {p: ts for p, (ts, _) in health.items()}
    series = {p: list(zip(ts, hs)) for p, (ts, hs) in health.items()}

    def hp_at(p, t, since):
        # Health only changes through logged damage and heals (plus regen,
        # which only raises it), so the last reading holds until the next one.
        # Readings from before this pull don't count: players top up between pulls.
        ts = times.get(p)
        if not ts:
            return None
        i = bisect.bisect_right(ts, t) - 1
        if i < 0 or ts[i] < since:
            return None
        return series[p][i][1]

    out = {f["id"]: {"players": {}, "dest": {}} for f in fights}
    started = {}  # (priest, spell) -> begincast timestamp
    for ev in class_casts(host, code, key, first, last, CROSS_SPELLS):
        src, name, ts = ev.get("sourceID"), ev.get("ability", {}).get("name"), ev["timestamp"]
        if src not in priests:
            continue
        if ev.get("type") == "begincast":
            started[(src, name)] = ts
            continue
        if ev.get("type") != "cast":
            continue
        fid = fight_at(ts)
        tgt = ev.get("targetID")
        if fid is None or tgt is None:
            continue
        t0 = started.pop((src, name), None)
        when = t0 if t0 is not None and 0 <= ts - t0 <= 4000 else ts  # the moment they chose the target
        st = out[fid]["players"].setdefault(str(src), {k: 0 for k in CROSS_STATS})
        dest = out[fid]["dest"].setdefault(str(src), {})
        g = group_of.get(tgt)
        dk = str(g) if g is not None else "out"
        dest[dk] = dest.get(dk, 0) + 1
        st["casts"] += 1
        mine = group_of.get(src)
        if g is not None and g == mine:
            st["own"] += 1
            continue
        st["cross"] += 1
        tank = roles.get(tgt) == "tank"
        st["crossTank"] += tank
        if mine is None:
            continue
        since = fstart[fid]
        readings = [(hp_at(p, when, since), p) for p in members.get(mine, []) if p != src]
        st["crossKnown"] += sum(1 for hp, _ in readings if hp is not None)
        st["crossSlots"] += len(readings)
        hurt = [(hp, p) for hp, p in readings if hp is not None and 0 < hp < HURT_PCT]
        if not hurt:
            continue
        st["crossHurt"] += 1
        low = min(hurt)[0]
        thp = hp_at(tgt, when, since)
        thp = 100.0 if thp is None else thp  # no reading this pull: untouched, so full
        if thp is not None and low <= thp - NEGLECT_GAP:
            st["neglect"] += 1
            st["neglectTank"] += tank
            st["neglectHpSum"] += low
    return out


CLUTCH_LEVELS = (40, 35, 30, 25, 20, 15, 10, 5)  # the page's slider: a player under this much health is in danger
CLUTCH_PCT = CLUTCH_LEVELS[0]  # the slider's starting level
CLUTCH_POINTS = {"heal": 1, "special": 1}  # any clutch or predictive heal; a special answer (shield, BoP)


def collect_clutch(host, code, key, fights, priests, comp, enemies=None):
    """Clutch moments: a priest answering a player in danger.

    Worked out at each of CLUTCH_LEVELS (the page has a slider to pick one): a moment
    keeps, per level it counts at, [drop, reaction, first answer, predictive, drop start, health].
    A player is in danger from the first health reading under the level until
    a reading back at or above it (or death). Health comes from
    player_health(): every logged reading for that player, from damage they
    took, heals they got and gave, and their own casts.

    A clutch moment is a healer starting a hard-cast heal (CLUTCH_HARD) on
    that player while they're in danger and finishing it (it lands), or
    casting an instant heal (CLUTCH_INSTANT, e.g. Holy Shock) on them: a
    clutch heal. Special answers (CLUTCH_SPECIAL: Power Word: Shield, Blessing
    of Protection) cast on them count too, under their own type.
    A predictive heal ("pred") is a hard cast started before the drop that
    lands while they're in danger: the healer saw it coming. Its react is
    negative (how long before the drop the cast started).
    Reaction time: from the reading that put them under the level to the
    healer starting the cast. A healer's first answer to a drop is their
    reaction; later casts on the same drop are follow-ups, shown but not used
    for reaction averages. Predictive heals don't count toward reaction
    averages either.
    Returns the moments, every drop (so the page can count unanswered ones per
    view) and a summary; the page builds the scores per view.
    """
    import bisect
    roster = {int(p): v for p, v in comp["roster"].items()}
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    first, last = windows[0][0], windows[-1][1]

    def fight_of(ts):
        return next(((s, e, i) for s, e, i in windows if s <= ts <= e), None)

    def name(a):
        if a in roster:
            return roster[a]["name"]
        return priests.get(a) or (enemies or {}).get(a)

    health = player_health(host, code, key, first, last, set(roster))

    def hp_at(t, ts, since):
        times, hps = health.get(t, ((), ()))
        j = bisect.bisect_right(times, ts) - 1
        if j < 0 or times[j] < since:
            return None
        return hps[j]

    # Drops at each level: each stretch a player spent under it, per pull.
    def find_drops(pct):
        out = []  # [target, fight id, start ts, end ts or None, lowest]
        for t, (times, hps) in health.items():
            for s, e, fid in windows:
                lo, hi = bisect.bisect_left(times, s), bisect.bisect_right(times, e)
                cur = None
                for ts, hp in zip(times[lo:hi], hps[lo:hi]):
                    if cur is None and 0 < hp < pct:
                        cur = [t, fid, ts, None, hp]
                    elif cur is not None:
                        if hp <= 0 or hp >= pct:
                            cur[3] = ts
                            out.append(cur)
                            cur = None
                        else:
                            cur[4] = min(cur[4], hp)
                if cur is not None:
                    cur[3] = e
                    out.append(cur)
        return out

    level_drops = {pct: find_drops(pct) for pct in CLUTCH_LEVELS}
    level_index = {}
    for pct, drops in level_drops.items():
        idx = level_index[pct] = {}
        for i, d in enumerate(drops):
            idx.setdefault(d[0], []).append(i)

    def drop_at(pct, t, ts):
        drops = level_drops[pct]
        for i in level_index[pct].get(t, []):
            if drops[i][2] <= ts < drops[i][3] or (drops[i][2] <= ts and drops[i][3] == ts):
                return i
        return None

    dmg_evs, heal_evs = hp_events(host, code, key, first, last)
    tl = {}  # target -> [entry], everything that happened to them
    for ev in list(dmg_evs) + list(heal_evs):
        t, typ = ev.get("targetID"), ev.get("type")
        if t not in roster or typ not in ("damage", "heal", "absorbed"):
            continue
        tl.setdefault(t, []).append({
            "ts": ev["timestamp"], "k": {"damage": "dmg", "heal": "heal", "absorbed": "abs"}[typ],
            "src": ev.get("sourceID"), "ab": ev.get("ability", {}).get("name", "?"), "amt": ev.get("amount", 0),
            "x": ev.get("absorbed", 0) if typ == "damage" else ev.get("overheal", 0),
            "tick": bool(ev.get("tick"))})
    for t in tl:
        tl[t].sort(key=lambda e: e["ts"])

    def seq(t, lo, hi, focus, f_start):
        out = []
        for e in tl.get(t, []):
            if lo <= e["ts"] <= hi:
                hp = hp_at(t, e["ts"], f_start)
                out.append([e["ts"] - f_start, e["k"], name(e["src"]) or "unknown", e["ab"], e["amt"], e["x"],
                            None if hp is None else round(hp), e["tick"]])
        if len(out) > 22:  # keep the events nearest the cast
            out.sort(key=lambda r: abs(r[0] - (focus - f_start)))
            out = sorted(out[:22], key=lambda r: r[0])
        return out

    moments, started, answered = [], {}, set()
    for ev in class_casts(host, code, key, first, last, CLUTCH_HARD + CLUTCH_INSTANT + tuple(CLUTCH_SPECIAL)):
        src, spell, ts = ev.get("sourceID"), ev.get("ability", {}).get("name"), ev["timestamp"]
        if src not in priests:
            continue
        if ev.get("type") == "begincast":
            started[(src, spell)] = ts
            continue
        if ev.get("type") != "cast":
            continue
        t0 = started.pop((src, spell), None)
        hard = spell in CLUTCH_HARD
        begin = t0 if hard and t0 is not None and 0 <= ts - t0 <= 4000 else ts
        t, fw = ev.get("targetID"), fight_of(ts)
        if fw is None or t not in roster:
            continue
        # Health just before the cast: an instant (Lay on Hands, Holy Shock) heals in
        # the same millisecond, so a reading at the cast itself is already healed.
        hp_begin, hp_land = hp_at(t, begin - 1, fw[0]), hp_at(t, ts - 1, fw[0])
        levels = {}  # level -> [drop index, reaction, first answer, predictive, drop start (pull time), health]
        for pct in CLUTCH_LEVELS:
            drops = level_drops[pct]
            if hp_begin is not None and 0 < hp_begin < pct:
                di, pred, hp = drop_at(pct, t, begin - 1), False, hp_begin  # started in danger: a reaction
            elif hard:
                # Predictive: started while they were fine (or untouched this pull), and it
                # landed while they were under the level: the drop came after the cast started.
                # Health at landing is the last reading before it.
                if hp_land is None or not 0 < hp_land < pct:
                    continue
                di = drop_at(pct, t, ts - 1)
                if di is None or drops[di][2] < begin:
                    continue
                pred, hp = True, hp_land
            else:
                continue
            if di is None:
                continue
            first_answer = (pct, di, src) not in answered
            answered.add((pct, di, src))
            levels[pct] = [di, begin - drops[di][2], first_answer, pred, drops[di][2] - fw[0], round(hp)]
        if not levels:
            continue
        top = max(levels)  # the highest level: its drop starts first, so the events shown cover every level
        d = level_drops[top][levels[top][0]]
        # What the cast did: the matching heal (or shield absorbs) and the health right after it.
        landed = [e for e in tl.get(t, []) if e["src"] == src and e["ab"] == spell and ts <= e["ts"] <= ts + 300
                  and e["k"] == "heal"]
        amount = sum(e["amt"] for e in landed)
        over = sum(e["x"] for e in landed)
        if spell == "Power Word: Shield":
            amount = sum(e["amt"] for e in tl.get(t, []) if e["src"] == src and e["k"] == "abs"
                         and ts <= e["ts"] <= ts + 30000)
        times, hps = health.get(t, ((), ()))
        j = bisect.bisect_right(times, ts + 300)
        after = hps[j - 1] if j and times[j - 1] >= ts else (hps[j] if j < len(hps) else None)
        moments.append({"type": CLUTCH_SPECIAL[spell][0] if spell in CLUTCH_SPECIAL else "heal", "cls": CLASS,
                        "fight": fw[2], "ts": ts,
                        "rel": ts - fw[0], "begin": begin - fw[0],
                        "lv": {str(p): v for p, v in levels.items()},
                        "priest": str(src), "target": str(t), "spell": spell,
                        "amount": amount, "over": over, "after": None if after is None else round(after),
                        "seq": seq(t, max(d[2] - 2000, begin - 10000), ts + 3000, begin, fw[0])})
    moments.sort(key=lambda m: m["ts"])

    deaths = len(get_json(host, "report/tables/deaths/" + code, key, start=first, end=last).get("entries", []))
    lows = [(hp, t) for t, (_, hps) in health.items() for hp in hps if hp > 0]
    lowest = min(lows) if lows else None
    summary = "%d player death%s in this log" % (deaths, "" if deaths == 1 else "s")
    if lowest:
        summary += "; the lowest anyone's health was logged at was %d%% (%s)" % (lowest[0], roster[lowest[1]]["name"])
    fstart = {i: s for s, e, i in windows}
    return {"moments": moments, "summary": summary + ".", "points": CLUTCH_POINTS,
            "levels": {str(p): [[str(d[0]), d[1], d[2] - fstart[d[1]], d[3] - fstart[d[1]], round(d[4])] for d in drops]
                       for p, drops in level_drops.items()},
            "rules": {"low": CLUTCH_PCT, "levels": list(CLUTCH_LEVELS), "hard": list(CLUTCH_HARD), "instant": list(CLUTCH_INSTANT),
                      "special": [{"spell": s, "key": k, "label": lab, "one": one}
                                  for s, (k, lab, one) in CLUTCH_SPECIAL.items()]}, "fightNames": {str(f["id"]): f.get("name", "?") for f in fights}}


def merge_clutch(parts):
    """One Clutch Moments section from each class page's: every healer's moments, each tagged with
    their class ("cls"), and "healers": {id: {name, cls, fights}}. Drops are the same on every page
    (they come from players' health, not from the healers), so the first page's are kept."""
    if not parts:
        return None
    first = next(iter(parts.values()))["data"]
    out = {k: v for k, v in first.items() if k not in ("moments", "rules")}
    out["moments"] = sorted((m for p in parts.values() for m in p["data"]["moments"]), key=lambda m: m["ts"])
    out["healers"] = {pid: h for p in parts.values() for pid, h in p["healers"].items()}
    rules = dict(first["rules"])
    rules["byClass"] = {cls: {"hard": p["data"]["rules"]["hard"], "instant": p["data"]["rules"]["instant"],
                              "special": p["data"]["rules"]["special"]} for cls, p in parts.items()}
    rules["hard"] = [s for p in parts.values() for s in p["data"]["rules"]["hard"]]
    rules["instant"] = [s for p in parts.values() for s in p["data"]["rules"]["instant"]]
    rules["special"] = [s for p in parts.values() for s in p["data"]["rules"]["special"]]
    out["rules"] = rules
    return out


TOP_TARGETS = 5


def collect_top_targets(host, code, key, meta, fights, priests, comp, scopes, spells):
    """Each priest's top healing targets per view, for the overview's hover cards.

    Effective healing (heals plus Power Word: Shield absorbs, overhealing left
    out, as in the healing table) per target, from the healing events, summed
    per fight. Each scope gets {priest: {"heal"|"trash"|"boss": {"total": n,
    "top": [[name, class, amount], ...]}}}: all its fights, its trash fights
    and its boss fights, matching the Healing, Trash and Boss columns; and
    "s<column>" for each spell rank column (e.g. "sFlash Heal|7"), all fights.
    Each also has "over": the overhealing of those heals (shield absorbs have none).
    """
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    first, last = windows[0][0], windows[-1][1]
    is_boss = {f["id"]: bool(f.get("boss")) for f in fights}
    who = {int(p): (v["name"], v["class"]) for p, v in comp["roster"].items()}
    for a in meta.get("friendlies", []):
        who.setdefault(a["id"], (a["name"], a.get("type", "")))
    for a in meta.get("friendlyPets", []):
        who.setdefault(a["id"], (a["name"], "Pet"))
    for a in meta.get("enemies", []) + meta.get("enemyPets", []):
        who.setdefault(a["id"], (a["name"], "Enemy"))
    per = {}  # fight -> priest -> "all" or spell column -> target -> amount
    amt = {}  # fight -> priest -> target -> spell name -> [healing, overhealing]
    col_of = {s["guid"]: g for g, s in spells.items()}  # spell id -> its rank's column
    # Some heals log under another id than their cast (Holy Shock): use the
    # spell's column by name when it has only one rank in this log.
    by_name = {}
    for g, s in spells.items():
        by_name.setdefault(s["name"], []).append(g)
    for ev_name, cols in by_name.items():
        if len(cols) == 1:
            col_of[ev_name] = cols[0]
    starts = [w[0] for w in windows]
    import bisect
    for ev in hp_events(host, code, key, first, last)[1]:
        src = ev.get("sourceID")
        amount = ev.get("amount") or 0
        over = (ev.get("overheal") or 0) if ev.get("type") == "heal" else 0
        if src not in priests or ev.get("type") not in ("heal", "absorbed") or not (amount or over):
            continue
        i = bisect.bisect_right(starts, ev["timestamp"]) - 1
        if i < 0 or ev["timestamp"] > windows[i][1]:
            continue
        mine = per.setdefault(windows[i][2], {}).setdefault(src, {})
        tgt = ev.get("targetID")
        ab = ev.get("ability", {})
        if tgt is not None:  # Healing Heatmap: healing and overhealing per target, per spell
            hs = amt.setdefault(windows[i][2], {}).setdefault(src, {}).setdefault(tgt, {})
            hs = hs.setdefault(ab.get("name") or "?", [0, 0])
            hs[0] += amount
            hs[1] += over
        for bucket in ("all", col_of.get(ab.get("guid")) or col_of.get(ab.get("name"))):
            if bucket:
                if amount:
                    t = mine.setdefault(bucket, {})
                    t[tgt] = t.get(tgt, 0) + amount
                mine["over:" + bucket] = mine.get("over:" + bucket, 0) + over
    for sc in scopes:
        out = {}
        cols = [("heal", "all", lambda f: True), ("trash", "all", lambda f: not is_boss[f]),
                ("boss", "all", lambda f: is_boss[f])] + [("s" + g, g, lambda f: True) for g in spells]
        for col, bucket, keep in cols:
            sums, overs = {}, {}
            for fid in sc["fights"]:
                if keep(fid):
                    for src, buckets in per.get(fid, {}).items():
                        mine = sums.setdefault(src, {})
                        for tgt, n in buckets.get(bucket, {}).items():
                            mine[tgt] = mine.get(tgt, 0) + n
                        overs[src] = overs.get(src, 0) + buckets.get("over:" + bucket, 0)
            for src, mine in sums.items():
                top = sorted(mine.items(), key=lambda kv: -kv[1])[:TOP_TARGETS]
                out.setdefault(str(src), {})[col] = {
                    "total": sum(mine.values()), "over": overs.get(src, 0),
                    "top": [[who.get(t, ("Unknown", ""))[0], who.get(t, ("", ""))[1], n] for t, n in top]}
        # Dispels and Fear Ward heal nothing: their card lists the players they went to most, by casts.
        for g, s in spells.items():
            if s["name"] not in TARGET_ONLY:
                continue
            sums = {}
            for fid in sc["fights"]:
                for src, cols in DISPEL_TARGETS.get(fid, {}).items():
                    mine = sums.setdefault(src, {})
                    for tgt, n in cols.get(g, {}).items():
                        mine[tgt] = mine.get(tgt, 0) + n
            for src, mine in sums.items():
                if mine:
                    top = sorted(mine.items(), key=lambda kv: -kv[1])[:TOP_TARGETS]
                    out.setdefault(str(src), {})["s" + g] = {
                        "total": sum(mine.values()), "over": 0, "unit": "casts",
                        "top": [[who.get(t, ("Unknown", ""))[0], who.get(t, ("", ""))[1], n] for t, n in top]}
        sc["top"] = out
        # Healing Heatmap's Healing and Overhealing maps: per priest and target,
        # thamt = [healing, overhealing]; thsp = spells on them as [name, healing, overhealing].
        sums = {}
        for fid in sc["fights"]:
            for src, per_tgt in amt.get(fid, {}).items():
                for tgt, by_spell in per_tgt.items():
                    mine = sums.setdefault(str(src), {}).setdefault(str(tgt), {})
                    for name, (h, o) in by_spell.items():
                        row = mine.setdefault(name, [0, 0])
                        row[0] += h
                        row[1] += o
        sc["thamt"] = {src: {tgt: [sum(r[0] for r in by.values()), sum(r[1] for r in by.values())]
                             for tgt, by in per_tgt.items()} for src, per_tgt in sums.items()}
        sc["thsp"] = {src: {tgt: [[n, h, o] for n, (h, o) in sorted(by.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:6]]
                            for tgt, by in per_tgt.items()} for src, per_tgt in sums.items()}


# ---------------------------------------------------------------- trinkets

# Trinkets by item id: (name, buff spell id or None, value model, effect text).
# The log names a use by its buff, not the trinket (Zandalarian Hero Charm shows as
# Unstable Power), and a use is not always logged as a cast, so uses are read from
# the buff's own events. Value models:
#   ("charges", n, c)  +n healing power on each of the next c heals; each heal uses a charge
#   ("stacks", n, c)   +n healing power per stack, c stacks; each spell cast takes one off
#   ("power", n)       +n healing power while the buff is up
#   ("speed", f, s)    cast time of spell s cut by f (0.40 = 40% faster) while the buff is up
#   ("mana", n)        each spell costs n less mana while the buff is up
#   ("haste", f)       casting speed up by f (0.33 = 33%) on every hard cast while the buff is up
#   ("absorb", s)      heals leave a shield (spell s) on the target; value = what the shields absorbed
#   ("build", n, c, s) each spell cast adds a stack of buff s (+n healing per stack, up to c);
#                      a spell gets the stacks already up when it is cast
#   ("restore", n)     restores n mana
#   ("heal", s)        heals a target with spell s; value = the healing it did (overhealing kept apart)
#   ("none",)          a use with no healing value (PvP trinkets and the like)
#   ("equip", n, m)    passive: +n healing power and m mana per 5 sec, in every pull it was worn
#   ("regen", s, ms)   passive proc (buff s, ms long): mana regeneration goes on while casting
#   None               passive with no healing value
# Effects are from Wowhead Classic. A trinket not listed here still shows, by its item id.
TRINKETS = {
    23047: ("Eye of the Dead", 28780, ("charges", 450, 5), "+450 healing power on the next 5 heals within 30 sec"),
    19950: ("Zandalarian Hero Charm", 24659, ("stacks", 34, 12),
            "+408 healing, 34 less with each spell cast, for 20 sec (shows as Unstable Power)"),
    18820: ("Talisman of Ephemeral Power", 23271, ("power", 175), "+175 healing power for 15 sec"),
    19990: ("Blessed Prayer Beads", 24354, ("power", 190), "+190 healing power for 20 sec"),
    22268: ("Draconic Infused Emblem", 27675, ("power", 190), "+190 healing power (and +100 spell damage) for 15 sec"),
    23046: ("The Restrained Essence of Sapphiron", 28779, ("power", 130), "+130 healing power for 20 sec"),
    19958: ("Hazza'rah's Charm of Healing", 24546, ("speed", 0.40, "Greater Heal"),
            "Greater Heal casts 40% faster, healing spells cost 5% less, for 15 sec (shows as Rapid Healing)"),
    11832: ("Burst of Knowledge", 15646, ("mana", 100), "spells cost 100 less mana for 10 sec"),
    209613: ("Insignia of the Alliance", 23276, ("none",), "PvP trinket: breaks fear, stun and other loss of control"),
    209614: ("Insignia of the Alliance", 23276, ("none",), "PvP trinket: breaks fear, stun and other loss of control"),
    # Paladin trinkets
    21625: ("Scarab Brooch", 26467, ("absorb", 26470),
            "heals leave a shield absorbing 15% of the amount healed, 30 sec (shows as Persistent Shield)"),
    19343: ("Scrolls of Blinding Light", 23733, ("haste", 0.33),
            "spell casting speed up 33% for 20 sec (shows as Blinding Light)"),
    22678: ("Talisman of Ascendance", 28200, ("build", 75, 5, 28204),
            "next 5 spells in 20 sec each add +75 healing, stacking to +375; ends on the 6th spell (shows as Ascendance)"),
    11819: ("Second Wind", None, ("restore", 300), "restores 30 mana a second for 10 sec"),
    12930: ("Briarwood Reed", None, ("equip", 29, 0), "passive: +29 spell damage and healing"),
    13966: ("Mark of Tyranny", None, None, "passive: armor, arcane resistance and dodge (a tanking trinket)"),
    19431: ("Styleen's Impeding Scarab", None, None, "passive: block and armor (a tanking trinket)"),
    18472: ("Royal Seal of Eldre'Thalas", None, ("equip", 22, 0), "passive: +22 healing and +150 armor"),
    17774: ("Mark of the Chosen", None, None, "passive: chance when hit to raise all stats for 1 min"),
    17744: ("Heart of Noxxion", None, ("none",), "removes a poison effect"),
    18634: ("Gyrofreeze Ice Reflector", None, ("none",), "reflects Frost spells for 5 sec"),
    20512: ("Sanctified Orb", None, ("none",), "+3% critical strike chance for 25 sec (crit isn't valued here)"),
    19812: ("Rune of the Dawn", None, None, "passive: +48 spell damage against undead"),
    # Use trinkets that leave no buff: their use is a cast (CAST_OF)
    23027: ("Warmth of Forgiveness", None, ("restore", 500), "restores 500 mana (shows as Mana Infusion)"),
    18637: ("Major Recombobulator", None, ("heal", 23064),
            "heals a target and restores mana to it (shows as Recombobulate)"),
    4397: ("Gnomish Cloaking Device", None, ("none",), "invisibility for 10 sec (shows as Cloaking)"),
    11122: ("Carrot on a Stick", None, None, "passive: mount speed"),
    # Druid passives seen (healing and feral)
    18470: ("Royal Seal of Eldre'Thalas", None, ("equip", 44, 0), "passive: +44 healing"),
    11815: ("Hand of Justice", None, None, "passive: chance of an extra melee attack (feral)"),
    13965: ("Blackhand's Breadth", None, None, "passive: +crit (feral)"),
    22321: ("Heart of Wyrmthalak", None, None, "passive: chance on hit to deal fire damage (feral)"),
    19395: ("Rejuvenating Gem", None, ("equip", 66, 9), "passive: +66 healing, 9 mana per 5 sec"),
    18469: ("Royal Seal of Eldre'Thalas", None, ("equip", 33, 4), "passive: +33 healing, 4 mana per 5 sec"),
    19288: ("Darkmoon Card: Blue Dragon", None, ("regen", 23684, 15000),
            "passive: 2% chance on a spell cast that mana regeneration continues in full while casting, for 15 sec "
            "(shows as Aura of the Blue Dragon)"),
}
# Longest each buff lasts; a use never runs past this, even when its end is missing from the log.
# Trinkets whose use is logged as a cast of this spell, not a buff.
CAST_OF = {23027: 28760, 18637: 23064, 4397: 4079}
BUFF_MS = {28780: 30000, 24659: 20000, 23271: 15000, 28779: 20000, 24546: 15000, 15646: 10000,
           26467: 30000, 23733: 20000, 28200: 20000, 23276: 10000, 24354: 20000, 27675: 15000, 23684: 15000}
# Use trinkets that also have a passive part: (+healing, mana per 5 sec) while worn.
EQUIP_PART = {23047: (70, 0), 23046: (40, 0), 11832: (12, 0), 11819: (22, 0), 23027: (0, 10)}
# Healing power coefficients (share of +healing a heal gets), Classic Era healer spells.
# HoTs are per tick: Renew 100% over 5 ticks, Rejuvenation 80% over 4. Regrowth's entry is its
# direct heal (28.6%); its HoT gets 70% more, spread over its ticks (HOT_PART).
# Lower ranks of Lesser Heal and Healing Touch have shorter casts, so a smaller share (cast time / 3.5).
RANK_CAST = {("Lesser Heal", 1): 1.5, ("Lesser Heal", 2): 2.0,
             ("Healing Touch", 1): 1.5, ("Healing Touch", 2): 2.0, ("Healing Touch", 3): 2.5, ("Healing Touch", 4): 3.0}
HEAL_COEF = {"Flash Heal": 1.5 / 3.5, "Heal": 3 / 3.5, "Greater Heal": 3 / 3.5, "Lesser Heal": 2.5 / 3.5,
             "Renew": 1.0 / 5, "Prayer of Healing": 3 / 3.5 / 3, "Desperate Prayer": 1.5 / 3.5,
             "Holy Nova": 1.5 / 3.5 / 3,
             "Flash of Light": 1.5 / 3.5, "Holy Light": 2.5 / 3.5, "Holy Shock": 1.5 / 3.5,
             "Healing Touch": 3.5 / 3.5, "Regrowth": 0.286, "Rejuvenation": 0.8 / 4}
HOT_TOTAL = {"Renew": 1.0, "Rejuvenation": 0.8}  # whole-HoT coefficient of each class's HoT
HOT_PART = {"Regrowth": 0.7}                     # HoT part of a heal that also lands a direct heal
# Ranks learned below level 20 get less of the +healing: 3.75% less for each level under 20.
LOW_RANK_LEVEL = {("Holy Light", 1): 1, ("Holy Light", 2): 6, ("Holy Light", 3): 14,
                  ("Lesser Heal", 1): 1, ("Lesser Heal", 2): 4, ("Lesser Heal", 3): 10,
                  ("Heal", 1): 16, ("Renew", 1): 8, ("Renew", 2): 14,
                  ("Healing Touch", 1): 1, ("Healing Touch", 2): 8, ("Healing Touch", 3): 14,
                  ("Rejuvenation", 1): 4, ("Rejuvenation", 2): 10, ("Rejuvenation", 3): 16,
                  ("Regrowth", 1): 12}


def heal_coef(ev):
    """Share of +healing that a heal event gets (its spell's coefficient, cut for low ranks)."""
    ab = ev.get("ability", {})
    ct = RANK_CAST.get((ab.get("name"), RANK_OF.get(ab.get("guid"))))
    return (ct / 3.5 if ct else HEAL_COEF.get(ab.get("name"), 0)) * rank_factor(ev)


def rank_factor(ev):
    """1, or less for a rank learned below level 20 (3.75% less for each level under 20)."""
    ab = ev.get("ability", {})
    lvl = LOW_RANK_LEVEL.get((ab.get("name"), RANK_OF.get(ab.get("guid"))))
    return 1 - max(0, 20 - lvl) * 0.0375 if lvl else 1
HOT_TICKS = {"Regrowth": 7}  # ticks of the HoT part of a heal that also lands a direct heal
PASSIVE_MODELS = ("equip", "regen")
HASTE_MANA_CUT = 0.05  # Hazza'rah's Charm of Healing: healing spells cost 5% less in the buff


def power_coef(ev):
    """Share of +healing power a heal event gets: heal_coef, except the HoT ticks of a heal that
    also lands a direct heal (Regrowth), which share HOT_PART of it."""
    name = ev.get("ability", {}).get("name")
    if ev.get("tick") and name in HOT_PART:
        return HOT_PART[name] / HOT_TICKS.get(name, 7) * rank_factor(ev)
    return heal_coef(ev)


def regen_per_sec(spirit):
    """Mana a second from spirit, outside the 5 second rule (Classic Era: a tick every 2 sec of
    12.5 + spirit/4 for priests, 15 + spirit/5 for paladins and druids). Talents that keep some
    regeneration going while casting (Meditation, Reflection) aren't counted."""
    tick = 12.5 + spirit / 4 if CLASS == "Priest" else 15 + spirit / 5
    return tick / 2


TRINKET_CLASSES = ("Priest", "Paladin", "Druid")  # pages with a Trinket Usage section
PREPULL_MS = 60000  # a use this long before a pull, with its buff still up at the pull, is a pre-pull use


def buff_sessions(events, cap):
    """Split one player's events for one buff into uses.

    A use starts at applybuff, or at the first stack change when the log has no
    applybuff for it, and ends at removebuff (never later than cap after its start).
    Each use is {"start", "end", "drops": [(time, stack before, stack after)]}: every
    time a stack (or the last one) went away while the buff was up.
    """
    out, cur = [], None
    for ts, kind, stack in events:
        if cur and ts > cur["start"] + cap + 1000:
            out.append(cur)
            cur = None
        if kind == "applybuff":
            if cur:
                out.append(cur)
            cur = {"start": ts, "end": None, "drops": [], "stack": None}
        elif kind in ("applybuffstack", "refreshbuff"):
            if not cur:
                cur = {"start": ts, "end": None, "drops": [], "stack": None}
            if stack is not None:
                cur["stack"] = stack
        elif kind == "removebuffstack":
            if not cur:  # no applybuff logged: the use started just before this
                cur = {"start": ts, "end": None, "drops": [], "stack": None}
            before = cur["stack"] if cur["stack"] is not None else (stack or 0) + 1
            cur["drops"].append((ts, before, stack or 0))
            cur["stack"] = stack
        elif kind == "removebuff":
            if not cur:
                continue
            cur["end"] = ts
            cur["removed"] = cur["stack"]
            out.append(cur)
            cur = None
    if cur:
        out.append(cur)
    for s in out:
        s["end"] = min(s["end"] if s["end"] is not None else s["start"] + cap, s["start"] + cap + 500)
    return out


def collect_trinkets(host, code, key, meta, fights, priests, scopes):
    """Each priest's trinkets and how their use trinkets were used, per view.

    Gear comes from the combatantinfo event logged at each pull. Uses come from the
    trinket's buff (see buff_sessions). A use counts in the fight it started in; a
    use up to a minute before a pull whose buff is still up when the pull starts is a
    pre-pull use of that fight. Value:
      charges  for each charge used, the heals landing at that moment get the bonus
               times the spell's coefficient, less any overhealing on them; a charge
               used by a Renew (no heal at that moment) gets the bonus times the share
               of that priest's Renew healing that was not overhealing
      stacks   the same, the bonus being the stacks left before that cast times n
      power    every heal in the window: bonus times coefficient, less overhealing
      speed    cast time saved on the trinket's spell (Greater Heal) cast in the window
               (the 1.5 sec global cooldown is the floor), and the extra casts that time
               is worth at the priest's average hard cast time
      mana     spells cast in the window, times the mana each one saved
    Returns {"items": {id: {...}}, "players": {pid: [item ids]}}; each scope gets
    "trinkets": {pid: {item id: {"uses", "pre", "heal", "buffed", "charges", "chargesMax",
    "savedMs", "extra", "casts"}}}.
    """
    duration = meta["end"] - meta["start"]
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    first, last = windows[0][0], windows[-1][1]

    # Gear: the trinket slots (13th and 14th items) of each priest, over every pull.
    gear, icons = {}, {}
    logged = {}  # player -> [(time, trinket ids, spirit)] at each pull with gear logged
    start = first
    while start is not None:
        page = get_json(host, "report/events/summary/" + code, key, start=start, end=last,
                        filter='type="combatantinfo"')  # same as the others, so it's asked once
        for ev in page.get("events", []):
            src = ev.get("sourceID")
            if ev.get("type") != "combatantinfo" or src not in priests:
                continue
            ids = []
            for it in ev.get("gear", [])[12:14]:
                if it.get("id"):
                    ids.append(it["id"])
                    gear.setdefault(src, [])
                    if it["id"] not in gear[src]:
                        gear[src].append(it["id"])
                    icons[it["id"]] = it.get("icon", "")
            logged.setdefault(src, []).append((ev["timestamp"], ids, ev.get("spirit") or 0))
        start = page.get("nextPageTimestamp")

    def worn_at(src, t):
        """(trinket ids, spirit) of a player at time t: the gear logged at the latest pull that logged it
        (boss pulls; trash pulls carry the gear from before), else the first one logged."""
        rows = sorted(logged.get(src, []), key=lambda r: r[0])
        if not rows:
            return [], 0
        before = [r for r in rows if r[0] <= t + 1000]
        r = before[-1] if before else rows[0]
        return r[1], r[2]

    # Uses of known trinkets: their buff on the priest wearing them.
    uses = []  # (start, end, priest, item, use)
    for item in sorted({i for ids in gear.values() for i in ids}):
        spell = TRINKETS.get(item, (None, None))[1]
        if not spell:
            continue
        events = {}
        for ev in pull_events(host, code, key, "buffs", 0, duration, abilityid=spell, hostility=0):
            tgt = ev.get("targetID")
            if tgt in priests and item in gear.get(tgt, []):
                events.setdefault(tgt, []).append((ev["timestamp"], ev.get("type"), ev.get("stack")))
        for tgt, evs in events.items():
            for s in buff_sessions(evs, BUFF_MS.get(spell, 30000)):
                uses.append((s["start"], s["end"], tgt, item, s))
    # Trinkets with no buff: a cast of their use spell is a use.
    for item in sorted({i for ids in gear.values() for i in ids} & set(CAST_OF)):
        for ev in pull_events(host, code, key, "casts", 0, duration, abilityid=CAST_OF[item]):
            src = ev.get("sourceID")
            if ev.get("type") == "cast" and src in priests and item in gear.get(src, []):
                uses.append((ev["timestamp"], ev["timestamp"] + 1000, src, item, {}))
    # Unlisted trinkets: a cast with the item's icon is a use (no value known).
    # Listed use trinkets with no buff to read (Second Wind) are found the same way, and keep their value.
    unknown_icon = {icons[i]: i for i in icons if icons[i] and (
        i not in TRINKETS or (TRINKETS[i][1] is None and TRINKETS[i][2] and i not in CAST_OF
                              and TRINKETS[i][2][0] not in PASSIVE_MODELS))}
    if unknown_icon:
        for ev in pull_events(host, code, key, "casts", 0, duration, sourceclass=CLASS):
            src, ab = ev.get("sourceID"), ev.get("ability", {})
            item = unknown_icon.get(ab.get("abilityIcon"))
            if ev.get("type") == "cast" and src in priests and item in gear.get(src, []) \
                    and ab.get("name") not in TRACKED_INDEX:
                uses.append((ev["timestamp"], ev["timestamp"] + 10000, src, item, {}))

    def fight_at(t):
        return next((i for s, e, i in windows if s <= t <= e), None)

    heals = [ev for ev in hp_events(host, code, key, first, last)[1]
             if ev.get("type") == "heal" and ev.get("sourceID") in priests]
    absorbs = [ev for ev in hp_events(host, code, key, first, last)[1]
               if ev.get("type") == "absorbed" and ev.get("sourceID") in priests
               and ev.get("ability", {}).get("guid") in {m[1] for _, _, m, _ in TRINKETS.values() if m and m[0] == "absorb"}]
    # Stack buffs read for "build" trinkets (Talisman of Ascendance), by (player, buff).
    stack_events = {}
    for item in {i for ids in gear.values() for i in ids}:
        m = (TRINKETS.get(item) or (None, None, None))[2]
        if m and m[0] == "build":
            for ev in pull_events(host, code, key, "buffs", 0, duration, abilityid=m[3], hostility=0):
                if ev.get("targetID") in priests:
                    stack_events.setdefault((ev["targetID"], m[3]), []).append(
                        (ev["timestamp"], ev.get("type"), ev.get("stack")))
    avg_cast = {}  # average hard cast time per priest, global cooldown as the floor
    for src, rows in HARD_DONE.items():
        if rows:
            avg_cast[src] = sum(max(1500, e - b) for b, e, _ in rows) / len(rows)
    # Casts by the class, for HoT snapshots, mana costs and the effective value.
    import bisect
    starts = [w[0] for w in windows]

    def fid_at(t):
        k = bisect.bisect_right(starts, t) - 1
        return windows[k][2] if k >= 0 and t <= windows[k][1] else None

    casts_of, hot_cast = {}, {}  # player -> [(time, guid, name)]; (player, target, HoT) -> [times]
    for ev in class_casts(host, code, key, first, last):
        if ev.get("type") != "cast" or ev.get("sourceID") not in priests:
            continue
        ab = ev.get("ability", {})
        casts_of.setdefault(ev["sourceID"], []).append((ev["timestamp"], ab.get("guid"), ab.get("name")))
        if ab.get("name") in HOT_TOTAL or ab.get("name") in HOT_PART:
            hot_cast.setdefault((ev["sourceID"], ev.get("targetID"), ab.get("name")), []).append(ev["timestamp"])

    def cast_time(ev):
        """When the heal was cast: a HoT tick keeps the +healing it had when its HoT was cast."""
        if not ev.get("tick"):
            return ev["timestamp"]
        ts = hot_cast.get((ev["sourceID"], ev.get("targetID"), ev.get("ability", {}).get("name")), [])
        k = bisect.bisect_right(ts, ev["timestamp"]) - 1
        return ts[k] if k >= 0 else ev["timestamp"]

    tick_eff = {}  # (player, HoT) -> [healing, healing + overhealing] of its ticks
    for ev in heals:
        if ev.get("tick"):
            r = tick_eff.setdefault((ev["sourceID"], ev.get("ability", {}).get("name")), [0, 0])
            r[0] += ev.get("amount") or 0
            r[1] += (ev.get("amount") or 0) + (ev.get("overheal") or 0)

    def eff(src, name):
        r = tick_eff.get((src, name), [0, 0])
        return r[0] / r[1] if r[1] else 0

    def bonus_at(src, t, bonus):
        """Extra effective healing from +bonus healing power on the heal(s) cast at t."""
        hit = [ev for ev in heals if ev["sourceID"] == src and not ev.get("tick") and abs(ev["timestamp"] - t) <= 100]
        if hit:
            out = 0
            for ev in hit:
                out += max(0, round(bonus * heal_coef(ev) - (ev.get("overheal") or 0)))
                name = ev.get("ability", {}).get("name")
                if name in HOT_PART:  # Regrowth: its HoT carries the rest of the bonus
                    out += round(bonus * HOT_PART[name] * rank_factor(ev) * eff(src, name))
            return out
        # No direct heal then: the class HoT (Renew, Rejuvenation), its bonus spread over its ticks.
        return round(bonus * HOT_TOTAL.get(SPELL, 0) * eff(src, SPELL))

    per = {}  # fight -> priest -> item -> stats

    def stats(fid, src, item):
        return per.setdefault(fid, {}).setdefault(src, {}).setdefault(
            item, {"uses": 0, "pre": 0, "heal": 0, "buffed": 0, "charges": 0, "chargesMax": 0,
                   "savedMs": 0, "extra": 0.0, "casts": 0, "mana": 0, "over": 0,
                   "pulls": 0, "procs": 0, "regenMs": 0, "eqHeal": 0, "eqBuffed": 0, "eqMana": 0})

    for lo, hi, src, item, s in uses:
        fid, pre = fight_at(lo), False
        if fid is None:  # before a pull: a pre-pull use if its buff is still up when the pull starts
            nxt = next(((ws, i) for ws, we, i in windows if ws > lo), None)
            if not (nxt and nxt[0] - lo <= PREPULL_MS and hi > nxt[0]):
                continue
            fid, pre = nxt[1], True
        st = stats(fid, src, item)
        st["pre" if pre else "uses"] += 1
        model = (TRINKETS.get(item) or (None, None, None))[2]
        if not model or s is None:
            continue
        if model[0] == "restore":
            st["mana"] += model[1]
            continue
        if model[0] == "heal":  # the heal lands with the cast
            for ev in heals:
                if ev["sourceID"] == src and ev.get("ability", {}).get("guid") == model[1] \
                        and lo - 200 <= ev["timestamp"] <= hi:
                    st["buffed"] += 1
                    st["heal"] += ev.get("amount") or 0
                    st["over"] += ev.get("overheal") or 0
            continue
        if not s:
            continue
        if model[0] == "charges":
            st["chargesMax"] += model[2]
            drops = list(s["drops"])
            # The last charge goes with the buff: a removebuff with one charge left, before the
            # buff would have run out, is that charge being used.
            if s.get("removed") == 1 and s["end"] < s["start"] + BUFF_MS.get(TRINKETS[item][1], 30000) - 1000:
                drops.append((s["end"], 1, 0))
            for t, before, after in drops:
                for _ in range(max(0, before - after)):
                    st["charges"] += 1
                    st["heal"] += bonus_at(src, t, model[1])
        elif model[0] == "stacks":
            drops = list(s["drops"])
            if s.get("removed") == 1 and s["end"] < s["start"] + BUFF_MS.get(TRINKETS[item][1], 30000) - 1000:
                drops.append((s["end"], 1, 0))
            for t, before, after in drops:
                st["buffed"] += 1
                st["heal"] += bonus_at(src, t, model[1] * before)
        elif model[0] == "power":  # heals cast in the buff (a HoT's ticks can land after it)
            for ev in heals:
                if ev["sourceID"] == src and lo <= ev["timestamp"] <= hi + 25000 and lo <= cast_time(ev) <= hi:
                    coef = power_coef(ev)
                    if coef:
                        st["buffed"] += 1
                        st["heal"] += max(0, round(model[1] * coef - (ev.get("overheal") or 0)))
        elif model[0] == "speed":
            for b, e, name in HARD_DONE.get(src, []):
                if lo <= e <= hi and name == model[2]:
                    ct = e - b
                    st["casts"] += 1
                    st["savedMs"] += max(0, max(1500, ct / (1 - model[1])) - max(1500, ct))
            if avg_cast.get(src):
                st["extra"] = round(st["savedMs"] / avg_cast[src], 2)
            # Hazza'rah's Charm also takes 5% off the mana cost of healing spells.
            for ts_, guid, name in casts_of.get(src, []):
                if lo <= ts_ <= hi and name in HEAL_COEF:
                    st["mana"] += round((spell_cost(guid) or 0) * HASTE_MANA_CUT)
        elif model[0] == "mana":
            n = sum(1 for ts_ in ALL_CASTS.get(src, []) if lo <= ts_ <= hi)
            st["casts"] += n
            st["mana"] = st.get("mana", 0) + n * model[1]
        elif model[0] == "haste":
            # Classic haste does not shorten the 1.5 sec global cooldown, so that stays the floor.
            for b, e, name in HARD_DONE.get(src, []):
                if lo <= e <= hi:
                    ct = e - b
                    st["casts"] += 1
                    st["savedMs"] += max(0, max(1500, ct * (1 + model[1])) - max(1500, ct))
            if avg_cast.get(src):
                st["extra"] = round(st["savedMs"] / avg_cast[src], 2)
        elif model[0] == "absorb":
            # Shields from this use can absorb up to 30 sec after the buff ends.
            for ev in absorbs:
                if ev.get("sourceID") == src and lo <= ev["timestamp"] <= hi + 30000:
                    st["buffed"] += 1
                    st["heal"] += ev.get("amount") or 0
        elif model[0] == "build":
            # The stack buff: each applybuff / applybuffstack is a spell cast (it gets the stacks
            # up before it); a removebuff with all stacks up, before the 20 sec run out, is the 6th
            # spell. The stacks outlive the trigger buff (it ends on the 5th spell), so read 20 sec.
            last, cap = 0, BUFF_MS.get(TRINKETS[item][1], 20000)
            for ts_, kind, stack in stack_events.get((src, model[3]), []):
                if not (lo <= ts_ <= lo + cap + 500):
                    continue
                if kind == "removebuff" and ts_ >= lo + cap - 1000:
                    break  # ran out: no 6th spell
                if kind == "applybuff":
                    before, last = 0, 1
                elif kind == "applybuffstack" and stack:
                    before, last = stack - 1, stack
                elif kind == "removebuff" and last == model[2]:
                    before, last = model[2], 0
                else:
                    continue
                st["buffed"] += 1
                if before:
                    st["heal"] += bonus_at(src, ts_, model[1] * before)

    # Passive trinkets, in every pull they were worn in (gear logged at boss pulls, carried to the trash after).
    worn_items = {i for ids in gear.values() for i in ids}
    regen_buffs = {}  # (player, buff) -> uses of a "regen" proc
    for item in worn_items:
        m = (TRINKETS.get(item) or (None, None, None))[2]
        if m and m[0] == "regen" and (None, m[1]) not in regen_buffs:
            regen_buffs[(None, m[1])] = True
            evs = {}
            for ev in pull_events(host, code, key, "buffs", 0, duration, abilityid=m[1], hostility=0):
                if ev.get("targetID") in priests:
                    evs.setdefault(ev["targetID"], []).append((ev["timestamp"], ev.get("type"), ev.get("stack")))
            for tgt, e in evs.items():
                regen_buffs[(tgt, m[1])] = buff_sessions(e, m[2])
    heals_of = {}
    for ev in heals:
        heals_of.setdefault(ev["sourceID"], []).append(ev)
    for ws, we, fid in windows:
        for src in priests:
            ids, spirit = worn_at(src, ws)
            for item in ids:
                m = (TRINKETS.get(item) or (None, None, None))[2]
                part = (m[1], m[2]) if m and m[0] == "equip" else EQUIP_PART.get(item)
                if not part and not (m and m[0] == "regen"):
                    continue
                st = stats(fid, src, item)
                st["pulls"] += 1
                if part:  # +healing on every heal of the pull, mana per 5 sec over its length
                    for ev in heals_of.get(src, []):
                        if ws <= ev["timestamp"] <= we:
                            coef = power_coef(ev)
                            if coef and part[0]:
                                st["eqBuffed"] += 1
                                st["eqHeal"] += max(0, round(part[0] * coef - (ev.get("overheal") or 0)))
                    st["eqMana"] += round(part[1] / 5 * (we - ws) / 1000)
                if m and m[0] == "regen":  # while the proc is up, regeneration goes on in the 5 sec after each cast
                    per_sec = regen_per_sec(spirit)
                    casts = ALL_CASTS.get(src, [])
                    for s in regen_buffs.get((src, m[1]), []):
                        lo, hi = max(s["start"], ws), min(s["end"], we)
                        if hi <= lo or not (ws <= s["start"] <= we):
                            continue
                        st["procs"] += 1
                        covered, upto = 0, lo
                        for c in sorted(t for t in casts if lo - 5000 <= t <= hi):
                            a, b = max(c, upto), min(c + 5000, hi)
                            if b > a:
                                covered += b - a
                                upto = b
                        st["regenMs"] += covered
                        st["mana"] += round(per_sec * covered / 1000)

    for sc in scopes:
        out = {}
        for fid in sc["fights"]:
            for src, items in per.get(fid, {}).items():
                for item, st in items.items():
                    o = out.setdefault(str(src), {}).setdefault(str(item), {k: 0 for k in st})
                    for k, v in st.items():
                        o[k] += v
        for items in out.values():
            for o in items.values():
                o["extra"] = round(o["extra"], 1)
                o["savedMs"] = round(o["savedMs"])
        # Effective value: everything as healing. Mana buys casts of the player's most cast heal
        # (its base mana cost from Wowhead), each worth what that spell healed per cast in this view;
        # casting time saved buys casts worth their average hard cast (Greater Heal for Hazza'rah's).
        fights_in = set(sc["fights"])
        rates = {}
        for src_s, items in out.items():
            src = int(src_s)
            n_by, name_of, eff_by, eff_name = {}, {}, {}, {}
            for ts_, guid, name in casts_of.get(src, []):
                if name in HEAL_COEF and fid_at(ts_) in fights_in:
                    n_by[guid] = n_by.get(guid, 0) + 1
                    name_of[guid] = name
            for ev in heals_of.get(src, []):
                if fid_at(ev["timestamp"]) in fights_in:
                    ab = ev.get("ability", {})
                    eff_by[ab.get("guid")] = eff_by.get(ab.get("guid"), 0) + (ev.get("amount") or 0)
                    eff_name[ab.get("name")] = eff_name.get(ab.get("name"), 0) + (ev.get("amount") or 0)

            def per_cast(guids):
                """Healing per cast of these spells. Paladin heals are logged under another spell id than
                their cast (Flash of Light: cast 19943, heal 19993): then all ranks of the spell by name."""
                if not guids:
                    return 0
                if all(g in eff_by for g in guids):
                    n = sum(n_by[g] for g in guids)
                    return sum(eff_by[g] for g in guids) / n if n else 0
                names = {name_of[g] for g in guids}
                n = sum(c for g, c in n_by.items() if name_of[g] in names)
                return sum(eff_name.get(nm, 0) for nm in names) / n if n else 0

            std = max((g for g in n_by if spell_cost(g)), key=lambda g: n_by[g], default=None)
            hard_names = {nm for _, _, nm in HARD_DONE.get(src, [])}
            r = {"spell": name_of.get(std, ""), "rank": RANK_OF.get(std), "cost": spell_cost(std) if std else 0,
                 "per": round(per_cast([std])) if std else 0,
                 "perHard": round(per_cast([g for g in n_by if name_of[g] in hard_names]))}
            rates[src_s] = r
            for item, o in items.items():
                mana = o["mana"] + o["eqMana"]
                o["manaCasts"] = round(mana / r["cost"], 1) if r["cost"] else 0
                # extra casts are counted in average hard casts (time saved / average hard cast time)
                o["eff"] = round(o["heal"] + o["eqHeal"] + o["manaCasts"] * r["per"] + o["extra"] * r["perHard"])
        sc["trinkets"] = out
        sc["trinketRates"] = rates

    items = {}
    for i, ic in icons.items():
        name, spell, model, text = TRINKETS.get(i, ("Item %d" % i, None, ("unknown",), "effect not known to this report"))
        items[str(i)] = {"name": name, "icon": ic, "kind": (model or ("passive",))[0], "effect": text}
    return {"items": items, "players": {str(p): ids for p, ids in gear.items()}}


# ---------------------------------------------------------------- dispels

WOWHEAD_CACHE = os.path.join(HERE, "wowhead_spells.json")  # spell descriptions fetched once, kept here


def spell_text(guid):
    """What a spell does, from Wowhead's tooltip service: {"type", "effect", "desc", "secs"} or {}.

    type    dispel type of the aura (Magic, Curse, Disease, Poison), if it has one
    effect  what the aura does to whoever has it ("Healing effects reduced by 75%.")
    desc    the spell's own description
    """
    import re, html as H
    try:
        with open(WOWHEAD_CACHE, encoding="utf-8") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        cache = {}
    if str(guid) in cache:
        return cache[str(guid)]
    out = {}
    try:
        req = urllib.request.Request("https://nether.wowhead.com/classic/tooltip/spell/%d" % guid,
                                     headers={"User-Agent": "healer-report/1.0"})
        d = json.load(urllib.request.urlopen(req, timeout=20))

        def text(s):
            s = re.sub(r"<br\s*/?>", "\n", s or "")
            return H.unescape(re.sub(r"<[^>]+>", "", s)).strip()

        buff = d.get("buff") or ""
        m = re.search(r"<th[^>]*>(.*?)</th>", buff)
        if m:
            out["type"] = text(m.group(1))
        tables = re.findall(r"<table><tr><td>(.*?)</td></tr></table>", buff, re.S)
        if tables:
            body = tables[-1]
            sec = re.search(r"(\d+) seconds? remaining", body)
            if sec:
                out["secs"] = int(sec.group(1))
            out["effect"] = text(re.sub(r"<span class=\"q\">[^<]*remaining</span>", "", body))
        m = re.search(r"<div class=\"q\">(.*?)</div>", d.get("tooltip") or "", re.S)
        if m:
            out["desc"] = text(m.group(1))
    except Exception as e:  # no network or no such spell: the card just shows the name
        print("  Wowhead: no description for spell %s (%s)" % (guid, e))
        return {}
    cache[str(guid)] = out
    with open(WOWHEAD_CACHE, "w", encoding="utf-8") as fh:
        json.dump(cache, fh, indent=1, sort_keys=True)
    return out


def spell_cost(guid):
    """A spell's base mana cost from Wowhead (Classic Era logs don't record costs), or None.
    Kept in the same cache file as spell_text, as "cost:<id>". Talents that lower costs
    (Improved Healing, Tranquil Spirit, Illumination) aren't in it."""
    import re
    try:
        with open(WOWHEAD_CACHE, encoding="utf-8") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        cache = {}
    k = "cost:%d" % guid
    if k in cache:
        return cache[k]
    try:
        req = urllib.request.Request("https://nether.wowhead.com/classic/tooltip/spell/%d" % guid,
                                     headers={"User-Agent": "healer-report/1.0"})
        d = json.load(urllib.request.urlopen(req, timeout=20))
        m = re.search(r"(\d+)\s+Mana", re.sub(r"<[^>]+>", " ", d.get("tooltip") or ""))
        cost = int(m.group(1)) if m else None
    except Exception as e:
        print("  Wowhead: no mana cost for spell %s (%s)" % (guid, e))
        return None
    cache[k] = cost
    with open(WOWHEAD_CACHE, "w", encoding="utf-8") as fh:
        json.dump(cache, fh, indent=1, sort_keys=True)
    return cost


DISPEL_GRACE_MS = 1500   # an own-group debuff counts as waiting once it has been up this long
NOT_DISPELS = {26677}    # "Cure Poison" from Elixir of Poison Resistance / Anti-Venom: an item, not a spell


def collect_dispels(host, code, key, meta, fights, priests, comp, scopes):
    """Dispels: which debuffs each player removed, and whether they cleared their own group first.

    Removals are the log's dispel events by this class's dispel spells (one per debuff removed).
    A debuff counts as one this class can remove when any player of the class removed it in the log.
    The priority check runs on dispel casts, the moment the player picked a target:
      own     the target was in their own group
      other   the target was outside it
      skipped an "other" cast while someone in their own group had a debuff this class can remove
              that had been up for DISPEL_GRACE_MS or more
    Own-group debuffs: every such debuff that landed on the player's own group while they were in
    the pull, and how it ended: removed by them, removed by someone else, or not removed (it ran
    out or the player died).
    Writes sc["dispels"] = {player: stats} into each scope and returns
    {"debuffs": {guid: {"name", "icon"}}, "grace": ms}.
    """
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    first, last = windows[0][0], windows[-1][1]

    def fight_at(ts):
        return next((i for s, e, i in windows if s <= ts <= e), None)

    group_of = {int(p): v["group"] for p, v in comp["players"].items()}
    for u in comp.get("unplaced", []):
        if u.get("group") is not None:
            group_of[int(u["id"])] = u["group"]
    members = {}
    for p, g in group_of.items():
        members.setdefault(g, []).append(p)
    cls_of = {a["id"]: a.get("type") for a in meta.get("friendlies", [])}
    present = {}  # fight -> players of this page in it
    for a in meta.get("friendlies", []):
        if a["id"] in priests:
            for pf in a.get("fights", []):
                present.setdefault(pf.get("id"), set()).add(a["id"])

    # 1. Removals. by_key: (target, debuff) -> [(time, remover)] for every remover, any class.
    # Offensive dispels (an enemy's buff removed) get their own columns, marked "offensive";
    # they stay out of the own-group checks below, which are about the raid's debuffs.
    can, info, mine, by_key = set(), {}, [], {}
    for ev in pull_events(host, code, key, "dispels", first, last, hostility=0):
        ab, ex = ev.get("ability", {}), ev.get("extraAbility", {})
        if ev.get("type") != "dispel":
            continue
        g, src, tgt, ts = ex.get("guid"), ev.get("sourceID"), ev.get("targetID"), ev["timestamp"]
        offensive = bool(ev.get("isBuff")) or ev.get("targetIsFriendly") is False
        if not offensive:
            by_key.setdefault((tgt, g), []).append((ts, src))
        if ab.get("name") not in DISPELS or ab.get("guid") in NOT_DISPELS or cls_of.get(src) != CLASS:
            continue
        if offensive:
            if ev.get("targetIsFriendly") is not False:  # a buff taken off a friendly (mind control): skip
                continue
            info[g] = {"name": ex.get("name", "?"), "icon": ex.get("abilityIcon", ""), "offensive": True}
        else:
            can.add(g)
            info[g] = {"name": ex.get("name", "?"), "icon": ex.get("abilityIcon", "")}
        if src in priests:
            mine.append((ts, src, tgt, g))

    # 2. When each of those debuffs was up on each player: tgt -> [(start, end, debuff)].
    up, open_ = {}, {}
    if can:
        flt = "ability.id in (%s)" % ", ".join(str(g) for g in sorted(can))
        for ev in pull_events(host, code, key, "debuffs", first, last, hostility=0, filter=flt):
            k, ts, kind = (ev.get("targetID"), ev.get("ability", {}).get("guid")), ev["timestamp"], ev.get("type")
            if kind == "removedebuff":
                s = open_.pop(k, None)
                if s is not None:
                    up.setdefault(k[0], []).append((s, ts, k[1]))
            elif kind in ("applydebuff", "applydebuffstack", "refreshdebuff") and k not in open_:
                open_[k] = ts
        for (tgt, g), s in open_.items():  # still up when the log ends: closed at the end of its pull
            end = next((e for ws, e, _ in windows if ws <= s <= e), s)
            up.setdefault(tgt, []).append((s, end, g))

    per = {}  # fight -> player -> stats

    def stats(fid, src):
        return per.setdefault(fid, {}).setdefault(src, {
            "by": {}, "byTgt": {}, "removed": 0, "casts": 0, "own": 0, "other": 0, "skipped": 0, "waitBy": {},
            "ownSeen": 0, "ownByMe": 0, "ownByOther": 0, "ownLeft": 0})

    for ts, src, tgt, g in mine:
        fid = fight_at(ts)
        if fid is None:
            continue
        st = stats(fid, src)
        st["removed"] += 1
        st["by"][str(g)] = st["by"].get(str(g), 0) + 1
        k = "%s:%s" % (g, tgt)  # debuff:target, for the hover card's top targets
        st["byTgt"][k] = st["byTgt"].get(k, 0) + 1

    # 3. Decisions: each dispel cast and the target it went to.
    for ev in class_casts(host, code, key, first, last, DISPELS):
        src, tgt, ts = ev.get("sourceID"), ev.get("targetID"), ev["timestamp"]
        if ev.get("type") != "cast" or src not in priests or ev.get("ability", {}).get("guid") in NOT_DISPELS:
            continue
        if ev.get("targetIsFriendly") is False:  # offensive dispel: not a choice between groups
            continue
        fid = fight_at(ts)
        if fid is None or tgt is None:
            continue
        st = stats(fid, src)
        st["casts"] += 1
        g = group_of.get(src)
        if g is not None and group_of.get(tgt) == g:
            st["own"] += 1
            continue
        st["other"] += 1
        if g is None:
            continue
        waiting = {info[d]["name"] for p in members.get(g, []) if p != tgt
                   for s, e, d in up.get(p, []) if s <= ts - DISPEL_GRACE_MS and e > ts}
        if waiting:
            st["skipped"] += 1
            for n in waiting:
                st["waitBy"][n] = st["waitBy"].get(n, 0) + 1

    # 4. Own-group debuffs and how each ended.
    for src in priests:
        g = group_of.get(src)
        if g is None:
            continue
        for p in members.get(g, []):
            for s, e, d in up.get(p, []):
                fid = fight_at(s)
                if fid is None or src not in present.get(fid, ()):
                    continue
                st = stats(fid, src)
                st["ownSeen"] += 1
                who = [r for t, r in by_key.get((p, d), []) if abs(t - e) <= 300]
                if src in who:
                    st["ownByMe"] += 1
                elif who:
                    st["ownByOther"] += 1
                else:
                    st["ownLeft"] += 1

    for sc in scopes:
        out = {}
        for fid in sc["fights"]:
            for src, st in per.get(fid, {}).items():
                o = out.setdefault(str(src), {"by": {}, "byTgt": {}, "waitBy": {}})
                for k, v in st.items():
                    if isinstance(v, dict):
                        for kk, n in v.items():
                            o[k][kk] = o[k].get(kk, 0) + n
                    else:
                        o[k] = o.get(k, 0) + v
        sc["dispels"] = out
    tgts = {t for _, _, t, _ in mine}
    return {"debuffs": {str(g): v for g, v in info.items()}, "grace": DISPEL_GRACE_MS,
            "names": {str(a["id"]): a["name"] for a in meta.get("friendlies", []) + meta.get("friendlyPets", [])
                      + meta.get("enemies", []) + meta.get("enemyPets", []) if a["id"] in tgts}}


# Power Word: Shield section (priest page).
SHIELD_SPELL = "Power Word: Shield"
SHIELD_BASE = {17: 44, 592: 88, 600: 158, 3747: 234, 6065: 301, 6066: 381,  # spell id -> base absorb
               10898: 484, 10899: 605, 10900: 763, 10901: 942}
SHIELD_MS = 30000          # how long a shield lasts
TANKS = 6                # tanks: the players who took the most damage over the whole log
NEEDED_LOW_PCT = 30        # a tank under this much health needed the shield...
NEEDED_LOW_BEFORE_MS = 3000   # ...from this long before the cast until the shield was gone
NEEDED_SHOUT_BEFORE_MS = 5000  # Challenging Shout / Roar this long before the cast (or while it was up)
SHIELD_POP_MS = 150        # gone this soon after its last absorb: the shield broke
# Debuffs that cut healing taken: found from each debuff's Wowhead text; these names count even
# when Wowhead can't be reached.
HEAL_CUT_NAMES = {"Mortal Strike", "Mortal Wound", "Mortal Cleave", "Necrotic Poison", "Veil of Shadow",
                  "Brood Affliction: Green", "Wound Poison"}


def collect_shields(host, code, key, meta, fights, priests, comp):
    """Power Word: Shield: who the shields went on and whether they did anything.

    Tanks are the TANKS players who took the most damage (absorbed damage included) over all the
    log's pulls; they count as tanks in every pull. A shield on a tank was needed when, while it was up (health: from
    NEEDED_LOW_BEFORE_MS before the cast), the tank had a debuff that cuts healing, dropped under
    NEEDED_LOW_PCT, or cast Challenging Shout or Challenging Roar (from NEEDED_SHOUT_BEFORE_MS before the cast).
    Every shield's absorbs are summed and its end noted: broken ("pop"), ran its 30 s ("exp"),
    gone early ("early": died, dispelled, cancelled) or still up when the pull ended ("fight").
    Returns {"list": [shield], "tanks": [[id, damage taken]], ...}; the page counts them per view.
    """
    import bisect, re
    cut_re = re.compile(r"\bheal(?:ing|ed|s)?\b[^.]*\b(?:reduc|decreas|lower)", re.I)
    roster = {int(p): v for p, v in comp["roster"].items()}
    windows = [(f["start_time"], f["end_time"], f["id"]) for f in fights]
    starts = [w[0] for w in windows]
    first, last = windows[0][0], windows[-1][1]

    def fight_of(ts):
        i = bisect.bisect_right(starts, ts) - 1
        return windows[i] if i >= 0 and ts <= windows[i][1] else None

    # 1. Tanks: picked once for the whole log, used for every pull.
    dmg, heal = hp_events(host, code, key, first, last)
    taken = {}
    for ev in dmg:
        t = ev.get("targetID")
        if t in roster and ev.get("type") == "damage" and fight_of(ev["timestamp"]):
            taken[t] = taken.get(t, 0) + ev.get("amount", 0) + ev.get("absorbed", 0)
    tank_rank = sorted(taken.items(), key=lambda kv: -kv[1])[:TANKS]
    tank_ids = {t for t, _ in tank_rank}

    # 2. Shields: one at a time per target (Weakened Soul), from applied to gone.
    shields, open_ = [], {}
    flt = 'ability.name = "%s"' % SHIELD_SPELL
    for ev in pull_events(host, code, key, "buffs", first, last, filter=flt):
        kind, t, ts = ev.get("type"), ev.get("targetID"), ev["timestamp"]
        if kind in ("applybuff", "refreshbuff", "removebuff") and t in open_:
            open_.pop(t)["end"] = ts
        if kind in ("applybuff", "refreshbuff") and ev.get("sourceID") in priests and t in roster:
            fw = fight_of(ts)
            if fw:
                s = {"src": ev["sourceID"], "tgt": t, "start": ts, "end": None, "fw": fw,
                     "guid": ev.get("ability", {}).get("guid"), "abs": 0, "lastAbs": None, "hits": {}}
                shields.append(s)
                open_[t] = s
    by_tgt = {}
    for s in shields:
        fe = s["fw"][1]
        s["kind"] = None
        if s["end"] is None or s["end"] > fe:
            s["end"], s["kind"] = fe, "fight"
        by_tgt.setdefault(s["tgt"], []).append(s)

    # 3. What each shield absorbed, and from what.
    for ev in heal:
        if ev.get("type") != "absorbed" or ev.get("ability", {}).get("name") != SHIELD_SPELL:
            continue
        t, ts = ev.get("targetID"), ev["timestamp"]
        lst = by_tgt.get(t, [])
        i = bisect.bisect_right([x["start"] for x in lst], ts) - 1
        if i < 0 or ts > lst[i]["end"] + 50:
            continue
        s, amt = lst[i], ev.get("amount", 0)
        s["abs"] += amt
        s["lastAbs"] = ts
        hit = ev.get("extraAbility", {}).get("name") or "Melee"
        s["hits"][hit] = s["hits"].get(hit, 0) + amt
    full = {}  # (priest, spell id) -> biggest broken shield: that priest's full shield size
    for s in shields:
        if s["kind"] is None:
            if s["lastAbs"] is not None and s["end"] - s["lastAbs"] <= SHIELD_POP_MS:
                s["kind"] = "pop"
            elif s["end"] - s["start"] >= SHIELD_MS - 1000:
                s["kind"] = "exp"
            else:
                s["kind"] = "early"
        if s["kind"] == "pop":
            k = (s["src"], s["guid"])
            full[k] = max(full.get(k, 0), s["abs"])

    # 4. Was a tank's shield needed? Healing cut, low health, Challenging Shout.
    health =player_health(host, code, key, first, last, tank_ids | {s["tgt"] for s in shields})
    cut_ok, cuts, open_ = {}, {}, {}
    for ev in pull_events(host, code, key, "debuffs", first, last, hostility=0):
        t = ev.get("targetID")
        if t not in tank_ids:
            continue
        ab, kind, ts = ev.get("ability", {}), ev.get("type"), ev["timestamp"]
        g = ab.get("guid")
        if g not in cut_ok:
            txt = spell_text(g) if g else {}
            cut_ok[g] = ab.get("name") in HEAL_CUT_NAMES or bool(cut_re.search(txt.get("effect") or txt.get("desc") or ""))
        if not cut_ok[g]:
            continue
        k = (t, g)
        if kind in ("applydebuff", "applydebuffstack", "refreshdebuff") and k not in open_:
            open_[k] = (ts, ab.get("name", "?"))
        elif kind == "removedebuff" and k in open_:
            s0, n = open_.pop(k)
            cuts.setdefault(t, []).append((s0, ts, n))
    for (t, g), (s0, n) in open_.items():  # still up when the log ends: closed at the end of its pull
        fw = fight_of(s0)
        cuts.setdefault(t, []).append((s0, fw[1] if fw else s0, n))
    shouts = {}
    for ev in class_casts(host, code, key, first, last, ("Challenging Shout", "Challenging Roar"), any_class=True):
        if ev.get("type") == "cast":
            shouts.setdefault(ev.get("sourceID"), []).append((ev["timestamp"], ev.get("ability", {}).get("name", "?")))

    def lowest(t, lo, hi):
        times, hps = health.get(t, ((), ()))
        a, b = bisect.bisect_left(times, lo), bisect.bisect_right(times, hi)
        vals = [h for h in hps[a:b] if h > 0]
        return min(vals) if vals else None

    out = []
    for s in shields:
        fid, f0, t = s["fw"][2], s["fw"][0], s["tgt"]
        tank = t in tank_ids
        low = lowest(t, max(f0, s["start"] - NEEDED_LOW_BEFORE_MS), s["end"])
        rec = {"f": fid, "p": str(s["src"]), "t": str(t), "ts": s["start"] - f0, "tank": tank, "end": s["kind"],
               "abs": s["abs"], "cap": max(full.get((s["src"], s["guid"]), 0), SHIELD_BASE.get(s["guid"], 0)),
               "dur": s["end"] - s["start"], "low": None if low is None else round(low),
               "hits": sorted(([n, a] for n, a in s["hits"].items()), key=lambda x: -x[1])[:3]}
        if tank:
            why = {}
            cut = sorted({n for a, b, n in cuts.get(t, []) if a <= s["end"] and b >= s["start"]})
            if cut:
                why["cut"] = cut
            if low is not None and low < NEEDED_LOW_PCT:
                why["low"] = round(low)
            used = [n for x, n in shouts.get(t, []) if s["start"] - NEEDED_SHOUT_BEFORE_MS <= x <= s["end"]]
            if used:
                why["shout"] = used[0]  # "Challenging Shout" or "Challenging Roar"
            rec["why"] = why
        out.append(rec)
    print("  Power Word: Shield: %d shields, %d on tanks" % (len(out), sum(r["tank"] for r in out)))
    return {"list": out, "tanks": [[str(t), n] for t, n in tank_rank],
            "fightNames": {str(f["id"]): f.get("name", "?") for f in fights},
            "rules": {"tanks": TANKS, "low": NEEDED_LOW_PCT, "lowBefore": NEEDED_LOW_BEFORE_MS,
                      "shoutBefore": NEEDED_SHOUT_BEFORE_MS, "durMs": SHIELD_MS}}


def merge_cross(parts):
    players, dest = {}, {}
    for part in parts:
        for p, st in part["players"].items():
            q = players.setdefault(p, {k: 0 for k in CROSS_STATS})
            for k in CROSS_STATS:
                q[k] += st[k]
        for p, d in part["dest"].items():
            q = dest.setdefault(p, {})
            for g, n in d.items():
                q[g] = q.get(g, 0) + n
    return {"players": players, "dest": dest}


def merge_targets(parts):
    """Sum {priest: {target: casts}} maps; keys become strings for the page."""
    out = {}
    for part in parts:
        for src, tt in part.items():
            mine = out.setdefault(str(src), {})
            for tgt, n in tt.items():
                mine[str(tgt)] = mine.get(str(tgt), 0) + n
    return out


def collect_tables(host, code, key, meta, fights, single, priests, casts, spells, renew, targets):
    """Healing, casting active time and casts per spell, per priest, for each view.

    Healing and active time come from the v1 healing and casts tables: "active"
    is the casts table's active time (every cast: heals, wand, buffs, damage,
    items), "healActive" the healing table's (healing only; what the Warcraft
    Logs healing page shows as Active). Over a
    time range they only count time inside fights, and encounter=0 limits them
    to trash. Cast counts come from collect(): the tables list only each
    priest's top few spells over a long range.
    """
    actor_icons = {}  # priest id -> spec icon name such as "Priest-Holy"

    def scope(label, kind, group, start, end, **extra):
        # No class filter: the tables list every player, and the same request serves all three
        # class pages (get_json keeps the response); each page picks out its own players below.
        args = dict(start=start, end=end, **extra)
        heal = get_json(host, "report/tables/healing/" + code, key, **args)
        cast_table = get_json(host, "report/tables/casts/" + code, key, **args)
        players = {}

        def player(pid):
            return players.setdefault(pid, {"heal": 0, "overheal": 0, "active": 0, "healActive": 0, "casts": {}})

        for e in heal.get("entries", []):
            if e["id"] in priests:
                player(e["id"]).update(heal=e.get("total", 0), overheal=e.get("overheal", 0),
                                       healActive=e.get("activeTime", 0))
                # Long ranges report just "Priest"; single fights add the spec ("Priest-Holy").
                icon = e.get("icon") or CLASS
                if "-" in icon or e["id"] not in actor_icons:
                    actor_icons[e["id"]] = icon
        for e in cast_table.get("entries", []):
            if e["id"] in priests:
                player(e["id"])["active"] = e.get("activeTime", 0)
        for f in group:
            for pid, spells in casts[f["id"]].items():
                mine = player(pid)["casts"]
                for name, n in spells.items():
                    mine[name] = mine.get(name, 0) + n
        duration = heal.get("totalTime") or (end - start)
        return {"label": label, "kind": kind, "duration": duration, "players": players,
                "renew": merge_renew([renew[f["id"]] for f in group]),
                "targets": merge_targets([targets[f["id"]] for f in group]),
                "fights": [f["id"] for f in group]}

    def merge(label, kind, parts):
        players = {}
        for sc in parts:
            for pid, p in sc["players"].items():
                q = players.setdefault(pid, {"heal": 0, "overheal": 0, "active": 0, "healActive": 0, "casts": {}})
                q["heal"] += p["heal"]
                q["overheal"] += p["overheal"]
                q["active"] += p["active"]
                q["healActive"] += p["healActive"]
                for g, n in p["casts"].items():
                    q["casts"][g] = q["casts"].get(g, 0) + n
        return {"label": label, "kind": kind,
                "duration": sum(sc["duration"] for sc in parts), "players": players,
                "renew": merge_renew([sc["renew"] for sc in parts]),
                "targets": merge_targets([sc["targets"] for sc in parts]),
                "fights": [i for sc in parts for i in sc["fights"]]}

    def boss_label(f):
        return "%s%s" % (f.get("name", "?"), "" if f.get("kill") else " (wipe)")

    if single:
        f = fights[0]
        scopes = [scope(boss_label(f), "boss" if f.get("boss") else "trash", [f],
                        f["start_time"], f["end_time"])]
    else:
        first, last = fights[0]["start_time"], fights[-1]["end_time"]
        boss_fights = [f for f in fights if f.get("boss")]
        whole = scope("Whole raid", "all", fights, first, last)
        trash = scope("Trash only", "trash", [f for f in fights if not f.get("boss")],
                      first, last, encounter=0)
        bosses = [scope(boss_label(f), "boss", [f], f["start_time"], f["end_time"])
                  for f in boss_fights]
        for sc, f in zip(bosses, boss_fights):  # portrait for the view buttons
            sc["icon"] = icon_data_uri(BOSS_ICON_URL, "%d-icon.jpg" % f["boss"])
            sc["kill"] = bool(f.get("kill"))
        scopes = [whole, merge("Bosses only", "bosses", bosses), trash] + bosses

    # Every view has Trash and Boss columns: the parts of its healing done on
    # trash and on bosses. For the whole raid they add up to the total.
    trash_heal = {pid: p["heal"] for sc in scopes if sc["kind"] == "trash"
                  for pid, p in sc["players"].items()}
    boss_heal = {pid: p["heal"] for sc in scopes if sc["kind"] == "bosses"
                 for pid, p in sc["players"].items()}
    for sc in scopes:
        for pid, p in sc["players"].items():
            if sc["kind"] == "all":
                p["trash"], p["boss"] = trash_heal.get(pid, 0), boss_heal.get(pid, 0)
            elif sc["kind"] == "trash":
                p["trash"], p["boss"] = p["heal"], 0
            else:
                p["trash"], p["boss"] = 0, p["heal"]

    start, end = local_time(meta["start"]), local_time(meta["end"])
    boss_fights = [f for f in fights if f.get("boss")]
    return {
        "title": report_title(meta, boss_fights, start),
        "when": when_text(start, end),
        "start": meta["start"], "end": meta["end"],
        "raidTime": meta["end"] - meta["start"],
        "bossTime": sum(f["end_time"] - f["start_time"] for f in boss_fights),
        "bossKills": sum(1 for f in boss_fights if f.get("kill")),
        "names": {str(k): v for k, v in priests.items()},
        "spells": {k: dict(s, src=icon_data_uri(SPELL_ICON_URL, s["icon"])) for k, s in spells.items()},
        "actors": {str(pid): {"icon": actor_icons.get(pid, CLASS),
                              "src": icon_data_uri(ACTOR_ICON_URL, actor_icons.get(pid, CLASS) + ".jpg")}
                   for pid in priests},
        "classIcon": icon_data_uri(ACTOR_ICON_URL, CLASS + ".jpg"),
        "scopes": [dict(sc, players={str(k): v for k, v in sc["players"].items()},
                        renew={"players": {str(k): v for k, v in sc["renew"]["players"].items()},
                               "matrix": sc["renew"]["matrix"],
                               # [overwriter, overwritten, ms into the old HoT]; ids as strings
                               "events": [[str(a), str(b), t] for a, b, t in sc["renew"].get("events", [])]})
                   for sc in scopes],
    }


# ---------------------------------------------------------------- shaping (PDF)

REPORT_TZ = "America/Chicago"  # raid dates and times are shown in US Central


def local_time(ms):
    """A log timestamp (ms since 1970) as a date and time in REPORT_TZ, whatever zone the machine
    is in. (Setting TZ=America/Chicago doesn't work on Windows: Python quietly uses UTC.)"""
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.fromtimestamp(ms / 1000.0, ZoneInfo(REPORT_TZ)).replace(tzinfo=None)
    except Exception:  # no time zone data on this machine: its own zone
        return datetime.datetime.fromtimestamp(ms / 1000.0)


def when_text(start, end):
    """The page header's date line, such as "Tue, Dec 8, 2026 · 8:09 – 10:07 PM"."""
    return "%s · %s – %s" % (start.strftime("%a, %b %d, %Y").replace(" 0", " "),
                             start.strftime("%I:%M").lstrip("0"), end.strftime("%I:%M %p").lstrip("0"))


def fix_times(D):
    """Rewrite a built page's date line and title date from its stored start and end in REPORT_TZ
    (pages built on Windows with TZ set got UTC)."""
    import re
    if not D.get("start") or not D.get("end"):
        return
    start, end = local_time(D["start"]), local_time(D["end"])
    D["when"] = when_text(start, end)
    if D.get("title"):
        D["title"] = re.sub(r"\d\d/\d\d/\d{4}$", start.strftime("%m/%d/%Y"), D["title"])


def fmt_duration(ms):
    s = int(round(ms / 1000.0))
    if s >= 3600:
        return "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60)
    return "%d:%02d" % (s // 60, s % 60)


def make_section(title, subtitle, group, priests, counts):
    """One table: Renew casts per priest summed over a group of fights."""
    totals = {}
    for f in group:
        for pid, n in counts[f["id"]].items():
            totals[pid] = totals.get(pid, 0) + n
    rows = sorted(((priests[i], n) for i, n in totals.items()), key=lambda r: (-r[1], r[0]))
    ms = sum(f["end_time"] - f["start_time"] for f in group)
    return {"title": title, "subtitle": subtitle, "rows": rows,
            "minutes": ms / 60000.0 or 1}


def build_sections(fights, priests, counts):
    def outcome(f):
        return "Kill" if f.get("kill") else "Wipe"

    if len(fights) == 1:
        f = fights[0]
        sub = "%s, %s" % (outcome(f), fmt_duration(f["end_time"] - f["start_time"]))
        return [make_section(f.get("name", "?"), sub, fights, priests, counts)]

    bosses = [f for f in fights if f.get("boss")]
    trash = [f for f in fights if not f.get("boss")]
    combat = sum(f["end_time"] - f["start_time"] for f in fights)
    sections = [make_section(
        "Whole raid", "%d fights, %s in combat" % (len(fights), fmt_duration(combat)),
        fights, priests, counts)]
    for f in bosses:
        sub = "%s, %s (fight %d)" % (outcome(f), fmt_duration(f["end_time"] - f["start_time"]), f["id"])
        sections.append(make_section(f.get("name", "?"), sub, [f], priests, counts))
    if trash:
        tms = sum(f["end_time"] - f["start_time"] for f in trash)
        sections.append(make_section(
            "Trash", "%d pulls combined, %s in combat" % (len(trash), fmt_duration(tms)),
            trash, priests, counts))
    return sections


# ---------------------------------------------------------------- PDF

def build_lines(meta, sections, url):
    lines = [
        ("B", 16, "Priest Renew Casts"),
        ("R", 10, ""),
        ("R", 10, "Report:  %s" % meta.get("title", "")),
        # Query string dropped: the full link is too wide for the page.
        ("R", 10, "Source:  %s" % url.split("?")[0]),
    ]
    for sec in sections:
        rows, minutes = sec["rows"], sec["minutes"]
        total = sum(n for _, n in rows)
        lines += [
            ("R", 10, ""),
            ("B", 12, sec["title"]),
            ("R", 10, sec["subtitle"]),
            ("B", 10, "%-24s %8s %12s" % ("Priest", "Renews", "Per minute")),
            ("R", 10, "-" * 46),
        ]
        for name, n in rows:
            lines.append(("R", 10, "%-24s %8d %12.1f" % (name, n, n / minutes)))
        if not rows:
            lines.append(("R", 10, "No priests in this fight."))
        lines.append(("R", 10, "-" * 46))
        lines.append(("B", 10, "%-24s %8d %12.1f" % ("Total (%d priests)" % len(rows), total, total / minutes)))
    return lines


def write_pdf(path, lines):
    """Tiny PDF writer (Courier, text only). Starts a new page when one fills up."""
    def esc(s):
        s = s.encode("cp1252", "replace").decode("latin-1")
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    pages, ops, y = [], ["BT"], 760
    for style, size, text in lines:
        if y < 50:
            pages.append(ops + ["ET"])
            ops, y = ["BT"], 760
        ops.append("/%s %d Tf 1 0 0 1 50 %d Tm (%s) Tj" % ("F2" if style == "B" else "F1", size, y, esc(text)))
        y -= size + 6
    pages.append(ops + ["ET"])

    # Objects: 1 catalog, 2 pages, 3 font, 4 bold font, then (page, contents) per page.
    n = len(pages)
    page_ids = [5 + 2 * i for i in range(n)]
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % i for i in page_ids).encode(), n),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>",
    ]
    for pid, page_ops in zip(page_ids, pages):
        stream = "\n".join(page_ops).encode("latin-1")
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                    b"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>" % (pid + 1))
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")

    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    with open(path, "wb") as f:
        f.write(out)


# ---------------------------------------------------------------- HTML

def write_html(path, data, url=None):
    """Fill report_template.html with the report data as JSON.

    url None: the data comes from a page built before (--template), so it keeps its own source
    and build time (the page matches composition edits saved in a browser to that build time)."""
    if url is not None:
        data = dict(data, source=url, built=datetime.datetime.now().isoformat(timespec="seconds"))
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    with open(TEMPLATE, encoding="utf-8") as f:
        page = fill_template(f.read(), data.get("cls") or {"name": "Priest", "hot": "Renew", "hotSecs": 15})
    with open(path, "w", encoding="utf-8") as f:
        f.write(page.replace("/*__DATA__*/null", blob))


def spell_list(names):
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def fill_template(page, cls):
    """Class words in the template: {{Class}} Priest, {{class}} priest, {{classes}} priests,
    {{Classes}}, {{HOT}} Renew, {{HOTs}}, {{HOT_SECS}}, {{HEAT_SPELLS}}, {{CROSS_SPELLS}},
    {{CLASS_COLOR}}. Text between <!--HOT--> and <!--/HOT--> is dropped when the class has no HoT."""
    import re
    if not cls.get("hot"):
        page = re.sub(r"<!--HOT-->.*?<!--/HOT-->", "", page, flags=re.S)
    if not cls.get("trinkets"):
        page = re.sub(r"<!--TRINKETS-->.*?<!--/TRINKETS-->", "", page, flags=re.S)
    if cls.get("name") != "Priest":
        page = re.sub(r"<!--SHIELDS-->.*?<!--/SHIELDS-->", "", page, flags=re.S)
    name = cls["name"]
    words = {"Class": name, "class": name.lower(), "Classes": name + "s", "classes": name.lower() + "s",
             "HOT": cls.get("hot") or "", "HOTs": (cls.get("hot") or "") + "s", "HOT_SECS": str(cls.get("hotSecs", "")),
             "HEAT_SPELLS": spell_list(cls.get("tracked") or ["healing spells"]),
             "CROSS_SPELLS": spell_list(cls.get("cross") or ["single-target heals"]),
             "CLASS_COLOR": cls.get("color", "#f2f2f2"),
             "HOT_EXTRA": " (Swiftmend eating it counts too)" if name == "Druid" else ""}
    return re.sub(r"\{\{(\w+)\}\}", lambda m: words.get(m.group(1), m.group(0)), page)


# ---------------------------------------------------------------- list of logs (home page)

LISTING_TEMPLATE = os.path.join(HERE, "listing_template.html")
# Classic Era raids: short name, accent colour, bosses as Warcraft Logs names them.
RAIDS = [
    ("MC", "#e8622c", ["Lucifron", "Magmadar", "Gehennas", "Garr", "Shazzrah", "Baron Geddon", "Sulfuron Harbinger",
                       "Golemagg the Incinerator", "Majordomo Executus", "Ragnaros"]),
    ("Ony", "#c0504d", ["Onyxia"]),
    ("BWL", "#e0952e", ["Razorgore the Untamed", "Vaelastrasz the Corrupt", "Broodlord Lashlayer", "Firemaw",
                        "Ebonroc", "Flamegor", "Chromaggus", "Nefarian"]),
    ("ZG", "#4caf50", ["High Priestess Jeklik", "High Priest Venoxis", "High Priestess Mar'li", "High Priest Thekal",
                       "High Priestess Arlokk", "Hakkar", "Bloodlord Mandokir", "Jin'do the Hexxer", "Gahz'ranka",
                       "Edge of Madness"]),
    ("AQ20", "#d4b44a", ["Kurinnaxx", "General Rajaxx", "Moam", "Buru the Gorger", "Ayamiss the Hunter",
                         "Ossirian the Unscarred"]),
    ("AQ40", "#c9a227", ["The Prophet Skeram", "Silithid Royalty", "Battleguard Sartura", "Fankriss the Unyielding",
                         "Viscidus", "Princess Huhuran", "Twin Emperors", "Ouro", "C'thun"]),
    ("Naxx", "#5b8def", ["Anub'Rekhan", "Grand Widow Faerlina", "Maexxna", "Noth the Plaguebringer",
                         "Heigan the Unclean", "Loatheb", "Instructor Razuvious", "Gothik the Harvester",
                         "The Four Horsemen", "Patchwerk", "Grobbulus", "Gluth", "Thaddius", "Sapphiron",
                         "Kel'Thuzad"]),
]


def report_title(meta, boss_fights, start):
    """Raid name(s) and date, such as "MC 12/10/2026" or "MC + Ony 12/10/2026".

    The raid comes from the bosses pulled, in the order first pulled; a log with no
    known boss keeps its own title.
    """
    raids = []
    for f in boss_fights:
        nm = f.get("name", "").lower()
        r = next((r[0] for r in RAIDS if nm in {b.lower() for b in r[2]}), None)
        if r and r not in raids:
            raids.append(r)
    return "%s %s" % (" + ".join(raids) or meta.get("title", "Raid"), start.strftime("%m/%d/%Y"))


def page_data(path):
    """The report data embedded in a built page (None if it isn't one)."""
    import re
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r"const D = (.*);\n", f.read())
        return json.loads(m.group(1)) if m else None
    except (OSError, ValueError):
        return None


def log_summary(folder, name):
    """One row of the list: raid, kills, wipes, bosses, date, healers per class."""
    D = page_data(os.path.join(folder, "priest.html")) or page_data(os.path.join(folder, "index.html"))
    if not D:
        return None, {}
    pulls = [sc for sc in D["scopes"] if sc.get("kind") == "boss"]
    bosses = {}  # boss name -> {icon, kill}; pulls of the same boss merge
    for sc in pulls:
        nm = sc["label"].replace(" (wipe)", "")
        b = bosses.setdefault(nm, {"name": nm, "icon": sc.get("icon", ""), "kill": False, "pulls": 0})
        b["kill"] = b["kill"] or bool(sc.get("kill"))
        b["pulls"] += 1
    low = {nm.lower() for nm in bosses}
    raid = max(RAIDS, key=lambda r: len(low & {b.lower() for b in r[2]}))
    if not low & {b.lower() for b in raid[2]}:
        raid = (D.get("title") or "Raid", "#a78bfa", list(bosses))
    order = {b.lower(): i for i, b in enumerate(raid[2])}
    boss_list = sorted(bosses.values(), key=lambda b: order.get(b["name"].lower(), 99))
    if D.get("start"):
        start, end = local_time(D["start"]), local_time(D["end"])
    else:  # pages built before start/end were stored: read the "when" line
        day, times = D["when"].split(" · ")[:2]
        a, b = [s.strip() for s in times.split("–")]
        end = datetime.datetime.strptime(day + " " + b, "%a, %b %d, %Y %I:%M %p")
        start = datetime.datetime.strptime(day + " " + a + " " + b[-2:], "%a, %b %d, %Y %I:%M %p")
        if start > end:
            start -= datetime.timedelta(hours=12)
    classes = []
    for cls in PAGES:
        d = D if cls == "Priest" else page_data(os.path.join(folder, PAGE_FILE[cls]))
        players = (d or {}).get("scopes", [{}])[0].get("players", {})
        ranked = sorted(players.items(), key=lambda kv: -kv[1].get("heal", 0))
        classes.append({"name": cls, "href": PAGE_FILE[cls], "count": len(players),
                        "healing": sum(p.get("heal", 0) for p in players.values()),
                        "top": [{"name": d["names"].get(pid, "?"), "heal": p.get("heal", 0)} for pid, p in ranked[:1]]})
    icons = {b["name"]: b.pop("icon") for b in boss_list}
    guild = D.get("guild") or {}
    return {
        "folder": name, "code": D.get("code") or name.split("_")[0], "title": D.get("title", ""),
        "guild": guild.get("name", ""), "server": guild.get("server", ""),
        "faction": guild.get("faction") or raid_faction(D) or "",
        "raid": raid[0], "color": raid[1], "killed": sum(1 for b in boss_list if b["kill"]), "total": len(raid[2]),
        "wipes": sum(1 for sc in pulls if not sc.get("kill")), "bosses": boss_list,
        "start": start.isoformat(), "end": end.isoformat(),
        "day": start.strftime("%a, %b %d, %Y").replace(" 0", " "), "month": start.strftime("%b").upper(),
        "date": start.day, "year": start.year,
        "time": "%s–%s" % (start.strftime("%I:%M %p").lstrip("0"), end.strftime("%I:%M %p").lstrip("0")),
        "raidTime": D.get("raidTime"), "source": D.get("source", ""), "classes": classes,
    }, icons


def write_listing(root):
    """site/index.html: every log built under root, newest first."""
    rows, icons = [], {}
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            folder = os.path.join(root, name)
            if os.path.isdir(folder):
                row, ic = log_summary(folder, name)
                if row:
                    rows.append(row)
                    icons.update({k: v for k, v in ic.items() if v})
    rows.sort(key=lambda r: r["start"], reverse=True)
    crests = {fac: icon_data_uri(SPELL_ICON_URL, f) for fac, f in FACTION_CRESTS.items()}
    data = {"logs": rows, "icons": icons, "crests": {k: v for k, v in crests.items() if v},
            "built": datetime.datetime.now().isoformat(timespec="seconds")}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    with open(LISTING_TEMPLATE, encoding="utf-8") as f:
        page = f.read()
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as f:
        f.write(page.replace("/*__DATA__*/null", blob))
    print("List of logs: %d log%s in %s" % (len(rows), "" if len(rows) == 1 else "s", os.path.join(root, "index.html")))


# ---------------------------------------------------------------- main

def find_comp_file(code):
    """composition_<code>.json: current folder, next to the script, then Downloads (newest, incl. 'name (1).json')."""
    import glob
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in (os.getcwd(), here):
        p = os.path.join(folder, "composition_%s.json" % code)
        if os.path.isfile(p):
            return p
    dl = glob.glob(os.path.join(os.path.expanduser("~"), "Downloads", "composition_%s*.json" % code))
    return max(dl, key=os.path.getmtime) if dl else None


def apply_comp_file(comp, path, code):
    """Replace the inferred groups with the ones in a composition file."""
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    if spec.get("report") not in (None, code):
        print("Note: %s is for log %s, not %s; ignoring it." % (path, spec.get("report"), code))
        return comp
    by_name = {v["name"].lower(): pid for pid, v in comp["roster"].items()}
    groups, numbers, unknown, placed = [], [], [], set()
    for num in sorted(spec.get("groups", {}), key=int):
        ids = []
        for nm in spec["groups"][num]:
            pid = by_name.get(str(nm).lower())
            if pid is None:
                unknown.append(str(nm))
            elif pid not in placed and len(ids) < 5:
                ids.append(pid)
                placed.add(pid)
        rpos = {pid: (comp["players"].get(pid) or {}).get("rosterPos") for pid in ids}
        ids.sort(key=lambda pid: row_key(comp["roster"][pid]["class"], 10 ** 6 if rpos[pid] is None else rpos[pid]))
        groups.append(ids)
        numbers.append({"number": int(num), "certainty": 100, "alternatives": [],
                        "why": ["set by hand in %s" % os.path.basename(path)]})
    if unknown:
        print("Note: not in this log, skipped: %s" % ", ".join(unknown))
    old_players, old_unplaced = comp["players"], {u["id"]: u for u in comp.get("unplaced", [])}
    players, unplaced = {}, []
    for gi, ids in enumerate(groups):
        for pid in ids:
            p = dict(old_players.get(pid) or {"fights": old_unplaced.get(pid, {}).get("fights"),
                                               "confidence": None, "evidence": [], "against": [], "rosterPos": None})
            p["group"] = gi
            players[pid] = p
    # A stand-in keeps the group they played in: the new group holding most of that old group.
    old_groups = comp["groups"]

    def regroup(old):
        if old is None or old >= len(old_groups):
            return None
        best = max(range(len(groups)), key=lambda gi: len(set(groups[gi]) & set(old_groups[old])), default=None)
        return best if best is not None and set(groups[best]) & set(old_groups[old]) else None

    for pid in list(old_players) + list(old_unplaced):
        if pid not in placed:
            old = old_unplaced.get(pid) or old_players.get(pid) or {}
            u = {"id": pid, "fights": old.get("fights"), "group": regroup(old.get("group"))}
            if old.get("swappedWith") in placed:
                u["swappedWith"] = old["swappedWith"]
            unplaced.append(u)
    comp = dict(comp, groups=groups, numbers=numbers, players=players, unplaced=unplaced,
                manual=os.path.basename(path))
    print("Raid composition from %s (%d players in %d groups)." % (path, len(placed), len(groups)))
    return comp


def retemplate(root, codes=()):
    """--template: refill every built page under root with the current report_template.html.

    Each page keeps the data it was built with, so nothing is asked of Warcraft Logs and the
    numbers don't change; only the page's look and code do. A section whose data the page doesn't
    have (data-need in the template) is left off the page; those are listed, since showing them
    takes a full build of that log. codes: only these logs' folders (default: all).
    """
    import re
    with open(TEMPLATE, encoding="utf-8") as f:
        template = f.read()

    def has(D, path):
        for k in path.split("."):
            if isinstance(D, list) and k.isdigit() and int(k) < len(D):
                D = D[int(k)]
            elif isinstance(D, dict) and D.get(k) is not None:
                D = D[k]
            else:
                return False
        return True

    done, gaps = 0, []
    for name in sorted(os.listdir(root)):
        folder = os.path.join(root, name)
        if not os.path.isdir(folder) or (codes and name not in codes):
            continue
        for cls in PAGES:
            path = os.path.join(folder, PAGE_FILE[cls])
            D = page_data(path)
            if not D:
                continue
            page = fill_template(template, D.get("cls") or {"name": cls})
            missing = [title.strip() for need, title in re.findall(r'data-need="([^"]+)"[^>]*>([^<]+)<', page)
                       if not has(D, need)]
            if missing:
                gaps.append("%s %s page: %s" % (name, cls.lower(), ", ".join(missing)))
            fix_times(D)
            if "guild" not in D:  # built before guilds were looked up: fill it in if we can (v2 API)
                guild = report_guild(D.get("code") or name.split("_")[0])
                if guild is not None:
                    D["guild"] = guild
            write_html(path, D)
            done += 1
        first = os.path.join(folder, PAGE_FILE[PAGES[0]])
        if os.path.exists(first):
            with open(first, encoding="utf-8") as a, open(os.path.join(folder, "index.html"), "w", encoding="utf-8") as b:
                b.write(a.read())
    print("Updated %d page%s with the current template; no Warcraft Logs requests." % (done, "" if done == 1 else "s"))
    if gaps:
        print("Left off for want of data (a full build of that log shows them):")
        for g in gaps:
            print("  " + g)
    write_listing(root)


def main():
    args = sys.argv[1:]
    comp_path, use_comp = None, True
    if "--no-comp" in args:
        args.remove("--no-comp")
        use_comp = False
    global SITE_ROOT, SITE
    if "--out" in args:
        i = args.index("--out")
        if i + 1 >= len(args):
            sys.exit("--out needs a folder")
        SITE_ROOT = os.path.abspath(args[i + 1])
        del args[i:i + 2]
    if "--list" in args:  # only rebuild the home page's list of logs
        write_listing(SITE_ROOT)
        return
    if "--template" in args:  # refill built pages with the current template, no Warcraft Logs requests
        args.remove("--template")
        retemplate(SITE_ROOT, set(args))
        return
    if "--comp" in args:
        i = args.index("--comp")
        if i + 1 >= len(args):
            sys.exit("--comp needs a file path")
        comp_path = args[i + 1]
        del args[i:i + 2]
    if len(args) != 1:
        sys.exit(__doc__)
    key = os.environ.get("WCL_API_KEY")
    if not key:
        sys.exit("Set the WCL_API_KEY environment variable first (see the top of this file).")
    url = args[0]
    host, code, fight_id = parse_report_url(url)
    # Each log gets its own folder under the site: site/<code>/ (or <code>_fight<N>).
    SITE = os.path.join(SITE_ROOT, code + ("_fight%d" % fight_id if fight_id else ""))
    os.makedirs(SITE, exist_ok=True)
    shared = {}  # composition and enemies: worked out once, used by every page
    for cls in PAGES:
        print("\n==== %s page ====" % cls)
        use_profile(cls)
        build_page(host, code, key, url, fight_id, comp_path, use_comp, shared)
    # Clutch Moments: every class's healers in one section, the same on every page.
    clutch = merge_clutch(shared.get("clutch", {}))
    pages = {cls: page_data(os.path.join(SITE, PAGE_FILE[cls])) for cls in PAGES}
    for cls, D in pages.items():  # spec badges: each healer's own class page has them
        for pid, h in (clutch or {}).get("healers", {}).items():
            a = ((D or {}).get("actors") or {}).get(pid) if h["cls"] == cls else None
            if a:
                h["src"], h["icon"] = a.get("src", ""), a.get("icon", "")
    for cls, D in pages.items():
        if D is not None and clutch:
            D["clutch"] = clutch
            write_html(os.path.join(SITE, PAGE_FILE[cls]), D)
    with open(os.path.join(SITE, PAGE_FILE[PAGES[0]]), encoding="utf-8") as a, \
            open(os.path.join(SITE, "index.html"), "w", encoding="utf-8") as b:
        b.write(a.read())
    write_listing(SITE_ROOT)
    print("\nSaved %s; the list of logs is %s." % (SITE, os.path.join(SITE_ROOT, "index.html")))

PAGES = ("Priest", "Paladin", "Druid")
PAGE_FILE = {c: c.lower() + ".html" for c in PAGES}
SITE_ROOT = os.path.join(os.getcwd(), "site")  # the home page (list of logs) lives here
SITE = SITE_ROOT  # this log's folder, set by main()


def build_page(host, code, key, url, fight_id, comp_path, use_comp, shared):
    """One class's page, written to site/<class>.html (the priest page also writes the Renew PDF)."""
    meta, fights, priests, casts, spells, targets = collect(host, code, fight_id, key)
    renew = collect_renew(host, code, key, fights, priests)
    data = collect_tables(host, code, key, meta, fights, fight_id is not None,
                          priests, casts, spells, renew, targets)
    unknown = sorted("%s (id %s)" % (s["name"], s["guid"]) for s in spells.values() if not s["rank"])
    if unknown:
        print("Note: no rank known for %s. Add the id to PROFILES." % ", ".join(unknown))
    if "comp" not in shared:
        comp = collect_groups(host, code, key, meta, fights)
        comp["inferred"] = {"groups": comp["groups"], "numbers": [n["number"] for n in comp["numbers"]]}
        if use_comp:
            comp_path = comp_path or find_comp_file(code)
            if comp_path:
                comp = apply_comp_file(comp, comp_path, code)
        shared["comp"] = comp
    data["comp"] = shared["comp"]
    data["code"] = code
    guild = report_guild(code)
    if guild is not None:
        data["guild"] = guild
    cross = collect_cross(host, code, key, fights, priests, data["comp"])
    for sc in data["scopes"]:
        sc["cross"] = merge_cross([cross[i] for i in sc["fights"]])
    data["crossRules"] = {"hurt": HURT_PCT, "gap": NEGLECT_GAP}
    enemies = {e["id"]: e["name"] for e in meta.get("enemies", []) + meta.get("enemyPets", [])}
    data["clutch"] = collect_clutch(host, code, key, fights, priests, data["comp"], enemies)
    # Clutch Moments is one section for every healer: main() merges the classes once all pages are built.
    present = {a["id"]: [f["id"] for f in a.get("fights", [])] for a in meta.get("friendlies", [])}
    shared.setdefault("clutch", {})[CLASS] = {"data": data["clutch"], "healers": {
        str(pid): {"name": nm, "cls": CLASS, "fights": present.get(pid, [])} for pid, nm in priests.items()}}
    collect_top_targets(host, code, key, meta, fights, priests, data["comp"], data["scopes"], data["spells"])
    # Cancelled hard casts per view: "cancel" total, "hardStarted", and per spell [started, cancelled].
    for sc in data["scopes"]:
        for pid, pl in sc["players"].items():
            by = {}
            for fid in sc["fights"]:
                for name, (s_, c_) in HARD_CASTS.get(fid, {}).get(int(pid), {}).items():
                    row = by.setdefault(name, [0, 0])
                    row[0] += s_
                    row[1] += c_
            pl["cancel"] = sum(r[1] for r in by.values())
            pl["hardStarted"] = sum(r[0] for r in by.values())
            pl["cancelBy"] = by
    # Heatmap hover cards: each caster's top 3 spells on each target, per view.
    for sc in data["scopes"]:
        sums = {}
        for fid in sc["fights"]:
            for src, per_tgt in SPELL_TARGETS.get(fid, {}).items():
                for tgt, by_spell in per_tgt.items():
                    mine = sums.setdefault(str(src), {}).setdefault(str(tgt), {})
                    for name, n in by_spell.items():
                        mine[name] = mine.get(name, 0) + n
        sc["tspells"] = {src: {tgt: sorted(by.items(), key=lambda kv: -kv[1])[:3] for tgt, by in per.items()}
                         for src, per in sums.items()}
    data["dispels"] = collect_dispels(host, code, key, meta, fights, priests, data["comp"], data["scopes"])
    for g, d in data["dispels"]["debuffs"].items():
        d["src"] = icon_data_uri(SPELL_ICON_URL, d["icon"]) if d["icon"] else ""
        d.update(spell_text(int(g)))
    if CLASS == "Priest":  # Power Word: Shield section
        data["shields"] = collect_shields(host, code, key, meta, fights, priests, data["comp"])
    if CLASS in TRINKET_CLASSES:  # Trinket Usage
        data["trinkets"] = collect_trinkets(host, code, key, meta, fights, priests, data["scopes"])
        for it in data["trinkets"]["items"].values():
            it["src"] = icon_data_uri(SPELL_ICON_URL, it["icon"])
    p = PROFILES[CLASS]
    data["cls"] = {"name": CLASS, "trinkets": CLASS in TRINKET_CLASSES, "hot": SPELL, "hotSecs": RENEW_MS // 1000,
                   "hotMs": RENEW_MS, "graceMs": OVERWRITE_GRACE_MS, "color": p["color"],
                   "tracked": [n for n, _, _ in p["tracked"]], "cross": list(CROSS_SPELLS),
                   "dispels": sorted(DISPELS), "targetOnly": sorted(TARGET_ONLY)}
    data["pages"] = [{"name": c, "href": PAGE_FILE[c]} for c in PAGES]
    print("%d %s%s, healing %s" % (len(priests), CLASS.lower(), "" if len(priests) == 1 else "s",
                                   sum(pl["heal"] for pl in data["scopes"][0]["players"].values())))
    if CLASS == "Priest":
        renews = {fid: {pid: sum(n for col, n in mine.items() if col.startswith(SPELL + "|"))
                        for pid, mine in per.items()}
                  for fid, per in casts.items()}
        lines = build_lines(meta, build_sections(fights, priests, renews), url)
        pdf = "renew_report_%s_%s.pdf" % (code, "fight%d" % fight_id if fight_id else "all")
        write_pdf(pdf, lines)
        print("Saved " + pdf)
    write_html(os.path.join(SITE, PAGE_FILE[CLASS]), data, url)

if __name__ == "__main__":
    main()
