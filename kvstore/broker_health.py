"""Serve the broker's private health probe without exposing Kafka to monitoring."""

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socket import create_connection


class BrokerHealth(BaseHTTPRequestHandler):
    target = ("127.0.0.1", 9092)

    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        try:
            with create_connection(self.target, timeout=1):
                status = 200
        except OSError:
            status = 503
        self.send_response(status)
        self.end_headers()

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    host, port = os.getenv("KAFKA_HEALTH_TARGET", "127.0.0.1:9092").rsplit(":", 1)
    BrokerHealth.target = (host, int(port))
    with ThreadingHTTPServer(("0.0.0.0", int(os.getenv("BROKER_HEALTH_PORT", "9183"))), BrokerHealth) as server:
        server.serve_forever()
