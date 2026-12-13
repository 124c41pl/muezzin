"""One HTTP server class for the three places muezzin listens: the web panel,
the media server the speakers are told to fetch, and a box's own request handler.

The standard library's HTTP server does something muezzin cannot afford. When it
binds, it asks the operating system for this machine's fully-qualified name and
keeps the answer in `server_name`:

    class HTTPServer(socketserver.TCPServer):
        def server_bind(self):
            socketserver.TCPServer.server_bind(self)
            host, port = self.socket.getsockname()[:2]
            self.server_name = socket.getfqdn(host)      # <- this one

For a machine listening on `0.0.0.0` that question has no good answer, and the
operating system does not say "no" quickly - it waits for name resolution to give
up. Measured on 2026-11-13 on an arm64 macOS runner whose hostname ends in
`.local`: constructing a server there took 35.0 seconds, while the same code on
Linux and on Windows took no measurable time, and `socket.getfqdn()` with no
argument on that machine took 70.0 seconds. A Raspberry Pi on a home network
with a name nothing resolves is the same situation, only permanent.

Nothing muezzin sends depends on that name - it appears in no status line, header
or body - so bind here and fill in the two attributes the standard library would
have set from what the socket already knows.
"""
from __future__ import annotations

import socketserver
from http.server import ThreadingHTTPServer


class LANServer(ThreadingHTTPServer):
    """A threaded HTTP server that never asks DNS who this machine is.

    `server_name` is the address this server is actually listening on, which is
    the honest answer and costs nothing. `server_port` is the port, which matters
    because a server started on port 0 is told its real port by the operating
    system.
    """

    def server_bind(self) -> None:
        # TCPServer, not HTTPServer: this is the part that binds and re-reads the
        # socket address, and it is HTTPServer's extra line after it that asks DNS.
        socketserver.TCPServer.server_bind(self)
        self.server_name = self.server_address[0]
        self.server_port = self.server_address[1]

    def stop_listening(self) -> None:
        """Stop serving and hand the port back.

        Two calls, and both are needed: `shutdown` ends the loop that is accepting
        requests, and only `server_close` gives up the listening socket. A shutdown
        that stops the loop but leaves the socket held keeps the port, so a restart -
        which is what a reload does before it starts the panel again - finds the
        address already taken. Every one of the three listeners closes this way; this
        is the one place that says so.
        """
        self.shutdown()
        self.server_close()


def let_go_of_the_listener(holder) -> None:
    """Stop the listener an owner keeps in `_httpd`, and forget that it had one.

    The panel, the media server, and a box each hold their `LANServer` in `_httpd`, and
    each is told to stop more than once in a normal run: a reload stops the panel before
    starting it again, and a daemon that is shutting down is stopped while nothing is
    running any more. Two things therefore have to happen together every time - close the
    listener the way `LANServer.stop_listening` says, and drop the reference - because an
    owner still holding a server whose socket is gone looks, to the next stop and to the
    next start, exactly like one that is still listening.
    """
    listener = getattr(holder, "_httpd", None)
    if listener is None:
        return
    listener.stop_listening()
    holder._httpd = None
