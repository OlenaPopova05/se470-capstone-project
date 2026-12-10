"""Serve the broker's private health probe without exposing Kafka to monitoring."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socket import create_connection


class BrokerHealth(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        try:
            with create_connection(("127.0.0.1", 9092), timeout=1):
                status = 200
        except OSError:
            status = 503
        self.send_response(status)
        self.end_headers()

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 9183), BrokerHealth) as server:
        server.serve_forever()
