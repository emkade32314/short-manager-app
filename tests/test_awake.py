import subprocess

from shortmanager.awake import Awake


def test_mac_stays_awake_only_as_long_as_needed():
    needed, started = [False], []

    def start():
        started.append(subprocess.Popen(["sleep", "60"]))
        return started[-1]
    awake = Awake(lambda: needed[0], start=start)
    awake.tick()
    assert started == []
    needed[0] = True
    awake.tick()
    awake.tick()
    assert len(started) == 1 and started[0].poll() is None
    needed[0] = False
    awake.tick()
    assert started[0].wait(2) is not None
    needed[0] = True
    awake.tick()
    started[1].kill()  # ktoś go zamknął, więc wraca
    started[1].wait()
    awake.tick()
    assert len(started) == 3
    awake.stop()
    assert started[2].wait(2) is not None


def test_store_knows_when_work_is_left(store):
    assert not store.busy()
    job = store.add_idea_job("x")
    assert store.busy()
    store.update_idea_job(job, status="error")
    assert not store.busy()
    store.add_film("aaaaaaaaaaa", "u")
    assert store.busy()
