"""The repo-root conftest keeps every Tk window unmapped during tests.

Builds the real ``App`` and one of its dialogs and checks neither is ever
shown, whatever the code (or a test) asks of the window manager. Skipped when
Tk or a display is unavailable.
"""
import os
import sys

import pytest

tk = pytest.importorskip("tkinter")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gui_app  # noqa: E402


@pytest.fixture(scope="module")
def app():
    # One App for the whole module: building it is the slow part.
    try:
        window = gui_app.App()
    except tk.TclError as exc:  # no display
        pytest.skip(f"no display available for Tk: {exc}")
    try:
        yield window
    finally:
        try:
            window.destroy()
        except tk.TclError:
            pass


@pytest.fixture(scope="module")
def dialog(app):
    ports = [
        {"name": "Ethernet1/1", "label": "Ethernet1/1", "reserved": False},
        {"name": "Ethernet1/2", "label": "Ethernet1/2", "reserved": False},
    ]
    app._agg_model_ports = lambda **_kw: ports  # this instance only
    before = set(app.winfo_children())
    app._ha_pick_ports()
    dialogs = [w for w in app.winfo_children()
               if w not in before and isinstance(w, tk.Toplevel)]
    assert len(dialogs) == 1
    return dialogs[0]


def _pump(window, times=5):
    for _ in range(times):
        window.update_idletasks()
        window.update()


def test_app_and_dialog_are_never_shown(app, dialog):
    _pump(app)

    assert app.winfo_viewable() == 0
    assert dialog.winfo_viewable() == 0
    assert app.state() == "withdrawn"
    assert dialog.state() == "withdrawn"


def test_show_and_focus_requests_are_ignored(app, dialog):

    for window in (app, dialog):
        window.deiconify()
        window.state("normal")
        window.state("zoomed")
        window.iconify()
        window.lift()
        window.focus_force()
        window.grab_set()
        window.attributes("-topmost", True)
        window.wait_visibility()
    _pump(app)

    for window in (app, dialog):
        assert window.winfo_viewable() == 0
        assert window.winfo_ismapped() == 0
        assert window.state() == "withdrawn"
        assert not int(window.attributes("-topmost"))


def test_layout_and_widget_queries_still_work(app, dialog):
    _pump(app)

    assert dialog.title() == "Select HA port(s)"
    assert dialog.winfo_reqwidth() > 1
    assert dialog.winfo_children()
    assert app.geometry().startswith("1280x720")
    assert app.winfo_reqwidth() > 1
    assert app.winfo_children()
    # Ordinary widgets still restack; only whole windows are held back.
    child = app.winfo_children()[0]
    child.lift()

    app.geometry("900x650")  # accepted; Tk reports it once a window is shown
    _pump(app)
    assert app.winfo_viewable() == 0


def test_plain_windows_are_hidden_too(app):
    top = tk.Toplevel(app)
    top.state("withdrawn")  # still accepted
    _pump(app)
    assert top.winfo_viewable() == 0
    assert top.state() == "withdrawn"
