"""Bind the bridge port, or join whoever already did.

THE ELECTION IS THE PORT ITSELF. There is no hub daemon to start and no
leader-election protocol: the first `mcp_server.py` to bind is the hub, and
every later one connects to it. That was chosen over a standalone hub process
because a daemon adds a lifecycle nobody owns, a new first-run step (CLAUDE.md
states `mcp_server.py` is THE entry point), a new failure mode ("the hub is not
running"), and a race over who starts it -- in exchange for an election the
port already gives away for free.

WHAT THIS CLOSES
----------------
Before this, a second session WALKED to 8766 and bound it. The extension's
sweep stops at the first server that answers, which is 8765, so session two got
a healthy bridge nobody talked to -- and the same trap swallows a panel-driven
agent spawned by the hub, because its child `mcp_server.py` would have done
exactly that. Here the second process does not bind at all, so the sweep
stopping at the first answer becomes CORRECT: that is the hub, and the hub is
where every controller already is.

THE WALK IS STILL NEEDED, for a different reason. Port 8765 may be held by
something that is not a ChromeBridge hub at all. Then neither binding nor
joining works and the next port is the right move, which is why a refused
handshake falls through to the next candidate rather than failing.
"""

from typing import Awaitable, Callable, Optional, Union

from core.bridge.hub_client import HubAttachRefused, HubClient
from core.bridge.server import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_REQUEST_TIMEOUT_SEC,
    PORT_RANGE_SPAN,
    ExtensionBridge,
)
from core.utils.logger import Logger

logger = Logger()

Bridge = Union[ExtensionBridge, HubClient]


async def attach_bridge(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    token: Optional[str] = None,
    request_timeout: float = DEFAULT_REQUEST_TIMEOUT_SEC,
    on_event: Optional[Callable[[dict], Awaitable[None]]] = None,
    span: int = PORT_RANGE_SPAN,
) -> Bridge:
    """Return a hub (we bound a port) or a controller (we joined one).

    `on_event` is registered BEFORE the socket is live, deliberately. A note
    sent in the window between the socket opening and a handler existing is
    dropped with an "unmatched message" warning -- which is the user's own
    words going missing with only a log line to show for it.
    """
    first, last_err = port, None
    for candidate in range(port, port + max(1, span)):
        hub = ExtensionBridge(host=host, port=candidate, token=token,
                              request_timeout=request_timeout)
        if on_event is not None:
            hub.set_event_handler(on_event)
        try:
            await hub.start(span=1)
            return hub
        except OSError as e:
            last_err = e

        # Taken. Is it one of ours?
        client = HubClient(host=host, port=candidate, token=token,
                           request_timeout=request_timeout)
        if on_event is not None:
            client.set_event_handler(on_event)
        try:
            await client.connect()
            return client
        except HubAttachRefused as e:
            last_err = e
            logger.debug(f"port {candidate} is busy but is not a joinable hub ({e}); "
                         "trying the next one")

    raise OSError(
        f"bridge ports {first}-{first + max(1, span) - 1} on {host} are all held by "
        f"something that is neither free nor a ChromeBridge hub we can join "
        f"(last error: {last_err}). Close those processes, or set BRIDGE_PORT in "
        f".env to a different starting port — note the extension probes the same "
        f"{PORT_RANGE_SPAN}-port span, so it must be moved too."
    )
