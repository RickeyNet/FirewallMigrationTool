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


# ---------------------------------------------------------------------------
# Blocking dialogs fail fast instead of hanging or popping up
# ---------------------------------------------------------------------------

def _new_toplevels(app, before):
    return [w for w in app.winfo_children()
            if w not in before and isinstance(w, tk.Toplevel)]


@pytest.mark.parametrize("open_dialog, title", [
    (lambda a: a._prompt_password("Cleanup password", "Enter it"),
     "Cleanup password"),
    (lambda a: a._show_message("Heads up", "Something happened"), "Heads up"),
    (lambda a: a._ask_yes_no("Really?", "Are you sure?"), "Really?"),
])
def test_app_modal_dialogs_fail_fast(app, blocked_dialogs, open_dialog, title):
    before = set(app.winfo_children())
    try:
        with pytest.raises(RuntimeError, match="wait_window") as caught:
            open_dialog(app)
        assert type(caught.value).__name__ == "UnstubbedDialogError"
        assert title in str(caught.value)
        assert len(blocked_dialogs) == 1
        for leftover in _new_toplevels(app, before):
            assert leftover.winfo_viewable() == 0
    finally:
        blocked_dialogs.clear()
        for leftover in _new_toplevels(app, before):
            leftover.destroy()


@pytest.mark.parametrize("open_popup", [
    lambda a: gui_app.messagebox.showerror("Oops", "text", parent=a),
    lambda a: gui_app.messagebox.showinfo("Oops", "text", parent=a),
    lambda a: gui_app.messagebox.showwarning("Oops", "text", parent=a),
    lambda a: gui_app.messagebox.askyesno("Oops", "text", parent=a),
    lambda a: gui_app.filedialog.askopenfilename(title="Oops", parent=a),
    lambda a: gui_app.filedialog.asksaveasfilename(title="Oops", parent=a),
    lambda a: gui_app.filedialog.askdirectory(title="Oops", parent=a),
    lambda a: gui_app.simpledialog.askstring("Oops", "text", parent=a),
])
def test_native_and_simple_dialogs_fail_fast(app, blocked_dialogs, open_popup):
    before = set(app.winfo_children())
    try:
        with pytest.raises(RuntimeError, match="Oops") as caught:
            open_popup(app)
        assert type(caught.value).__name__ == "UnstubbedDialogError"
        assert len(blocked_dialogs) == 1
    finally:
        blocked_dialogs.clear()
        for leftover in _new_toplevels(app, before):
            leftover.destroy()


def test_stubbed_dialogs_still_work(app, blocked_dialogs, monkeypatch):
    monkeypatch.setattr(gui_app.messagebox, "showerror", lambda *a, **k: "ok")
    monkeypatch.setattr(gui_app.filedialog, "askdirectory",
                        lambda *a, **k: "C:/somewhere")
    assert gui_app.messagebox.showerror("Oops", "text") == "ok"
    assert gui_app.filedialog.askdirectory(title="Pick") == "C:/somewhere"
    assert blocked_dialogs == []


def test_waiting_on_a_closed_window_is_left_to_tk(app, blocked_dialogs):
    top = tk.Toplevel(app)
    top.destroy()
    with pytest.raises(tk.TclError):  # Tk's own answer, as without the guard
        app.wait_window(top)
    assert blocked_dialogs == []


def test_swallowed_dialog_error_still_fails_the_test(tmp_path):
    # A separate pytest run in its own folder, using the repo-root conftest:
    # the code under test swallows the error, the test is failed anyway.
    import shutil
    import subprocess

    root_conftest = os.path.join(os.path.dirname(__file__), "..", "conftest.py")
    shutil.copy(root_conftest, tmp_path / "conftest.py")
    (tmp_path / "test_inner.py").write_text(
        "from tkinter import messagebox\n"
        "def test_swallows():\n"
        "    try:\n"
        "        messagebox.showinfo('Hidden', 'text')\n"
        "    except Exception:\n"
        "        pass\n"
        "def test_clean():\n"
        "    pass\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--rootdir", str(tmp_path), str(tmp_path)],
        capture_output=True, text=True, timeout=120, cwd=str(tmp_path),
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "2 passed" in result.stdout, result.stdout
    assert "1 error" in result.stdout, result.stdout
    assert "Blocking dialog(s) reached without a stub" in result.stdout
    assert "Hidden" in result.stdout
