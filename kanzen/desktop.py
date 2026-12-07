"""The desktop app: a native window (pywebview — Edge WebView2 on Windows, WebKit on macOS, WebKitGTK on Linux)
around the local interface, with native file pickers and drag-and-drop of files onto the window.

Run with --browser to use your web browser instead of a window.
"""
import json
import threading
import webbrowser

from . import paths, server


class Desktop:
    """Native helpers the server calls on behalf of the page."""

    def __init__(self):
        self.window = None
        self.is_fullscreen = False

    def fullscreen(self, on=None):
        """Switch the window to or from fullscreen (on=None toggles). Returns the new state."""
        want = (not self.is_fullscreen) if on is None else bool(on)
        if want != self.is_fullscreen:
            try:
                self.window.toggle_fullscreen()
                self.is_fullscreen = want
            except Exception:  # noqa: BLE001
                pass
        return self.is_fullscreen

    def dialog(self, kind="folder", multiple=False, types=None, start=None):
        import webview
        fd = getattr(webview, "FileDialog", None)
        if kind == "folder":
            t = fd.FOLDER if fd else webview.FOLDER_DIALOG
        else:
            t = fd.OPEN if fd else webview.OPEN_DIALOG
        r = self.window.create_file_dialog(t, directory=start or "", allow_multiple=bool(multiple),
                                           file_types=tuple(types or ()))
        if not r:
            return []
        return [r] if isinstance(r, str) else list(r)

    def focus(self):
        w = self.window
        try:
            w.restore()
            w.show()
            w.on_top = True       # Windows won't let a background app steal focus; this brings it up
            w.on_top = False
        except Exception:  # noqa: BLE001
            pass

    def bind_drop(self):
        """Files dropped on the window arrive with their full paths (pywebview adds pywebviewFullPath)."""
        if paths.SYSTEM != "Windows":
            # pywebview listens for drops through evaluate_js, which wraps the script in eval(); in WebKit (a Mac,
            # and WebKitGTK on Linux) the page's Content-Security-Policy (script-src 'self') refuses that. So no
            # dropping there: the page points to Add files and Add folder instead. (WebView2 on Windows doesn't
            # apply the CSP to it.)
            return
        try:
            from webview.dom import DOMEventHandler
        except ImportError:
            return

        def on_drop(e):
            files = (e.get("dataTransfer") or {}).get("files") or []
            ps = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
            if ps:
                self.window.evaluate_js(f"window.kanzenDrop && window.kanzenDrop({json.dumps(ps)})")

        doc = self.window.dom.document
        doc.events.dragover += DOMEventHandler(lambda e: None, True, True)
        doc.events.drop += DOMEventHandler(on_drop, True, True)


def _busy():
    return any(j.status in ("running", "queued") for j in server.JOBS)


def main(argv):
    nums = [a for a in argv if a.isdigit()]
    port = int(nums[0]) if nums else 8765
    try:
        status, url = server.start(port)
    except Exception as e:  # noqa: BLE001
        paths.notify(f"{paths.APP_NAME} couldn't start: {e}")
        return
    quiet = "--no-browser" in argv
    if status == "reuse":            # already open: bring that window forward instead
        if not server.focus_other(url) and not quiet:
            webbrowser.open(server.page_url(url, ours=False))
        return
    if status == "busy":
        paths.notify(f"An older copy of {paths.APP_NAME} is still downloading or converting. "
                     "Let it finish, or cancel it in Activity, then open the app again.")
        if not server.focus_other(url) and not quiet:
            webbrowser.open(server.page_url(url, ours=False))
        return

    webview = None
    if "--browser" not in argv:
        try:
            import webview
        except ImportError:
            webview = None
    if webview is None:              # no window toolkit: use the web browser
        done = threading.Event()
        server.ON_SHUTDOWN = done.set
        if "--no-browser" not in argv:
            webbrowser.open(server.page_url(url))
        print(f"{paths.APP_NAME} is running at {server.page_url(url)}  (Ctrl+C to quit)")
        try:
            done.wait()
        except KeyboardInterrupt:
            pass
        return

    d = Desktop()
    win = webview.create_window(paths.APP_NAME, server.page_url(url), width=1360, height=880, min_size=(960, 620),
                                background_color="#12151b", text_select=True)
    d.window = win
    server.DESKTOP = d
    server.ON_FOCUS = d.focus
    server.ON_SHUTDOWN = win.destroy

    def on_closing():
        if _busy():
            return win.create_confirmation_dialog(
                f"Quit {paths.APP_NAME}?", "A download or conversion is still running and will be stopped.")
        return True

    win.events.closing += on_closing
    win.events.loaded += d.bind_drop
    webview.start(private_mode=False, storage_path=str(paths.DATA_DIR / "webview"))
    server.ON_SHUTDOWN = None
    server.stop()
