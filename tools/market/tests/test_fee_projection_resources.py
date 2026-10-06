"""Exercise the public projection with a transaction batch large enough for Paper."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from tools.market.lib.historical_store import HistoricalStore
from tools.market.tests import test_historical_store as fixtures


ROOT = Path(__file__).resolve().parents[3]


def resident_bytes(pid):
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in (
                    "peak_working_set", "working_set", "peak_paged", "paged",
                    "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile",
                )
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        handle = kernel.OpenProcess(0x0400 | 0x0010, False, pid)
        if not handle:
            return 0
        try:
            value = Counters()
            value.cb = ctypes.sizeof(value)
            if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(value), value.cb):
                raise ctypes.WinError(ctypes.get_last_error())
            return value.working_set
        finally:
            kernel.CloseHandle(handle)
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except FileNotFoundError:
        pass
    return 0


@unittest.skipUnless(sys.platform in ("win32", "linux"), "process RSS probe needs Windows or Linux")
class FeeProjectionResourceTests(unittest.TestCase):
    def test_public_projection_fits_paper_memory_and_preserves_duplicate_transactions(self):
        with tempfile.TemporaryDirectory(prefix="aiql-fee-resource-") as temporary:
            root = Path(temporary)
            store = HistoricalStore(root / "workspace/data/market/research-history.duckdb")
            fixture = fixtures.SecuritiesLendingHistoricalStoreTests()
            fixture.setUp()
            try:
                contract = fixture.contract
            finally:
                fixture.tearDown()
            row = fixtures.SecuritiesLendingHistoricalStoreTests.rows("2025-01-02")[0]
            raw = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            row_hash = hashlib.sha256(raw.encode()).hexdigest()
            count = 300_000
            digest = hashlib.sha256()
            for _ in range(count):
                digest.update((raw + "\n").encode())
            connection = store._connect()
            try:
                # The occurrence index preserves separate, identical transactions.
                connection.execute("""
                    INSERT INTO securities_lending_observations
                    SELECT 'TaiwanStockSecuritiesLending', 'TAIWAN-SECURITIES-LENDING-ALL',
                           DATE '2025-01-02', ?, CAST(i AS INTEGER), '2330', 100, 0.5, ?
                    FROM range(?) AS input(i)
                """, [row_hash, raw, count])
                connection.execute("""
                    INSERT INTO securities_lending_batch_membership
                    SELECT 'volume-fixture', dataset, product, observation_date,
                           row_sha256, occurrence_index
                    FROM securities_lending_observations
                """)
                connection.execute("""
                    INSERT INTO historical_batches VALUES (
                        'volume-fixture', 'finmind', 'TaiwanStockSecuritiesLending',
                        'TAIWAN-SECURITIES-LENDING-ALL', '2025-01-02', '2025-01-02',
                        '2025-01-02', '2025-01-02', '2025-01-02T16:00:00+08:00', ?, ?, ?)
                """, [count, digest.hexdigest(), json.dumps(contract)])
            finally:
                connection.close()
            environment = {key: value for key, value in os.environ.items()
                           if key.upper() in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")}
            environment.update(AIQL_MARKET_RUNTIME_ROOT=str(root), PYTHONUTF8="1")
            command = [sys.executable, "-B", "tools/market/bin/market.py", "data", "project",
                       "--dataset", "securities-lending-fee-crowding",
                       "--start", "2025-01-02", "--end", "2025-01-02"]
            process = subprocess.Popen(command, cwd=ROOT, env=environment,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            peak = 0
            started = time.monotonic()
            try:
                while process.poll() is None:
                    peak = max(peak, resident_bytes(process.pid))
                    if peak > 512 * 1024 * 1024 or time.monotonic() - started > 60:
                        process.kill()
                        break
                    time.sleep(0.005)
                output, error = process.communicate(timeout=5)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
            self.assertGreater(peak, 0, "RSS must actually be observed")
            self.assertLessEqual(peak, 512 * 1024 * 1024,
                                 f"projection exceeded Paper's 512 MiB: {peak / 1024**2:.2f} MiB")
            self.assertEqual(process.returncode, 0, (error + output).decode("utf-8"))
            response = json.loads(output)
            self.assertEqual(response["status"], "ok")
            projected = [json.loads(line) for line in Path(response["data"]["artifact"]).read_text().splitlines()]
            self.assertEqual(projected, [{
                "date": "2025-01-02", "unique_security_count": 1,
                "median_stock_fee_rate": 0.5, "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }])
            self.assertEqual(response["evidence"][0]["sha256"], digest.hexdigest())


if __name__ == "__main__":
    unittest.main()
