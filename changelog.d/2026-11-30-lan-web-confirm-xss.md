### `lan-web`: names reach confirm prompts as data, not as handler code (2026-11-30)

Staff pages built their delete and revoke prompts as inline handlers, such as
`onsubmit="return confirm('Delete {{ t.name }} and its roster?')"`. Jinja escapes `'`
to `&#39;`, but the browser decodes the entity before it runs the handler, so a
publicly registered team name could run script in a staff session. Any name with an
apostrophe also broke the prompt, and the form then submitted without asking.

- Every prompt that interpolated a value (`admin.html` team delete, staff revoke and
  stale-row clear; `audit.html` undo; `awards.html` delete; `checkin.html` reset;
  `seeds.html` set draw; `stations.html` station and stream delete) now carries its
  text in `data-confirm`. `static/confirm.js`, loaded from `base.html`, reads it in a
  delegated submit/click handler. The prompt text is unchanged.
- The audit undo prompt now strips markup from the previous score, so an unset score
  reads "none" instead of breaking the attribute.
- `watch.html` passes the Twitch channel to its script with `|tojson`.
- `stations.html` links a stream URL only when it is `http://` or `https://`.
- `tests/test_confirm_no_script_injection.py` renders the admin, audit, awards,
  stations and watch pages with hostile names. It also sweeps every template for an
  interpolation inside an `on*=` handler, a `<script>` block (unless `|tojson`) or a
  `javascript:` link.
