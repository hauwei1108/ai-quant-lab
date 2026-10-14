"""The security probe must fail when either required write is unverified."""
import contextlib
import ctypes
import io
import unittest
from unittest.mock import patch

from tests.cloud import verify_zlib_error_state as target


class Function:
    def __init__(self, call):
        self.call = call

    def __call__(self, *args):
        return self.call(*args)


class Library:
    def __init__(self, first=0, error=-1, cleared=0, small=8, corrupt=False):
        self.error, self.cleared = error, cleared
        self.buffer = None
        self.zlibVersion = Function(lambda: b"controlled")
        self.gzdopen = Function(lambda *_: 1)
        self.gzwrite = Function(self.write)
        self.gzclearerr = Function(self.clear)
        self.gzerror = Function(self.get_error)
        self.gzclose = Function(lambda *_: 0)
        self.first, self.small, self.corrupt = first, small, corrupt

    def write(self, writer, buffer, length):
        if self.buffer is None:
            self.buffer = buffer
            return self.first
        if self.corrupt:
            ctypes.memset(ctypes.addressof(self.buffer) + 65536, 0, 1)
        return self.small

    def clear(self, writer):
        self.error = self.cleared

    def get_error(self, writer, code):
        ctypes.cast(code, ctypes.POINTER(ctypes.c_int))[0] = self.error
        return b"controlled"


class ErrorStateProbeTests(unittest.TestCase):
    def run_probe(self, library):
        with patch.object(target.ctypes, "CDLL", return_value=library), \
             patch.object(target.ctypes.util, "find_library", return_value="controlled"), \
             patch.object(target.resource, "setrlimit"), \
             patch.object(target.os, "open", return_value=123), \
             contextlib.redirect_stdout(io.StringIO()):
            return target.probe()

    def test_both_required_paths_and_intact_buffer_pass(self):
        self.assertEqual(self.run_probe(Library()), 0)

    def test_unverified_write_paths_never_pass(self):
        for options in ({"first":1}, {"error":-4}, {"cleared":-1},
                        {"small":0}, {"small":7}):
            with self.subTest(options=options), self.assertRaises(RuntimeError):
                self.run_probe(Library(**options))

    def test_observed_corruption_fails(self):
        self.assertEqual(self.run_probe(Library(corrupt=True)), 1)


if __name__ == "__main__":
    unittest.main()
