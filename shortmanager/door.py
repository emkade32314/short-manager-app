"""Wejście z sieci: otwarte tylko wtedy, gdy ktoś ma po co przyjść."""
import threading


class Door:
    def __init__(self, make, wanted, store):
        """`make()` tworzy serwer dla sieci, a `wanted()` mówi, czy jest teraz potrzebny."""
        self._make, self._wanted, self._store = make, wanted, store
        self._lock, self._server, self.waiting = threading.Lock(), None, None

    @property
    def is_open(self):
        return self._server is not None

    def sync(self, again_after=None):
        """Otwiera albo zamyka, zależnie od tego, czy ktoś tego potrzebuje. `again_after`: za ile sekund sprawdzić jeszcze raz."""
        with self._lock:
            if self._wanted() and not self._server:
                self._open()
            elif self._server and not self._wanted():
                self._shut()
        if again_after:
            self.waiting = threading.Timer(again_after, self.sync)
            self.waiting.daemon = True
            self.waiting.start()

    def close(self):
        with self._lock:
            if self._server:
                self._shut()

    def _open(self):
        try:
            self._server = self._make()
        except OSError as error:
            self._store.log("Urządzenia", "Nie udało się otworzyć programu dla urządzeń z sieci.", why=str(error), todo="Uruchom program jeszcze raz.")
            return
        threading.Thread(target=self._server.serve_forever, args=(0.1,), name="Urządzenia", daemon=True).start()

    def _shut(self):
        self._server.shutdown()
        self._server.server_close()
        self._server = None
