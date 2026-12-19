"""Worker execution with bounded retries for explicitly idempotent reads."""
from threading import Thread
from time import sleep


def start(queue, key, work, done, retries=0):
    def worker():
        for attempt in range(retries + 1):
            try:
                value = work()
            except Exception as error:
                if attempt < retries and isinstance(error, OSError) and not isinstance(error, InterruptedError):
                    sleep(.25 * (attempt + 1))
                    continue
                queue.put((key, done, None, error))
            else:
                queue.put((key, done, value, None))
            return

    Thread(target=worker, name=f"PiHarness-{key}", daemon=True).start()
