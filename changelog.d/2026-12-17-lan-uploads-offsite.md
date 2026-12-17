### `ops`: an offsite leg for lan-web's uploaded photos and demo zips (2026-12-17)

New `scripts/ktp-lan-offsite.sh` and `scripts/cron.d/ktp-lan-offsite`. Operator ruling 2026-12-17:
the LAN app's uploads go to the archive box, the preferred backup target. Until now nothing copied
`/var/lib/lan-web/photos` or `/var/lib/lan-web/demos`; the weekly dump holds only the `ktp_lan` rows
that point at them.

Rsync-only like the corpus leg: `--checksum --mkpath --partial`, then an itemize pass over the same
file list that fails the run on any file missing or different on arrival. It never deletes on the far
side, so a source deletion (a photo takedown included) does not propagate. It refuses to run when
`KTP_OFFSITE_RSYNC_LAN_DIR` or either target variable is unset, or when the directory equals another
leg's. Dry run unless `--commit`. Nightly at 07:15, clear of the 03:00 restarts and the Sunday legs.
`docs/BACKUP_SCOPE.md` §1.3 has the conf line. Merged is not installed: the install steps are in the PR.

**Privacy takedowns (operator ruling 2026-12-17).** `--purge photos/<name>` or `demos/<name>` deletes
one file from the far side (a photo's thumbnail goes with it), for a staff privacy takedown. It is the
script's only delete: an empty-directory sync with `--delete`, filtered to that name. It accepts only a
plain file name under those two directories, refuses while the source file still exists (the nightly
run would copy it back), dry-runs unless `--commit`, and lists the directory again to confirm the file
is gone. The runbook is in `BACKUP_SCOPE.md` §1.3 and the lan-web README points to it.
