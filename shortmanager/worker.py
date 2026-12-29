"""Praca w tle: wspólna podstawa kolejki filmów, pomysłów i pobierania."""
import threading
import traceback

from . import media


class Worker:
    """Jeden wątek, który robi jeden krok naraz.

    Klasa z kolejką dopisuje: `recover` (porządek po przerwanej pracy), `_next` (co teraz), `_advance` (jeden krok),
    `_failed` (co zrobić z błędem) i `_clean` (posprzątaj pliki). Wynik kroku od razu trafia do bazy.
    """

    def __init__(self, area, stop_after=5, tell=None):
        """`tell(praca, tytuł, treść)` dostaje wiadomość, gdy praca się skończy albo zatrzyma."""
        self._area, self._stop_after = area, stop_after
        self.tell = tell or (lambda job, title, text: None)
        self._lock, self._current, self._removed = threading.RLock(), None, set()
        self._wake, self._stopping, self._thread = threading.Event(), threading.Event(), None

    def tick(self):
        """Jeden krok pracy. False, gdy nie ma teraz nic do zrobienia."""
        with self._lock:
            job = self._next()
            if not job:
                return False
            self._current = job["id"]
        try:
            self._advance(job)
        except media.Cancelled:
            pass
        except Exception as error:
            if job["id"] not in self._removed:
                self._failed(job, error)
        finally:
            with self._lock:
                self._current = None
                if job["id"] in self._removed:
                    self._removed.discard(job["id"])
                    self._clean(job["id"])
        return True

    @property
    def current(self):
        """Numer pracy, przy której właśnie trwa krok."""
        return self._current

    @property
    def working(self):
        """Czy właśnie trwa jakiś krok. Praca, która czeka na swoją godzinę albo na dysk, się nie liczy."""
        return self._current is not None

    def _forget(self, job_id, delete):
        """Usuwa pracę z listy. Gdy właśnie trwa, przerywa ją, a posprząta po niej wątek, który przy niej pracuje."""
        with self._lock:
            delete(job_id)
            if self._current == job_id:
                self._removed.add(job_id)
            else:
                self._clean(job_id)

    def _still_wanted(self, job_id):
        if self._stopping.is_set() or job_id in self._removed:
            raise media.Cancelled

    def _reporter(self, job_id, save):
        """Postęp 0..1 zapisywany co procent. Przy okazji przerywa pracę, której nikt już nie chce."""
        last = [-1.0]

        def report(done):
            self._still_wanted(job_id)
            if done < last[0] or done - last[0] >= 0.01:
                last[0] = done
                save(done)
        return report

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
