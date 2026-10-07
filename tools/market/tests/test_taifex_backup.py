import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from tools.market.lib import taifex_backup as backup
from tools.market.lib.sources import MarketSourceError


class TaifexBackupTests(unittest.TestCase):
    def test_real_cli_dry_run_does_not_activate_source(self):
        root=Path(__file__).resolve().parents[3]
        result=subprocess.run([sys.executable,"-B","tools/market/bin/market.py","data","source-check","--source","taifex","--dataset","futures-daily","--product","TX","--date","2026-10-06","--dry-run"],cwd=root,capture_output=True,text=True,encoding="utf-8")
        value=json.loads(result.stdout)
        self.assertEqual(result.returncode,0,result.stdout)
        self.assertEqual(value["status"],"ok")
        self.assertFalse(value["data"]["source_activation"])

    def future(self, **fields):
        return {"Date":"20261006","Contract":"TX","ContractMonth(Week)":"202610","Open":"50000","High":"50100","Low":"49900","Last":"50060","Volume":"100,000","SettlementPrice":"50061","OpenInterest":"70,000","TradingSession":"一般",**fields}

    def institutional(self, product="TX", **fields):
        return {"Date":"20261006","ContractCode":product,"Item":"外資","TradingVolume(Long)":"100","TradingVolume(Short)":"200","OpenInterest(Long)":"300","OpenInterest(Short)":"400",**fields}

    def test_exact_date_outright_and_session_normalization(self):
        rows=backup.futures_rows([self.future(),self.future(TradingSession="盤後",SettlementPrice="-",OpenInterest="-")],"TX","2026-10-06")
        self.assertEqual(len(rows),2);self.assertEqual(rows[0]["trading_session"],"after_market")
        self.assertEqual(rows[1]["volume"],100000)
        for bad in ([self.future(Date="20261005")],[self.future(TradingSession="unknown")],[self.future(),self.future()],[self.future(High="49900")]):
            with self.assertRaises(MarketSourceError):backup.futures_rows(bad,"TX","2026-10-06")

    def test_all_three_institutional_identities_are_required(self):
        future=[self.institutional()]; options=[self.institutional("TXO",CallPut="買權"),self.institutional("TXO",CallPut="賣權")]
        rows=backup.institutional_rows(future,options,"2026-10-06")
        self.assertEqual(len(rows),3);self.assertEqual(rows[-1]["option_type"],"put")
        for invalid in (options[:1],options+options[:1],[self.institutional("TXO",CallPut="週選")]):
            with self.assertRaises(MarketSourceError):backup.institutional_rows(future,invalid,"2026-10-06")

    def test_parity_rejects_missing_contracts_and_any_signal_field_difference(self):
        rows=backup.futures_rows([self.future()],"TX","2026-10-06")
        result=backup.compare(rows,rows,"futures-daily","TX","2026-10-06")
        self.assertTrue(result["matched"]);self.assertFalse(result["source_activation"])
        changed=copy.deepcopy(rows);changed[0]["close"]+=1
        self.assertFalse(backup.compare(rows,changed,"futures-daily","TX","2026-10-06")["matched"])
        changed=copy.deepcopy(rows);changed[0]["contract_date"]="202611"
        result=backup.compare(rows,changed,"futures-daily","TX","2026-10-06")
        self.assertEqual(result["missing_identity_count"],1);self.assertEqual(result["extra_identity_count"],1)

    def test_nan_and_negative_values_are_rejected(self):
        for value in ("NaN","Infinity","-1","12.5"):
            with self.assertRaises(MarketSourceError):backup.futures_rows([self.future(Volume=value)],"TX","2026-10-06")


if __name__=="__main__":unittest.main()
