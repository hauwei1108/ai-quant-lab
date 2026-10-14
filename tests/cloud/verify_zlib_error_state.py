"""Check that a failed direct gzip writer cannot retain a caller buffer.

The probe uses a read-only /dev/null descriptor and an owned canary buffer.
It has no network, credentials, repository state, or trading capability.
Run in an isolated native Linux container; a changed canary fails the check.
"""
import ctypes
import ctypes.util
import json
import os
import resource
import subprocess
import sys


def probe():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    library = ctypes.CDLL(ctypes.util.find_library("z") or "libz.so.1")
    library.zlibVersion.restype = ctypes.c_char_p
    library.gzdopen.argtypes = [ctypes.c_int, ctypes.c_char_p]
    library.gzdopen.restype = ctypes.c_void_p
    library.gzwrite.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    library.gzwrite.restype = ctypes.c_int
    library.gzclearerr.argtypes = [ctypes.c_void_p]
    library.gzerror.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
    library.gzerror.restype = ctypes.c_char_p
    library.gzclose.argtypes = [ctypes.c_void_p]
    library.gzclose.restype = ctypes.c_int
    print(json.dumps({"version":library.zlibVersion().decode()}),flush=True)
    length, guard_size = 65536, 32
    owned = ctypes.create_string_buffer(b"A" * length + b"X" * guard_size)
    descriptor = os.open(os.devnull, os.O_RDONLY)
    writer = library.gzdopen(descriptor, b"wbT")
    if not writer:
        os.close(descriptor)
        raise RuntimeError("gzip writer could not be initialized")
    try:
        failed = library.gzwrite(writer, owned, length)
        error = ctypes.c_int()
        library.gzerror(writer, ctypes.byref(error))
        if failed != 0 or error.value != -1:  # Z_ERRNO from the read-only descriptor.
            raise RuntimeError("probe did not exercise the failed-write path")
        library.gzclearerr(writer)
        library.gzerror(writer, ctypes.byref(error))
        if error.value != 0:
            raise RuntimeError("probe could not clear the writer error")
        small = ctypes.create_string_buffer(b"CANARY!!")
        if library.gzwrite(writer, small, 8) != 8:
            raise RuntimeError("probe did not exercise the small-write path")
        intact = owned.raw[length:length + guard_size] == b"X" * guard_size
    finally:
        library.gzclose(writer)
    print(json.dumps({"probe":"zlib_failed_direct_write","version":library.zlibVersion().decode(),
                      "caller_buffer_intact":intact,"status":"passed" if intact else "failed",
                      "network_access":False,"trading_effect":"none"}))
    return 0 if intact else 1


def main():
    if sys.argv[1:] == ["--child"]:
        return probe()
    environment = {key:os.environ[key] for key in ("PATH","LD_LIBRARY_PATH","LANG","LC_ALL") if key in os.environ}
    try:
        result = subprocess.run([sys.executable,"-B",__file__,"--child"],env=environment,
                                capture_output=True,text=True,timeout=10)
    except subprocess.TimeoutExpired:
        print(json.dumps({"probe":"zlib_failed_direct_write","status":"failed","reason":"probe_timeout"}))
        return 1
    events=[]
    for line in result.stdout.splitlines():
        try: events.append(json.loads(line))
        except json.JSONDecodeError: pass
    version=next((event.get("version") for event in events if isinstance(event,dict) and "version" in event),"unknown")
    passed=result.returncode==0 and any(isinstance(event,dict) and event.get("caller_buffer_intact") is True for event in events)
    print(json.dumps({"probe":"zlib_failed_direct_write","status":"passed" if passed else "failed",
                      "version":version,"child_exit_code":result.returncode,
                      "reason":"" if passed else "child_crashed" if result.returncode<0 else "caller_buffer_changed_or_unverified",
                      "network_access":False,"trading_effect":"none"}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
