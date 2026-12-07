// Copy and share for invite links. Data attributes only: the page policy refuses inline handlers.
(function () {
  "use strict";
  function text(id) {
    var el = document.getElementById(id);
    return el ? el.textContent.trim() : "";
  }
  function say(btn, msg) {
    var s = btn.parentNode.querySelector("[data-copy-status]");
    if (s) s.textContent = msg;
  }
  function selectFallback(id) {
    var el = document.getElementById(id), r = document.createRange();
    r.selectNodeContents(el);
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
  }
  if (navigator.share) {
    document.querySelectorAll("[data-share-from]").forEach(function (b) { b.hidden = false; });
  }
  document.addEventListener("click", function (e) {
    var copy = e.target.closest && e.target.closest("[data-copy-from]");
    if (copy) {
      var id = copy.getAttribute("data-copy-from"), url = text(id);
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(url).then(function () { say(copy, "Copied."); },
          function () { selectFallback(id); say(copy, "Selected: copy it now."); });
      } else {
        selectFallback(id);
        say(copy, "Selected: copy it now.");
      }
      return;
    }
    var share = e.target.closest && e.target.closest("[data-share-from]");
    if (share && navigator.share) {
      navigator.share({ title: share.getAttribute("data-share-title") || "", url: text(share.getAttribute("data-share-from")) })
        .catch(function () {});
    }
  });
})();
