/* The header menus work as plain <details> without this; it only closes them the
   way a menu is expected to close: another one opening, a click outside, Escape. */
(function () {
  "use strict";
  var menus = document.querySelectorAll(".site-nav details.site-menu");
  if (!menus.length) return;
  function closeAll(except) {
    menus.forEach(function (d) { if (d !== except) d.open = false; });
  }
  menus.forEach(function (d) {
    d.addEventListener("toggle", function () { if (d.open) closeAll(d); });
  });
  document.addEventListener("click", function (e) {
    if (!e.target.closest || !e.target.closest(".site-nav details.site-menu")) closeAll(null);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    var open = document.querySelector(".site-nav details.site-menu[open]");
    if (open) { open.open = false; open.querySelector("summary").focus(); return; }
    var drawer = document.getElementById("site-drawer");
    if (drawer && drawer.checked) { drawer.checked = false; drawer.focus(); }
  });
})();
