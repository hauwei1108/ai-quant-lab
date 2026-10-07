"""Append-only backup snapshots, with the original primary index untouched.

Old readers ignore providers/taifex. New readers use a backup date only when
the primary has no observations for that date; never mix providers within a day.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

from tools.market.lib.sources import MarketSourceError

DATASETS={"TX":"TaiwanFuturesDaily","TMF":"TaiwanFuturesDaily","TX-INSTITUTIONAL":"InstitutionalDerivatives"}


def fail(code,details=None):
    raise MarketSourceError(4,code,"Market snapshot integrity or coverage is invalid",details)


def digest(path):
    if path.is_symlink() or not path.is_file():
        fail("resilient_snapshot_missing",{"snapshot_file":path.name})
    result=hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda:handle.read(128*1024),b""):result.update(chunk)
    return result.hexdigest()


def file_at(root, value, suffix):
    # Source snapshots may have been relocated from another Runtime. Use only
    # the published leaf name; never follow an absolute path outside this root.
    leaf=str(value).replace("\\","/").rsplit("/",1)[-1]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+",leaf) or not leaf.endswith(suffix):fail("resilient_snapshot_path_invalid")
    path=root/leaf
    if path.is_symlink() or path.resolve().parent!=root.resolve():fail("resilient_snapshot_path_invalid")
    return path


def key(row, product):
    try:date.fromisoformat(row["date"])
    except (KeyError,ValueError,TypeError):fail("resilient_snapshot_row_invalid")
    if product in {"TX","TMF"}:
        if row.get("futures_id")!=product or row.get("trading_session") not in {"position","after_market"}:fail("resilient_snapshot_row_invalid")
        return row["date"],row.get("contract_date"),row["trading_session"]
    if product!="TX-INSTITUTIONAL" or row.get("investor")!="foreign":fail("resilient_snapshot_row_invalid")
    identity=(row.get("market"),row.get("product"),row.get("option_type"))
    if identity not in {("futures","TX",None),("options","TXO","call"),("options","TXO","put")}:fail("resilient_snapshot_row_invalid")
    if row.get("observation_status")!="complete":fail("resilient_snapshot_row_invalid")
    for field in ("long_deal_volume","short_deal_volume","long_open_interest","short_open_interest"):
        try:value=Decimal(str(row[field]))
        except (KeyError,InvalidOperation):fail("resilient_snapshot_row_invalid")
        if not value.is_finite() or value<0 or value!=value.to_integral_value():fail("resilient_snapshot_row_invalid")
    return row["date"],*identity


def read_json(path, code):
    try:
        value=json.loads(path.read_bytes())
        if not isinstance(value,dict):fail(code)
        return value
    except (OSError,ValueError):fail(code)


def required_primary_refs(snapshots,start,end):
    """A verified history prefix plus updates, never a snapshot past cutoff.

    Both the producer's integrity check and bounded Signal reader use this
    selection. Callers must verify every returned manifest/data hash before
    using rows; a corrupt newest prefix never falls back to an older prefix.
    """
    relevant=[]
    for position,ref in enumerate(snapshots):
        try:
            first=date.fromisoformat(ref["requested_start"])
            last=date.fromisoformat(ref["requested_end"])
        except (KeyError,TypeError,ValueError):fail("resilient_snapshot_index_invalid")
        if first>last:fail("resilient_snapshot_index_invalid")
        if str(last)<=str(end) and str(last)>=str(start) and str(first)<=str(end):
            relevant.append((position,first,last,ref))
    prefixes=[item for item in relevant if str(item[1])<=str(start)]
    if not prefixes:return [item[3] for item in relevant]
    anchor=max(prefixes,key=lambda item:(item[2],item[0]))
    return [ref for position,first,last,ref in relevant if position>=anchor[0] or last>anchor[2]]


def read_index(root, product, *, backup=False, start=None, end=None, excluded_dates=(), prefer_covering_snapshot=False):
    root=Path(root)
    if root.is_symlink() or root.parent.is_symlink():fail("resilient_snapshot_path_invalid")
    index_path=root/"latest-index.json"
    if index_path.is_symlink():fail("resilient_snapshot_path_invalid")
    if not index_path.is_file():return [],[]
    index=read_json(index_path,"resilient_snapshot_index_invalid")
    source="taifex" if backup else "finmind"
    if index.get("source")!=source or index.get("dataset")!=DATASETS.get(product) or index.get("product")!=product or not isinstance(index.get("snapshots"),list):fail("resilient_snapshot_index_invalid")
    snapshots=index["snapshots"]
    if prefer_covering_snapshot:
        if backup or product not in {"TX","TMF"} or start is None or end is None:fail("resilient_snapshot_index_invalid")
        snapshots=required_primary_refs(snapshots,start,end)
    selected={}; evidence=[]
    for ref in snapshots:
        if not isinstance(ref,dict):fail("resilient_snapshot_index_invalid")
        if any(not re.fullmatch(r"[a-f0-9]{64}",str(ref.get(field,""))) for field in ("manifest_sha256","data_sha256")):fail("resilient_snapshot_index_invalid")
        manifest_path=file_at(root,ref.get("manifest_path"),".manifest.json")
        data_path=file_at(root,ref.get("data_path"),".jsonl")
        if digest(manifest_path)!=ref.get("manifest_sha256"):fail("resilient_snapshot_hash_mismatch")
        manifest=read_json(manifest_path,"resilient_snapshot_manifest_invalid")
        if manifest.get("source")!=source or manifest.get("dataset")!=DATASETS[product] or manifest.get("product")!=product or manifest.get("immutable") is not True or manifest.get("sha256")!=ref["data_sha256"] or file_at(root,manifest.get("data_path"),".jsonl")!=data_path:fail("resilient_snapshot_manifest_invalid")
        if backup and (manifest.get("backup_contract_version")!=1 or manifest.get("requested_start")!=manifest.get("requested_end")):fail("resilient_snapshot_manifest_invalid")
        if product=="TX-INSTITUTIONAL":
            required={"investor":"foreign","markets":["futures","options"],"read_only":True,"order_effect":"none","paper_effect":"none","live_effect":"none"}
            if any(manifest.get(field)!=value for field,value in required.items()):fail("resilient_snapshot_manifest_invalid")
        if not backup:
            try:first=date.fromisoformat(ref["requested_start"]);last=date.fromisoformat(ref["requested_end"])
            except (KeyError,TypeError,ValueError):fail("resilient_snapshot_index_invalid")
            if first>last:fail("resilient_snapshot_index_invalid")
            if manifest.get("requested_start")!=str(first) or manifest.get("requested_end")!=str(last):fail("resilient_snapshot_manifest_invalid")
            if start is not None and str(last)<str(start) or end is not None and str(first)>str(end):continue
        if backup:
            day=manifest.get("requested_end")
            try:date.fromisoformat(day)
            except (ValueError,TypeError):fail("resilient_snapshot_manifest_invalid")
            if day in excluded_dates or start is not None and day<str(start) or end is not None and day>str(end):continue
        if digest(data_path)!=ref.get("data_sha256"):fail("resilient_snapshot_hash_mismatch")
        seen=set()
        with data_path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():continue
                try:row=json.loads(line)
                except ValueError:fail("resilient_snapshot_row_invalid")
                if not isinstance(row,dict):fail("resilient_snapshot_row_invalid")
                identity=key(row,product)
                if identity in seen:fail("resilient_snapshot_duplicate")
                seen.add(identity)
                if backup and row["date"]!=manifest["requested_end"]:fail("resilient_snapshot_date_invalid")
                if (start is None or row["date"]>=str(start)) and (end is None or row["date"]<=str(end)):selected[identity]=row
        evidence.extend([{"type":"manifest","provider":source,"path":str(manifest_path),"sha256":ref["manifest_sha256"]},{"type":"dataset","provider":source,"path":str(data_path),"sha256":ref["data_sha256"]}])
    return list(selected.values()),evidence


def overlay(root, product, primary, start=None, end=None):
    if product not in DATASETS:return primary,[]
    present={row["date"] for row in primary}
    rows,evidence=read_index(Path(root)/"providers"/"taifex",product,backup=True,start=start,end=end,excluded_dates=present)
    return [*primary,*rows],evidence if rows else []


@contextmanager
def writer_lock(root):
    """Cross-process lock covers the complete read/append/publish transaction."""
    path=root/".writer.lock"
    if path.is_symlink():fail("resilient_snapshot_path_invalid")
    with path.open("a+b") as handle:
        # Windows permits locking a byte beyond EOF. Keep this file empty:
        # writing an initializer before locking races another lock holder.
        deadline=time.monotonic()+10
        while True:
            try:
                handle.seek(0)
                if os.name=="nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic()>=deadline:fail("resilient_snapshot_writer_busy")
                time.sleep(0.02)
        try:yield
        finally:
            if os.name=="nt":
                handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(handle.fileno(),fcntl.LOCK_UN)


def publish_backup(root, product, day, rows, primary_error):
    try:valid_day=date.fromisoformat(day).isoformat()==day
    except (ValueError,TypeError):valid_day=False
    if product not in DATASETS or not valid_day or not rows or any(not isinstance(row,dict) or row.get("date")!=day for row in rows):fail("resilient_backup_invalid")
    identities=[key(row,product) for row in rows]
    if len(set(identities))!=len(identities):fail("resilient_snapshot_duplicate")
    root=Path(root)/"providers"/"taifex"
    if root.is_symlink() or root.parent.is_symlink() or root.parent.parent.is_symlink():fail("resilient_snapshot_path_invalid")
    root.mkdir(parents=True,exist_ok=True)
    with writer_lock(root):_publish_locked(root,product,day,rows,primary_error)


def _publish_locked(root,product,day,rows,primary_error):
    existing,_=read_index(root,product,backup=True)
    # A verified date is reusable, but a changed response never overwrites it.
    old=[r for r in existing if r["date"]==day]
    canonical=lambda values:json.dumps(sorted(values,key=lambda r:str(key(r,product))),sort_keys=True,separators=(",",":"),ensure_ascii=False)
    if old:
        if canonical(old)!=canonical(rows):fail("resilient_backup_conflict")
        return
    token=uuid.uuid4().hex;stem=day+"."+token
    data_path=root/(stem+".jsonl");manifest_path=root/(stem+".manifest.json")
    raw=("\n".join(json.dumps(r,sort_keys=True,separators=(",",":"),ensure_ascii=False) for r in sorted(rows,key=lambda r:str(key(r,product))))+"\n").encode()
    with data_path.open("xb") as handle:handle.write(raw)
    now=datetime.now(timezone.utc).isoformat()
    manifest={"schema_version":"1","backup_contract_version":1,"snapshot_id":token,"source":"taifex","dataset":DATASETS[product],"product":product,"requested_start":day,"requested_end":day,"data_start":day,"data_end":day,"fetched_at":now,"record_count":len(rows),"data_path":str(data_path),"sha256":hashlib.sha256(raw).hexdigest(),"immutable":True,"primary_error":primary_error,"order_effect":"none","live_effect":"none"}
    if product=="TX-INSTITUTIONAL":manifest.update(investor="foreign",markets=["futures","options"],read_only=True,paper_effect="none")
    with manifest_path.open("x",encoding="utf-8") as handle:json.dump(manifest,handle,sort_keys=True)
    path=root/"latest-index.json"
    index=json.loads(path.read_bytes()) if path.is_file() else {"schema_version":"1","source":"taifex","dataset":DATASETS[product],"product":product,"snapshots":[]}
    index["snapshots"].append({"manifest_path":str(manifest_path),"manifest_sha256":digest(manifest_path),"data_path":str(data_path),"data_sha256":manifest["sha256"]})
    temporary=root/(".latest-index."+token+".tmp")
    with temporary.open("x",encoding="utf-8") as handle:json.dump(index,handle,sort_keys=True)
    temporary.replace(path)
