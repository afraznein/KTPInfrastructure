/* The feedback form on /feedback: posts to /api/feedback and says plainly what
   happened. Same messages and guards as the form on the old home page. */
(function () {
  "use strict";
  var form = document.getElementById("fb-form");
  if (!form) return;
  var result = document.getElementById("fb-result");
  var opened = Date.now();

  function say(kind, text) {
    result.className = "hint mt8 formstat" + (kind ? " " + kind : "");
    result.textContent = text;
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var btn = form.querySelector("button[type=submit]");
    var body = document.getElementById("fb-body");
    document.getElementById("fb-started").value = String(Math.round((Date.now() - opened) / 1000));
    if (!body.value.trim()) { say("err", "Nothing written yet."); return; }
    btn.disabled = true;
    say("work", "Sending…");
    fetch(form.action, {
      method: "POST", credentials: "same-origin",
      headers: { "Accept": "application/json" }, body: new FormData(form)
    }).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (j) {
        return { ok: r.ok, status: r.status, body: j };
      });
    }).then(function (r) {
      btn.disabled = false;
      if (r.ok) {
        say("ok", "Sent, thanks. Staff read everything; a reply, if one's needed, comes via Discord.");
        body.value = "";
      } else if (r.status === 401 || r.status === 403) {
        say("err", "Your sign-in didn't carry, so nothing was sent. Sign in again and resend.");
      } else if (r.status === 429) {
        say("err", "That's a few too many for one hour, so nothing was sent. Try again later.");
      } else {
        var d = r.body && typeof r.body.detail === "string" ? r.body.detail : "";
        say("err", d || "Couldn't send that (HTTP " + r.status + "). Nothing was recorded.");
      }
    }).catch(function () {
      btn.disabled = false;
      say("err", "Couldn't reach the server, so nothing was sent.");
    });
  });
})();
