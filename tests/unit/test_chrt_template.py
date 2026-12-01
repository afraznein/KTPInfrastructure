"""Both ktp-apply-chrt.sh generators render one template.

They once carried two hand-copied heredocs and drifted: only the provisioner's
re-asserted the performance governor, while the live hosts came from the other one.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
TEMPLATE = ROOT / "scripts" / "ktp-apply-chrt.sh.in"
GENERATORS = [ROOT / "scripts" / "deploy-chrt-service.sh",
              ROOT / "provision" / "provision-gameserver.sh"]


@pytest.mark.parametrize("gen", GENERATORS, ids=lambda p: p.name)
def test_generator_renders_the_shared_template(gen):
    text = gen.read_text(encoding="utf-8")
    assert "<< CHRTSCRIPT" not in text
    assert "ktp-apply-chrt.sh.in" in text
    assert "@CPU_COMMENT@" in text and "@CPU_MAP_LINE@" in text


def test_template_carries_the_governor_reassert():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "scaling_governor" in text
    assert text.index("scaling_governor") < text.index("pgrep -f hlds_linux")


@pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="needs bash")
def test_rendered_script_is_valid_bash_with_no_placeholders(tmp_path):
    out = tmp_path / "ktp-apply-chrt.sh"
    render = (
        'tpl=$(cat "$1"); '
        'tpl=${tpl//@CPU_COMMENT@/"# CPU layout: 0=sys & more"}; '
        'tpl=${tpl//@CPU_MAP_LINE@/"declare -A PORT_CPU_MAP=([27015]=1 [27016]=2 )"}; '
        "printf '%s\\n' \"$tpl\" > \"$2\""
    )
    subprocess.run(["bash", "-c", render, "_", str(TEMPLATE), str(out)], check=True)
    rendered = out.read_text()
    assert "@CPU_" not in rendered
    assert "declare -A PORT_CPU_MAP=([27015]=1 [27016]=2 )" in rendered
    assert "# CPU layout: 0=sys & more" in rendered
    subprocess.run(["bash", "-n", str(out)], check=True)
