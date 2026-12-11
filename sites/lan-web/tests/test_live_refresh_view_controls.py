"""A view toggle on a live board must not stop it reloading.

The phone bracket toggle and the nav drawer are checkboxes. Before data-view the
refresher read a ticked one as an edited form and waited forever, so a phone left on
the bracket showed stale results all day.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"
SCRIPT = APP / "static" / "live_refresh.js"
TEMPLATES = APP / "templates"

# A DOM just large enough for live_refresh.js: elements, focus, sessionStorage, timers.
HARNESS = r"""
const fs = require("fs");
const spec = JSON.parse(process.argv[3]);
const store = Object.assign({}, spec.storage || {});
function el(d) {
  const e = Object.assign({ type: "", value: "", defaultValue: "", checked: false,
                            defaultChecked: false, open: false, attrs: {} }, d);
  e.hasAttribute = (n) => Object.prototype.hasOwnProperty.call(e.attrs, n);
  return e;
}
const els = spec.elements.map(el);
let timer = null, reloads = 0;
global.location = { pathname: "/bracket" };
global.window = { location: { reload: () => { reloads++; } } };
global.sessionStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: (k) => { delete store[k]; },
};
global.setTimeout = (fn) => { timer = fn; };
global.document = {
  body: { getAttribute: () => "60" },
  activeElement: spec.focus == null ? null : els[spec.focus],
  querySelectorAll: (sel) => sel.indexOf("[data-view]") >= 0
    ? els.filter((e) => e.hasAttribute("data-view") && e.id && /^(INPUT|DETAILS)$/.test(e.tagName))
    : els.filter((e) => /^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName)),
};
const restored = {};
eval(fs.readFileSync(process.argv[2], "utf8"));
els.forEach((e) => { if (e.id) restored[e.id] = e.tagName === "DETAILS" ? e.open : e.checked; });
if (spec.apply) Object.keys(spec.apply).forEach((i) => Object.assign(els[i], spec.apply[i]));
timer();
console.log(JSON.stringify({ reloads, store, restored }));
"""

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def run(spec, tmp_path):
    harness = tmp_path / "harness.js"
    harness.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run([NODE, str(harness), str(SCRIPT), json.dumps(spec)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


TOGGLE = {"tagName": "INPUT", "type": "checkbox", "id": "bkt-show", "attrs": {"data-view": ""}}
SCORE = {"tagName": "INPUT", "type": "text", "id": "score"}


@needs_node
def test_a_ticked_view_toggle_still_lets_the_board_reload(tmp_path):
    spec = {"elements": [TOGGLE, SCORE], "focus": 0, "apply": {"0": {"checked": True}}}
    result = run(spec, tmp_path)
    assert result["reloads"] == 1
    assert json.loads(result["store"]["live_refresh:view:/bracket"]) == {"bkt-show": True}


@needs_node
def test_a_half_typed_score_still_holds_the_reload(tmp_path):
    spec = {"elements": [TOGGLE, SCORE], "focus": None, "apply": {"1": {"value": "13"}}}
    assert run(spec, tmp_path)["reloads"] == 0


@needs_node
def test_an_unmarked_checkbox_still_holds_the_reload(tmp_path):
    box = {"tagName": "INPUT", "type": "checkbox", "id": "is_sub"}
    spec = {"elements": [box], "focus": None, "apply": {"0": {"checked": True}}}
    assert run(spec, tmp_path)["reloads"] == 0


@needs_node
def test_the_toggle_and_folds_come_back_as_they_were(tmp_path):
    fold = {"tagName": "DETAILS", "id": "round-1", "attrs": {"data-view": ""}}
    saved = json.dumps({"bkt-show": True, "round-1": True})
    spec = {"elements": [TOGGLE, fold], "focus": None,
            "storage": {"live_refresh:view:/bracket": saved}}
    result = run(spec, tmp_path)
    assert result["restored"] == {"bkt-show": True, "round-1": True}


def _tag(template, ident):
    src = (TEMPLATES / template).read_text(encoding="utf-8")
    m = re.search(r'<(?:input|details)\b[^>]*\bid="%s"[^>]*>' % re.escape(ident), src)
    assert m, f"{ident} not found in {template}"
    return m.group(0)


@pytest.mark.parametrize("template,ident", [
    ("bracket.html", "bkt-show"),
    ("bracket.html", "bkt-how"),
    ("_site_header.html", "site-drawer"),
    ("schedule.html", "round-{{ rnum }}"),
    ("schedule.html", "sched-times"),
])
def test_view_only_controls_on_live_pages_are_marked(template, ident):
    assert "data-view" in _tag(template, ident)


def test_the_refresher_skips_marked_controls():
    js = SCRIPT.read_text(encoding="utf-8")
    assert 'hasAttribute("data-view")' in js and "sessionStorage" in js
