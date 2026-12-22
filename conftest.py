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

This file is only loaded by pytest, so the application itself is unchanged.
It lives in the repo root (alongside tests/conftest.py, which pytest also
loads) so it applies to every test in the repository.
"""
import pytest

try:
    import tkinter
except ImportError:  # Python built without Tk: nothing to guard.
    tkinter = None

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
