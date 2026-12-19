"""A minimal Server-Sent Events reader for tests: a background thread parses the stream into
a queue, so tests can wait for the next event with a timeout (or prove nothing arrived)."""

import contextlib
import json
import queue
import socket
import threading
from typing import Any

import httpx

END: dict[str, Any] = {"end": True}


class EventStream:
    def __init__(
        self, client: httpx.Client, url: str, headers: dict[str, str] | None = None
    ) -> None:
        self._context = client.stream("GET", url, headers=headers or {})
        self.response = self._context.__enter__()
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue()
        if self.response.status_code == 200:
            threading.Thread(target=self._read, daemon=True).start()
        else:
            self.response.read()

    def _read(self) -> None:
        fields: dict[str, Any] = {}
        try:
            for line in self.response.iter_lines():
                if line == "":
                    if fields:
                        if "data" in fields:
                            fields["data"] = json.loads(fields["data"])
                        self._queue.put(fields)
                        fields = {}
                elif line.startswith(":"):
                    self._queue.put({"comment": line[1:].strip()})
                else:
                    name, _, value = line.partition(":")
                    fields[name] = value.removeprefix(" ")
        except (httpx.HTTPError, RuntimeError, ValueError):
            pass
        finally:
            self._queue.put(END)

    def next(self, timeout: float = 5.0, comments: bool = False) -> dict[str, Any]:
        """The next event (or comment, if asked); END when the stream closed."""
        while True:
            try:
                item = self._queue.get(timeout=timeout)
            except queue.Empty:
                raise AssertionError(f"no event within {timeout}s") from None
            if "comment" in item and not comments:
                continue
            return item

    def nothing_within(self, seconds: float) -> bool:
        try:
            item = self._queue.get(timeout=seconds)
        except queue.Empty:
            return True
        self._queue.put(item)
        return "comment" in item

    def close(self) -> None:
        """Really hang up. Closing the response from this thread does not interrupt the reader
        thread's blocked read, so the connection would stay open until the server next wrote;
        shutting the socket down does, as a browser closing the tab would."""
        network = self.response.extensions.get("network_stream")
        sock = network.get_extra_info("socket") if network is not None else None
        if sock is not None:
            with contextlib.suppress(OSError):  # already closed by the server
                sock.shutdown(socket.SHUT_RDWR)
        self._context.__exit__(None, None, None)

    def __enter__(self) -> "EventStream":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
