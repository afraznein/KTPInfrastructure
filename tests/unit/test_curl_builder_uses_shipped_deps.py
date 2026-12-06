"""The curl module image builds against the deps/ the module repo ships, not a stack of its own."""
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[2] / "build" / "curl" / "Dockerfile"


def test_curl_module_builds_against_the_shipped_deps():
    curl = DOCKERFILE.read_text(encoding="utf-8")
    assert "wget" not in curl and "./configure" not in curl
    assert "KTP_NO_STAGE=1 bash build_linux.sh" in curl
    assert "OK: KTPAmxxCurl build_linux.sh$' /tmp/build.log" in curl
    assert "cp build/amxxcurl_ktp_i386.so /output/ktpamx/modules/" in curl
