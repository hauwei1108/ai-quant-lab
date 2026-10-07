import hashlib
import importlib.util
import json
import multiprocessing
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.market.lib import resilient_store as store
from tools.market.lib.sources import MarketSourceError
from tools.market.tests.test_market_cli import market_cli as cli


def concurrent_publish(root,day,ready,go,result):
    # Hold the critical section long enough to expose a lost update without a lock.
    original=store.read_index
    def slow_read(*args,**kwargs):
        import time
        value=original(*args,**kwargs);time.sleep(0.15);return value
    ready.put(True);go.wait(10)
    try:
        with patch.object(store,"read_index",side_effect=slow_read):
            store.publish_backup(root,"TX",day,[ResilientSourceTests().row(day)],"finmind_unavailable")
        result.put("ok")
    except Exception as exc:result.put(type(exc).__name__)


class ResilientSourceTests(unittest.TestCase):
    def backtest(self):
        spec=importlib.util.spec_from_file_location("resilient_backtest",Path(__file__).resolve().parents[2]/"backtest/bin/backtest.py")
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module

    def row(self,day="2026-10-05",product="TX",**extra):
        return {"date":day,"futures_id":product,"contract_date":"202610","trading_session":"position","open":50000,"max":50100,"min":49900,"close":50060,"volume":1000,"settlement_price":50061,"open_interest":5000,**extra}

    def primary(self,root,rows,product="TX"):
        root.mkdir(parents=True,exist_ok=True)
        data=root/"primary.jsonl";data.write_text("\n".join(json.dumps(r) for r in rows)+"\n",encoding="utf-8")
        sha=store.digest(data)
        manifest=root/"primary.manifest.json"
        manifest.write_text(json.dumps({"schema_version":"2","source":"finmind","dataset":store.DATASETS[product],"product":product,"immutable":True,"requested_start":"2024-07-29","requested_end":max(r["date"] for r in rows),"fetched_at":"2026-10-06T08:00:00+08:00","data_path":str(data),"sha256":sha,"investor":"foreign","markets":["futures","options"],"read_only":True,"order_effect":"none","paper_effect":"none","live_effect":"none"}),encoding="utf-8")
        value=json.loads(manifest.read_bytes())
        value.update(data_start=min(r["date"] for r in rows),data_end=max(r["date"] for r in rows),record_count=len(rows))
        manifest.write_text(json.dumps(value))
        (root/"latest-index.json").write_text(json.dumps({"source":"finmind","dataset":store.DATASETS[product],"product":product,"snapshots":[{"requested_start":"2024-07-29","requested_end":max(r["date"] for r in rows),"manifest_path":str(manifest),"manifest_sha256":store.digest(manifest),"data_path":str(data),"data_sha256":sha}]}),encoding="utf-8")

    def args(self,**extra):
        return SimpleNamespace(**{"context":None,"product":"TX","dataset":"futures-daily","start":"2026-10-05","end":"2026-10-06","dry_run":False,**extra})

    def test_primary_outage_reaches_real_market_and_backtest_readers(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root=Path(tmp);root=data_root/"finmind"/"TaiwanFuturesDaily"/"TX"
            self.primary(root,[self.row()]);original=(root/"latest-index.json").read_bytes()
            missing=cli.CliError(6,"finmind_unavailable","simulated transport outage")
            with patch.object(cli,"DATA_ROOT",data_root),patch.object(cli,"command_data_sync",side_effect=missing) as primary,patch.object(cli.taifex_backup,"fetch",return_value=[self.row("2026-10-06")]) as alternative:
                result,code=cli.command_data_ensure(self.args())
                self.assertEqual(code,0);self.assertEqual(result["data"]["selected_provider"],"taifex")
                rows,refs=cli.load_rows("TX")
                self.assertEqual(sorted({r["date"] for r in rows}),["2026-10-05","2026-10-06"])
                self.assertTrue(any("providers" in r["path"] for r in refs))
                status,_=cli.command_data_status(SimpleNamespace(context=None,product="TX"))
                self.assertEqual(status["data"]["data_end"],"2026-10-06")
                self.assertEqual(status["data"]["sources"],["finmind","taifex"])
                again,code=cli.command_data_ensure(self.args())
                self.assertTrue(again["data"]["used_verified_cache"])
                self.assertEqual(primary.call_count,1);self.assertEqual(alternative.call_count,1)
            self.assertEqual(original,(root/"latest-index.json").read_bytes())
            module=self.backtest()
            from datetime import date
            with patch.object(module,"MARKET_ROOT",root.parent):
                rows,_=module.load_market("TX",date(2026,10,5),date(2026,10,6))
                self.assertEqual(sorted({r["date"] for r in rows}),["2026-10-05","2026-10-06"])

    def test_institutional_outage_reaches_actual_signal_data_reader(self):
        def daily(day):
            return [{"date":day,"market":market,"product":product,"option_type":option,"investor":"foreign",
                "long_deal_volume":10,"short_deal_volume":9,"long_open_interest":20,"short_open_interest":18,
                "observation_status":"complete"} for market,product,option in (("futures","TX",None),("options","TXO","call"),("options","TXO","put"))]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"
            self.primary(root,daily("2026-10-05"),"TX-INSTITUTIONAL")
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync",side_effect=cli.CliError(6,"finmind_http_error","offline")),patch.object(cli.taifex_backup,"fetch",return_value=daily("2026-10-06")):
                result,code=cli.command_data_ensure(self.args(product="TX-INSTITUTIONAL",dataset="institutional-derivatives"))
                self.assertEqual(code,0);self.assertEqual(result["data"]["selected_provider"],"taifex")
            from datetime import date
            rows,refs=self.backtest().load_institutional_derivatives_market(date(2026,10,5),date(2026,10,6),root=root)
            self.assertEqual(len(rows),6)
            self.assertEqual({r["option_type"] for r in rows},{None,"call","put"})
            self.assertTrue(any(r.get("provider")=="taifex" for r in refs))
            # A self-consistent hash is insufficient if the existing reader's
            # safety contract rejects the manifest.
            path=root/"primary.manifest.json"
            manifest=json.loads(path.read_bytes());manifest["read_only"]=False
            path.write_text(json.dumps(manifest))
            index_path=root/"latest-index.json";index=json.loads(index_path.read_bytes())
            index["snapshots"][0]["manifest_sha256"]=store.digest(path)
            index_path.write_text(json.dumps(index))
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync") as network:
                with self.assertRaises(cli.CliError) as caught:cli.command_data_ensure(self.args(product="TX-INSTITUTIONAL",dataset="institutional-derivatives"))
                self.assertEqual(caught.exception.error_code,"resilient_snapshot_manifest_invalid")
                network.assert_not_called()

    def test_stale_backup_and_missing_night_session_fail_closed(self):
        for alternative in ([self.row("2026-10-05",product="TMF")],[self.row("2026-10-06",product="TMF")]):
            with self.subTest(alternative=alternative),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)/"finmind/TaiwanFuturesDaily/TMF"
                self.primary(root,[self.row(product="TMF"),self.row(product="TMF",trading_session="after_market")],"TMF")
                with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync",side_effect=cli.CliError(6,"finmind_unavailable","offline")),patch.object(cli.taifex_backup,"fetch",return_value=alternative):
                    with self.assertRaises(cli.CliError) as caught:cli.command_data_ensure(self.args(product="TMF"))
                    self.assertEqual(caught.exception.error_code,"resilient_backup_incomplete")
                self.assertFalse((root/"providers").exists())

    def test_linked_provider_directory_is_rejected_before_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            original=Path.is_symlink
            with patch.object(Path,"is_symlink",lambda path:path.name=="providers" or original(path)),patch.object(Path,"mkdir") as mkdir:
                with self.assertRaises(MarketSourceError):store.publish_backup(root,"TX","2026-10-06",[self.row("2026-10-06")],"offline")
                mkdir.assert_not_called()

    def test_primary_success_and_primary_date_are_never_replaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"finmind/TaiwanFuturesDaily/TX"
            self.primary(root,[self.row(),self.row("2026-10-06")])
            store.publish_backup(root,"TX","2026-10-06",[self.row("2026-10-06",close=50001)],"finmind_unavailable")
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli.taifex_backup,"fetch") as fetch,patch.object(cli,"command_data_sync") as network:
                result,code=cli.command_data_ensure(self.args())
                self.assertEqual(code,0);self.assertEqual(result["data"]["selected_provider"],"finmind")
                rows,_=cli.load_rows("TX")
                self.assertEqual(next(r for r in rows if r["date"]=="2026-10-06")["close"],50060)
                fetch.assert_not_called();network.assert_not_called()

    def test_corruption_staleness_and_history_holes_do_not_activate_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"finmind/TaiwanFuturesDaily/TX"
            self.primary(root,[self.row("2026-10-02")])
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync",side_effect=cli.CliError(6,"finmind_unavailable","offline")),patch.object(cli.taifex_backup,"fetch") as fetch:
                with self.assertRaises(cli.CliError) as caught:cli.command_data_ensure(self.args())
                self.assertEqual(caught.exception.error_code,"resilient_prefix_incomplete");fetch.assert_not_called()
            self.primary(root,[self.row()]);(root/"primary.jsonl").write_text("tampered")
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli.taifex_backup,"fetch") as fetch:
                with self.assertRaises(cli.CliError) as caught:cli.command_data_ensure(self.args())
                self.assertEqual(caught.exception.error_code,"resilient_snapshot_hash_mismatch");fetch.assert_not_called()

    def test_two_recent_dates_cannot_claim_long_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"finmind/TaiwanFuturesDaily/TX"
            self.primary(root,[self.row(),self.row("2026-10-06")])
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync",side_effect=cli.CliError(6,"finmind_unavailable","offline")),patch.object(cli.taifex_backup,"fetch") as fetch:
                with self.assertRaises(cli.CliError):cli.command_data_ensure(self.args(start="2024-07-29"))
                fetch.assert_not_called()

    def test_unindexed_partial_primary_is_seen_by_ensure_and_never_mixed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"finmind/TaiwanFuturesDaily/TX"
            self.primary(root,[self.row()]);index=json.loads((root/"latest-index.json").read_bytes())
            # An interrupted primary publication may leave a valid manifest not in index.
            (root/"primary.jsonl").rename(root/"old.jsonl")
            old=json.loads((root/"primary.manifest.json").read_text());old["data_path"]=str(root/"old.jsonl")
            (root/"old.manifest.json").write_text(json.dumps(old))
            index["snapshots"][0].update(manifest_path=str(root/"old.manifest.json"),manifest_sha256=store.digest(root/"old.manifest.json"),data_path=str(root/"old.jsonl"))
            self.primary(root,[self.row("2026-10-06",trading_session="after_market")])
            (root/"latest-index.json").write_text(json.dumps(index))
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync",side_effect=cli.CliError(6,"finmind_unavailable","offline")),patch.object(cli.taifex_backup,"fetch") as fetch:
                with self.assertRaises(cli.CliError) as caught:cli.command_data_ensure(self.args())
                self.assertEqual(caught.exception.error_code,"resilient_primary_incomplete");fetch.assert_not_called()
            # Even a complete orphan date must be indexed by primary refresh;
            # the bounded Signal reader cannot consume an unindexed file.
            self.primary(root,[self.row("2026-10-06")])
            (root/"latest-index.json").write_text(json.dumps(index))
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync",side_effect=cli.CliError(6,"finmind_unavailable","offline")) as network,patch.object(cli.taifex_backup,"fetch") as fetch:
                with self.assertRaises(cli.CliError) as caught:cli.command_data_ensure(self.args())
                self.assertEqual(caught.exception.error_code,"resilient_primary_incomplete")
                self.assertEqual(network.call_count,1);fetch.assert_not_called()

    def test_missing_primary_artifact_cannot_be_hidden_by_cached_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"finmind/TaiwanFuturesDaily/TX"
            self.primary(root,[self.row(),self.row("2026-10-06")])
            store.publish_backup(root,"TX","2026-10-06",[self.row("2026-10-06")],"offline")
            (root/"primary.jsonl").unlink()
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync") as network:
                with self.assertRaises(cli.CliError) as caught:cli.command_data_ensure(self.args())
                self.assertEqual(caught.exception.error_code,"resilient_snapshot_missing")
                self.assertEqual(caught.exception.details,{"snapshot_file":"primary.jsonl"})
                network.assert_not_called()

    def test_superseded_missing_index_reference_does_not_block_current_complete_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"finmind/TaiwanFuturesDaily/TX"
            self.primary(root,[self.row(),self.row("2026-10-06")])
            path=root/"latest-index.json";index=json.loads(path.read_bytes())
            obsolete={**index["snapshots"][0],"requested_start":"2026-10-05","requested_end":"2026-10-05",
                "manifest_path":str(root/"retired.manifest.json"),"data_path":str(root/"retired.jsonl")}
            index["snapshots"].insert(0,obsolete);path.write_text(json.dumps(index))
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync") as network:
                result,code=cli.command_data_ensure(self.args())
                self.assertEqual(code,0);self.assertEqual(result["data"]["selected_provider"],"finmind")
                network.assert_not_called()
            # A later reference is not superseded and cannot be ignored.
            index["snapshots"].append(obsolete);path.write_text(json.dumps(index))
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync") as network:
                with self.assertRaises(cli.CliError) as caught:cli.command_data_ensure(self.args())
                self.assertEqual(caught.exception.error_code,"resilient_snapshot_missing")
                network.assert_not_called()

            # A snapshot ending after the requested cutoff cannot retire the
            # required historical reference (bounded reader cannot select it).
            index["snapshots"]=index["snapshots"][:2]
            full=index["snapshots"][1];full["requested_end"]="2026-10-07"
            manifest_path=Path(full["manifest_path"]);manifest=json.loads(manifest_path.read_bytes())
            manifest["requested_end"]="2026-10-07";manifest_path.write_text(json.dumps(manifest))
            full["manifest_sha256"]=store.digest(manifest_path);path.write_text(json.dumps(index))
            with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync") as network:
                with self.assertRaises(cli.CliError):cli.command_data_ensure(self.args())
                network.assert_not_called()

    def test_concurrent_processes_preserve_both_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=multiprocessing.get_context("spawn")
            ready=ctx.Queue();go=ctx.Event();result=ctx.Queue()
            workers=[ctx.Process(target=concurrent_publish,args=(tmp,day,ready,go,result)) for day in ("2026-10-05","2026-10-06")]
            try:
                for worker in workers:worker.start()
                for _ in workers:ready.get(timeout=15)
                go.set()
                self.assertEqual(sorted(result.get(timeout=15) for _ in workers),["ok","ok"])
                for worker in workers:worker.join(timeout=5);self.assertEqual(worker.exitcode,0)
                rows,_=store.overlay(Path(tmp),"TX",[])
                self.assertEqual({r["date"] for r in rows},{"2026-10-05","2026-10-06"})
            finally:
                for worker in workers:
                    if worker.is_alive():worker.terminate();worker.join()
                ready.close();result.close()

    def test_next_day_refresh_or_backup_uses_complete_prefix_in_actual_bounded_reader(self):
        from datetime import date
        for outage in (False,True):
            with self.subTest(outage=outage),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)/"finmind/TaiwanFuturesDaily/TX"
                self.primary(root,[self.row(),self.row("2026-10-06")])
                path=root/"latest-index.json";index=json.loads(path.read_bytes())
                obsolete={**index["snapshots"][0],"requested_start":"2026-10-05","requested_end":"2026-10-05",
                    "manifest_path":str(root/"retired.manifest.json"),"data_path":str(root/"retired.jsonl")}
                index["snapshots"].insert(0,obsolete);path.write_text(json.dumps(index))
                def refresh(args):
                    if outage:raise cli.CliError(6,"finmind_unavailable","offline")
                    self.primary(root,[self.row(),self.row("2026-10-06"),self.row("2026-10-07")])
                with patch.object(cli,"DATA_ROOT",Path(tmp)),patch.object(cli,"command_data_sync",side_effect=refresh) as primary,patch.object(cli.taifex_backup,"fetch",return_value=[self.row("2026-10-07")]) as backup:
                    result,code=cli.command_data_ensure(self.args(end="2026-10-07"))
                    self.assertEqual(code,0);self.assertEqual(primary.call_count,1)
                    self.assertEqual(result["data"]["selected_provider"],"taifex" if outage else "finmind")
                    self.assertEqual(backup.call_count,1 if outage else 0)
                module=self.backtest()
                with patch.object(module,"MARKET_ROOT",root.parent):
                    rows,_=module.load_bounded_market_history("TX",date(2026,10,5),date(2026,10,7))
                self.assertEqual({r["date"] for r in rows},{"2026-10-05","2026-10-06","2026-10-07"})

    def test_backup_is_immutable_and_filtered_to_requested_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            store.publish_backup(root,"TX","2026-10-06",[self.row("2026-10-06")],"finmind_unavailable")
            with self.assertRaises(MarketSourceError):store.publish_backup(root,"TX","2026-10-06",[self.row("2026-10-06",close=50002)],"finmind_unavailable")
            rows,refs=store.overlay(root,"TX",[],"2026-10-05","2026-10-05")
            self.assertEqual(rows,[]);self.assertEqual(refs,[])
            store.publish_backup(root,"TX","2026-10-07",[self.row("2026-10-07")],"finmind_unavailable")
            rows,refs=store.overlay(root,"TX",[],"2026-10-06","2026-10-06")
            self.assertEqual(len(rows),1)
            self.assertTrue(all("2026-10-06" in r["path"] for r in refs))


if __name__=="__main__":unittest.main()
