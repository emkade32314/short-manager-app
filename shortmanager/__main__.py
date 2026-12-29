"""Start programu: python -m shortmanager"""
import argparse
import os
import signal
import sys
import threading
import time
import webbrowser
from pathlib import Path

from .app import App
from .awake import Awake, reason
from .downloader import Downloader
from .gemini import Clients
from .pipeline import Pipeline
from .places import Places, bundle, first_work_folder
from .server import make_server
from .settings import Settings, import_from_old
from .steps import Steps
from .store import Store
from .thinker import Thinker
from .updates import LATEST, Updates

SUPPORT = Path.home() / "Library/Application Support/Short Manager 1"
OLD_PROGRAM = Path("/Applications/ShortManager")
PORT = 8770
PORT_TAKEN = 3  # aplikacja poczeka, aż poprzednie uruchomienie się zamknie


def follow(parent, stop):
    """Kończy program, gdy zniknie aplikacja, która go uruchomiła, nawet gdy zniknęła nagle."""
    while os.getppid() == parent != 1:
        time.sleep(0.5)
    stop()


def app_arguments(arguments):
    """Argumenty samej aplikacji, bez tych, które dokłada sama, żeby po aktualizacji ruszyła tak samo."""
    return [a for a in arguments if a not in ("--with-app", "--no-browser")]


def main():
    parent = os.getppid()
    parser = argparse.ArgumentParser(prog="shortmanager")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true", help="nie otwieraj przeglądarki")
    parser.add_argument("--support", type=Path, default=SUPPORT, help="folder z ustawieniami i stanem (osobny do prób)")
    parser.add_argument("--with-app", action="store_true", help="zakończ się razem z aplikacją, która uruchomiła program")
    parser.add_argument("--updates", default=LATEST, help="skąd brać nowe wersje (inne miejsce do prób)")
    options = parser.parse_args()

    support = options.support.resolve()
    support.mkdir(parents=True, exist_ok=True)
    settings = Settings(support / "ustawienia.json")
    if not settings.get("work_folder"):
        settings.update({"work_folder": str(first_work_folder())})
    places = Places(support, Path(settings.get("work_folder")))
    places.ensure()
    import_from_old(settings, places, OLD_PROGRAM)
    store = Store(places.state_file)
    clients = Clients(settings)
    steps = Steps(places, settings, clients)
    pipeline, thinker = Pipeline(places, settings, store, steps), Thinker(settings, places, store, clients, steps.online)
    downloader = Downloader(places, settings, store, steps.online)
    workers = (pipeline, thinker, downloader)

    updates = Updates(places, store, bundle() if options.with_app else None, working=lambda: any(worker.working for worker in workers), port=options.port,
                      args=app_arguments(sys.argv[1:]), parent=parent, latest=options.updates)

    address = f"http://127.0.0.1:{options.port}/"
    try:
        app = App(places, settings, store, *workers, port=options.port, updates=updates, make_remote=lambda app: make_server(app, options.port, remote=True))
        server = make_server(app, options.port)
    except OSError:  # port zajęty, czyli program już działa
        print(f"Program już działa: {address}")
        if options.with_app:
            return PORT_TAKEN
        webbrowser.open(address)
        return 0

    def stop(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if options.with_app:
        threading.Thread(target=follow, args=(parent, stop), daemon=True).start()

    app.door.sync()  # podłączone wcześniej urządzenia mogą wejść od razu
    helpers = (*workers, app.notifier, updates, Awake(lambda: reason(store.busy(), app.door.is_open)))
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
