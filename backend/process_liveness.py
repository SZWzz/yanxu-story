"""Read-only owner checks for shared local resources."""

import errno
import os


def process_is_running(pid: int) -> bool:
    """Return false only when the OS confirms that the owner is gone."""

    if not 0 < pid <= 0x7FFFFFFF:
        return True  # Not an identifiable owner. Wait for the reservation to expire.
    if os.name == "nt":
        # os.kill(pid, 0) can terminate a process on Windows. Query its process
        # handle instead; any uncertain result is treated as live to avoid deleting
        # a file that might still be serving a response.
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            open_process = kernel32.OpenProcess
            open_process.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
            open_process.restype = ctypes.c_void_p
            get_exit_code = kernel32.GetExitCodeProcess
            get_exit_code.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
            get_exit_code.restype = ctypes.c_int
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = (ctypes.c_void_p,)
            close_handle.restype = ctypes.c_int

            handle = open_process(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ctypes.get_last_error() not in {87, 1168}  # invalid parameter / not found
            try:
                exit_code = ctypes.c_ulong()
                if not get_exit_code(handle, ctypes.byref(exit_code)):
                    return True
                return exit_code.value == 259  # STILL_ACTIVE
            finally:
                close_handle(handle)
        except Exception:
            return True

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        return exc.errno != errno.ESRCH
    return True
