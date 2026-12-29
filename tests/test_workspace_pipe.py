"""Windows desktop IPC must not block a worker's first native import."""

import subprocess
import sys
from queue import Queue
from threading import Thread

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop pipe")
def test_native_import_with_idle_pipe_and_partial_command():
    # A separate process ensures a cold import and an actual Windows stdin pipe.
    code = """
import sys
from queue import Queue
from threading import Thread
from types import SimpleNamespace
from brain.workspace import Workspace

assert 'numpy' not in sys.modules
inbox = Queue()
Workspace.connect(SimpleNamespace(inbox=inbox))
assert inbox.get(timeout=5) == ('first', {})
assert inbox.get(timeout=5) == ('second', {})
def load():
    import numpy
    print('loaded', flush=True)
thread = Thread(target=load)
thread.start()
thread.join()
assert inbox.get(timeout=5) == ('third', {})
assert inbox.get(timeout=5) is None
"""
    with subprocess.Popen(
        [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as process:
        try:
            process.stdin.write(
                b'{"action":"first","data":{}}\n{"action":"second","data":{}}\n{"act'
            )
            process.stdin.flush()
            # Keep the pipe open without writing again until the import returns.
            ready = Queue()
            Thread(
                target=lambda: ready.put(process.stdout.readline()), daemon=True
            ).start()
            assert ready.get(timeout=10).strip() == b"loaded"
            process.stdin.write(b'ion":"third","data":{}}\n')
            process.stdin.close()
            assert process.wait(timeout=10) == 0
        finally:
            if process.poll() is None:
                process.kill()
