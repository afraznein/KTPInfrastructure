// Reloads a live board on its timer, but never while someone is typing into it:
// a reload mid-entry clears the score boxes.
(function () {
  "use strict";
  var secs = parseInt(document.body.getAttribute("data-refresh"), 10);
  if (!(secs > 0)) return;
  var retry = Math.min(secs, 10) * 1000;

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
    if (a && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName)) return true;
    var fields = document.querySelectorAll("input, select, textarea");
    for (var i = 0; i < fields.length; i++) {
      if (edited(fields[i])) return true;
    }
    return false;
  }

  function tick() {
    if (busy()) { setTimeout(tick, retry); return; }
    window.location.reload();
  }
  setTimeout(tick, secs * 1000);
})();
