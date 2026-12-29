"""Mac nie zasypia z bezczynności, gdy coś się robi albo gdy ktoś może wejść z telefonu."""
import os
import subprocess
import threading

EVERY = 20


def _caffeinate():
    return subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])  # -w: kończy się razem z programem, nawet nagłym


class Awake:
    def __init__(self, needed, start=_caffeinate):
        self._needed, self._start, self._process, self._stopping = needed, start, None, threading.Event()

    def tick(self):
        running = self._process is not None and self._process.poll() is None
        if self._needed() and not running:
            self._process = self._start()
        elif running and not self._needed():
            self._let_sleep()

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
