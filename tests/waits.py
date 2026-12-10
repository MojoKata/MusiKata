"""How long a test waits for what it waits on before it fails (docs/process/testing.md, "Wait for
the event, never for a set time"): one generous ceiling, which a test that passes never reaches. A
wait on a condition returns the moment it holds, so the ceiling costs a passing run nothing, and a
false failure on a busy machine costs far more than a slow pass. Speed isn't checked through these.

    qtbot.waitUntil(lambda: ..., timeout=WAIT)     Qt's waits take milliseconds
    assert started.wait(WAIT_S)                    threading's, futures' and the like, seconds
    subprocess.run(..., timeout=PROCESS_S)         a process of its own: Python and Qt start in it
"""

WAIT = 30_000  # ms
WAIT_S = WAIT / 1000  # the same, in seconds
PROCESS_S = 120  # seconds: a program started and run to its end, beside busy workers
