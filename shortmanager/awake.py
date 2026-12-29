"""Mac nie zasypia z bezczynności, gdy coś się robi albo gdy ktoś może wejść z telefonu."""
import os
import subprocess
import threading

EVERY = 20


def reason(working, devices):
    """Praca trzyma Maca zawsze. Samo czekanie na telefon tylko na zasilaczu, żeby nie zjadać baterii."""
    return "-i" if working else "-s" if devices else None


def _caffeinate(how):
    return subprocess.Popen(["caffeinate", how, "-w", str(os.getpid())])  # -w: kończy się razem z programem, nawet nagłym


class Awake:
    def __init__(self, needed, start=_caffeinate):
        """`needed()` mówi, jak trzymać Maca (zob. `reason`), albo None, gdy może spać."""
        self._needed, self._start, self._stopping = needed, start, threading.Event()
        self._process, self._how = None, None

    def tick(self):
        how, running = self._needed(), self._process is not None and self._process.poll() is None
        if running and how == self._how:
            return
        self._let_sleep()
        if how:
            self._process, self._how = self._start(how), how

    def _let_sleep(self):
        if self._process:
            self._process.terminate()
            self._process.wait()
            self._process = None

    def start(self):
        threading.Thread(target=self._loop, name="Czuwanie", daemon=True).start()

    def stop(self):
        self._stopping.set()
        self._let_sleep()

    def _loop(self):
        while not self._stopping.is_set():
            self.tick()
            self._stopping.wait(EVERY)
