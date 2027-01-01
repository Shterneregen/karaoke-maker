"""Cancellation scoped to one generation worker, including nested media tools."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import re
import shutil
import signal
import stat
from tempfile import TemporaryDirectory
import subprocess
from threading import Event, Lock, Thread

from karaoke_app.infrastructure.storage import model_environment
from karaoke_app.infrastructure import network


class GenerationCancelled(Exception):
    pass


_current = ContextVar("generation_job", default=None)


class GenerationJob:
    def __init__(self, output):
        self.output = Path(output).resolve()
        self.workspace = None
        self.model_env = None
        self.routes = network.snapshot()
        self.cancelled = Event()
        self._lock = Lock()
        self._finished = False

    def cancel(self):
        with self._lock:
            if self._finished or self.cancelled.is_set():
                return False
            self.cancelled.set()
            return True

    def finish(self):
        with self._lock:
            self._finished = True
            return self.cancelled.is_set()

    @contextmanager
    def scope(self):
        token = _current.set(self)
        try:
            checkpoint()
            self.model_env = model_environment()
            with network.using(self.routes):
                yield
        finally:
            _current.reset(token)


def job_model_environment():
    job = _current.get()
    return job.model_env if job else model_environment()


def checkpoint():
    job = _current.get()
    if job and job.cancelled.is_set():
        raise GenerationCancelled("Generation cancelled.")


def publish(source, destination):
    job = _current.get()
    # A reference generated inside the staging directory is still cancellable.
    if job and destination.parent == job.output:
        with job._lock:
            checkpoint()
            result = source.rename(destination)
            job._finished = True
            return result
    checkpoint()
    return source.rename(destination)


def _lock_marker(stream):
    # The OS releases this lock even when the worker process crashes.
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _signature(folder):
    return f"KaraokeMaker staging v1\n{folder.resolve()}".encode("utf-8")


def clean_interrupted(root, log):
    """Only reclaim a marked, unlocked workspace in its original location."""
    for marker in root.glob(".*/.karaokemaker-job"):
        folder = marker.parent
        if not re.fullmatch(r"\.(karaoke|alternative|retime|pending)-[a-z0-9_]{8}", folder.name):
            continue
        try:
            if folder.resolve() != root.resolve() / folder.name or not marker.is_file() or marker.is_symlink():
                continue
            if getattr(folder.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            signature = _signature(folder)
            with marker.open("r+b") as stream:
                _lock_marker(stream)
                if stream.read(len(signature) + 1) != signature:
                    continue
        except (OSError, RuntimeError):
            continue
        try:
            shutil.rmtree(folder)
            log(f"Removed interrupted job: {folder.name}")
        except OSError as exc:
            log(f"Could not remove interrupted job {folder.name}: {exc}")


@contextmanager
def staging(root, prefix, log):
    checkpoint()
    clean_interrupted(root, log)
    job = _current.get()
    checkpoint()
    with TemporaryDirectory(dir=root, prefix=prefix) as work:
        folder = Path(work)
        marker = folder / ".karaokemaker-job"
        with marker.open("xb") as stream:
            _lock_marker(stream)
            stream.write(_signature(folder))
            stream.flush()
            if job:
                previous, job.workspace = job.workspace, folder
            try:
                yield folder
            finally:
                if job:
                    job.workspace = previous
        marker.unlink()


def scratch_directory():
    job = _current.get()
    return TemporaryDirectory(dir=job.workspace if job else None)


def stop_process_tree(process):
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           creationflags=subprocess.CREATE_NO_WINDOW,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if process.poll() is None:
        process.kill()


@contextmanager
def media_process(cmd, **kwargs):
    """Interrupt even a silent process while the worker blocks reading stdout."""
    checkpoint()
    job = _current.get()
    if job and os.name != "nt":
        kwargs["start_new_session"] = True
    with subprocess.Popen(cmd, **kwargs) as process:
        if not job:
            yield process
            return
        done = Event()

        def watch():
            while not done.wait(.05):
                if job.cancelled.is_set():
                    stop_process_tree(process)
                    return

        watcher = Thread(target=watch, name="media-cancellation", daemon=True)
        watcher.start()
        try:
            yield process
        finally:
            done.set()
            watcher.join()
            if process.poll() is None:
                stop_process_tree(process)
                process.wait()
    checkpoint()


def probe_runtime(cmd, *, check=False, **kwargs):
    with media_process(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs) as process:
        stdout, stderr = process.communicate()
        result = subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)
    if check:
        result.check_returncode()
    return result
