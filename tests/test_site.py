import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="node não instalado")
def test_funcoes_do_site():
    raiz = Path(__file__).resolve().parents[1]
    r = subprocess.run(["node", str(raiz / "tests/js/test_util.mjs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
