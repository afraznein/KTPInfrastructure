"""Import the MMR payloads the weekly CI run published on `mmr-ratings`.

Runs ON the data server (ktp-mmr-import.timer), from the serving checkout:
  python3 -m scripts.mmr_import_published --repo .

The ladder runs in CI, which holds no write credential for this box, and must
not get one. So CI publishes `mmr_openskill_payload.json`,
`rating_methodology_payload.json`, `stat_baselines_division_payload.json` and
`ktpr_division_bands_payload.json` to the public `mmr-ratings` branch, and this pulls them and hands each to `report_service import-mmr` -- the same guarded
insert the operator used to run by hand. ktp-reports' report_sync step then
publishes the new revision to the website on its next 15-minute tick.

Safe to run as often as you like: import-mmr writes nothing when the payload
hash matches the latest revision, so an unchanged week is a no-op.

Exit codes: 0 imported or unchanged; 1 import-mmr refused a payload;
2 could not fetch (network, HTTP error, oversized or non-JSON body).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE = ("https://raw.githubusercontent.com/afraznein/KTPInfrastructure/"
                "mmr-ratings")
# The ratings payload must exist; the methodology document predates nothing
# the card needs, so a branch without it is skipped rather than failed.
PAYLOADS = (("mmr_openskill_payload.json", True),
            ("rating_methodology_payload.json", False),
            ("stat_baselines_division_payload.json", False),
            ("ktpr_division_bands_payload.json", False))
# Both files are tens of KB; a body this large is not one of them.
MAX_BYTES = 5 * 1024 * 1024
FETCH_TIMEOUT = 60


class FetchError(Exception):
    pass


class NotPublished(FetchError):
    pass


def fetch(url: str, opener=urllib.request.urlopen) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ktp-mmr-import"})
    try:
        with opener(req, timeout=FETCH_TIMEOUT) as resp:
            body = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise NotPublished(f"{url}: 404") from exc
        raise FetchError(f"{url}: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise FetchError(f"{url}: {exc}") from exc
    if len(body) > MAX_BYTES:
        raise FetchError(f"{url}: larger than {MAX_BYTES} bytes, refusing")
    try:
        json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise FetchError(f"{url}: not a JSON document ({exc})") from exc
    return body


def _report_service_import(repo: Path, payload: Path) -> int:
    # Lazy: report_service imports `pwd`, and only the box needs it.
    from scripts import report_service
    return report_service.main(["--repo", str(repo), "import-mmr", str(payload)])


def run(repo: Path, base: str, *, opener=urllib.request.urlopen,
        importer=_report_service_import) -> int:
    rc = 0
    # Staged outside the checkout: the payload is not a tracked file.
    with tempfile.TemporaryDirectory(prefix="ktp-mmr-import-") as tmp:
        for name, required in PAYLOADS:
            url = f"{base.rstrip('/')}/{name}"
            try:
                body = fetch(url, opener)
            except NotPublished as exc:
                if required:
                    print(f"error: {exc} -- the ratings payload is not published")
                    return 2
                print(f"  {name}: not published, skipped")
                continue
            except FetchError as exc:
                print(f"error: {exc}")
                return 2
            path = Path(tmp) / name
            path.write_bytes(body)
            print(f"  {name}: fetched {len(body)} bytes")
            step = importer(repo, path)
            if step != 0:
                rc = rc or step
    return rc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, required=True,
                    help="KTPInfrastructure serving checkout on this server")
    ap.add_argument("--base-url",
                    default=os.environ.get("KTP_MMR_PUBLISHED_BASE", DEFAULT_BASE),
                    help="where the mmr-ratings files are served from")
    args = ap.parse_args(argv)
    return run(args.repo, args.base_url)


if __name__ == "__main__":
    raise SystemExit(main())
