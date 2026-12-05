"""Process-level local caller header for wrapper-managed Python services (loaded via PYTHONPATH by the routing file).

Adds X-Intel-Caller (this group's local caller token) to requests sent to THIS group's local listener only, for urllib, requests
(urllib3) and httpx. Nothing is added to any other host, so hosted requests never carry it. The router checks the header and strips
it before any forwarding. Without TJRHQ_LOCAL_PORT and TJRHQ_LOCAL_CALLER this module does nothing.
"""
import os

_PORT = os.environ.get("TJRHQ_LOCAL_PORT", "")
_TOKEN = os.environ.get("TJRHQ_LOCAL_CALLER", "")
if _PORT.isdigit() and _TOKEN:
    import http.client

    _port = int(_PORT)
    _orig_endheaders = http.client.HTTPConnection.endheaders

    def _endheaders(self, message_body=None, *args, **kwargs):
        if self.host == "127.0.0.1" and self.port == _port:
            self.putheader("X-Intel-Caller", _TOKEN)
        return _orig_endheaders(self, message_body, *args, **kwargs)

    http.client.HTTPConnection.endheaders = _endheaders
    try:  # httpx (supabase-py and most newer clients) uses its own transport
        import httpx

        _orig_send = httpx.Client.send

        def _send(self, request, *args, **kwargs):
            if request.url.host == "127.0.0.1" and request.url.port == _port:
                request.headers["X-Intel-Caller"] = _TOKEN
            return _orig_send(self, request, *args, **kwargs)

        httpx.Client.send = _send
    except ImportError:
        pass
