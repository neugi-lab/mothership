"""v8 IPC: Windows named-pipe logic (fake Win32 layer, since
this host is POSIX) + POSIX expected_peer_pid / max_attempts /
expiry mitigations. Nothing here proves real Windows; the
status test pins that honesty."""
import os
import pathlib
import tempfile
import threading
import time
import unittest

from mothership_app import connect_ipc

OWN_SID = "S-1-5-21-1000"
OTHER_SID = "S-1-5-21-2000"
PIPE = "\\\\.\\pipe\\mothership-test"


class _PipeState:
    def __init__(self, client_pid, server_pid):
        self.client_pid = client_pid
        self.server_pid = server_pid
        self.connected = threading.Event()
        self.client_connected = False
        self.client_closed = False
        self.server_open = True
        self.disconnected = False
        self.to_server = bytearray()
        self.to_client = bytearray()
        self.lock = threading.Lock()


class FakeWin32:
    """In-memory stand-in for connect_ipc._Win32API."""

    def __init__(self, client_pid=4242, server_pid=777,
                 sids=None):
        self.client_pid = client_pid
        self.server_pid = server_pid
        self.sids = sids or {client_pid: OWN_SID,
                             server_pid: OWN_SID}
        self.pipes = {}
        self.created = []
        self._last_error = 0

    def last_error(self):
        return self._last_error

    def current_user_sid(self):
        return OWN_SID

    def process_user_sid(self, pid):
        if pid not in self.sids:
            raise connect_ipc.ConnectIPCError("no such pid")
        return self.sids[pid]

    def create_named_pipe(self, name, open_mode, pipe_mode,
                          max_instances, sddl):
        self.created.append({
            "name": name, "open_mode": open_mode,
            "pipe_mode": pipe_mode,
            "max_instances": max_instances, "sddl": sddl})
        self.pipes[name] = _PipeState(self.client_pid,
                                      self.server_pid)
        return ("server", name)

    def connect_named_pipe(self, handle):
        state = self.pipes[handle[1]]
        if not state.connected.wait(timeout=10):
            raise connect_ipc.ConnectIPCError("connect hang")

    def disconnect_named_pipe(self, handle):
        state = self.pipes[handle[1]]
        with state.lock:
            state.to_server.clear()
            state.to_client.clear()
            state.client_connected = False
            state.disconnected = True
        state.connected.clear()

    def close_handle(self, handle):
        state = self.pipes.get(handle[1])
        if state is None:
            return
        with state.lock:
            if handle[0] == "server":
                state.server_open = False
            else:
                # The single instance stays busy until the
                # server disconnects it; a second client gets
                # ERROR_PIPE_BUSY meanwhile, as on Windows.
                state.client_closed = True

    def flush(self, handle):
        # Real FlushFileBuffers on a named-pipe server handle
        # does not return until the client has read all data;
        # model that so disconnect cannot discard the reply.
        state = self.pipes[handle[1]]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with state.lock:
                if not state.to_client or state.client_closed:
                    return
            time.sleep(0.005)

    def get_named_pipe_client_process_id(self, handle):
        return self.pipes[handle[1]].client_pid

    def get_named_pipe_server_process_id(self, handle):
        return self.pipes[handle[1]].server_pid

    def wait_named_pipe(self, name, timeout_ms):
        return name in self.pipes

    def create_file_pipe(self, name):
        state = self.pipes.get(name)
        if state is None or not state.server_open:
            self._last_error = connect_ipc.ERROR_FILE_NOT_FOUND
            return None
        with state.lock:
            if state.client_connected:
                self._last_error = connect_ipc.ERROR_PIPE_BUSY
                return None
            state.client_connected = True
            state.client_closed = False
            state.disconnected = False
        state.connected.set()
        self._last_error = 0
        return ("client", name)

    def write_file(self, handle, data):
        state = self.pipes[handle[1]]
        with state.lock:
            buf = (state.to_server if handle[0] == "client"
                   else state.to_client)
            buf.extend(data)
        return len(data)

    def peek_available(self, handle):
        state = self.pipes[handle[1]]
        with state.lock:
            if handle[0] == "server":
                if state.client_closed and not state.to_server:
                    raise connect_ipc.ConnectIPCError(
                        "broken pipe")
                return len(state.to_server)
            if state.disconnected and not state.to_client:
                raise connect_ipc.ConnectIPCError(
                    "broken pipe")
            return len(state.to_client)

    def read_file(self, handle, count):
        state = self.pipes[handle[1]]
        with state.lock:
            buf = (state.to_server if handle[0] == "server"
                   else state.to_client)
            chunk = bytes(buf[:count])
            del buf[:count]
        return chunk


def _win_server(api, exchange, **kw):
    server = connect_ipc.ConnectIPCServer(
        exchange=exchange, pipe_name=PIPE,
        _win32_api=api, **kw)
    server.start()
    return server


class StatusHonestyTests(unittest.TestCase):
    def test_windows_code_present_not_proven(self):
        status = connect_ipc.ipc_status()
        self.assertTrue(status["windows_named_pipe_code"])
        self.assertFalse(status["windows_named_pipe_proven"])
        self.assertFalse(status["windows_named_pipe"])
        self.assertIn("not proven", status["residual"])
        self.assertIn("same-uid", status["residual"])


class SddlAndFlagTests(unittest.TestCase):
    def test_sddl_grants_only_current_user(self):
        sddl = connect_ipc._sddl_for_user_sid(OWN_SID)
        self.assertEqual(sddl, "D:P(A;;GA;;;%s)" % OWN_SID)
        self.assertNotIn("WD", sddl)  # Everyone
        self.assertNotIn("AU", sddl)  # Authenticated Users

    def test_sddl_rejects_injection(self):
        for bad in ("S-1-5-21-1);(A;;GA;;;WD", "WD", "",
                    "S-1-5-21-1 ", None, 42):
            with self.assertRaises(
                    connect_ipc.ConnectIPCError):
                connect_ipc._sddl_for_user_sid(bad)

    def test_pipe_flags_reject_remote_and_squatting(self):
        self.assertTrue(
            connect_ipc._pipe_mode()
            & connect_ipc.PIPE_REJECT_REMOTE_CLIENTS)
        self.assertEqual(connect_ipc.PIPE_REJECT_REMOTE_CLIENTS,
                         0x00000008)
        self.assertTrue(
            connect_ipc._pipe_open_mode()
            & connect_ipc.FILE_FLAG_FIRST_PIPE_INSTANCE)
        self.assertTrue(
            connect_ipc._pipe_open_mode()
            & connect_ipc.PIPE_ACCESS_DUPLEX)

    def test_pipe_name_validation(self):
        self.assertEqual(
            connect_ipc._validate_pipe_name(PIPE), PIPE)
        for bad in ("\\\\evilhost\\pipe\\x", "mothership",
                    "\\\\.\\pipe\\a\\b", "\\\\.\\pipe\\",
                    "\\\\.\\pipe\\a b", None):
            with self.assertRaises(
                    connect_ipc.ConnectIPCError):
                connect_ipc._validate_pipe_name(bad)
        auto = connect_ipc._auto_pipe_name()
        self.assertEqual(
            connect_ipc._validate_pipe_name(auto), auto)
        self.assertNotEqual(auto,
                            connect_ipc._auto_pipe_name())


class WindowsFakeExchangeTests(unittest.TestCase):
    def test_exchange_and_creation_arguments(self):
        api = FakeWin32()
        server = _win_server(
            api, lambda code: "tok" if code == "abc" else None)
        try:
            self.assertEqual(
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", _win32_api=api), "tok")
            self.assertIsNone(
                connect_ipc.exchange_via_ipc(
                    PIPE, "no", _win32_api=api))
        finally:
            server.stop()
        self.assertEqual(len(api.created), 1)
        made = api.created[0]
        self.assertEqual(made["max_instances"], 1)
        self.assertEqual(
            made["sddl"], "D:P(A;;GA;;;%s)" % OWN_SID)
        self.assertTrue(
            made["pipe_mode"]
            & connect_ipc.PIPE_REJECT_REMOTE_CLIENTS)
        self.assertTrue(
            made["open_mode"]
            & connect_ipc.FILE_FLAG_FIRST_PIPE_INSTANCE)

    def test_other_user_client_rejected_before_exchange(self):
        calls = []
        api = FakeWin32(sids={4242: OTHER_SID, 777: OWN_SID})
        server = _win_server(
            api, lambda code: calls.append(code) or "tok")
        try:
            self.assertIsNone(
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", _win32_api=api))
        finally:
            server.stop()
        self.assertEqual(calls, [])

    def test_expected_peer_pid_mismatch_rejected(self):
        calls = []
        api = FakeWin32(client_pid=4242)
        server = _win_server(
            api, lambda code: calls.append(code) or "tok",
            expected_peer_pid=9999)
        try:
            self.assertIsNone(
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", _win32_api=api))
        finally:
            server.stop()
        self.assertEqual(calls, [])

    def test_expected_peer_pid_match_accepted(self):
        api = FakeWin32(client_pid=4242)
        server = _win_server(api, lambda code: "tok",
                             expected_peer_pid=4242)
        try:
            self.assertEqual(
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", _win32_api=api), "tok")
        finally:
            server.stop()

    def test_client_refuses_other_user_server(self):
        api = FakeWin32(sids={4242: OWN_SID, 777: OTHER_SID})
        server = _win_server(api, lambda code: "tok")
        server._read_timeout = 0.5
        try:
            with self.assertRaises(
                    connect_ipc.ConnectIPCError):
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", timeout=2, _win32_api=api)
        finally:
            server.stop()

    def test_max_attempts_one_shot_withdraws_pipe(self):
        api = FakeWin32()
        server = _win_server(api, lambda code: "tok",
                             max_attempts=1)
        try:
            self.assertEqual(
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", _win32_api=api), "tok")
            with self.assertRaises(
                    connect_ipc.ConnectIPCError):
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", timeout=0.5, _win32_api=api)
            self.assertEqual(server.attempts_used, 1)
        finally:
            server.stop()

    def test_expiry_rejects_late_client(self):
        calls = []
        api = FakeWin32()
        server = _win_server(
            api, lambda code: calls.append(code) or "tok",
            expiry_seconds=0.2)
        try:
            time.sleep(0.35)
            self.assertIsNone(
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", timeout=2, _win32_api=api))
        finally:
            server.stop()
        self.assertEqual(calls, [])

    def test_stalled_client_times_out_and_server_survives(self):
        api = FakeWin32()
        server = _win_server(
            api, lambda code: "tok" if code == "abc" else None)
        server._read_timeout = 0.3
        try:
            raw = api.create_file_pipe(PIPE)
            self.assertIsNotNone(raw)
            # Send nothing; server must reply ok=false, then
            # serve the next real client.
            deadline = time.monotonic() + 3
            data = b""
            while b"\n" not in data:
                self.assertLess(time.monotonic(), deadline)
                if api.peek_available(raw):
                    data += api.read_file(raw, 4096)
                else:
                    time.sleep(0.01)
            self.assertIn(b'"ok":false', data)
            api.close_handle(raw)
            self.assertEqual(
                connect_ipc.exchange_via_ipc(
                    PIPE, "abc", _win32_api=api), "tok")
        finally:
            server.stop()


class LimitValidationTests(unittest.TestCase):
    def test_bad_limits_rejected(self):
        for kw in ({"expected_peer_pid": 0},
                   {"expected_peer_pid": -1},
                   {"expected_peer_pid": True},
                   {"max_attempts": 0},
                   {"max_attempts": 1.5},
                   {"expiry_seconds": 0},
                   {"expiry_seconds": -1}):
            with self.assertRaises(ValueError):
                connect_ipc.ConnectIPCServer(
                    exchange=lambda code: None,
                    pipe_name=PIPE, _win32_api=FakeWin32(),
                    **kw)


class PeerAllowedTests(unittest.TestCase):
    def test_matrix(self):
        allowed = connect_ipc._peer_allowed
        self.assertTrue(allowed((10, 1000), 1000, None))
        self.assertFalse(allowed((10, 1001), 1000, None))
        self.assertTrue(allowed((10, 1000), 1000, 10))
        self.assertFalse(allowed((11, 1000), 1000, 10))
        # Unverifiable peer: ok only without a pinned PID.
        self.assertTrue(allowed(None, 1000, None))
        self.assertFalse(allowed(None, 1000, 10))


@unittest.skipUnless(os.name == "posix", "POSIX IPC")
class PosixMitigationTests(unittest.TestCase):
    def _server(self, td, **kw):
        server = connect_ipc.ConnectIPCServer(
            td, lambda code: "tok" if code == "abc" else None,
            **kw)
        return server, server.start()

    def test_expected_peer_pid_match_and_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            server, path = self._server(
                td, expected_peer_pid=os.getpid())
            try:
                self.assertEqual(
                    connect_ipc.exchange_via_ipc(path, "abc"),
                    "tok")
            finally:
                server.stop()
        # Loop: rejection closes the socket, the client
        # must return None, never BrokenPipe (race seen
        # under parallel suite load, 23 Dec 2026).
        for _ in range(10):
            with tempfile.TemporaryDirectory() as td:
                server, path = self._server(
                    td, expected_peer_pid=os.getpid() + 1)
                try:
                    self.assertIsNone(
                        connect_ipc.exchange_via_ipc(
                            path, "abc"))
                finally:
                    server.stop()

    def test_max_attempts_one_shot(self):
        with tempfile.TemporaryDirectory() as td:
            server, path = self._server(td, max_attempts=1)
            try:
                self.assertEqual(
                    connect_ipc.exchange_via_ipc(path, "abc"),
                    "tok")
                with self.assertRaises(OSError):
                    connect_ipc.exchange_via_ipc(path, "abc")
                # Socket cleanup is async in the server
                # thread; poll briefly instead of racing it
                # under full-suite load (flaky 23 Dec).
                for _ in range(50):
                    if not pathlib.Path(path).exists():
                        break
                    time.sleep(0.04)
                self.assertFalse(pathlib.Path(path).exists())
            finally:
                server.stop()

    def test_wrong_codes_burn_attempts(self):
        with tempfile.TemporaryDirectory() as td:
            server, path = self._server(td, max_attempts=2)
            try:
                self.assertIsNone(
                    connect_ipc.exchange_via_ipc(path, "no"))
                self.assertIsNone(
                    connect_ipc.exchange_via_ipc(path, "no"))
                with self.assertRaises(OSError):
                    connect_ipc.exchange_via_ipc(path, "abc")
                self.assertEqual(server.attempts_used, 2)
            finally:
                server.stop()

    def test_expiry_withdraws_socket(self):
        with tempfile.TemporaryDirectory() as td:
            server, path = self._server(td,
                                        expiry_seconds=0.3)
            try:
                self.assertEqual(
                    connect_ipc.exchange_via_ipc(path, "abc"),
                    "tok")
                time.sleep(0.6)
                with self.assertRaises(OSError):
                    connect_ipc.exchange_via_ipc(path, "abc")
                # Socket cleanup is async in the server
                # thread; poll briefly instead of racing it
                # under full-suite load (flaky 23 Dec).
                for _ in range(50):
                    if not pathlib.Path(path).exists():
                        break
                    time.sleep(0.04)
                self.assertFalse(pathlib.Path(path).exists())
            finally:
                server.stop()

    def test_exchange_exception_replies_false_and_survives(self):
        def boom(code):
            if code == "boom":
                raise RuntimeError("secret internals")
            return "tok"

        with tempfile.TemporaryDirectory() as td:
            server = connect_ipc.ConnectIPCServer(td, boom)
            path = server.start()
            try:
                self.assertIsNone(
                    connect_ipc.exchange_via_ipc(path, "boom"))
                self.assertEqual(
                    connect_ipc.exchange_via_ipc(path, "abc"),
                    "tok")
            finally:
                server.stop()


if __name__ == "__main__":
    unittest.main()
