"""Start programu: python -m shortmanager"""
import argparse
import signal
import sys
import threading
import webbrowser
from pathlib import Path

from .app import App
from .awake import Awake, reason
from .downloader import Downloader
from .gemini import Clients
from .pipeline import Pipeline
from .places import Places
from .server import make_server
from .settings import Settings, import_from_old
from .steps import Steps
from .store import Store
from .thinker import Thinker

SUPPORT = Path.home() / "Library/Application Support/Short Manager 1"
OLD_PROGRAM = Path("/Applications/ShortManager")
PORT = 8770


def main():
    parser = argparse.ArgumentParser(prog="shortmanager")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true", help="nie otwieraj przeglądarki")
    parser.add_argument("--support", type=Path, default=SUPPORT, help="folder z ustawieniami i stanem (osobny do prób)")
    options = parser.parse_args()

    support = options.support.resolve()
    support.mkdir(parents=True, exist_ok=True)
    settings = Settings(support / "ustawienia.json")
    if not settings.get("work_folder"):
        settings.update({"work_folder": str(Path(__file__).resolve().parents[2] / "dane")})
    places = Places(support, Path(settings.get("work_folder")))
    places.ensure()
    import_from_old(settings, places, OLD_PROGRAM)
    store = Store(places.state_file)
    clients = Clients(settings)
    steps = Steps(places, settings, clients)
    pipeline, thinker = Pipeline(places, settings, store, steps), Thinker(settings, places, store, clients, steps.online)
    downloader = Downloader(places, settings, store, steps.online)
    workers = (pipeline, thinker, downloader)

    address = f"http://127.0.0.1:{options.port}/"
    try:
        app = App(places, settings, store, *workers, port=options.port, make_remote=lambda app: make_server(app, options.port, remote=True))
        server = make_server(app, options.port)
    except OSError:  # port zajęty, czyli program już działa
        print(f"Program już działa: {address}")
        webbrowser.open(address)
        return 0

    def stop(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    app.door.sync()  # podłączone wcześniej urządzenia mogą wejść od razu
    helpers = (*workers, app.notifier, Awake(lambda: reason(store.busy(), app.door.is_open)))
    for helper in helpers:
        helper.start()
    print(f"Short Manager działa: {address}", flush=True)
    if not options.no_browser:
        webbrowser.open(address)
    server.serve_forever()
    app.door.close()
    for helper in helpers:
        helper.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
