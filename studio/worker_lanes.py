"""Schedule local workers and coordinate shutdown."""
from contextlib import contextmanager
from threading import Lock, Thread


def worker_lanes(fixture, *, ace_cpu=None, ace_gpu=None, heart=None, yue=None, stable=None, stable_sfx=None, stable_open=None, parallel=False):
    """Preserve serial order unless explicitly split into one CPU and one GPU lane."""
    if yue is not None and parallel:
        raise ValueError("YuE2 requires a serial worker lane")
    if not parallel:
        return (tuple(task for task in (fixture, ace_cpu, ace_gpu, heart, stable, stable_sfx, stable_open, yue) if task is not None),)
    if ace_gpu is None and heart is None and stable_open is None:
        return (tuple(task for task in (fixture, ace_cpu, stable, stable_sfx) if task is not None),)

    # ACE CPU also takes the host flock in its transient worker. Let the CPU
    # lane skip it while GPU uses that flock and proceed to other CPU work.
    # This admission gate does not replace the host's process-lifetime lock.
    shared_runtime = Lock()

    def guarded(task):
        if task is None:
            return None

        def attempt(stopping):
            if stopping() or not shared_runtime.acquire(blocking=False):
                return False
            try:
                return task(stopping)
            finally:
                shared_runtime.release()

        return attempt

    cpu = tuple(task for task in (fixture, guarded(ace_cpu), stable, stable_sfx) if task is not None)
    gpu = tuple(task for task in (guarded(ace_gpu), guarded(heart), stable_open) if task is not None)
    return cpu, gpu


def _run_worker_lane(tasks, stop):
    while not stop.is_set():
        worked = False
        for task in tasks:
            if stop.is_set():
                break
            worked = task(stop.is_set) or worked
        if not worked:
            stop.wait(.25)


@contextmanager
def running_worker_lanes(lanes, stop):
    """Stop and join all started workers, including on partial startup failure."""
    started = []
    try:
        for index, tasks in enumerate(lanes):
            thread = Thread(target=_run_worker_lane, args=(tasks, stop), name=f"studio-worker-{index}")
            thread.start()
            started.append(thread)
        yield
    finally:
        stop.set()
        for thread in started:
            thread.join()
