"""Praca w tle: wspólna podstawa kolejki filmów, pomysłów i pobierania."""
import threading
import traceback


class Worker:
    """Jeden wątek, który robi jeden krok naraz. Kroki opisuje `tick`, a `recover` porządkuje po przerwanej pracy."""

    def __init__(self, area, stop_after=5):
        self._area, self._stop_after = area, stop_after
        self._wake, self._stopping, self._thread = threading.Event(), threading.Event(), None

    def tick(self):
        """Jeden krok pracy. False, gdy nie ma teraz nic do zrobienia."""
        raise NotImplementedError

    def recover(self):
        raise NotImplementedError

    def wake(self):
        """Coś się zmieniło, więc trzeba sprawdzić od razu."""
        self._wake.set()

    def start(self):
        self._stopping.clear()
        self.recover()
        self._thread = threading.Thread(target=self._loop, name=self._area, daemon=True)
        self._thread.start()

    def stop(self):
        """Kończy pracę. Długiego kroku nie czeka, bo po restarcie i tak rusza on od nowa."""
        self._stopping.set()
        self._wake.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=self._stop_after)

    def _loop(self):
        while not self._stopping.is_set():
            try:
                busy = self.tick()
            except Exception:
                self.store.log(self._area, "Nieoczekiwany błąd w tle.", todo="Uruchom program ponownie.", details=traceback.format_exc())
                busy = False
            if not busy:
                self._wake.wait(2)
                self._wake.clear()
