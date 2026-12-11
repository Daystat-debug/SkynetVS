"""Fence nonblocking enqueue against a new journal owner. No audio under the lock."""


def owned_output(journal, enqueue):
    def send(text):
        # The coordinator already serializes this connection. Handoff on a
        # different connection must serialize with the last ownership check.
        with journal.transaction():
            state = journal.state()
            if state["boot"] != journal.boot or not state["enabled"]:
                raise RuntimeError("retired_output")
            enqueue(journal.boot, state["epoch"], text)
    return send
