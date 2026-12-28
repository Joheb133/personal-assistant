import gc

import pytest


@pytest.fixture(autouse=True)
def isolate_personal_sources(monkeypatch):
    """Developer settings must never import private legacy notes into test indexes."""
    for key in ("AI_TEACHER_LEGACY_VAULTS", "AI_TEACHER_LOCAL_MODEL"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(scope="session")
def _tk_interpreter():
    """Use one Tcl interpreter. Every GUI test owns a separate hidden Toplevel."""
    tk = pytest.importorskip("tkinter")
    root = tk.Tk()
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


@pytest.fixture
def desktop(_tk_interpreter):
    """Keep Tk finalizers off worker threads that happen to trigger collection."""
    enabled = gc.isenabled()
    gc.disable()
    try:
        gc.collect()
        yield _tk_interpreter
    finally:
        gc.collect()
        if enabled:
            gc.enable()
