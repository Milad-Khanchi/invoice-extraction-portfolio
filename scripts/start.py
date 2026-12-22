"""Run both local services and terminate their process groups together."""
import os
import signal
import subprocess
import time


def stop(*_):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, stop)
    processes = []
    try:
        for target in ("start-backend", "start-frontend"):
            processes.append(subprocess.Popen(["make", target], start_new_session=True))
        while all(p.poll() is None for p in processes):
            time.sleep(0.25)
        return next(p.returncode for p in processes if p.returncode is not None)
    except KeyboardInterrupt:
        return 0
    finally:
        for p in processes:
            if p.poll() is not None:
                continue
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except PermissionError:
                p.terminate()
        for p in processes:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()


if __name__ == "__main__":
    raise SystemExit(main())
