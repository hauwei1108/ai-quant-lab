import copy
import csv
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
import zipfile
from unittest.mock import MagicMock, patch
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
        rows=backup.futures_rows([self.future(),self.future(TradingSession="盤後",SettlementPrice="NULL",OpenInterest="NULL")],"TX","2026-10-06")
        self.assertEqual(len(rows),2);self.assertEqual(rows[0]["trading_session"],"after_market")
        self.assertEqual(rows[1]["volume"],100000)
        self.assertEqual(rows[0]["settlement_price"],"0")
        for bad in ([self.future(Date="20261005")],[self.future(TradingSession="unknown")],[self.future(),self.future()],[self.future(High="49900")]):
            with self.assertRaises(MarketSourceError):backup.futures_rows(bad,"TX","2026-10-06")

    def test_all_three_institutional_identities_are_required(self):
        future=[self.institutional()]; options=[self.institutional("TXO",CallPut="買權"),self.institutional("TXO",CallPut="賣權")]
        rows=backup.institutional_rows(future,options,"2026-10-06")
        self.assertEqual(len(rows),3);self.assertEqual(rows[-1]["option_type"],"put")
        for invalid in (options[:1],options+options[:1],[self.institutional("TXO",CallPut="週選")]):
            with self.assertRaises(MarketSourceError):backup.institutional_rows(future,invalid,"2026-10-06")

    def test_official_chinese_names_and_csv_headers(self):
        future=[self.institutional("臺股期貨",Item="外資及陸資")]
        options=[self.institutional("臺指選擇權",CallPut="買權",Item="外資及陸資"),self.institutional("臺指選擇權",CallPut="賣權",Item="外資及陸資")]
        self.assertEqual(len(backup.institutional_rows(future,options,"2026-10-06")),3)
        reverse={value:key for key,value in backup.FUTURES_CSV_COLUMNS.items()}
        row=self.future();header=[reverse.get(key,key) for key in row]
        output=io.StringIO();writer=csv.writer(output);writer.writerow(header);writer.writerow(list(row.values()))
        parsed=backup._decode_document(output.getvalue().encode(),backup.FUTURES,{})
        self.assertEqual(backup.futures_rows(parsed,"TX","2026-10-06")[0]["close"],"50060")
        # Chinese/English aliases must not create a hidden duplicate column.
        output=io.StringIO();writer=csv.writer(output);writer.writerow(header+["Last"]);writer.writerow(list(row.values())+["50000"])
        with self.assertRaises(MarketSourceError):backup._decode_document(output.getvalue().encode(),backup.FUTURES,{})

    def test_institutional_chinese_csv_and_duplicate_json_keys(self):
        reverse={v:k for k,v in backup.INSTITUTIONAL_CSV_COLUMNS.items()}
        rows=[self.institutional("臺指選擇權",CallPut=kind,Item="外資及陸資") for kind in ("買權","賣權")]
        output=io.StringIO();writer=csv.writer(output);writer.writerow([reverse[k] for k in rows[0]])
        for row in rows:writer.writerow(list(row.values()))
        parsed=backup._decode_document(output.getvalue().encode(),backup.OPTIONS,{})
        self.assertEqual(len(backup.institutional_rows([self.institutional()],parsed,"2026-10-06")),3)
        with self.assertRaises(MarketSourceError):backup._decode_document(b'[{"Date":"20261006","Date":"20261005"}]',backup.POSITIONS,{})

    def test_parity_rejects_missing_contracts_and_any_signal_field_difference(self):
        rows=backup.futures_rows([self.future()],"TX","2026-10-06")
        result=backup.compare(rows,rows,"futures-daily","TX","2026-10-06")
        self.assertTrue(result["matched"]);self.assertFalse(result["source_activation"])
        changed=copy.deepcopy(rows);changed[0]["close"]="50061"
        self.assertFalse(backup.compare(rows,changed,"futures-daily","TX","2026-10-06")["matched"])
        changed=copy.deepcopy(rows);changed[0]["contract_date"]="202611"
        result=backup.compare(rows,changed,"futures-daily","TX","2026-10-06")
        self.assertEqual(result["missing_identity_count"],1);self.assertEqual(result["extra_identity_count"],1)

    def test_nan_and_negative_values_are_rejected(self):
        for value in ("NaN","Infinity","-1","12.5","1e9999"):
            with self.assertRaises(MarketSourceError):backup.futures_rows([self.future(Volume=value)],"TX","2026-10-06")

    def test_published_missing_quote_remains_explicit_and_cannot_match_a_price(self):
        rows=backup.futures_rows([self.future(High="-",Low="-")],"TX","2026-10-06")
        self.assertEqual(rows[0]["unavailable_price_fields"],["max","min"])
        self.assertEqual(rows[0]["max"],"0")
        complete=backup.futures_rows([self.future()],"TX","2026-10-06")
        self.assertFalse(backup.compare(complete,rows,"futures-daily","TX","2026-10-06")["matched"])

    def test_compare_does_not_hide_precision_or_accept_nonfinite_values(self):
        rows=backup.futures_rows([self.future()],"TX","2026-10-06")
        left=copy.deepcopy(rows); right=copy.deepcopy(rows)
        left[0]["volume"]=10**30+1;right[0]["volume"]=10**30+2
        self.assertFalse(backup.compare(left,right,"futures-daily","TX","2026-10-06")["matched"])
        for invalid in ("NaN","Infinity","-1","1e9999"):
            changed=copy.deepcopy(rows);changed[0]["close"]=invalid
            with self.assertRaises(MarketSourceError):backup.compare(changed,changed,"futures-daily","TX","2026-10-06")

    def test_html_response_has_bounded_diagnostics_without_body(self):
        response=MagicMock();response.__enter__.return_value=response
        response.headers={"Content-Type":"text/html"};response.read.return_value=b"<html>provider maintenance</html>"
        with patch.object(backup.urllib.request,"urlopen",return_value=response):
            with self.assertRaises(MarketSourceError) as caught:backup.fetch_document(backup.FUTURES)
        self.assertEqual(caught.exception.details["response_kind"],"html")
        self.assertNotIn("provider maintenance",str(caught.exception.details))

    def test_standard_download_encodings_are_bounded_and_do_not_extract(self):
        rows=[self.future()];raw=json.dumps(rows).encode()
        self.assertEqual(backup._decode_document(gzip.compress(raw),backup.FUTURES,{}),rows)
        self.assertEqual(backup._decode_document(json.dumps(rows).encode("utf-16"),backup.FUTURES,{}),rows)
        packed=io.BytesIO()
        with zipfile.ZipFile(packed,"w") as archive:archive.writestr("../../data.json",raw)
        self.assertEqual(backup._decode_document(packed.getvalue(),backup.FUTURES,{}),rows)
        with patch.object(backup,"MAX_RESPONSE_BYTES",10):
            with self.assertRaises(MarketSourceError):backup._decode_document(gzip.compress(raw),backup.FUTURES,{})
        packed=io.BytesIO()
        with zipfile.ZipFile(packed,"w") as archive:
            archive.writestr("one.json",raw);archive.writestr("two.json",raw)
        with self.assertRaises(MarketSourceError):backup._decode_document(packed.getvalue(),backup.FUTURES,{})

    def test_documented_csv_needs_the_exact_dataset_header(self):
        output=io.StringIO();writer=csv.DictWriter(output,fieldnames=list(self.future()));writer.writeheader();writer.writerow(self.future());raw=output.getvalue().encode()
        self.assertEqual(backup._decode_document(raw,backup.FUTURES,{})[0]["Contract"],"TX")
        with self.assertRaises(MarketSourceError):backup._decode_document(b'<html>denied</html>',backup.FUTURES,{})

    def test_duplicate_missing_csv_columns_and_bad_row_width_are_rejected(self):
        row=self.future();keys=list(row)
        for header,values in ((keys+["Last"],list(row.values())+["50000"]),(keys,list(row.values())+["extra"]),(keys,list(row.values())[:-1]),([k for k in keys if k!="SettlementPrice"],[v for k,v in row.items() if k!="SettlementPrice"])):
            output=io.StringIO();writer=csv.writer(output);writer.writerow(header);writer.writerow(values)
            with self.assertRaises(MarketSourceError):backup._decode_document(output.getvalue().encode(),backup.FUTURES,{})
        for field in ("SettlementPrice","OpenInterest"):
            invalid=self.future();del invalid[field]
            with self.assertRaises(MarketSourceError):backup.futures_rows([invalid],"TX","2026-10-06")


if __name__=="__main__":unittest.main()
