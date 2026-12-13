# `sites/` — tracked static pages and web apps

Where each thing under this directory is actually served from, because the URL
does not tell you and a wrong guess becomes a write in the wrong place.

## Nothing here deploys itself

Only `lan-web` has deploy tooling (`provision/deploy-lan-web.sh`, which ships its
`app/`, `tools/`, `migrations/` and `migrate.py`; see `sites/lan-web/README.md`). Every other
page in this directory reaches production by a manual copy to the data server.
Merging a change to `sites/` does not publish it, and no workflow or script in
this repo will. Judge a page by fetching its public URL — not by the PR merging,
and not over `http://127.0.0.1`, which cannot reach these vhosts.

## `sites/netcode/index.html` — the netcode advice page

Public URL `https://fastdl.ktpdod.com/netcode/`. **It is not served from the
FastDL docroot.** The `fastdl.ktpdod.com` vhost has `root /var/www/fastdl`, but
`/netcode` is an nginx `alias`:

```nginx
location /netcode {
    alias /var/www/netcode; index index.html; autoindex off;
    ...
}
```

So the file lives at `/var/www/netcode/index.html`, and `/var/www/fastdl/netcode`
does not exist. One useful consequence: being outside `/var/www/fastdl/` means
this page is not FTP-reachable, unlike anything under that docroot.

Deploying a change:

- Back up the live file to `/root/netcode-backups/` first. That directory is
  deliberately outside every docroot — a backup left beside a live page is a
  served page, and `sites-enabled/` is included as `*`, so one left there is
  loaded.
- Capture owner and mode from the live file and restore them rather than
  assuming; it is `www-data:www-data`, mode 644.
- `/var/www/netcode/` also holds the page's icons and logo. They are not tracked
  at that path here, so copy `index.html` alone unless an asset really changed.

## `sites/fastdl/index.html` — the FastDL landing page

Public URL `https://fastdl.ktpdod.com/`. The `fastdl.ktpdod.com` vhost has
`root /var/www/fastdl`, so the page is `/var/www/fastdl/index.html`. That path is
derived from the vhost's `root`, not yet confirmed by an md5 match on the box:
confirm it that way before the first write (see below). Unlike the netcode page it
sits inside the FTP-reachable docroot.

Deploying a change follows the netcode steps: back up the live file to
`/root/netcode-backups/` (outside every docroot), keep its owner and mode, and
copy `index.html` alone.

## `sites/wsdod-lan-2026/` — the WSDoD site

Not served as tracked. `build_site.py` builds `dist/` (gitignored) from
`design/prototype.html`, and **lan-web** serves that build at
`https://dodworldseries.com/` from the directory named by `LAN_SITE_DIR` in its
env file on the data server (`LAN_SITE_AT_ROOT=1`; see `sites/lan-web/README.md`).
Read `LAN_SITE_DIR` there before copying a build; it is not recorded here.

The directory carries every edition, not only 2026; the name is historical. Nothing
on the box reads it (the build is copied to `LAN_SITE_DIR`, and `LAN_MATCH_SLUGS`
points at its own copy), so a rename is a repo-only change, kept for a quiet week
because most open lan-web branches touch files under it.

The build links lan-web's shared sheet, script and font at lan-web's own
`/static/` URLs, with the same `?v=` content hash its templates add, rather than
copying them into `dist/assets/`. A visitor moving between the static pages and
lan-web's pages then downloads them once.

## `sites/icons/` — favicons

`make-icons.py` builds the three icon files; its docstring lists the docroots
they are copied into. Not checked for drift.

## Retired: `sites/support-web/`

The support app was never fielded and its source was removed on 2026-12-02; it
is in git history before that. Its status poller lives on in
`services/support-poller/`, which is the source of record for what runs from
`/opt/support-web`.

## Drift check

`scripts/audit-static-pages.py` fetches each tracked page's public URL and
compares the md5 of what is served with the tracked file. Read-only, one GET per
page; exit 0 all match, 1 a page differs, 2 a page could not be fetched. The
page-to-URL map is in the script, and a unit test fails when a page under
`sites/` is in neither that map nor its not-served list.

It is not yet a step of the weekly fleet audit; wiring it into
`.github/workflows/fleet-audit.yml` is a follow-up.

## Locating a page's real path

Match the **outgoing md5** across candidate paths instead of trusting a path you
reasoned your way to. That is how the netcode page was found at all: the obvious
candidate under the FastDL docroot came back absent, and the md5 sweep is what
kept a wrong guess from becoming a write somewhere else. The FastDL page's path
above has not been through that check yet.
