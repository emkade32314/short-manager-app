import subprocess

from shortmanager.awake import Awake, reason


def test_mac_stays_awake_only_as_long_as_needed():
    needed, started, how = [None], [], []

    def start(flag):
        how.append(flag)
        started.append(subprocess.Popen(["sleep", "60"]))
        return started[-1]
    awake = Awake(lambda: needed[0], start=start)
    awake.tick()
    assert started == []
    needed[0] = "-i"
    awake.tick()
    awake.tick()
    assert len(started) == 1 and started[0].poll() is None
    needed[0] = None
    awake.tick()
    assert started[0].wait(2) is not None
    needed[0] = "-i"
    awake.tick()
    started[1].kill()  # ktoś go zamknął, więc wraca
    started[1].wait()
    awake.tick()
    assert len(started) == 3
    needed[0] = "-s"  # praca skończona, ale telefon dalej może wejść
    awake.tick()
    assert started[2].wait(2) is not None and how == ["-i", "-i", "-i", "-s"]
    awake.stop()
    assert started[3].wait(2) is not None


def test_store_knows_when_work_is_left(store):
    assert not store.busy()
    job = store.add_idea_job("x")
    assert store.busy()
    store.update_idea_job(job, status="error")
    assert not store.busy()
    store.add_film("aaaaaaaaaaa", "u")
    assert store.busy()


def test_battery_is_spared_when_a_phone_only_might_come():
    assert reason(working=True, devices=True) == reason(working=True, devices=False) == "-i"
    assert reason(working=False, devices=True) == "-s"  # tylko na zasilaczu
    assert reason(working=False, devices=False) is None
