// Reloads a live board on its timer, but never while someone is typing into it:
// a reload mid-entry clears the score boxes.
// Controls marked data-view only change what is shown (a phone toggle, a folded
// round), so they never hold the reload, and their state survives it.
(function () {
  "use strict";
  var secs = parseInt(document.body.getAttribute("data-refresh"), 10);
  if (!(secs > 0)) return;
  var retry = Math.min(secs, 10) * 1000;
  var KEY = "live_refresh:view:" + location.pathname;

  function views() {
    return document.querySelectorAll("input[data-view][id], details[data-view][id]");
  }

  // The mark is read on the control itself, never an ancestor: a real form inside a
  // folded round must still hold the reload.
  function isView(el) {
    return !!(el && el.hasAttribute && el.hasAttribute("data-view"));
  }

  // Consumed once, so only a timed reload carries state; a fresh visit starts at the defaults.
  function restore() {
    var saved;
    try {
      saved = JSON.parse(sessionStorage.getItem(KEY) || "null");
      sessionStorage.removeItem(KEY);
    } catch (e) { return; }
    if (!saved) return;
    var els = views();
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (!Object.prototype.hasOwnProperty.call(saved, el.id)) continue;
      if (el.tagName === "DETAILS") el.open = !!saved[el.id];
      else el.checked = !!saved[el.id];
    }
  }

  function save() {
    var state = {};
    var els = views();
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      state[el.id] = el.tagName === "DETAILS" ? el.open : el.checked;
    }
    try { sessionStorage.setItem(KEY, JSON.stringify(state)); } catch (e) { /* private mode: reload anyway */ }
  }

  function edited(el) {
    if (el.type === "hidden" || el.type === "submit" || el.type === "button") return false;
    if (el.type === "checkbox" || el.type === "radio") return el.checked !== el.defaultChecked;
    if (el.tagName === "SELECT") {
      for (var i = 0; i < el.options.length; i++) {
        if (el.options[i].selected !== el.options[i].defaultSelected) return true;
      }
      return false;
    }
    return el.value !== el.defaultValue;
  }

  function busy() {
    var a = document.activeElement;
    if (a && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName) && !isView(a)) return true;
    var fields = document.querySelectorAll("input, select, textarea");
    for (var i = 0; i < fields.length; i++) {
      if (!isView(fields[i]) && edited(fields[i])) return true;
    }
    return false;
  }

  function tick() {
    if (busy()) { setTimeout(tick, retry); return; }
    save();
    window.location.reload();
  }

  restore();
  setTimeout(tick, secs * 1000);
})();
