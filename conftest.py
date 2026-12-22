"""Repo-root pytest setup: keep Tk windows off the desktop during tests.

GUI tests build the real ``App`` window. Left alone, each window appears on
the desktop and takes keyboard focus, which disturbs whoever is using the
machine (several test runs can be going at once). While pytest runs, every
``tkinter.Tk`` and ``tkinter.Toplevel`` is withdrawn the moment it is created
- before the event loop can map it - and every request that would show it or
take focus (deiconify, a normal/zoomed/iconic state, lift, focus_force,
grab_set, topmost/fullscreen, wait_visibility) is ignored. update(),
update_idletasks(), geometry() and widget queries are untouched, and
``state()`` keeps reporting ``'withdrawn'``.

Blocking dialogs fail fast instead of hanging the run or popping up: waiting
on a window that is still open (``wait_window``, which the app's own modal
dialogs and ``simpledialog`` use) and opening a native ``messagebox`` /
``filedialog`` / ``colorchooser`` popup both raise ``UnstubbedDialogError``.
Because GUI code and Tk callbacks can swallow that error, each one is also
recorded and the test that caused it is failed afterwards. A test that needs
such a dialog replaces it (``monkeypatch.setattr``) with a canned answer.

This file is only loaded by pytest, so the application itself is unchanged.
It lives in the repo root (alongside tests/conftest.py, which pytest also
loads) so it applies to every test in the repository.
"""
import pytest

try:
    import tkinter
    from tkinter import commondialog
except ImportError:  # Python built without Tk: nothing to guard.
    tkinter = None
    commondialog = None


class UnstubbedDialogError(RuntimeError):
    """A test reached a blocking dialog without replacing it first."""


# One message per blocked dialog since the last per-test check.
_blocked_dialogs = []


def _block(description: str) -> None:
    message = (
        f"{description} would block the test run waiting for a person. "
        "Replace it in the test (for example with monkeypatch.setattr) so it "
        "returns a canned answer."
    )
    _blocked_dialogs.append(message)
    raise UnstubbedDialogError(message)

# (class, attribute name) -> original attribute, for restoring afterwards.
_originals = {}

_SHOWING_STATES = ("normal", "zoomed", "iconic", "icon")
_SHOWING_ATTRIBUTES = ("topmost", "fullscreen", "zoomed")


def _is_window(widget) -> bool:
    return isinstance(widget, (tkinter.Tk, tkinter.Toplevel))


def _withdraw(window) -> None:
    try:
        window.tk.call("wm", "withdraw", window._w)
    except Exception:  # no window (useTk=False) or already destroyed
        pass


def _patch(cls, names, make_replacement) -> None:
    """Replace cls.<name> for each alias in *names* with one wrapper."""
    original = cls.__dict__[names[0]]
    replacement = make_replacement(original)
    replacement.__name__ = names[0]
    replacement.__doc__ = original.__doc__
    for name in names:
        if name in cls.__dict__:
            _originals[(cls, name)] = cls.__dict__[name]
            setattr(cls, name, replacement)


def _make_init(original):
    def __init__(self, *args, **kwargs):
        original(self, *args, **kwargs)
        _withdraw(self)
    return __init__


def _make_ignored(original):
    def ignored(self, *args, **kwargs):
        return None
    return ignored


def _make_state(original):
    def wm_state(self, newstate=None):
        if newstate is not None and str(newstate) in _SHOWING_STATES:
            return ""
        return original(self, newstate)
    return wm_state


def _make_attributes(original):
    def wm_attributes(self, *args, **kwargs):
        # Queries (no args, or a single option name) pass straight through.
        if len(args) >= 2:
            kept = []
            for option, value in zip(args[0::2], args[1::2]):
                if str(option).lstrip("-") not in _SHOWING_ATTRIBUTES:
                    kept += [option, value]
            if not kept and not kwargs:
                return ""
            args = tuple(kept)
        setting = {k: v for k, v in kwargs.items() if k != "return_python_dict"}
        if setting:
            kwargs = {k: v for k, v in kwargs.items()
                      if k not in _SHOWING_ATTRIBUTES}
            if not args and not any(k != "return_python_dict" for k in kwargs):
                return ""
        return original(self, *args, **kwargs)
    return wm_attributes


def _make_raise(original):
    def tkraise(self, aboveThis=None):
        # Ordinary widgets still restack among their siblings; only whole
        # windows are kept from being raised.
        if _is_window(self):
            return None
        return original(self, aboveThis)
    return tkraise


def _make_wait_visibility(original):
    def wait_visibility(self, window=None):
        # A withdrawn window never becomes visible; waiting would hang.
        self.update_idletasks()
    return wait_visibility


def _make_wait_window(original):
    def wait_window(self, window=None):
        target = self if window is None else window
        try:
            still_open = bool(int(target.winfo_exists()))
            title = target.winfo_toplevel().title() if still_open else ""
        except Exception:  # already destroyed: nothing to wait for
            still_open, title = False, ""
        if still_open:
            _block(f"wait_window() on the open dialog {title!r} ({target})")
        return original(self, window)
    return wait_window


def _make_native_dialog(original):
    def show(self, **options):
        merged = dict(getattr(self, "options", None) or {}, **options)
        kind = f"{type(self).__module__}.{type(self).__name__}"
        _block(f"The native popup {kind} (title {merged.get('title')!r})")
    return show


def install_tk_window_guard() -> None:
    """Start keeping Tk windows unmapped. Safe to call more than once."""
    if tkinter is None or _originals:
        return
    _patch(tkinter.Tk, ("__init__",), _make_init)
    _patch(tkinter.Toplevel, ("__init__",), _make_init)
    _patch(tkinter.Wm, ("wm_deiconify", "deiconify"), _make_ignored)
    _patch(tkinter.Wm, ("wm_iconify", "iconify"), _make_ignored)
    _patch(tkinter.Wm, ("wm_state", "state"), _make_state)
    _patch(tkinter.Wm, ("wm_attributes", "attributes"), _make_attributes)
    _patch(tkinter.Misc, ("tkraise", "lift"), _make_raise)
    _patch(tkinter.Misc, ("focus_force",), _make_ignored)
    _patch(tkinter.Misc, ("grab_set",), _make_ignored)
    _patch(tkinter.Misc, ("grab_set_global",), _make_ignored)
    _patch(tkinter.Misc, ("wait_visibility",), _make_wait_visibility)
    _patch(tkinter.Misc, ("wait_window",), _make_wait_window)
    # messagebox, filedialog and colorchooser all open through this method.
    _patch(commondialog.Dialog, ("show",), _make_native_dialog)


def uninstall_tk_window_guard() -> None:
    for (cls, name), original in _originals.items():
        setattr(cls, name, original)
    _originals.clear()


def pytest_configure(config) -> None:
    # Installed before collection too, so a window created while a test
    # module is being imported is covered as well.
    install_tk_window_guard()


@pytest.fixture(scope="session", autouse=True)
def _tk_windows_stay_hidden():
    """Session-wide guard: no Tk window is shown or takes focus in tests."""
    install_tk_window_guard()
    yield
    uninstall_tk_window_guard()


@pytest.fixture
def blocked_dialogs():
    """Messages for dialogs blocked so far in this test.

    A test that expects a blocked dialog clears this list once it has checked
    it; whatever is left fails the test.
    """
    return _blocked_dialogs


@pytest.fixture(autouse=True)
def _no_unstubbed_dialogs():
    """Fail a test that reached a blocking dialog, even if the error raised
    at the time was swallowed by the code under test or a Tk callback."""
    _blocked_dialogs.clear()
    yield
    if _blocked_dialogs:
        messages = list(_blocked_dialogs)
        _blocked_dialogs.clear()
        pytest.fail("Blocking dialog(s) reached without a stub:\n"
                    + "\n".join(messages), pytrace=False)
