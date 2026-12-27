"""Locks that end with their process, and running a command so that a stop signal ends everything it started. Used by hf.py."""
import os
import signal
import sys
import threading
import time

from uppercut_subprocess_runner import run


def say(text):
    print(f"hf.py: {text}", file=sys.stderr, flush=True)


class Lock:
    """A file held for as long as this process lives. The system lets go of it however the process ends."""

    def __init__(self, path):
        self.path = path
        self.file = None

    def take(self, patience=0):
        """True when the lock is ours. A held() probe owns it for an instant, so its real owner passes some patience."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        until = time.monotonic() + patience
        while not self._try():
            if time.monotonic() >= until:
                return False
            time.sleep(0.02)
        return True

    def _try(self):
        f = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self.file = f
        return True

    def release(self):
        if self.file:
            self.file.close()
            self.file = None
        try:
            os.remove(self.path)
        except OSError:
            pass


def held(path):
    if not path or not os.path.exists(path):
        return False
    probe = Lock(path)
    if probe.take():
        probe.file.close()
        return False
    return True


def run_child(cmd, env, cwd=None, stdout=None):
    """Run cmd to its end, passing its output on (stdout to a file object, when given). A stop signal to this process ends
    the command and every browser it started first, and the exit code is then 130."""
    stop = threading.Event()
    handlers = {}
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
        if hasattr(signal, name):
            handlers[name] = signal.signal(getattr(signal, name), lambda *_: stop.set())

    def pass_on(name, chunk):
        stream = stdout if name == "stdout" and stdout else getattr(sys, name)
        raw = getattr(stream, "buffer", stream)
        try:
            raw.write(chunk)
        except TypeError:  # a stand-in that takes text only
            raw.write(chunk.decode("utf-8", "replace"))
        raw.flush()
    try:
        done = run(cmd, cwd=cwd, env=env, cancel=stop, on_output=pass_on, max_output=1, stop_on_output_limit=False)
    finally:
        for name, handler in handlers.items():
            signal.signal(getattr(signal, name), handler)
    if done.stop_reason == "spawn-failed":
        raise SystemExit(f"hf.py: {cmd[0]} could not be started: {done.error}")
    return 130 if done.cancelled else done.exit_code


def ask_to_stop(pid):
    """Send a process that runs run_child the signal it ends its command on. On Windows there is none: end the tree."""
    if os.name == "nt":
        from uppercut_subprocess_runner import kill_tree
        kill_tree(pid)
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
