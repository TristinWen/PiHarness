import os
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import listener, runtime


class PortTests(unittest.TestCase):
    def test_busy_or_unavailable_table_requires_socket_check(self):
        with patch.object(listener.os, "name", "nt"), patch.object(listener, "_listeners") as rows:
            rows.side_effect = [[], [(bytes(16), 18080, 5)]]
            self.assertFalse(listener.port_unused(18080))
            rows.side_effect = [[], OSError("changed")]
            self.assertFalse(listener.port_unused(18080))
            rows.side_effect = [[], []]
            with patch("socket.socket") as factory:
                self.assertFalse(runtime.port_open(18080))
                factory.assert_not_called()

    def test_loopback_still_accepts_connections(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            port = sock.getsockname()[1]
            self.assertTrue(runtime.port_open(port))
            if os.name == "nt":
                self.assertEqual(listener._owner(port), os.getpid())

    @unittest.skipUnless(socket.has_dualstack_ipv6(), "needs a dual-stack socket")
    def test_dual_stack_listener_accepts_ipv4_connections(self):
        with socket.create_server(("::", 0), family=socket.AF_INET6, dualstack_ipv6=True) as sock:
            self.assertTrue(runtime.port_open(sock.getsockname()[1]))
