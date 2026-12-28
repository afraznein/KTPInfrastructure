### `build-game-files-manifest.py`: the file list comes from KTPDoDServerConfig (2026-12-28)

- `--filelist` now defaults to `ktp_file.ini` in a KTPDoDServerConfig checkout beside this one, and the
  runbook says to pass that copy. The one in KTPFileChecker was shorter than the list the fleet runs and
  is being removed.
- The fleet's list also names skybox images. The next rebuild may add the ones no `.res` file lists, at
  severity `review`: reported to an admin, never scored, and not counted by the scope gate.
