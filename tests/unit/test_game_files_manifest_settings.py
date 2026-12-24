"""The manifest's own `_meta` settings survive a rebuild and cannot change unannounced.

They are set by a person, so nothing on the source tree implies a value: a generator that
rebuilds `_meta` from scratch loses them, and an installer that compares only file entries
does not notice. Both settings run through every case, so neither can be special-cased.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import types
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
NAMES = ("trailing_search_scan", "shadow_search_scan")
LIVE = "/opt/ktp-ac-api/game_files_manifest.json"


def load(filename, alias):
    sys.modules.setdefault("paramiko", types.ModuleType("paramiko"))
    spec = importlib.util.spec_from_file_location(alias, SCRIPTS / filename)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def gen():
    return load("build-game-files-manifest.py", "_ktp_manifest_settings_gen")


@pytest.fixture(scope="module")
def inst():
    return load("install-game-files-manifest.py", "_ktp_manifest_settings_inst")


def flag(name, prefix="--"):
    return prefix + name.replace("_", "-")


def manifest(**settings):
    return {"_meta": {"version": "v0", "total_files": 1, "by_severity": {}, **settings},
            "files": [{"path": "models/a.mdl", "sha256": "0" * 64, "size": 1, "origin": ".res",
                       "category": "model_other", "severity": "violation"}]}


# ---------------------------------------------------------------- generator


@pytest.fixture
def build(gen, tmp_path, monkeypatch):
    """Runs main() with the real assemble_manifest; `connects` records SSH use."""
    connects = []

    class Client:
        def set_missing_host_key_policy(self, *a):
            pass

        def connect(self, *a, **k):
            connects.append(a)

        def close(self):
            pass

    def run(baseline_text, *argv):
        out = tmp_path / "candidate.json"
        baseline = tmp_path / "installed.json"
        if baseline_text is not None:
            baseline.write_text(baseline_text, encoding="utf-8")
        monkeypatch.setattr(gen, "build_manifest", lambda *a, **k: manifest()["files"])
        monkeypatch.setattr(gen, "paramiko", types.SimpleNamespace(
            SSHClient=Client, AutoAddPolicy=lambda: None))
        monkeypatch.setattr(sys, "argv", [
            "build-game-files-manifest.py", "--out", str(out), "--baseline", str(baseline),
            "--filelist", str(tmp_path / "ktp_file.ini"), "--ssh-password", "unused", *argv])
        gen.main()
        return json.loads(out.read_text(encoding="utf-8"))["_meta"]

    run.connects = connects
    run.out = tmp_path / "candidate.json"
    return run


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("value", [True, False])
def test_a_set_value_is_carried_over(build, capsys, name, value):
    meta = build(json.dumps(manifest(**{name: value})))

    assert meta[name] is value
    other = next(n for n in NAMES if n != name)
    assert other not in meta, "the other setting was absent and stays absent"
    err = capsys.readouterr().err
    word = "on" if value else "off"
    assert f"{name}: {word} -> {word}  (unchanged)" in err
    assert f"{other}: absent (off) -> absent (off)  (unchanged)" in err


def test_absent_is_carried_over_as_absent_and_printed(build, capsys):
    meta = build(json.dumps(manifest()))

    assert not set(NAMES) & set(meta)
    err = capsys.readouterr().err
    for name in NAMES:
        assert f"{name}: absent (off) -> absent (off)  (unchanged)" in err


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("before,asked", [(True, "off"), (False, "on"), (None, "on")])
def test_an_explicit_change_is_written_and_reported(build, capsys, name, before, asked):
    old = manifest() if before is None else manifest(**{name: before})
    meta = build(json.dumps(old), flag(name), asked)

    assert meta[name] is (asked == "on")
    err = capsys.readouterr().err
    assert "SETTINGS CHANGED 1" in err
    assert f"-> {asked}  (CHANGED)" in err
    assert "no change:" not in err


@pytest.mark.parametrize("baseline", [
    None, "{ not json", "[]", '{"_meta": {}}', '{"files": []}',
    json.dumps(manifest(trailing_search_scan="true", shadow_search_scan=1)),
], ids=["missing", "not-json", "not-an-object", "no-files", "no-meta", "not-booleans"])
def test_no_usable_baseline_requires_both_values_before_connecting(build, baseline):
    with pytest.raises(SystemExit) as exc:
        build(baseline)

    for name in NAMES:
        assert f"{flag(name)} on|off" in str(exc.value)
    assert build.connects == []
    assert not build.out.exists()


@pytest.mark.parametrize("baseline", [None, "{ not json"])
def test_no_usable_baseline_with_one_value_names_the_other(build, baseline):
    with pytest.raises(SystemExit) as exc:
        build(baseline, flag(NAMES[0]), "on")
    assert flag(NAMES[1]) in str(exc.value)
    assert f"{flag(NAMES[0])} on|off" not in str(exc.value)


@pytest.mark.parametrize("baseline", [None, "{ not json"])
def test_no_usable_baseline_with_both_values_builds(build, capsys, baseline):
    meta = build(baseline, flag(NAMES[0]), "on", flag(NAMES[1]), "off")

    assert (meta[NAMES[0]], meta[NAMES[1]]) == (True, False)
    err = capsys.readouterr().err
    assert f"{NAMES[0]} = on" in err and f"{NAMES[1]} = off" in err


# ---------------------------------------------------------------- installer


class FakeSFTP:
    def __init__(self, files):
        self.files = dict(files)

    def open(self, path, mode="r"):
        if "r" in mode:
            if path not in self.files:
                raise FileNotFoundError(path)
            return io.BytesIO(self.files[path])
        files = self.files

        class Writer(io.BytesIO):
            def close(self):
                files[path] = self.getvalue()
                super().close()
        return Writer()

    def stat(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)

    def chmod(self, *a):
        pass

    def remove(self, path):
        del self.files[path]

    def posix_rename(self, a, b):
        self.files[b] = self.files.pop(a)


@pytest.fixture
def install(inst, tmp_path, monkeypatch):
    def run(installed, candidate, *argv):
        sftp = FakeSFTP({} if installed is None else {LIVE: json.dumps(installed).encode()})
        path = tmp_path / "candidate.json"
        path.write_text(json.dumps(candidate), encoding="utf-8")
        monkeypatch.setattr(inst, "connect", lambda *a, **k: types.SimpleNamespace(
            open_sftp=lambda: sftp, close=lambda: None))
        rc = inst.main(["--server", "example.invalid", "--reason", "test", "--manifest",
                        str(path), "--installed-path", LIVE, *argv])
        return rc, json.loads(sftp.files[LIVE])["_meta"]
    return run


def test_the_installer_has_a_flag_for_every_setting(gen, inst):
    assert inst.SETTINGS == gen.MANIFEST_SETTINGS == NAMES


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("before,after,new", [
    ({True}, set(), "off"), ({True}, {False}, "off"), (set(), {True}, "on"),
    ({False}, {True}, "on")], ids=["dropped", "on-off", "absent-on", "off-on"])
def test_a_changed_setting_refuses_until_its_new_value_is_named(
        install, capsys, name, before, after, new):
    old = manifest(**{name: v for v in before})
    cand = manifest(**{name: v for v in after})
    accept = flag(name, "--accept-")

    rc, live = install(old, cand)
    assert rc == 2 and live == old["_meta"]
    err = capsys.readouterr().err
    assert f"{accept} {new}" in err and "no change:" not in err

    rc, live = install(old, cand, accept, "on" if new == "off" else "off")
    assert rc == 2 and live == old["_meta"], "the opposite value is not an acknowledgement"

    rc, live = install(old, cand, accept, new)
    assert rc == 0 and live == cand["_meta"]


@pytest.mark.parametrize("name", NAMES)
def test_absent_to_false_is_not_a_change(install, capsys, name):
    rc, _ = install(manifest(), manifest(**{name: False}))
    assert rc == 0
    assert "SETTINGS CHANGED" not in capsys.readouterr().err


@pytest.mark.parametrize("name", NAMES)
def test_an_acknowledgement_for_no_change_refuses(install, name):
    old = manifest(**{name: True})
    cand = dict(old, extra=1)
    assert install(old, cand)[0] == 0
    assert install(old, cand, flag(name, "--accept-"), "on")[0] == 2


@pytest.mark.parametrize("name", NAMES)
def test_an_unparseable_candidate_value_is_rejected(install, name):
    with pytest.raises(SystemExit) as exc:
        install(manifest(), manifest(**{name: "true"}))
    assert name in str(exc.value)


@pytest.mark.parametrize("name", NAMES)
def test_an_unusable_installed_value_needs_an_acknowledgement(install, name):
    old = manifest(**{name: "true"})
    assert install(old, manifest())[0] == 2
    assert install(old, manifest(), flag(name, "--accept-"), "off")[0] == 0


@pytest.mark.parametrize("name", NAMES)
def test_no_gate_still_reports_the_change(install, capsys, name):
    rc, _ = install(manifest(**{name: True}), manifest(), "--no-gate")
    assert rc == 0
    assert f"WARNING: this install changes setting {name}: on -> absent" in capsys.readouterr().err


@pytest.mark.parametrize("name", NAMES)
def test_no_gate_with_a_setting_flag_is_contradictory(install, name):
    with pytest.raises(SystemExit) as exc:
        install(manifest(**{name: True}), manifest(), "--no-gate",
                flag(name, "--accept-"), "off")
    assert "contradictory" in str(exc.value)
