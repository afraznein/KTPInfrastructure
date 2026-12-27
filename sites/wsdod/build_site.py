"""Build the multi-page WSDoD site from design/prototype.html.

The prototype is one self-contained file carrying every edition. That is right
for review and wrong for publishing: a visitor reading 2026 downloaded 2025 too,
and — the reason this exists — an edition could not be linked to at all. The
switcher never touched the URL, so every edition shared one address and one
Discord preview.

This emits a page per edition, each carrying only its own data, with the edition
bar as real links. Sections are flat in the source (verified: max nesting depth
1), so they can be routed by their data-ed attribute without an HTML parser.

  dist/index.html          Philly 2027   (the upcoming edition lives at the root)
  dist/2026/index.html     Philly 2026, the overview (champion, standings, the final)
  dist/2026/<tab>/         one page per kind of record (ARCHIVES: results, bracket,
                           stats, teams, awards, photos, rules)
  dist/2026/match/<slug>/  Philly 2026 match pages
  dist/2025/index.html     Philly 2025, the overview, and dist/2025/<tab>/ likewise
  dist/assets/site.css     shared, cached across editions
  dist/assets/site.js
  (not copied)             lan-web's shared sheet, chrome.js and the font are linked
                           at lan-web's /static/, the URL its own pages use
  dist/favicon.ico         copied from static/, with the icon and the share card

Philly 2026 used to sit at the root while the site was also mounted at /2026, so
its pages were shared under both. Redirect stubs keep every old address
answering: LEGACY_REDIRECTS for edition pages, build_match_pages for matches.

CSS and JS move to shared files rather than being inlined three times: the point
of a multi-page site is that moving between editions re-fetches only the page.
The single-file build still exists for the artifact preview — see the scratchpad
build_artifact.py — and is unaffected.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "design", "prototype.html")
DIST = os.path.join(HERE, "dist")

# Which data blocks belong to which edition. Anything not listed is shared.
OWNED = {
    "philly-2026": ["lan-data", "lanboard-data", "player-names", "demo-urls",
                    "awards-data", "veto-data", "match-teams", "match-notes",
                    "uploads"],
    "philly-2025": ["lan-data-2025"],
    "philly-2027": [],
}

# Owned blocks the event needs before its stats publish. Every other owned block
# is withheld by lan-web while its edition's stats_published is off, so a new
# block is gated until it is listed here.
EVENT_BLOCKS = frozenset({"demo-urls", "awards-data", "veto-data", "match-teams",
                          "match-notes", "uploads"})


def stats_blocks():
    """{edition: its stats block ids}, the list lan-web's gate strips."""
    return {eid: [b for b in names if b not in EVENT_BLOCKS] for eid, names in OWNED.items()}

# Keys to keep from a data block, by block id -- everything else in that block
# is dropped at publish time rather than trusted to stay trimmed at the source.
# awards-data's page renderer reads only .vote/.ballots (the live-voting
# ballots, still fed from this static block); .decided/.positions/.single_match
# are dead now that GET /api/awards/candidates drives that content, and they
# carried player stats -- shipping them anyway put ~46 players' names and
# figures past the stats_published gate regardless of its state. Trimming here,
# not by hand-editing the source block, means the trim survives whatever
# regenerates that JSON.
TRIM_KEYS = {
    "awards-data": ["vote", "ballots"],
}
PAGE = {                       # slug, title, description
    "philly-2027": ("", "Philly 2027",
                    "The World Series of Day of Defeat returns to Philadelphia in 2027, "
                    "at TAP Esports Center, Chinatown (924 Cherry St). "
                    "Team registration is open."),
    "philly-2026": ("2026", "Philly 2026",
                    "The World Series of Day of Defeat, Philadelphia 2026: "
                    "ten teams, 100 matches, full player stats, brackets and demos."),
    "philly-2025": ("2025", "Philly 2025",
                    "Philly 2025: twelve teams, the Sunday bracket, "
                    "and the player stats Jane compiled by hand."),
}


# What each edition page is, for its title.
PAGE_NAME = {
    "philly-2027": "World Series of Day of Defeat",
    "philly-2026": "Results and stats",
    "philly-2025": "Results",
}


def page_title(eid):
    """"Page · Edition · WSDoD", the pattern lan-web's pages use too."""
    return "%s · %s · WSDoD" % (PAGE_NAME[eid], PAGE[eid][1])


# The header and footer are lan-web's own templates rendered here, so the two halves
# of the site cannot carry different ones; lan-web's tests/test_header_parity.py checks it.
LAN_WEB_APP = os.path.join(HERE, os.pardir, "lan-web", "app")
HEADER_TEMPLATE = "_site_header.html"
HEADER_SLOT = "<!--site-header-->"
FOOTER_TEMPLATE = "_site_footer.html"
FOOTER_SLOT = "<!--site-footer-->"
BACKED_SLOT = "<!--backed-by-->"
# The invite lan-web's templating.py hands its pages as wsdod_discord.
WSDOD_DISCORD = "https://discord.gg/bDw2NmEFj2"
STATUS_SLOT = "<!--edition-status-->"
# lan-web's route names, as the static pages reach them.
STATIC_ROUTES = {"registration": "/registration", "free_agents": "/free-agents",
                 "teams": "/teams", "announcements": "/announcements", "rules": "/rules",
                 "admin": "/admin", "login": "/login", "logout": "/logout",
                 "feedback": "/feedback", "venue": "/venue", "register_team": "/register"}


# Runs right after the header, before first paint: the static pages learn the
# session late, so they show the last known one until /api/session answers.
HEADER_SCRIPT = """\
<script>
/* Paint the visitor's last known session before /api/session answers, so the
   header changes only when the state really did. WSHeader.settle() reconciles. */
(function () {
  "use strict";
  var KEY = "wsdod-nav";
  function $(id) { return document.getElementById(id); }
  function paint(s) {
    var on = !!(s && s.logged_in);
    $("nav-signin").hidden = on;
    $("nav-signedin").hidden = !on;
    $("nav-who").textContent = $("nav-who").title = on ? (s.discord_name || "") : "";
    var team = on && s.team_name;
    $("nav-team").hidden = !team;
    if (team) {
      var a = $("nav-team-link");
      a.href = "/team/" + encodeURIComponent(s.team_id);
      a.textContent = s.team_name + (s.is_captain ? " (CPT)" : "");
      a.title = "Your team, " + s.team_name + ": roster, schedule and bracket";
    }
    var reg = $("nav-register");
    $("nav-manage").hidden = !(team && (s.is_captain || reg));
    $("nav-manage").textContent = s && s.is_captain ? "Manage team" : "My team";
    if (reg) reg.hidden = !!team;
    $("nav-staff").hidden = !(on && s.is_admin);
  }
  function settle(s) {
    var keep = {logged_in: !!s.logged_in, discord_name: s.discord_name || null,
                team_id: s.team_id || null, team_name: s.team_name || null,
                is_captain: !!s.is_captain, is_admin: !!s.is_admin};
    try { sessionStorage.setItem(KEY, JSON.stringify(keep)); } catch (e) { /* storage off */ }
    paint(keep);
  }
  var last = null;
  try { last = JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch (e) { last = null; }
  if (last) paint(last);
  window.WSHeader = {paint: paint, settle: settle};
})();
</script>"""


class _URL:
    def __init__(self, path):
        self.path, self.query = path, ""


class _Request:
    def __init__(self, path):
        self.url, self.base_url = _URL(path), "/"


def _template(name):
    try:
        import jinja2
    except ImportError:
        sys.exit("build: the header and footer are lan-web's Jinja templates; pip install jinja2")
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(os.path.join(LAN_WEB_APP, "templates")), autoescape=True)
    return env.get_template(name)


def _url_for(name, **_kw):
    if name not in STATIC_ROUTES:
        sys.exit("build: the shared chrome links lan-web route %r, which STATIC_ROUTES lacks" % name)
    return STATIC_ROUTES[name]


def render_header(eid, editions, page_slugs, path=None):
    """One edition page's header, signed out; the page script paints the session
    in. editions is the #editions data, page_slugs {edition: slug}; path is the
    page's own address when it is not the edition's root (an archive tab)."""
    slug = page_slugs[eid]
    chips = [(page_slugs[o] + "/" if page_slugs[o] else "", editions["editions"][o]["label"], o)
             for o in editions["order"] if o in page_slugs]
    return _template(HEADER_TEMPLATE).render(
        static_site=True, request=_Request(path or "/" + (slug + "/" if slug else "")), home="/",
        url_for=_url_for, registration_enabled=lambda: True, event_phase=lambda: "register",
        primary_nav="home" if eid == editions["order"][0] else "",
        editions=chips, edition_page=eid).strip() + "\n" + HEADER_SCRIPT + "\n"


def render_footer():
    """lan-web's footer; add_sponsors hangs the edition's logos in it."""
    return _template(FOOTER_TEMPLATE).render(
        request=_Request("/"), home="/", url_for=_url_for, wsdod_discord=WSDOD_DISCORD,
        sponsor_logos=lambda: []).strip() + "\n"


def add_footer(page_html):
    if page_html.count(FOOTER_SLOT) != 1:
        sys.exit("build: expected exactly one %s in the page" % FOOTER_SLOT)
    return page_html.replace(FOOTER_SLOT, render_footer())


def add_header(page_html, eid, editions, page_slugs, path=None):
    """The shared header in its slot, and the edition's status in the archive's
    landmark row."""
    if page_html.count(HEADER_SLOT) != 1:
        sys.exit("build: expected exactly one %s in the page" % HEADER_SLOT)
    out = page_html.replace(HEADER_SLOT, render_header(eid, editions, page_slugs, path))
    return out.replace(STATUS_SLOT, _esc(editions["editions"][eid].get("status") or ""))


# lan-web serves this build, so linking its /static/ copy means a visitor moving
# between the two halves downloads the sheet and the font once, not twice.
CHROME = "/static/"


def chrome_url(name):
    """The exact URL lan-web's own pages use: the same content-hash query (see
    lan-web's caching.asset_version), so the browser treats it as one file and
    lan-web sends its year-long cache header. A stale hash is served uncached."""
    with open(os.path.join(LAN_WEB_APP, "static", name), "rb") as f:
        return "%s%s?v=%s" % (CHROME, name, hashlib.sha256(f.read()).hexdigest()[:12])


SITE_URL = "https://dodworldseries.com/"
# Files copied into dist/ as they are: the icon and the share card. Drawn by
# design/make_share_assets.py; build_site.py itself needs no image library.
STATIC_DIR = os.path.join(HERE, "static")
SHARE_IMAGE = ("assets/share.png", 1200, 630, "WSDoD · Philly 2027, the World Series of Day of Defeat")


def head_tags(base, title, desc, url=None):
    """Icon links and the share card. base is the page's relative way back to
    the site root, so the tags also resolve under the /2026 mount."""
    img, w, hgt, alt = SHARE_IMAGE
    tags = [
        '<link rel="icon" href="%sfavicon.ico" sizes="48x48">' % base,
        '<link rel="icon" href="%sassets/icon.svg" type="image/svg+xml">' % base,
        '<link rel="apple-touch-icon" href="%sassets/icon-180.png">' % base,
        '<meta name="theme-color" content="#171c0a">',
        '<meta property="og:site_name" content="WSDoD · World Series of Day of Defeat">',
        '<meta property="og:type" content="website">',
        '<meta property="og:title" content="%s">' % _esc(title),
        '<meta property="og:description" content="%s">' % _esc(desc),
        '<meta property="og:image" content="%s%s">' % (SITE_URL, img),
        '<meta property="og:image:width" content="%d">' % w,
        '<meta property="og:image:height" content="%d">' % hgt,
        '<meta property="og:image:alt" content="%s">' % _esc(alt),
        '<meta name="twitter:card" content="summary_large_image">',
        '<meta name="twitter:title" content="%s">' % _esc(title),
        '<meta name="twitter:description" content="%s">' % _esc(desc),
        '<meta name="twitter:image" content="%s%s">' % (SITE_URL, img),
    ]
    if url:
        tags.insert(6, '<meta property="og:url" content="%s">' % url)
        tags.append('<link rel="canonical" href="%s">' % url)
    return "\n".join(tags) + "\n"


def font_preload():
    """The body face, fetched alongside the sheet that names it rather than after it."""
    return ('<link rel="preload" href="%sfonts/JetBrainsMono-Regular.woff2" as="font" '
            'type="font/woff2" crossorigin>\n' % CHROME)


def copy_static(dist):
    """The icon and share card into dist/, refusing to overwrite a built file."""
    for root, _dirs, files in os.walk(STATIC_DIR):
        for name in files:
            src = os.path.join(root, name)
            dst = os.path.join(dist, os.path.relpath(src, STATIC_DIR))
            if os.path.exists(dst):
                sys.exit("static: %s would overwrite a built file" % os.path.relpath(dst, dist))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)

# Old edition address -> where it lives now, both relative to dist/. The 2026/
# keys exist because the old site was served at /2026 as well as at the root.
LEGACY_REDIRECTS = {
    "next": "",
    "2026/2025": "2025",
    "2026/next": "",
}

MATCH_DIR = "2026/match"

# One list per edition: sponsors/<edition>.json. Logos live in sponsors/logos/.
SPONSORS_DIR = os.path.join(HERE, "sponsors")
SPONSOR_KEYS = {"name", "link", "logo", "width", "height", "tier"}
LOGO_TYPES = {".svg": "image/svg+xml", ".png": "image/png"}
LOGO_MAX_BYTES = 64 * 1024


def load_sponsors(eid, sponsors_dir=None):
    """The edition's sponsor list, validated, with each logo inlined as a data
    URI so every page depth (and lan-web, which reads the copy in dist/) can
    paint it without a path to resolve.

    Each entry is {"name", "link"?, "logo"?, "width"?, "height"?, "tier"?}.
    A missing file is an error rather than an empty list, so a misnamed file
    cannot hide a sponsor without the build saying so."""
    sponsors_dir = sponsors_dir or SPONSORS_DIR
    path = os.path.join(sponsors_dir, eid + ".json")
    if not os.path.isfile(path):
        sys.exit("sponsors: %s is missing -- every edition needs one, [] for none" % path)
    entries = json.load(open(path, encoding="utf-8"))
    if not isinstance(entries, list):
        sys.exit("sponsors: %s must hold a JSON list" % path)
    out = []
    for i, e in enumerate(entries):
        where = "%s[%d]" % (os.path.basename(path), i)
        if not isinstance(e, dict) or not str(e.get("name") or "").strip():
            sys.exit("sponsors: %s needs a name" % where)
        unknown = set(e) - SPONSOR_KEYS
        if unknown:
            sys.exit("sponsors: %s has unknown key(s) %s" % (where, sorted(unknown)))
        link = e.get("link")
        if link is not None and not str(link).startswith("https://"):
            sys.exit("sponsors: %s link must be an https:// URL" % where)
        item = {"name": str(e["name"]).strip(), "link": link, "tier": e.get("tier"),
                "logo": None, "width": 3, "height": 1}
        if e.get("logo"):
            name = str(e["logo"])
            ext = os.path.splitext(name)[1].lower()
            lp = os.path.join(sponsors_dir, "logos", name)
            if os.path.basename(name) != name or ext not in LOGO_TYPES:
                sys.exit("sponsors: %s logo must be a bare .svg or .png file name" % where)
            if not os.path.isfile(lp):
                sys.exit("sponsors: %s logo %s is not in sponsors/logos/" % (where, name))
            raw = open(lp, "rb").read()
            if len(raw) > LOGO_MAX_BYTES:
                sys.exit("sponsors: %s logo is over %d KB; it is inlined into every page"
                         % (where, LOGO_MAX_BYTES // 1024))
            item["logo"] = "data:%s;base64,%s" % (LOGO_TYPES[ext],
                                                  base64.b64encode(raw).decode("ascii"))
            for k in ("width", "height"):
                if k in e:
                    if not isinstance(e[k], (int, float)) or e[k] <= 0:
                        sys.exit("sponsors: %s %s must be a positive number" % (where, k))
                    item[k] = e[k]
        out.append(item)
    return out


def _logo_mark(sp):
    # Painted as a mask over currentColor, so any logo takes the theme's text colour.
    return ('<span class="sp-logo" aria-hidden="true" style="aspect-ratio:%s/%s;'
            '-webkit-mask-image:url(%s);mask-image:url(%s)"></span>'
            % (sp["width"], sp["height"], sp["logo"], sp["logo"]))


def sponsor_strip(sponsors):
    """The footer logo row: sponsors that have a logo, nothing at all otherwise."""
    items = []
    for sp in sponsors:
        if not sp["logo"]:
            continue
        if sp["link"]:
            items.append('<li><a href="%s" target="_blank" rel="noopener noreferrer" '
                         'aria-label="%s">%s</a></li>'
                         % (_esc(sp["link"]), _esc(sp["name"]), _logo_mark(sp)))
        else:
            items.append('<li><span role="img" aria-label="%s">%s</span></li>'
                         % (_esc(sp["name"]), _logo_mark(sp)))
    if not items:
        return ""
    return '<ul class="sponsor-strip" aria-label="Sponsors">%s</ul>' % "".join(items)


def backed_by_section(sponsors):
    """The home page's credits: everyone on the list, people as well as companies."""
    if not sponsors:
        return ""
    items = []
    for sp in sponsors:
        name = _esc(sp["name"])
        if sp["link"]:
            name = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (
                _esc(sp["link"]), name)
        items.append('<li>%s<span class="nm">%s</span>%s</li>'
                     % (_logo_mark(sp) if sp["logo"] else "", name,
                        ('<span class="tier">%s</span>' % _esc(sp["tier"])) if sp["tier"] else ""))
    return ('<section id="backed-by"><div class="sec-head"><h2>Backed by</h2>'
            '<span class="meta">the people and companies who paid for this event</span></div>'
            '<ul class="backers">%s</ul></section>\n  ' % "".join(items))


ED_TAG = re.compile(r'<([a-z][a-z0-9]*)\b[^>]*\sdata-ed="([^"]+)"[^>]*>')
VOID_TAGS = frozenset({"img", "br", "hr", "input", "meta", "link", "source"})


def strip_other_editions(page_html, eid):
    """Drops every element marked for other editions, so a page carries one
    edition's header and masthead even before the script runs. Sections are
    routed separately; this is for the shell around them."""
    out, pos = [], 0
    while True:
        m = ED_TAG.search(page_html, pos)
        if not m:
            out.append(page_html[pos:])
            return "".join(out)
        tag, eds = m.group(1), m.group(2).split()
        if eid in eds:
            out.append(page_html[pos:m.end()])
            pos = m.end()
            continue
        # the indent the element sat on goes with it, and so does its newline
        before = page_html[pos:m.start()]
        trimmed = before.rstrip(" ")
        own_line = trimmed.endswith("\n") or (not trimmed and out and out[-1].endswith("\n"))
        if own_line and trimmed:
            out.append(trimmed)
        elif not own_line:
            out.append(before)
        if tag in VOID_TAGS:
            end = m.end()
        else:
            depth, end = 1, m.end()
            tok = re.compile(r"<(/?)%s\b[^>]*>" % tag)
            while depth:
                t = tok.search(page_html, end)
                if not t:
                    sys.exit("build: <%s data-ed=...> at %d is never closed" % (tag, m.start()))
                depth += -1 if t.group(1) else 1
                end = t.end()
        if own_line and page_html.startswith("\n", end):
            end += 1
        pos = end


ED_HERO = '<div id="ed-hero" hidden></div>'


def bake_hero_heading(page_html, ed):
    """A data-rendered edition's name as the page's <h1>, in the markup. The
    edition script rebuilds the masthead around it; a reader without the
    script still gets a heading."""
    if ed.get("markup"):
        return page_html
    if page_html.count(ED_HERO) != 1:
        sys.exit("build: expected exactly one empty #ed-hero to bake the heading into")
    return page_html.replace(ED_HERO, '<div id="ed-hero"><h1>%s</h1></div>'
                             % _esc(ed.get("name") or ed.get("label")), 1)


HERO_OPEN = '<header class="hero">'
ED_SECTION = '<section id="edition" hidden></section>'
STAGE_STATES = ("done", "now", "next")


def weekend_line(stages):
    """The edition's stages as one ordered line: done, then at most one now, then
    next. Each stage links to the page that owns it."""
    states = [st.get("state", "next") for st in stages]
    if any(s not in STAGE_STATES for s in states):
        sys.exit("build: a stage's state is one of %s" % ", ".join(STAGE_STATES))
    if states.count("now") > 1 or states != sorted(states, key=STAGE_STATES.index):
        sys.exit("build: stages run done, then at most one now, then next")
    items = []
    for i, (st, state) in enumerate(zip(stages, states)):
        name = _esc(st["label"])
        if st.get("href"):
            label = '<a class="wl-label" href="%s"%s>%s</a>' % (
                _esc(st["href"]), ' aria-current="step"' if state == "now" else "", name)
        else:
            label = '<span class="wl-label">%s</span>' % name
        end = " wl-end" if i == len(stages) - 1 else ""
        track = '<span class="wl-track%s" aria-hidden="true"><i class="wl-dot"></i></span>' % end
        note = ('<span class="wl-note">%s</span>' % _esc(st["note"])) if st.get("note") else ""
        items.append('<li class="%s">%s%s%s</li>' % (state, label, track, note))
    return ('<ol class="wline" aria-label="Where the event stands">\n      %s\n    </ol>'
            % "\n      ".join(items))


def home_hero(ed):
    out = ['<h1 class="home-title">%s <span class="ed">%s</span></h1>'
           % (_esc(ed["name"]), _esc(ed["label"]))]
    if ed.get("lede"):
        out.append('<p class="home-lede">%s</p>' % _esc(ed["lede"]))
    acts = []
    if ed.get("cta"):
        acts.append('<a class="btn btn--lg" href="%s">%s</a>'
                    % (_esc(ed["cta"]["href"]), _esc(ed["cta"]["label"])))
    if ed.get("discord"):
        acts.append('<a href="%s">Join the Discord</a>' % _esc(ed["discord"]))
    addr = ed.get("address")
    if addr:
        acts.append('<a class="home-address" href="%s">%s</a>'
                    % (_esc(STATIC_ROUTES["venue"]), _esc(addr["text"])))
    if acts:
        out.append('<p class="home-actions">%s</p>' % "\n      ".join(acts))
    if ed.get("feed"):
        # Filled from /api/session for a rostered player once the schedule is out.
        out.append('<aside class="next-match" id="home-next" aria-label="Your next match" hidden></aside>')
    out.append(weekend_line(ed["stages"]))
    return "\n    " + "\n    ".join(out) + "\n    "


def home_body(ed):
    cols = []
    if ed.get("settled") or ed.get("unsettled"):
        # data-fact names the row /api/home may restate from the staff settings.
        rows = "".join('<dt>%s</dt><dd%s>%s</dd>'
                       % (_esc(r["k"]), ' data-fact="%s"' % _esc(r["fact"]) if r.get("fact") else "",
                          _esc(r["v"]))
                       for r in ed.get("settled") or [])
        part = ['<h2>What\'s settled</h2>']
        part.append('<dl class="dl" id="home-facts">%s</dl>' % rows)
        if ed.get("unsettled"):
            part.append('<p class="home-unsettled"%s>%s</p>'
                        % (' data-dated="%s"' % _esc(ed["dated"]) if ed.get("dated") else "",
                           _esc(ed["unsettled"])))
        cols.append("<div>%s</div>" % "\n      ".join(part))
    feed = ed.get("feed")
    if ed.get("teams_note"):
        # The note and the link are what a reader sees until the feed answers,
        # and all they see if it never does.
        live = ('<p class="home-count" hidden></p>\n      '
                '<ul class="home-teams" hidden></ul>\n      ') if feed else ""
        cols.append('<div%s><h2>Teams so far</h2>\n      %s<p class="home-note">%s</p>\n      '
                    '<p><a href="/teams">All teams</a></p></div>'
                    % (' id="home-field" data-feed="%s"' % _esc(feed) if feed else "",
                       live, _esc(ed["teams_note"])))
    out = []
    if cols:
        out.append('<div class="home-cols">\n    %s\n  </div>' % "\n    ".join(cols))
    if feed:
        # Shown only once the feed returns at least one post.
        out.append('<div class="home-news" id="home-news" hidden><h2>News</h2>\n    '
                   '<ul></ul>\n    <p><a href="/announcements">All news</a></p></div>')
    last = ed.get("last_year")
    if last:
        out.append('<div class="home-last"><h2>Last year: %s</h2>\n    '
                   '<p><b>%s</b> won it. %s</p>\n    <p><a href="%s">%s</a></p></div>'
                   % (_esc(last["label"]), _esc(last["champion"]), _esc(last["summary"]),
                      _esc(last["href"]), _esc(last["link"])))
    return "\n  " + "\n  ".join(out) + "\n  "


def bake_home(page_html, ed):
    """An edition with stages (the upcoming one, at the root) gets its masthead,
    weekend line and facts in the markup, so the page reads whole before any
    script runs. The edition module leaves a baked masthead alone."""
    if not ed.get("stages"):
        return page_html
    for needle in (HERO_OPEN, ED_HERO, ED_SECTION):
        if page_html.count(needle) != 1:
            sys.exit("build: expected exactly one %s to bake the home page into" % needle)
    page_html = page_html.replace(HERO_OPEN, '<header class="hero hero--home">', 1)
    page_html = page_html.replace(
        ED_HERO, '<div id="ed-hero" data-baked>%s</div>' % home_hero(ed), 1)
    return page_html.replace(
        ED_SECTION, '<section id="edition" class="home-body" data-baked>%s</section>'
        % home_body(ed), 1)


def add_sponsors(page_html, sponsors, home=True):
    """Drops the strip into the page's footer and, on an edition home page, the
    Backed by section above it. An empty list leaves the page byte-identical."""
    if not sponsors:
        return page_html
    if page_html.count("</footer>") != 1:
        sys.exit("sponsors: expected exactly one </footer> to hang the strip on")
    out = page_html.replace("</footer>", sponsor_strip(sponsors) + "</footer>", 1)
    if home:
        if BACKED_SLOT in out:
            out = out.replace(BACKED_SLOT, backed_by_section(sponsors), 1)
        else:
            n = out.count("<footer")
            if n != 1:
                sys.exit("sponsors: expected exactly one <footer, found %d" % n)
            i = out.index("<footer")
            out = out[:i] + backed_by_section(sponsors) + out[i:]
    return out


_ROW_RE = re.compile(
    r'(<tr><td>\d+</td><td>[\d:]+</td><td class="map">)(dod_[a-z0-9_]+)(</td>.*?'
    r'data-match="([\w-]+)".*?</tr>)', re.S)


def linkify_match_log(html, slugs):
    """Wraps each match-log row's map cell in a link to its page (Results
    §Discovery: the log is the only entry point, match pages aren't in the
    nav). A row whose match_id has no slug -- the two aborted starts -- is
    left exactly as it prints today; there's no page to send it to."""
    def sub(m):
        pre, dod_map, post, mid = m.groups()
        slug = slugs.get(mid)
        if not slug:
            return m.group(0)
        return '%s<a href="match/%s/">%s</a>%s' % (pre, slug, dod_map, post)
    out, n = _ROW_RE.subn(sub, html)
    linked = len(re.findall(r'<a href="match/', out))
    if linked != len(slugs):
        sys.exit("match log: linked %d rows but have %d slugs -- a row's shape "
                  "changed under _ROW_RE" % (linked, len(slugs)))
    return out


def write_redirect(dist, from_path, to_path, title, desc="", canonical=None):
    """A static redirect page at dist/<from_path>/ pointing at dist/<to_path>/,
    with the target's title and OG tags so an old link still unfurls."""
    depth = len([p for p in from_path.split("/") if p])
    to = to_path.strip("/")
    href = ("../" * depth + (to + "/" if to else "")) or "./"
    page = (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n"
        "<meta charset=\"utf-8\">\n"
        "<meta http-equiv=\"refresh\" content=\"0; url=%s\">\n"
        "<title>%s</title>\n"
        "%s"
        "</head>\n<body><p><a href=\"%s\">%s</a></p></body>\n</html>\n"
        % (href, _esc(title), head_tags("../" * depth, title, desc, canonical),
           href, _esc(title)))
    path = os.path.join(dist, *from_path.split("/"), "index.html")
    if os.path.exists(path):
        sys.exit("redirect: %s/ already holds a page; a stub would replace it" % from_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8", newline="").write(page)


def rel(from_slug, to_slug):
    """Link between edition pages, both directions, from a nested or root page."""
    up = "" if not from_slug else "../"
    return (up + (to_slug + "/" if to_slug else "")) or "./"


# ---------------------------------------------------------------------------
# Per-match pages. Static shell (teams, map, day, round, score, veto, demos,
# notes -- all baked, none gated, per MATCH_PAGES_SPEC.md), fetched scoreboard
# and awards strip. Slugs and the score/round derivation are frozen data --
# see lan-stats/freeze_match_slugs.py and lan-stats/build_match_extras.py for
# how match-slugs.json/match-extras.json were built and why; this function
# only reads them.
# ---------------------------------------------------------------------------

def _esc(s):
    if s is None:
        return ""
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _half_table(teams, cols, decides=False):
    """Two club rows against per-half columns.

    `cols` is [(heading, [club_a, club_b] | None), ...]; a None column prints an
    em dash, which is how a half nobody has a figure for renders without the
    reader taking a blank for a nil.

    `decides` puts gold on whoever leads the last column, and belongs only to
    the table that settles the match. Flags captured led a different club in
    four matches -- all of them one- or two-flag margins -- so a gold row there
    would contradict the score panel directly above it.
    """
    a, b = teams
    final = cols[-1][1] if decides else None
    win = "" if final is None or final[0] == final[1] else ("a" if final[0] > final[1] else "b")

    def cells(i):
        return "".join('<td class="r%s">%s</td>'
                       % ("" if v else " na", _esc(v[i]) if v else "&mdash;")
                       for _h, v in cols)
    return (
        '<table class="scoretable"><thead><tr><th></th>%s</tr></thead><tbody>'
        '<tr class="%s"><td>%s</td>%s</tr>'
        '<tr class="%s"><td>%s</td>%s</tr></tbody></table>'
        % ("".join('<th class="r">%s</th>' % h for h, _v in cols),
           "m1" if win == "a" else "", _esc(a), cells(0),
           "m1" if win == "b" else "", _esc(b), cells(1)))


def _points_table(teams, points):
    """The match score -- team score, what the match was decided on.

    Half 2 is the half's own points, not the cumulative figure the in-game
    scoreboard shows at the whistle; that cumulative reading is the Final
    column. lan-stats/build_match_extras.py has the derivation.
    """
    if points is None:
        return ('<p class="hint">Not recorded — no score survived for this '
                'match.</p>')
    table = _half_table(teams, [("Half 1", points["h1"]), ("Half 2", points["h2"]),
                                ("Final", points["total"])], decides=True)
    if points["total"] is None:
        table += ('<p class="hint mt16">Half 2 never started — this match was '
                  'abandoned at the break, so there is no final.</p>')
    return table


def _score_table(teams, score):
    """Flags captured per half -- NOT the match score, which is above it on the
    page. These are capture events per club; both figures are real and they do
    not track each other, so the panel headings have to keep them apart.
    """
    if score is None:
        return ('<p class="hint">Not recorded — logging ended before this '
                'match closed. What survived (half boundaries, players, the map) '
                'is above; the flag count is not.</p>')
    return _half_table(teams, [("Half 1", score["h1"]), ("Half 2", score["h2"]),
                               ("Final", score["final"])])


VETO_ACTION_WORD = {"ban": "banned", "pick": "picked", "decider": "decider"}


def _veto_list(steps, ts_name, ls_name):
    if not steps:
        return ""
    rows = []
    for st in steps:
        actor = ts_name if st["actor"] == "TS" else ls_name
        word = VETO_ACTION_WORD.get(st["action"], st["action"])
        side = (" · " + _esc(st["side"])) if st.get("side") else ""
        # One span per grid column: loose text would become grid items of its own.
        rows.append('<li><span class="rn">%s</span><span class="rv">%s <b>%s</b>%s</span></li>'
                    % (_esc(actor), word, _esc(st["map"]), side))
    return ('<div class="panel"><div class="head">Veto sequence</div><div class="body">'
            '<ol class="runners tied veto">%s</ol></div></div>' % "".join(rows))


def _demo_list(urls):
    if not urls:
        return '<p class="hint">No demos on file for this match.</p>'
    items = "".join(
        '<li><a href="%s">Half %d demo</a></li>' % (_esc(u), i + 1)
        for i, u in enumerate(urls))
    return '<ul class="crit" style="flex-direction:column;align-items:flex-start">%s</ul>' % items


def build_match_pages(dist, data, editions, sponsors=()):
    """Returns the match_id -> slug map (empty if the two lan-stats/ inputs
    aren't there yet), so the Results match-log linkifier and this function
    agree on the exact same set without loading the file twice."""
    lan_stats = os.path.join(HERE, "lan-stats")
    slugs_path = os.path.join(lan_stats, "match-slugs.json")
    extras_path = os.path.join(lan_stats, "match-extras.json")
    if not (os.path.exists(slugs_path) and os.path.exists(extras_path)):
        print("match pages: skipped -- run freeze_match_slugs.py and "
              "build_match_extras.py first (lan-stats/)")
        return {}

    slugs = json.load(open(slugs_path, encoding="utf-8"))
    extras = json.load(open(extras_path, encoding="utf-8"))
    # bracket.json's team_a is consistently the higher (numerically lower)
    # seed -- verified against the Final (team_a=icyHOT, seed 1; team_b=NATO,
    # seed 3) -- which is what veto.json's "TS"/"LS" actor codes mean.
    bracket_by_mkey = {s["mkey"]: s for s in json.load(
        open(os.path.join(lan_stats, "bracket.json"), encoding="utf-8"))}
    match_teams = json.loads(data["match-teams"])
    demo_urls = json.loads(data["demo-urls"]) if "demo-urls" in data else {}
    veto_data = json.loads(data["veto-data"]) if "veto-data" in data else {}
    match_notes = json.loads(data["match-notes"]) if "match-notes" in data else {}

    missing_extras = [m for m in slugs if m not in extras]
    if missing_extras:
        sys.exit("match pages: %d slug(s) have no match-extras.json entry: %s"
                  % (len(missing_extras), missing_extras))

    DAY_NAME = {"sat": "Saturday", "sun": "Sunday"}
    page_slugs = {e: v[0] for e, v in PAGE.items()}

    built = 0
    for mid, slug in slugs.items():
        teams = match_teams[mid]
        ex = extras[mid]
        day = DAY_NAME.get(slug.split("-", 1)[0], slug.split("-", 1)[0])
        title = "%s vs %s · %s · Philly 2026 · WSDoD" % (teams[0], teams[1], ex["map"][4:])
        desc = ("%s vs %s, %s (%s) — %s. WSDoD Philly 2026 match record."
                % (teams[0], teams[1], ex["map"][4:], day, ex["round"]))

        veto_steps = veto_data.get(ex["mkey"]) if ex.get("mkey") else None
        bseries = bracket_by_mkey.get(ex.get("mkey"))
        ts_name, ls_name = (bseries["team_a"], bseries["team_b"]) if bseries else ("Team A", "Team B")
        note = match_notes.get(mid)
        note_html = ('<div class="note-box"><b>%s</b></div>'
                     % _esc(note["why"])) if note else ""

        body = (
            '<main id="main"><div class="wrap">'
            '<p class="hint mt16"><a href="../../results/">&larr; Results</a></p>'
            '<header class="hero" style="padding-top:16px">'
            '<h1>%s <span style="color:var(--faint)">vs</span> %s</h1>'
            '<p class="lede">%s &middot; %s &middot; %s</p>'
            '</header>'
            '%s'
            '<div class="panel mt16"><div class="head">Score'
            '<span class="n">team score &middot; per half</span></div>'
            '<div class="body">%s</div></div>'
            '<div class="panel mt16"><div class="head">Flags captured'
            '<span class="n">per half &middot; not the match score</span></div>'
            '<div class="body">%s</div></div>'
            '%s'
            '<div class="panel mt16"><div class="head">Demos</div><div class="body">%s</div></div>'
            '<section style="padding-top:32px"><div class="sec-head"><h2>Scoreboard</h2></div>'
            '<div id="match-scoreboard" class="scrollbox"><p class="formstat work">Loading…</p></div></section>'
            '<section style="padding-top:32px"><div class="sec-head"><h2>Records</h2>'
            '<span class="meta">this match\'s own single-match candidates</span></div>'
            '<div id="match-awards"></div></section>'
            '</div></main>'
            % (_esc(teams[0]), _esc(teams[1]), _esc(ex["map"]), day, _esc(ex["round"]),
               note_html, _points_table(teams, ex.get("points")),
               _score_table(teams, ex["score"]),
               _veto_list(veto_steps, ts_name, ls_name), _demo_list(demo_urls.get(mid)))
        )

        page = (
            "<!doctype html>\n<html lang=\"en\">\n<head>\n"
            "<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>%s</title>\n"
            "<meta name=\"description\" content=\"%s\">\n"
            "%s"
            "%s"
            "<link rel=\"stylesheet\" href=\"../../../assets/site.css\">\n"
            "<link rel=\"stylesheet\" href=\"%s\">\n"
            "</head>\n<body data-match-key=\"%s\" class=\"match-page\">\n"
            "%s%s\n%s"
            "<script src=\"../../../assets/site.js\"></script>\n"
            "<script src=\"%s\" defer></script>\n</body>\n</html>\n"
            % (_esc(title), _esc(desc),
               head_tags("../../../", title, desc, "%s%s/%s/" % (SITE_URL, MATCH_DIR, slug)),
               font_preload(), chrome_url("chrome.css"), mid,
               render_header("philly-2026", editions, page_slugs,
                             "/%s/%s/" % (MATCH_DIR, slug)),
               body, render_footer(), chrome_url("chrome.js"))
        )

        page = add_sponsors(page, sponsors, home=False)

        path = os.path.join(dist, *MATCH_DIR.split("/"), slug, "index.html")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w", encoding="utf-8", newline="").write(page)

        # The raw key, and both pre-2027 forms (the old site served match pages
        # at /match/ as well as /2026/match/), all land on the slug page.
        canonical = "https://dodworldseries.com/%s/%s/" % (MATCH_DIR, slug)
        for old in ("%s/%s" % (MATCH_DIR, mid), "match/%s" % slug, "match/%s" % mid):
            write_redirect(dist, old, "%s/%s" % (MATCH_DIR, slug), title, desc, canonical)

        built += 1

    print("match pages: %d built (dist/%s/<slug>/, plus redirects from the raw key "
          "and the old /match/ paths)" % (built, MATCH_DIR))
    return slugs


# ---------------------------------------------------------------------------
# The archive editions. Each is an overview that leads with the champion, then
# one page per kind of record: /2026/results/, /2026/stats/ and so on. The old
# single page's anchors (/2026/#results, /2025/#ed-teams, any id inside a moved
# section) forward to the page that now holds them, from a script in the
# overview's <head>, because a fragment never reaches the server.
# ---------------------------------------------------------------------------

def _final(ed):
    return next((m for m in ed.get("bracket") or [] if m.get("round") == "Final"), None)


def _series(m):
    s = (m.get("series") or "").split("-")
    if len(s) != 2:
        return None
    a, b = s
    return (m["team_a"], a, m["team_b"], b) if m["winner"] == m["team_a"] else (m["team_b"], b, m["team_a"], a)


def _rows(pairs):
    return "".join("<dt>%s</dt><dd>%s</dd>" % (_esc(k), _esc(v)) for k, v in pairs if v)


def _staff_line(credits):
    """'Staff: a (role), b and c.' then one sentence per non-staff credit."""
    staff, other = [], []
    for c in credits or []:
        what = c.get("what") or ""
        if what == "LAN staff":
            staff.append(_esc(c["who"]))
        elif what == "tournament director":
            staff.insert(0, "%s (tournament director)" % _esc(c["who"]))
        else:
            other.append("%s %s." % (_esc(c["who"]), _esc(what)))
    if not staff and not other:
        return ""
    names = (", ".join(staff[:-1]) + " and " + staff[-1]) if len(staff) > 1 else "".join(staff)
    text = ("Staff: %s." % names if staff else "") + "".join(" " + o for o in other)
    return '<p class="arc-staff" id="ed-credits">%s</p>\n' % text.strip()


def render_overview_data(ed):
    """A data edition's overview body: standings, the final, how it ran, staff."""
    rows = "".join("<tr><td>%s</td><td>%s</td></tr>" % (s["place"], _esc(s["team"]))
                   for s in ed.get("standings") or [])
    left = ('<div id="ed-results"><h2>Final standings</h2>\n'
            '<table class="arc-standings"><thead><tr><th scope="col">Place</th>'
            '<th scope="col">Team</th></tr></thead><tbody>%s</tbody></table>\n' % rows)
    if ed.get("placings_note"):
        left += '<p class="arc-more">%s</p>\n' % _esc(ed["placings_note"])
    left += '<p class="arc-more"><a href="bracket/">Bracket</a> <a href="teams/">Teams</a></p></div>\n'

    right = ""
    fm = _final(ed)
    s = _series(fm) if fm else None
    if s:
        right += ('<h2>The final</h2>\n<p>%s %s, %s %s%s.</p>\n'
                  % (_esc(s[0]), s[1], _esc(s[2]), s[3],
                     ", best of three" if fm.get("format") == "BO3" else ""))
        if fm.get("games"):
            right += '<p class="arc-more">%s</p>\n' % ", ".join(
                "%s %s&ndash;%s" % (_esc(g["map"].replace("dod_", "")), g["score"][0], g["score"][1])
                for g in fm["games"])
    right += '<h2>How it ran</h2>\n<dl class="arc-facts" id="ed-record">%s</dl>\n' % _rows([
        ("Where", ed.get("venue_full") or ed.get("venue")),
        ("Entry", ed.get("entry_fee")), ("Format", ed.get("format")),
        ("Backing", ed.get("sponsor_note"))])
    if ed.get("prize_pool"):
        place = {1: "First", 2: "Second", 3: "Third"}
        right += ('<h2>The purse</h2>\n<dl class="arc-facts" id="ed-purse">%s</dl>\n'
                  % _rows([(place.get(p["place"], "%sth" % p["place"]), p["amount"])
                           for p in ed["prize_pool"]]))
    return ('<div class="arc-overview">\n<div>\n%s</div>\n<div>\n%s</div>\n</div>\n%s'
            % (left, right, _staff_line(ed.get("credits"))))


BRACKET_ROUNDS = [  # the edition module's BKT_ROUNDS, so the same CSS draws it
    ("Play-in", "c-playin", "upper"), ("Quarter-final", "c-qf", "upper"),
    ("Semi-final", "c-sf", "upper"), ("Final", "c-final", "upper"),
    ("Lower semi-final", "c-lsf", "lower"), ("Lower final", "c-lf", "lower"),
    ("Third place", "c-third", "lower"),
]


def _format_words(fmt):
    """'BO3' -> 'Best of 3'; anything else passes through."""
    m = re.fullmatch(r"BO(\d+)", fmt or "", re.I)
    return "Best of %s" % m.group(1) if m else (fmt or "")


def _bracket_card(m):
    s = (m.get("series") or "").split("-")
    rows = ""
    for i, name in enumerate((m["team_a"], m["team_b"])):
        rows += ('<div class="bkt-c%s"><span class="bkt-name">%s</span>%s</div>'
                 % (" win" if name == m.get("winner") else "", _esc(name),
                    '<span class="bkt-score">%s</span>' % _esc(s[i]) if len(s) == 2 else ""))
    fmt = _format_words(m.get("format"))
    if m.get("games"):
        maps = ", ".join(
            "%s %s–%s" % ((g.get("map") or "?").replace("dod_", ""), g["score"][0], g["score"][1])
            for g in m["games"])
        rows += '<div class="bkt-maps">%s</div>' % _esc(fmt + ": " + maps if fmt else maps)
    elif fmt or m.get("series"):
        rows += '<div class="bkt-maps">%s</div>' % _esc(", ".join(
            x for x in (fmt, "game detail not recorded" if m.get("note") else None) if x))
    title = ' title="%s"' % _esc(m["note"]) if m.get("note") else ""
    return '<div class="bkt-card"%s>%s</div>' % (title, rows)


def render_bracket_data(ed):
    """A data edition's bracket, drawn as the edition module drew it."""
    body = ""
    for side in ("upper", "lower"):
        rounds = [r for r in BRACKET_ROUNDS
                  if r[2] == side and any(m["round"] == r[0] for m in ed["bracket"])]
        if not rounds:
            continue
        cols = "".join(
            '<div class="bkt-round %s"><div class="bkt-round-head">%s</div><div class="bkt-body">%s</div></div>'
            % (cls, _esc(label), "".join('<div class="bkt-m has">%s</div>' % _bracket_card(m)
                                         for m in ed["bracket"] if m["round"] == label))
            for label, cls, _side in rounds)
        body += '<div class="scrollbox"><div class="bkt-tree bkt-%s">%s</div></div>' % (side, cols)
    if ed.get("bracket_note"):
        body += '<p class="status-foot">%s</p>' % _esc(ed["bracket_note"])
    return ('<section id="ed-bracket"><div class="sec-head"><h2>Bracket</h2>'
            '<span class="meta">Played on Sunday, double elimination.</span></div>'
            '<div class="panel"><div class="body">%s</div></div></section>\n' % body)


def render_teams_data(ed):
    """A data edition's team cards, in finishing order."""
    teams = sorted(ed.get("teams") or [], key=lambda t: t.get("place") or 99)
    podium = all(t.get("place") == i + 1 for i, t in enumerate(teams[:3]))
    cards = ""
    for i, t in enumerate(teams):
        medal = (" place-gold", " place-silver", " place-bronze")[i] if podium and i < 3 else ""
        roster = "".join(
            '<li><span class="num">%d</span>%s<span class="nm">%s</span></li>'
            % (n + 1, '<span class="cpt">CPT</span>' if p == t.get("captain") else "", _esc(p))
            for n, p in enumerate(t["players"]))
        cards += ('<div class="panel teamcard%s"><div class="head"><b>%s</b>%s</div>'
                  '<div class="body"><ol class="roster">%s</ol></div>'
                  '<div class="reg">%d players</div></div>'
                  % (medal, _esc(t["name"]),
                     '<span class="n">%s</span>' % _ordinal(t["place"]) if t.get("place") else "",
                     roster, len(t["players"])))
    note = ('<p class="status-foot"><b>Rosters:</b> %s</p>' % _esc(ed["roster_note"])
            if ed.get("roster_note") else "")
    return ('<section id="ed-teams"><div class="sec-head"><h2>Teams</h2>'
            '<span class="meta">%d teams in finishing order.</span></div>'
            '<div class="teamgrid%s">%s</div>%s</section>\n'
            % (len(teams), " podium-lead" if podium else "", cards, note))


def _ordinal(n):
    if 11 <= n % 100 <= 13:
        return "%dth" % n
    return "%d%s" % (n, {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


# slug, tab label, page name (None on the overview), sections from the prototype,
# data blocks the page carries, and a renderer for an edition that ships as data.
ARCHIVES = {
    "philly-2026": {
        "dates": "31 Jul to 2 Aug 2026",
        "champion": "North Atlantic Treaty Org",
        "won": "won the World Series of Day of Defeat, beating icyHOT in the final.",
        "line": [("Friday 31 Jul", "draft, 16 matches", None),
                 ("Saturday 1 Aug", "groups, 31 matches", "results/"),
                 ("Sunday 2 Aug", "playoffs, 27 matches", "bracket/"),
                 ("North Atlantic Treaty Org", "champion", "teams/")],
        "tabs": [
            ("", "Overview", None, ("event", "staff-sec"), (), None),
            ("results", "Results", "Results", ("results",),
             ("match-teams", "demo-urls", "match-notes"), None),
            ("bracket", "Bracket", "Bracket", ("bracket",), ("veto-data",), None),
            ("stats", "Stats", "Player stats", ("stats",),
             ("lanboard-data", "lan-data", "player-names"), None),
            ("teams", "Teams", "Teams", ("teams",), (), None),
            ("awards", "Awards", "Awards", ("awards",), ("awards-data",), None),
            ("photos", "Photos and demos", "Photos and demos", ("archive",),
             ("uploads", "match-teams"), None),
            ("rules", "Rules as played", "Rules as played", ("rules",), (), None),
        ],
    },
    "philly-2025": {
        "dates": "1 to 3 Aug 2025",
        "champion": "G.SKILL",
        "won": "won the World Series of Day of Defeat, beating dicE in the final.",
        "line": [("Saturday 2 Aug", "group stage", None),
                 ("Sunday 3 Aug", "double-elimination playoffs", "bracket/"),
                 ("G.SKILL", "champion", "teams/")],
        "tabs": [
            ("", "Overview", None, (), (), render_overview_data),
            ("bracket", "Bracket", "Bracket", (), (), render_bracket_data),
            ("teams", "Teams", "Teams", (), (), render_teams_data),
            ("stats", "Stats", "Player stats", ("stats-25",), ("lan-data-2025",), None),
        ],
    },
}

# An old anchor that named a whole section lands on its page with no fragment:
# the page IS that section, and scrolling to it would hide the tabs.
SECTION_ANCHORS = {"teams", "results", "bracket", "stats", "awards", "rules", "archive",
                   "stats-25", "ed-teams", "ed-bracket"}
_ID = re.compile(r'\sid="([^"]+)"')
# The upload forms file into the running edition, so a finished edition's pages
# carry none. lan-web strips the same block from any past edition's page it serves.
UPLOAD_FORMS = re.compile(r"[ \t]*<!--upload-forms-->.*?<!--/upload-forms-->\r?\n?", re.S)
UPLOAD_FORM_IDS = ('id="photo-form"', 'id="demo-form"')


def strip_upload_forms(page_html):
    out = UPLOAD_FORMS.sub("", page_html)
    left = [i for i in UPLOAD_FORM_IDS if i in out]
    if left:
        sys.exit("archive: upload form %s survived the strip" % left[0])
    return out
HERO_BLOCK = re.compile(r'<header class="hero">.*?</header>', re.S)


def archive_head(eid, ed, tab, editions_label):
    """The head every page of an archive shares: the edition and its champion,
    the finished weekend line on the overview, and the tab row."""
    arc = ARCHIVES[eid]
    up = "" if not tab else "../"
    out = ['<header class="arc-head">',
           '<div class="arc-title"><h1>%s</h1><span class="arc-dates">%s</span></div>'
           % (_esc(editions_label), _esc(arc["dates"]))]
    if not tab:
        out.append('<p class="arc-champ">%s</p>' % _esc(arc["champion"]))
        out.append('<p class="arc-won">%s</p>' % _esc(arc["won"]))
        items = []
        for stage, what, href in arc["line"]:
            name = ('<a class="arc-stage" href="%s">%s</a>' % (href, _esc(stage)) if href
                    else '<span class="arc-stage">%s</span>' % _esc(stage))
            items.append('<li>%s<span class="arc-what">%s</span></li>' % (name, _esc(what)))
        out.append('<ol class="arc-line" aria-label="The weekend">%s</ol>' % "".join(items))
    else:
        out.append('<p class="arc-won-sm">Won by <a href="../">%s</a></p>' % _esc(arc["champion"]))
    links = []
    for slug, label, _name, _secs, blocks, _r in arc["tabs"]:
        href = up + (slug + "/" if slug else "") or "./"
        cur = ' aria-current="page"' if slug == tab else ""
        gate = " data-stats-link" if slug == "stats" else ""
        links.append('<a href="%s"%s%s>%s</a>' % (href, cur, gate, _esc(label)))
    out.append('<nav class="arc-tabs" aria-label="%s">%s</nav>' % (_esc(editions_label), "".join(links)))
    out.append('<div id="ed-hero" hidden></div>')
    out.append('</header>')
    return "\n    ".join(out)


def anchor_map(pages):
    """{old id: (tab slug, keep the fragment)} for every id that left the overview."""
    on_overview = set(_ID.findall(pages[""]))
    out = {}
    for tab, body in pages.items():
        if not tab:
            continue
        for i in _ID.findall(body):
            if i not in on_overview and i not in out:
                out[i] = (tab, i not in SECTION_ANCHORS)
    return out


def hash_forward_script(amap):
    """For the overview's <head>: an old /2026/#results link opens /2026/results/."""
    table = {i: [t + "/", keep] for i, (t, keep) in sorted(amap.items())}
    return ("<script>(function () { var m = %s, h = location.hash.slice(1), "
            "t = m[h]; if (t) location.replace(t[0] + (t[1] ? \"#\" + h : \"\")); })();</script>\n"
            % json.dumps(table, separators=(",", ":")))


def _relink(body, tab, here, amap):
    """An in-page #link whose target moved to another tab follows it there."""
    def sub(m):
        i = m.group(1)
        if i in here or i not in amap:
            return m.group(0)
        to = amap[i][0]
        base = ("../" if tab else "") + (to + "/" if to else "")
        return 'href="%s#%s"' % (base or "./", i)
    return re.sub(r'href="#([^"]+)"', sub, body)


def build_archive_pages(dist, eid, shell, sections, data, editions, sponsors, match_slugs):
    """Writes one edition's overview and tab pages; returns [(eid, path, bytes)]."""
    arc = ARCHIVES[eid]
    slug = PAGE[eid][0]
    ed = editions["editions"][eid]
    label = ed.get("label") or PAGE[eid][1]
    owned = set(OWNED.get(eid, []))
    shipped = {b for t in arc["tabs"] for b in t[4]}
    if owned - shipped:
        sys.exit("archive: %s owns %s, which no tab carries" % (eid, sorted(owned - shipped)))
    by_id = {k: s for k, s in sections.items() if isinstance(k, str)}
    claimed = [s for t in arc["tabs"] for s in t[3]]
    mine = [k for k, s in by_id.items() if s["eds"] and eid in s["eds"]]
    if sorted(claimed) != sorted(mine):
        sys.exit("archive: %s's sections %s, tabs place %s" % (eid, sorted(mine), sorted(claimed)))

    bodies = {}
    for tab, _label, _name, secs, _blocks, render in arc["tabs"]:
        out = strip_other_editions(shell, eid)
        for k, s in sections.items():
            keep = s["eds"] is None or k in secs
            out = out.replace("\x00%s\x00" % id(s), s["html"] if keep else "")
        out = strip_upload_forms(out)
        if render:
            out = out.replace('<section id="edition" hidden></section>',
                              '<section id="edition" hidden></section>\n  ' + render(ed), 1)
        if tab == "results" and match_slugs:
            out = linkify_match_log(out, match_slugs).replace('<a href="match/', '<a href="../match/')
        if len(HERO_BLOCK.findall(out)) != 1:
            sys.exit("archive: expected exactly one <header class=\"hero\"> to replace")
        out = HERO_BLOCK.sub(lambda _m: archive_head(eid, ed, tab, label), out, count=1)
        bodies[tab] = out
    amap = anchor_map(bodies)

    built = []
    page_slugs = {e: v[0] for e, v in PAGE.items()}
    for tab, _label, name, _secs, blocks, _render in arc["tabs"]:
        here = set(_ID.findall(bodies[tab]))
        out = _relink(bodies[tab], tab, here, amap)
        out = add_footer(out)
        out = add_sponsors(out, sponsors, home=not tab).replace(BACKED_SLOT, "")
        path_url = "/" + slug + "/" + (tab + "/" if tab else "")
        out = add_header(out, eid, editions, page_slugs, path_url)

        # The edition renders here, not in the edition module: markup is set so
        # the module leaves the page as built, and the record it would have drawn
        # from (teams, bracket, standings) stays out of the payload.
        eds = {"default": eid, "order": editions["order"], "editions": {}}
        for oid, oed in editions["editions"].items():
            if oid == eid:
                eds["editions"][oid] = dict(
                    {k: v for k, v in oed.items() if not isinstance(v, (list, dict))},
                    href=None, markup=True)
            else:
                eds["editions"][oid] = {
                    "label": oed.get("label"), "status": oed.get("status"), "markup": False,
                    "href": ("../" if tab else "") + rel(slug, PAGE[oid][0])}
        js_blocks = ['<script id="editions" type="application/json">%s</script>'
                     % json.dumps(eds, ensure_ascii=False, separators=(",", ":"))]
        for b in blocks:
            if b in data:
                payload = data[b].strip()
                keep = TRIM_KEYS.get(b)
                if keep is not None:
                    obj = json.loads(payload)
                    payload = json.dumps({k: obj[k] for k in keep if k in obj},
                                         ensure_ascii=False, separators=(",", ":"))
                js_blocks.append('<script id="%s" type="application/json">%s</script>' % (b, payload))

        base = "../../" if tab else "../"
        title = "%s · %s · WSDoD" % (name, label) if name else page_title(eid)
        page = (
            "<!doctype html>\n<html lang=\"en\">\n<head>\n"
            "<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>%s</title>\n"
            "<meta name=\"description\" content=\"%s\">\n"
            "%s%s%s"
            "<link rel=\"stylesheet\" href=\"%sassets/site.css\">\n"
            "<link rel=\"stylesheet\" href=\"%s\">\n"
            "</head>\n<body data-stats=\"on\" data-edition=\"%s\" class=\"arc-page\">\n"
            "%s\n%s\n<script src=\"%sassets/site.js\"></script>\n"
            "<script src=\"%s\" defer></script>\n</body>\n</html>\n"
            % (_esc(title), _esc(PAGE[eid][2]),
               "" if tab else hash_forward_script(amap),
               head_tags(base, title, PAGE[eid][2], SITE_URL + path_url.lstrip("/")),
               font_preload(), base, chrome_url("chrome.css"), eid, out, "\n".join(js_blocks), base,
               chrome_url("chrome.js")))
        path = os.path.join(dist, slug, *([tab] if tab else []), "index.html")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w", encoding="utf-8", newline="").write(page)
        built.append((eid, path, len(page)))
    return built


def main():
    html = open(SRC, encoding="utf-8").read()

    css = "\n".join(m.group(1) for m in re.finditer(r"<style[^>]*>(.*?)</style>", html, re.S))
    js_blocks = re.findall(r"<script(?![^>]*application/json)[^>]*>(.*?)</script>", html, re.S)
    js = "\n;\n".join(js_blocks)
    data = dict(re.findall(
        r'<script id="([a-z0-9_-]+)" type="application/json">(.*?)</script>', html, re.S))
    editions = json.loads(data["editions"])

    body = re.search(r"<body[^>]*>(.*?)</body>", html[html.index("</head>"):], re.S)
    body = body.group(1)
    # strip the blocks that become shared assets or are re-emitted per page
    body = re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.S)
    # The publication switcher is a reviewer's tool for reading the prototype in
    # both gate states. Production decides server-side, so it must not ship.
    body, gone = re.subn(r'\n?<div class="mock">.*?</div>\s*</div>', "", body, flags=re.S)
    if gone != 1:
        sys.exit("build: expected exactly one mockup switcher to strip, found %d" % gone)

    sections = {}
    for m in re.finditer(r"<section\b([^>]*)>.*?</section>", body, re.S):
        attrs = m.group(1)
        sid = re.search(r'id="([^"]+)"', attrs)
        eds = re.search(r'data-ed="([^"]+)"', attrs)
        sections[sid.group(1) if sid else m.start()] = {
            "html": m.group(0), "eds": (eds.group(1).split() if eds else None)}

    shell = body
    for s in sections.values():
        shell = shell.replace(s["html"], "\x00%s\x00" % id(s), 1)

    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(os.path.join(DIST, "assets"))
    copy_static(DIST)
    open(os.path.join(DIST, "assets", "site.css"), "w", encoding="utf-8").write(css)
    open(os.path.join(DIST, "assets", "site.js"), "w", encoding="utf-8").write(js)
    open(os.path.join(DIST, "assets", "stats-blocks.json"), "w", encoding="utf-8",
         newline="").write(json.dumps(stats_blocks(), sort_keys=True))

    sponsors = {eid: load_sponsors(eid) for eid in PAGE}
    # lan-web reads these to put the same strip on its own pages.
    os.makedirs(os.path.join(DIST, "assets", "sponsors"))
    for eid, lst in sponsors.items():
        open(os.path.join(DIST, "assets", "sponsors", eid + ".json"), "w",
             encoding="utf-8", newline="").write(json.dumps(lst, ensure_ascii=False))

    match_slugs = build_match_pages(DIST, data, editions, sponsors["philly-2026"])

    built = []
    for eid, (slug, title, desc) in PAGE.items():
        if eid in ARCHIVES:
            built += build_archive_pages(DIST, eid, shell, sections, data, editions,
                                         sponsors[eid], match_slugs)
            continue
        out = strip_other_editions(shell, eid)
        for s in sections.values():
            keep = s["eds"] is None or eid in s["eds"]
            out = out.replace("\x00%s\x00" % id(s), s["html"] if keep else "")
        if eid == "philly-2026" and match_slugs:
            out = linkify_match_log(out, match_slugs)
        out = add_footer(out)
        out = add_sponsors(out, sponsors[eid]).replace(BACKED_SLOT, "")
        ed = editions["editions"][eid]
        out = bake_home(out, ed) if ed.get("stages") else bake_hero_heading(out, ed)
        out = add_header(out, eid, editions, {e: v[0] for e, v in PAGE.items()})

        # Only this edition's payload. Other editions keep just what the bar
        # needs -- label, status and where to go -- so 2025's rosters and
        # bracket do not ride along on the 2026 page.
        eds = {"default": eid, "order": editions["order"], "editions": {}}
        for oid, ed in editions["editions"].items():
            if oid == eid:
                eds["editions"][oid] = dict(ed, href=None)
            else:
                eds["editions"][oid] = {
                    "label": ed.get("label"), "status": ed.get("status"),
                    "markup": False, "href": rel(slug, PAGE[oid][0])}

        blocks = ['<script id="editions" type="application/json">%s</script>'
                  % json.dumps(eds, ensure_ascii=False, separators=(",", ":"))]
        for name in OWNED.get(eid, []):
            if name in data:
                payload = data[name].strip()
                keep = TRIM_KEYS.get(name)
                if keep is not None:
                    obj = json.loads(payload)
                    payload = json.dumps({k: obj[k] for k in keep if k in obj},
                                          ensure_ascii=False, separators=(",", ":"))
                blocks.append('<script id="%s" type="application/json">%s</script>'
                              % (name, payload))

        base = "" if not slug else "../"
        page = (
            "<!doctype html>\n<html lang=\"en\">\n<head>\n"
            "<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>%s</title>\n"
            "<meta name=\"description\" content=\"%s\">\n"
            "%s%s"
            "<link rel=\"stylesheet\" href=\"%sassets/site.css\">\n"
            "<link rel=\"stylesheet\" href=\"%s\">\n"
            "</head>\n<body data-stats=\"on\" data-edition=\"%s\">\n"
            "%s\n%s\n<script src=\"%sassets/site.js\"></script>\n"
            "<script src=\"%s\" defer></script>\n</body>\n</html>\n"
            % (_esc(page_title(eid)), _esc(desc),
               head_tags(base, page_title(eid), desc, SITE_URL + (slug + "/" if slug else "")),
               font_preload(), base, chrome_url("chrome.css"), eid, out, "\n".join(blocks), base,
               chrome_url("chrome.js")))

        path = os.path.join(DIST, slug, "index.html") if slug else os.path.join(DIST, "index.html")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w", encoding="utf-8", newline="").write(page)
        built.append((eid, path, len(page)))

    by_slug = {v[0]: eid for eid, v in PAGE.items()}
    for old, new in LEGACY_REDIRECTS.items():
        eid = by_slug[new]
        write_redirect(DIST, old, new, page_title(eid), PAGE[eid][2],
                       SITE_URL + (new + "/" if new else ""))

    print("assets: site.css %.0f KB   site.js %.0f KB" % (len(css) / 1024, len(js) / 1024))
    for eid, path, n in built:
        print("  %-14s %-34s %6.0f KB"
              % (eid, os.path.relpath(path, HERE).replace("\\", "/"), n / 1024))
    total = sum(n for _, _, n in built) + len(css) + len(js)
    print("total shipped: %.0f KB (single-file prototype is %.0f KB)"
          % (total / 1024, len(html) / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())
