// Page behaviour rides in data- attributes, never inline handlers: the page policy refuses those, and a name is only ever data.
(function () {
  "use strict";
  document.addEventListener("submit", function (e) {
    var form = e.target;
    var msg = form.getAttribute("data-confirm");
    // Opt-in: {field} reads that control's current choice (its data-name, when the
    // value is an id), so the prompt names what was picked.
    if (msg !== null && form.hasAttribute("data-confirm-fill")) {
      msg = msg.replace(/\{(\w+)\}/g, function (m, k) { var f = form.elements[k];
        if (!f) return m;
        var o = f.selectedOptions && f.selectedOptions[0];
        return (o && o.getAttribute("data-name")) || f.value;
      });
    }
    if (msg !== null && !window.confirm(msg)) { e.preventDefault(); return; }
    if (form.hasAttribute("data-disable-on-submit")) {
      form.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
    }
  });
  document.addEventListener("click", function (e) {
    var btn = e.target.closest && e.target.closest("button[data-confirm], input[data-confirm]");
    if (btn && !window.confirm(btn.getAttribute("data-confirm"))) { e.preventDefault(); return; }
    var clear = e.target.closest && e.target.closest("[data-clear-field]");
    if (clear && clear.form) {
      var field = clear.form.elements[clear.getAttribute("data-clear-field")];
      if (field) field.value = "";
    }
  });
  document.addEventListener("change", function (e) {
    if (e.target.hasAttribute && e.target.hasAttribute("data-autosubmit") && e.target.form) {
      e.target.form.submit();
    }
  });
})();
