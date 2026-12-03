"""Single-owner, bounded-queue SQLite writer."""
from concurrent.futures import Future
from queue import Queue
from threading import Thread


class SQLiteWriter:
    def __init__(self, repository, *, queue_size=8):
        if queue_size < 1:
            raise ValueError("queue_size must be positive")
        self.repository = repository
        self._queue = Queue(maxsize=queue_size)
        self._closed = False
        self._thread = Thread(target=self._run, name="sector-index-sqlite-writer", daemon=True)
        self._thread.start()

    def _run(self):
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                future, method, args, kwargs = item
                if future.set_running_or_notify_cancel():
                    try:
                        future.set_result(getattr(self.repository, method)(*args, **kwargs))
                    except BaseException as exc:
                        future.set_exception(exc)
            finally:
                self._queue.task_done()

    def submit(self, method, *args, **kwargs):
        if self._closed:
            raise RuntimeError("SQLiteWriter is closed")
        future = Future()
        self._queue.put((future, method, args, kwargs))
        return future.result()

    def close(self):
        if not self._closed:
            self._closed = True
            self._queue.put(None)
            self._queue.join()
            self._thread.join()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
