"""Launch Overview in a Windows desktop window."""

import ctypes
import logging
import os
from pathlib import Path
import threading

import webview

import app

APP_USER_MODEL_ID = "saraelkady-code.Overview"


def taskbar_icon():
    return app.ROOT / "overview.ico"


def identify_taskbar_app():
    """Windows otherwise groups this window under python.exe and shows that icon."""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)


def main():
    identify_taskbar_app()
    log_dir = Path(os.environ["LOCALAPPDATA"]) / "Overview"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=log_dir / "desktop.log", encoding="utf-8", level=logging.INFO,
        format="%(asctime)s %(levelname)s: %(message)s",
    )
    monitor = app.Monitor()
    server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(monitor))
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    try:
        monitor.start()
        server_thread.start()
        webview.create_window(
            "Overview", f"http://127.0.0.1:{server.server_port}/",
            width=1440, height=920, min_size=(760, 600), background_color="#0b0d12",
        )
        icon = taskbar_icon()
        if icon.is_file():
            webview.start(gui="edgechromium", icon=str(icon))
        else:
            logging.warning("Taskbar icon missing: %s", icon)
            webview.start(gui="edgechromium")
    finally:
        monitor.stop_event.set()
        if server_thread.is_alive():
            server.shutdown()
            server_thread.join()
        server.server_close()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("Could not start Overview")
        ctypes.windll.user32.MessageBoxW(
            None,
            "Overview could not start. Check the Microsoft Edge WebView2 Runtime "
            "and the log in %LOCALAPPDATA%\\Overview\\desktop.log.",
            "Overview", 0x10,
        )
