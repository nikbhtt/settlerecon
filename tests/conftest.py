import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def example(tmp_path_factory):
    d = tmp_path_factory.mktemp("ex")
    src = (ROOT / "examples" / "build_example.py").read_text()
    script = d / "build_example.py"
    script.write_text(src)
    subprocess.run([sys.executable, str(script)], check=True, capture_output=True)
    return d / "settlements.csv", d / "bank.csv"


@pytest.fixture
def write(tmp_path):
    def _w(name, text):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        return p
    return _w
