### `stage-wave.py`: curl 1.4.2 accepted by the module-dependency gate (2026-12-28)

- `stage-wave.py` accepts `amxxcurl_ktp_i386.so` md5 `ea35613d9341606d5a0189ed24993eac` (KTPAMXXCurl 1.4.2, built from
  `afraznein/KTPAMXXCurl@a9c7d438460b59c070aa3bcec7850100852167fa`) for plugins that need the TLS-capable
  curl module. Without it, every such plugin was refused once 1.4.2 went live.
- `provision/expected-binaries.conf` pins that build, so the weekly audit does not report it as drift.
