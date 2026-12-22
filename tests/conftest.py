import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def carpeta_config(tmp_path_factory, monkeypatch):
    """Las pruebas nunca escriben en la carpeta de configuración real (libreta, registros)."""
    carpeta = tmp_path_factory.mktemp("config")
    monkeypatch.setenv("CRUCE_CARPETA_CONFIG", str(carpeta))
    return carpeta
