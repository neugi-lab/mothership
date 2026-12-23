"""Protected local IPC for connect-code handoff (R3).

POSIX: Unix domain socket in a private 0700 directory, socket
0600, peer UID checked with SO_PEERCRED where available. The
code never travels in argv, a terminal, or a browser profile.

Windows: named pipe via ctypes. The pipe is created with a
protected DACL granting access only to the current user's SID
(SDDL), PIPE_REJECT_REMOTE_CLIENTS, and
FILE_FLAG_FIRST_PIPE_INSTANCE (a squatter cannot pre-create the
name). After a client connects, the server resolves the client
PID with GetNamedPipeClientProcessId and verifies that the
client process token's user SID equals the current user's SID;
the client symmetrically verifies the server process SID via
GetNamedPipeServerProcessId. This code is present and unit
tested against a fake Win32 layer, but it has NOT been proven
on real Windows in this build; ipc_status() says so honestly.

Same-UID processes can still connect to a same-UID socket/pipe,
so this closes argv/profile exposure, not the fundamental
same-UID boundary. Callers that know the peer process can pin
``expected_peer_pid``; ``max_attempts`` (1 = one-shot) and
``expiry_seconds`` bound code-guessing and replay windows on
both transports. Every accepted connection burns an attempt,
including rejected peers and malformed requests.
"""
import json
import os
import pathlib
import re
import secrets
import socket
import struct
import threading
import time

__all__ = ["ConnectIPCError", "ConnectIPCServer",
           "exchange_via_ipc", "ipc_status"]

_MAX_MESSAGE = 4096
_READ_TIMEOUT = 5.0

# Win32 constants (values from the Windows SDK headers).
PIPE_ACCESS_DUPLEX = 0x00000003
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
PIPE_TYPE_BYTE = 0x00000000
PIPE_READMODE_BYTE = 0x00000000
PIPE_WAIT = 0x00000000
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_SDDL_REVISION_1 = 1
ERROR_FILE_NOT_FOUND = 2
ERROR_BROKEN_PIPE = 109
ERROR_PIPE_BUSY = 231
ERROR_PIPE_CONNECTED = 535

_SID_RE = re.compile(r"^S-\d+(-\d+)+$")
_PIPE_NAME_RE = re.compile(
    r"^\\\\\.\\pipe\\[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class ConnectIPCError(RuntimeError):
    pass


def ipc_status():
    return {
        "posix_unix_socket": os.name == "posix",
        "peer_credential_check": bool(
            os.name == "posix"
            and hasattr(socket, "SO_PEERCRED")),
        # Proven/active claim only: stays False until the pipe
        # path is exercised on real Windows.
        "windows_named_pipe": False,
        "windows_named_pipe_code": True,
        "windows_named_pipe_proven": False,
        "windows_client_sid_check_code": True,
        "expected_peer_pid_supported": True,
        "max_attempts_supported": True,
        "expiry_supported": True,
        "closes": "argv/terminal/browser-profile exposure",
        "residual": "same-uid process can still connect "
                    "unless expected_peer_pid is pinned; "
                    "Windows named-pipe code present but "
                    "not proven on real Windows",
    }


def _validate_limits(expected_peer_pid, max_attempts,
                     expiry_seconds):
    if expected_peer_pid is not None and (
            not isinstance(expected_peer_pid, int)
            or isinstance(expected_peer_pid, bool)
            or expected_peer_pid <= 0):
        raise ValueError(
            "expected_peer_pid must be a positive int")
    if max_attempts is not None and (
            not isinstance(max_attempts, int)
            or isinstance(max_attempts, bool)
            or max_attempts < 1):
        raise ValueError("max_attempts must be an int >= 1")
    if expiry_seconds is not None and expiry_seconds <= 0:
        raise ValueError("expiry_seconds must be > 0")


def _sddl_for_user_sid(sid):
    """Protected DACL: generic-all for exactly this user SID.

    The SID is validated strictly so it can never break out of
    the ACE and inject extra grants (e.g. Everyone/WD).
    """
    if not isinstance(sid, str) or not _SID_RE.match(sid):
        raise ConnectIPCError("refusing malformed user SID")
    return "D:P(A;;GA;;;%s)" % sid


def _pipe_open_mode():
    return PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE


def _pipe_mode():
    return (PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT
            | PIPE_REJECT_REMOTE_CLIENTS)


def _validate_pipe_name(name):
    if not isinstance(name, str) or not _PIPE_NAME_RE.match(
            name):
        raise ConnectIPCError(
            "pipe name must be a local \\\\.\\pipe\\<name> "
            "with a simple name; remote pipes are refused")
    return name


def _auto_pipe_name():
    return "\\\\.\\pipe\\mothership-connect-%d-%s" % (
        os.getpid(), secrets.token_hex(8))


def _peer_allowed(creds, own_uid, expected_peer_pid):
    """creds is (pid, uid) or None when unverifiable.

    An explicit expected_peer_pid fails closed when the peer
    cannot be verified; without one, the historical UID-only
    behaviour is kept (uid check skipped where SO_PEERCRED is
    unavailable, e.g. macOS).
    """
    if creds is None:
        return expected_peer_pid is None
    pid, uid = creds
    if uid != own_uid:
        return False
    if (expected_peer_pid is not None
            and pid != expected_peer_pid):
        return False
    return True


class _Win32API:
    """Real Win32 layer via ctypes (Windows only).

    Kept behind a small method surface so the server/client
    logic above it can be unit tested with a fake on POSIX.
    Every failure raises ConnectIPCError (fail closed), except
    create_file_pipe, which returns None and records
    last_error() so the client can retry on ERROR_PIPE_BUSY.
    """

    def __init__(self):
        if os.name != "nt":
            raise ConnectIPCError(
                "Win32 named pipes require Windows")
        import ctypes
        import ctypes.wintypes as wt
        self._ctypes = ctypes
        kernel32 = ctypes.WinDLL("kernel32",
                                 use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32",
                                 use_last_error=True)
        self._k = kernel32
        self._a = advapi32
        self._wt = wt
        self._last_error = 0
        handle = wt.HANDLE
        dword = wt.DWORD
        pdword = ctypes.POINTER(dword)
        lpvoid = ctypes.c_void_p
        prototypes = [
            (kernel32, "CreateNamedPipeW",
             [wt.LPCWSTR, dword, dword, dword, dword, dword,
              dword, lpvoid], handle),
            (kernel32, "ConnectNamedPipe",
             [handle, lpvoid], wt.BOOL),
            (kernel32, "DisconnectNamedPipe",
             [handle], wt.BOOL),
            (kernel32, "GetNamedPipeClientProcessId",
             [handle, pdword], wt.BOOL),
            (kernel32, "GetNamedPipeServerProcessId",
             [handle, pdword], wt.BOOL),
            (kernel32, "CreateFileW",
             [wt.LPCWSTR, dword, dword, lpvoid, dword, dword,
              handle], handle),
            (kernel32, "WaitNamedPipeW",
             [wt.LPCWSTR, dword], wt.BOOL),
            (kernel32, "ReadFile",
             [handle, lpvoid, dword, pdword, lpvoid], wt.BOOL),
            (kernel32, "WriteFile",
             [handle, lpvoid, dword, pdword, lpvoid], wt.BOOL),
            (kernel32, "PeekNamedPipe",
             [handle, lpvoid, dword, pdword, pdword, pdword],
             wt.BOOL),
            (kernel32, "FlushFileBuffers", [handle], wt.BOOL),
            (kernel32, "CloseHandle", [handle], wt.BOOL),
            (kernel32, "GetCurrentProcess", [], handle),
            (kernel32, "OpenProcess",
             [dword, wt.BOOL, dword], handle),
            (kernel32, "LocalFree", [lpvoid], lpvoid),
            (advapi32, "OpenProcessToken",
             [handle, dword, ctypes.POINTER(handle)],
             wt.BOOL),
            (advapi32, "GetTokenInformation",
             [handle, dword, lpvoid, dword, pdword], wt.BOOL),
            (advapi32, "ConvertSidToStringSidW",
             [lpvoid, ctypes.POINTER(wt.LPWSTR)], wt.BOOL),
            (advapi32,
             "ConvertStringSecurityDescriptorTo"
             "SecurityDescriptorW",
             [wt.LPCWSTR, dword, ctypes.POINTER(lpvoid),
              pdword], wt.BOOL),
        ]
        for dll, name, argtypes, restype in prototypes:
            func = getattr(dll, name)
            func.argtypes = argtypes
            func.restype = restype

    # -- helpers -------------------------------------------------
    def _fail(self, what):
        err = self._ctypes.get_last_error()
        raise ConnectIPCError("%s failed (Win32 error %d)"
                              % (what, err))

    def _invalid(self, handle):
        return handle in (None, 0,
                          self._ctypes.c_void_p(-1).value)

    def last_error(self):
        return self._last_error

    # -- identity ------------------------------------------------
    def _token_user_sid(self, token):
        ctypes = self._ctypes
        needed = self._wt.DWORD(0)
        self._a.GetTokenInformation(
            token, _TOKEN_USER, None, 0,
            ctypes.byref(needed))
        if needed.value == 0:
            self._fail("GetTokenInformation(size)")
        buf = ctypes.create_string_buffer(needed.value)
        if not self._a.GetTokenInformation(
                token, _TOKEN_USER, buf, needed.value,
                ctypes.byref(needed)):
            self._fail("GetTokenInformation")
        # TOKEN_USER.User.Sid is the first field.
        sid_ptr = ctypes.cast(
            buf, ctypes.POINTER(ctypes.c_void_p))[0]
        text = self._wt.LPWSTR()
        if not self._a.ConvertSidToStringSidW(
                sid_ptr, ctypes.byref(text)):
            self._fail("ConvertSidToStringSidW")
        try:
            return text.value
        finally:
            self._k.LocalFree(
                ctypes.cast(text, ctypes.c_void_p))

    def current_user_sid(self):
        ctypes = self._ctypes
        token = self._wt.HANDLE()
        if not self._a.OpenProcessToken(
                self._k.GetCurrentProcess(), TOKEN_QUERY,
                ctypes.byref(token)):
            self._fail("OpenProcessToken(current)")
        try:
            return self._token_user_sid(token)
        finally:
            self._k.CloseHandle(token)

    def process_user_sid(self, pid):
        ctypes = self._ctypes
        proc = self._k.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if self._invalid(proc):
            self._fail("OpenProcess(%d)" % pid)
        try:
            token = self._wt.HANDLE()
            if not self._a.OpenProcessToken(
                    proc, TOKEN_QUERY, ctypes.byref(token)):
                self._fail("OpenProcessToken(%d)" % pid)
            try:
                return self._token_user_sid(token)
            finally:
                self._k.CloseHandle(token)
        finally:
            self._k.CloseHandle(proc)

    # -- pipe lifecycle ------------------------------------------
    def create_named_pipe(self, name, open_mode, pipe_mode,
                          max_instances, sddl):
        ctypes = self._ctypes

        class SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("nLength", self._wt.DWORD),
                        ("lpSecurityDescriptor",
                         ctypes.c_void_p),
                        ("bInheritHandle", self._wt.BOOL)]

        descriptor = ctypes.c_void_p()
        convert = getattr(
            self._a,
            "ConvertStringSecurityDescriptorTo"
            "SecurityDescriptorW")
        if not convert(sddl, _SDDL_REVISION_1,
                       ctypes.byref(descriptor), None):
            self._fail("ConvertStringSecurityDescriptor")
        try:
            attrs = SECURITY_ATTRIBUTES(
                ctypes.sizeof(SECURITY_ATTRIBUTES),
                descriptor, False)
            handle = self._k.CreateNamedPipeW(
                name, open_mode, pipe_mode, max_instances,
                _MAX_MESSAGE, _MAX_MESSAGE, 5000,
                ctypes.byref(attrs))
            if self._invalid(handle):
                self._fail("CreateNamedPipeW")
            return handle
        finally:
            # CreateNamedPipe copies the descriptor.
            self._k.LocalFree(descriptor)

    def connect_named_pipe(self, handle):
        if self._k.ConnectNamedPipe(handle, None):
            return
        if (self._ctypes.get_last_error()
                == ERROR_PIPE_CONNECTED):
            return
        self._fail("ConnectNamedPipe")

    def disconnect_named_pipe(self, handle):
        self._k.DisconnectNamedPipe(handle)

    def close_handle(self, handle):
        if not self._invalid(handle):
            self._k.CloseHandle(handle)

    def flush(self, handle):
        self._k.FlushFileBuffers(handle)

    def _pipe_peer_pid(self, handle, server_side):
        pid = self._wt.DWORD(0)
        func = (self._k.GetNamedPipeClientProcessId
                if server_side
                else self._k.GetNamedPipeServerProcessId)
        if not func(handle, self._ctypes.byref(pid)):
            self._fail("GetNamedPipe*ProcessId")
        return pid.value

    def get_named_pipe_client_process_id(self, handle):
        return self._pipe_peer_pid(handle, True)

    def get_named_pipe_server_process_id(self, handle):
        return self._pipe_peer_pid(handle, False)

    # -- client --------------------------------------------------
    def wait_named_pipe(self, name, timeout_ms):
        return bool(self._k.WaitNamedPipeW(
            name, max(1, int(timeout_ms))))

    def create_file_pipe(self, name):
        handle = self._k.CreateFileW(
            name, GENERIC_READ | GENERIC_WRITE, 0, None,
            OPEN_EXISTING, 0, None)
        if self._invalid(handle):
            self._last_error = self._ctypes.get_last_error()
            return None
        self._last_error = 0
        return handle

    # -- I/O -----------------------------------------------------
    def write_file(self, handle, data):
        written = self._wt.DWORD(0)
        buf = self._ctypes.create_string_buffer(data,
                                                len(data))
        if not self._k.WriteFile(
                handle, buf, len(data),
                self._ctypes.byref(written), None):
            self._fail("WriteFile")
        return written.value

    def peek_available(self, handle):
        avail = self._wt.DWORD(0)
        if not self._k.PeekNamedPipe(
                handle, None, 0, None,
                self._ctypes.byref(avail), None):
            self._fail("PeekNamedPipe")
        return avail.value

    def read_file(self, handle, count):
        buf = self._ctypes.create_string_buffer(count)
        read = self._wt.DWORD(0)
        if not self._k.ReadFile(
                handle, buf, count,
                self._ctypes.byref(read), None):
            if (self._ctypes.get_last_error()
                    == ERROR_BROKEN_PIPE):
                return b""
            self._fail("ReadFile")
        return buf.raw[:read.value]


def _win_write_all(api, handle, data):
    offset = 0
    while offset < len(data):
        written = api.write_file(handle, data[offset:])
        if written <= 0:
            raise ConnectIPCError("short write on named pipe")
        offset += written


def _win_read_line(api, handle, timeout, stop_event=None):
    """Read one newline-terminated message via Peek polling.

    Polling (instead of a blocking ReadFile) gives a hard
    deadline and lets stop() interrupt a stalled peer.
    """
    deadline = time.monotonic() + timeout
    buf = b""
    while b"\n" not in buf:
        if len(buf) > _MAX_MESSAGE:
            raise ConnectIPCError("IPC message too large")
        if stop_event is not None and stop_event.is_set():
            raise ConnectIPCError("IPC server stopping")
        avail = api.peek_available(handle)
        if avail:
            chunk = api.read_file(
                handle, min(avail, _MAX_MESSAGE + 1
                            - len(buf)))
            if not chunk:
                break
            buf += chunk
            continue
        if time.monotonic() >= deadline:
            raise ConnectIPCError("IPC read timed out")
        time.sleep(0.01)
    return buf.split(b"\n", 1)[0]


def _windows_exchange(api, pipe_name, code, timeout):
    _validate_pipe_name(pipe_name)
    if timeout <= 0:
        raise ValueError("timeout must be > 0")
    deadline = time.monotonic() + timeout
    handle = None
    while handle is None:
        handle = api.create_file_pipe(pipe_name)
        if handle is not None:
            break
        if api.last_error() not in (ERROR_PIPE_BUSY,
                                    ERROR_FILE_NOT_FOUND):
            raise ConnectIPCError(
                "cannot open named pipe (Win32 error %d)"
                % api.last_error())
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ConnectIPCError(
                "named pipe not available before timeout")
        api.wait_named_pipe(pipe_name, remaining * 1000)
        time.sleep(0.01)
    try:
        # Refuse a pipe served by another user's process even
        # if its DACL let us connect (squatting defence).
        server_pid = api.get_named_pipe_server_process_id(
            handle)
        if (api.process_user_sid(server_pid)
                != api.current_user_sid()):
            raise ConnectIPCError(
                "named pipe server is not the current user")
        _win_write_all(
            api, handle,
            json.dumps({"code": code}).encode() + b"\n")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ConnectIPCError("IPC exchange timed out")
        data = _win_read_line(api, handle, remaining)
    finally:
        api.close_handle(handle)
    reply = json.loads(data.decode())
    return reply.get("token") if reply.get("ok") else None


class ConnectIPCServer:
    """Code exchange over Unix socket (POSIX) or named pipe.

    ``directory`` is used on POSIX; on Windows ``pipe_name``
    (or an auto-generated unguessable name) is used instead.
    ``max_attempts=1`` makes the server one-shot;
    ``expiry_seconds`` is counted from start().
    """

    def __init__(self, directory=None, exchange=None, *,
                 expected_peer_pid=None, max_attempts=None,
                 expiry_seconds=None, pipe_name=None,
                 _win32_api=None):
        if exchange is None:
            raise ValueError("exchange callable is required")
        _validate_limits(expected_peer_pid, max_attempts,
                         expiry_seconds)
        self.exchange = exchange
        self.expected_peer_pid = expected_peer_pid
        self.max_attempts = max_attempts
        self.expiry_seconds = expiry_seconds
        self.attempts_used = 0
        self._deadline = None
        self._stop = threading.Event()
        self._thread = None
        self._sock = None
        self._pipe_handle = None
        self._read_timeout = _READ_TIMEOUT
        if _win32_api is not None or os.name == "nt":
            self.transport = "windows_named_pipe"
            self._api = _win32_api or _Win32API()
            self.path = _validate_pipe_name(
                pipe_name or _auto_pipe_name())
            self.directory = None
        elif os.name == "posix":
            if directory is None:
                raise ValueError(
                    "directory is required on POSIX")
            self.transport = "posix_unix_socket"
            self._api = None
            self.directory = pathlib.Path(directory)
            self.directory.mkdir(parents=True, exist_ok=True)
            os.chmod(self.directory, 0o700)
            self.path = self.directory / "connect.sock"
        else:
            raise ConnectIPCError(
                "protected IPC unsupported on this platform")

    # -- shared limit logic --------------------------------------
    def _expired(self):
        return (self._deadline is not None
                and time.monotonic() >= self._deadline)

    def _exhausted(self):
        return (self.max_attempts is not None
                and self.attempts_used >= self.max_attempts)

    def _handle_request(self, data):
        try:
            request = json.loads(data.decode())
            token = self.exchange(request.get("code", ""))
        except Exception:
            # justified: malformed request or exchange failure
            # must reply ok=false, never kill the server or
            # leak internals to the peer.
            token = None
        reply = {"ok": bool(token)}
        if token:
            reply["token"] = token
        return (json.dumps(reply) + "\n").encode()

    def start(self):
        if self.expiry_seconds is not None:
            self._deadline = (time.monotonic()
                              + self.expiry_seconds)
        if self.transport == "windows_named_pipe":
            sddl = _sddl_for_user_sid(
                self._api.current_user_sid())
            self._pipe_handle = self._api.create_named_pipe(
                self.path, _pipe_open_mode(), _pipe_mode(),
                1, sddl)
            target = self._serve_windows
        else:
            if self.path.exists() or self.path.is_symlink():
                self.path.unlink()
            sock = socket.socket(socket.AF_UNIX,
                                 socket.SOCK_STREAM)
            sock.bind(str(self.path))
            os.chmod(self.path, 0o600)
            sock.listen(4)
            sock.settimeout(0.2)
            self._sock = sock
            target = self._serve_posix
        self._thread = threading.Thread(target=target,
                                        daemon=True)
        self._thread.start()
        return self.path

    def stop(self):
        self._stop.set()
        if self.transport == "windows_named_pipe":
            # Wake a thread blocked in ConnectNamedPipe with a
            # throwaway self-connection; the serve loop checks
            # _stop before counting or serving it.
            try:
                wake = self._api.create_file_pipe(self.path)
                if wake is not None:
                    self._api.close_handle(wake)
            except ConnectIPCError:
                # justified: wake-up best effort; join/close below still stop the server
                pass
            if self._thread is not None:
                self._thread.join(timeout=5)
            if self._pipe_handle is not None:
                self._api.close_handle(self._pipe_handle)
                self._pipe_handle = None
            return
        if self._sock is not None:
            self._sock.close()
        if self._thread is not None:
            self._thread.join(timeout=2)
        try:
            self.path.unlink()
        except OSError:
            # justified: socket file already gone on stop
            pass

    # -- POSIX ---------------------------------------------------
    def _peer_credentials(self, conn):
        if not hasattr(socket, "SO_PEERCRED"):
            return None
        raw = conn.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED,
            struct.calcsize("iII"))
        pid, uid, _gid = struct.unpack("iII", raw)
        return pid, uid

    def _peer_ok(self, conn):
        return _peer_allowed(self._peer_credentials(conn),
                             os.getuid(),
                             self.expected_peer_pid)

    def _recv_line(self, conn):
        buf = b""
        while b"\n" not in buf and len(buf) <= _MAX_MESSAGE:
            try:
                chunk = conn.recv(_MAX_MESSAGE + 1 - len(buf))
            except socket.timeout:
                break
            if not chunk:
                break
            buf += chunk
        return buf.split(b"\n", 1)[0]

    def _serve_posix(self):
        try:
            while not self._stop.is_set():
                if self._expired() or self._exhausted():
                    return
                try:
                    conn, _ = self._sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    return
                self.attempts_used += 1
                with conn:
                    conn.settimeout(self._read_timeout)
                    try:
                        if (self._expired()
                                or not self._peer_ok(conn)):
                            reply = b'{"ok":false}\n'
                        else:
                            reply = self._handle_request(
                                self._recv_line(conn))
                    except OSError:
                        reply = b'{"ok":false}\n'
                    try:
                        conn.sendall(reply)
                    except OSError:
                        # justified: peer vanished; attempt already counted, reply undeliverable
                        pass
        finally:
            # Expiry / attempts exhausted / stop: withdraw the
            # socket so later connects are refused outright.
            if self._sock is not None:
                self._sock.close()
            try:
                self.path.unlink()
            except OSError:
                # justified: socket already withdrawn on expiry/stop
                pass

    # -- Windows -------------------------------------------------
    def _windows_peer_ok(self, handle):
        try:
            client_pid = (
                self._api.get_named_pipe_client_process_id(
                    handle))
            if (self.expected_peer_pid is not None
                    and client_pid != self.expected_peer_pid):
                return False
            # Note: the PID could in principle be recycled
            # between connect and this check; the SID check
            # still binds the peer to the current user, and
            # expected_peer_pid callers accept that window.
            return (self._api.process_user_sid(client_pid)
                    == self._api.current_user_sid())
        except ConnectIPCError:
            return False

    def _serve_windows(self):
        api = self._api
        handle = self._pipe_handle
        try:
            while not self._stop.is_set():
                if self._expired() or self._exhausted():
                    return
                try:
                    api.connect_named_pipe(handle)
                except ConnectIPCError:
                    return
                try:
                    if self._stop.is_set():
                        return
                    self.attempts_used += 1
                    if (self._expired()
                            or not self._windows_peer_ok(
                                handle)):
                        reply = b'{"ok":false}\n'
                    else:
                        try:
                            data = _win_read_line(
                                api, handle,
                                self._read_timeout,
                                stop_event=self._stop)
                            reply = self._handle_request(data)
                        except ConnectIPCError:
                            reply = b'{"ok":false}\n'
                    try:
                        _win_write_all(api, handle, reply)
                        api.flush(handle)
                    except ConnectIPCError:
                        # justified: client vanished; attempt counted, disconnect in finally
                        pass
                finally:
                    api.disconnect_named_pipe(handle)
        finally:
            # Handle itself is closed by stop(); closing here
            # too would race a concurrent stop(). But when the
            # loop ends on its own (expiry/attempts), withdraw
            # the pipe so later clients cannot connect.
            if not self._stop.is_set():
                api.close_handle(handle)
                if self._pipe_handle is handle:
                    self._pipe_handle = None


def exchange_via_ipc(path, code, timeout=5, *,
                     _win32_api=None):
    if (_win32_api is not None or os.name == "nt"
            or (isinstance(path, str)
                and path.startswith("\\\\.\\pipe\\"))):
        api = _win32_api or _Win32API()
        return _windows_exchange(api, str(path), code,
                                 timeout)
    if os.name != "posix":
        raise ConnectIPCError(
            "protected IPC unsupported on this platform")
    if timeout <= 0:
        raise ValueError("timeout must be > 0")
    with socket.socket(socket.AF_UNIX,
                       socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(path))
        try:
            sock.sendall(json.dumps({"code": code}).encode()
                         + b"\n")
        except (BrokenPipeError, ConnectionResetError):
            # Server rejected the peer (e.g. pinned PID
            # mismatch) and closed before reading: that is
            # a refusal, not a client crash.
            return None
        buf = b""
        while b"\n" not in buf and len(buf) <= _MAX_MESSAGE:
            try:
                chunk = sock.recv(
                    _MAX_MESSAGE + 1 - len(buf))
            except (BrokenPipeError,
                    ConnectionResetError):
                break
            if not chunk:
                break
            buf += chunk
    if not buf.strip():
        return None
    reply = json.loads(buf.split(b"\n", 1)[0].decode())
    return reply.get("token") if reply.get("ok") else None
