### `stage-wave.py`: curl 1.4.1 accepted by the module-dependency gate (2026-12-06)

- `amxxcurl_ktp_i386.so` md5 `2d6bae678c22db65660645b6d7f57a69` (KTPAMXXCurl 1.4.1, built from
  `afraznein/KTPAMXXCurl@d13ebaa825d1df5b1e4be5955b459d0d0750f883`) joins 1.4.0 (`cdbb655bd66d58075eedca627ceffd01`)
  in the approved set for both `MODULE_DEPENDENCIES` rows. Without it, a
  KTPMatchHandler >= 0.10.192 or any plugin built against the TLS-verifying
  `ktp_discord.inc` is refused on an instance running 1.4.1. 1.4.0 stays
  accepted while the canary is on it.
