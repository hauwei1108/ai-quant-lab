"""Exact-date official data for validating a FinMind backup; no trading authority.

The public OpenAPI publishes its available dates, not arbitrary historical
ranges. Never silently substitute the newest date for the requested date.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import csv
import gzip
import hashlib
import io
import json
import math
import re
import urllib.error
import urllib.request
import zipfile

from tools.market.lib.sources import MarketSourceError

BASE = "https://openapi.taifex.com.tw/v1/"
FUTURES = "DailyMarketReportFut"
POSITIONS = "MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate"
OPTIONS = "MarketDataOfMajorInstitutionalTradersDetailsOfCallsAndPutsBytheDate"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
FUTURES_CSV_COLUMNS = {
    "日期":"Date","契約代號":"Contract","到期月份(週別)":"ContractMonth(Week)",
    "開盤價":"Open","最高價":"High","最低價":"Low","最後成交價":"Last",
    "合計成交量":"Volume","結算價":"SettlementPrice","未沖銷契約數":"OpenInterest",
    "交易時段":"TradingSession",
}
INSTITUTIONAL_CONTRACTS = {"TX":"TX","臺股期貨":"TX","TXO":"TXO","臺指選擇權":"TXO"}
INSTITUTIONAL_CSV_COLUMNS = {
    "日期":"Date","商品名稱":"ContractCode","身份別":"Item","買賣權別":"CallPut",
    "多方交易口數":"TradingVolume(Long)","買方交易口數":"TradingVolume(Long)",
    "空方交易口數":"TradingVolume(Short)","賣方交易口數":"TradingVolume(Short)",
    "多方未平倉口數":"OpenInterest(Long)","買方未平倉口數":"OpenInterest(Long)",
    "空方未平倉口數":"OpenInterest(Short)","賣方未平倉口數":"OpenInterest(Short)",
}


def _required_fields(endpoint):
    if endpoint==FUTURES:
        return {"Date","Contract","TradingSession","ContractMonth(Week)","Open","High","Low","Last","Volume","SettlementPrice","OpenInterest"}
    fields={"Date","ContractCode","Item","TradingVolume(Long)","TradingVolume(Short)","OpenInterest(Long)","OpenInterest(Short)"}
    return fields | ({"CallPut"} if endpoint==OPTIONS else set())


def _error(code, message, details=None):
    return MarketSourceError(4, code, message, details)


def _decode_document(raw, endpoint, details):
    """Honor bounded standard download encodings; never execute provider content."""
    if raw.startswith(b"\x1f\x8b"):
        details["response_kind"]="gzip"
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as zipped:
            raw=zipped.read(MAX_RESPONSE_BYTES+1)
    elif raw.startswith(b"PK\x03\x04"):
        details["response_kind"]="zip"
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members=[m for m in archive.infolist() if not m.is_dir()]
            if len(members)!=1 or members[0].flag_bits & 1 or members[0].file_size>MAX_RESPONSE_BYTES:
                raise _error("taifex_archive_invalid","Expected one bounded unencrypted data file",details)
            # No archive path is extracted to the filesystem.
            with archive.open(members[0]) as member: raw=member.read(MAX_RESPONSE_BYTES+1)
    if len(raw)>MAX_RESPONSE_BYTES:
        raise _error("taifex_response_too_large","Decoded response exceeded its bound",details)
    encoding="utf-16" if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig"
    text=raw.decode(encoding)
    stripped=text.lstrip()
    if stripped.startswith(("[","{")):
        def unique_object(pairs):
            result={}
            for key,value in pairs:
                if key in result:raise _error("taifex_json_schema_invalid","Duplicate JSON field",details)
                result[key]=value
            return result
        return json.loads(text,object_pairs_hook=unique_object)
    # Swagger explicitly offers text/csv as well as JSON. Accept only its
    # endpoint-specific named header, never an arbitrary tabular/HTML response.
    reader=csv.DictReader(io.StringIO(text))
    required=_required_fields(endpoint)
    if reader.fieldnames:
        columns=FUTURES_CSV_COLUMNS if endpoint==FUTURES else INSTITUTIONAL_CSV_COLUMNS
        reader.fieldnames=[columns.get(name,name) for name in reader.fieldnames]
    if reader.fieldnames and required <= set(reader.fieldnames):
        if len(reader.fieldnames)!=len(set(reader.fieldnames)) or any(not name for name in reader.fieldnames):
            raise _error("taifex_csv_header_invalid","Duplicate or empty CSV column",details)
        details["response_kind"]="csv"
        rows=list(reader)
        if any(None in row or any(value is None for value in row.values()) for row in rows):
            raise _error("taifex_csv_row_invalid","CSV row width differs from its header",details)
        return rows
    if stripped.startswith("<"): details["response_kind"]="html"
    elif reader.fieldnames and 2 < len(reader.fieldnames) <= 40 and all(isinstance(name,str) and len(name)<=64 and "<" not in name for name in reader.fieldnames):
        details["header_fields"]=reader.fieldnames
    raise _error("taifex_response_invalid","TAIFEX response is not a recognized data document",details)


def fetch_document(endpoint):
    if endpoint not in {FUTURES, POSITIONS, OPTIONS}:
        raise _error("taifex_endpoint_invalid", "Unregistered TAIFEX endpoint")
    req = urllib.request.Request(BASE + endpoint, headers={"Accept":"application/json", "User-Agent":"AI-Quant-Lab-Market-Tool/1"})
    response_details = {}
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            response_details = {"content_type":str(response.headers.get("Content-Type", ""))[:128],
                                "content_encoding":str(response.headers.get("Content-Encoding", ""))[:64],
                                "response_bytes":len(raw),"response_kind":"html" if raw.lstrip().startswith(b"<") else "non_json"}
        if len(raw) > MAX_RESPONSE_BYTES:
            raise _error("taifex_response_too_large", "TAIFEX response exceeded its bound")
        rows = _decode_document(raw,endpoint,response_details)
    except urllib.error.HTTPError as exc:
        raise MarketSourceError(6,"taifex_http_error","TAIFEX rejected the request",{"http_status":exc.code}) from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise MarketSourceError(6,"taifex_unavailable","TAIFEX is unavailable") from exc
    except (UnicodeError, json.JSONDecodeError, csv.Error, gzip.BadGzipFile, zipfile.BadZipFile, EOFError) as exc:
        raise _error("taifex_response_invalid","TAIFEX did not return valid JSON",response_details) from exc
    if not isinstance(rows,list) or not rows or not all(isinstance(row,dict) for row in rows):
        raise _error("taifex_response_invalid","TAIFEX response is not a nonempty row list")
    return rows


def _day(value):
    text = str(value).strip()
    for fmt in ("%Y%m%d", "%Y/%m/%d", "%Y-%m-%d"):
        try: return datetime.strptime(text,fmt).date().isoformat()
        except ValueError: pass
    raise _error("taifex_date_invalid","TAIFEX date is invalid")


def _decimal(value, *, integer=False, missing=None):
    text=str(value).strip().replace(",", "")
    if text in {"", "-", "--", "None", "NULL"} and missing is not None: return Decimal(missing)
    if len(text)>512: raise _error("taifex_value_invalid","Numeric field exceeds its bound")
    try: number=Decimal(text)
    except InvalidOperation as exc: raise _error("taifex_value_invalid","TAIFEX numeric field is invalid") from exc
    if not number.is_finite() or number < 0 or integer and number != number.to_integral_value() or number.adjusted()>308 or number.as_tuple().exponent < -308:
        raise _error("taifex_value_invalid","TAIFEX numeric field is outside its contract")
    return number


def _number(value, *, integer=False, missing=None):
    number=_decimal(value,integer=integer,missing=missing)
    result=int(number) if integer else float(number)
    if not integer and not math.isfinite(result):
        raise _error("taifex_value_invalid","Numeric conversion overflow")
    return result


def _field_number(row, field, *, integer=False, missing=None):
    try:
        return _decimal(row.get(field),integer=integer,missing=missing)
    except MarketSourceError as exc:
        value=str(row.get(field,"" )).strip()
        exc.details.update(field=field,contract=str(row.get("Contract",row.get("ContractCode","")))[:48],
                           contract_month=str(row.get("ContractMonth(Week)",""))[:16],
                           trading_session=str(row.get("TradingSession",""))[:24],
                           missing_marker=value if value in {"","-","--","---","None","NULL"} else None)
        raise


def _decimal_text(number):
    # Decimal.normalize applies the ambient precision and can hide differences.
    text=format(number,"f")
    if "." in text: text=text.rstrip("0").rstrip(".")
    return text if number else "0"


def _source_shape(rows, contract_field):
    """Only public schema/date/identity labels; never numerical records or body."""
    dates=set(); invalid_dates=0
    for row in rows:
        try:dates.add(_day(row.get("Date")))
        except MarketSourceError:invalid_dates+=1
    labels=lambda field:sorted({str(r.get(field,""))[:48] for r in rows})[:24]
    return {"available_dates":sorted(dates)[-5:],"invalid_date_count":invalid_dates,
            "contract_labels":labels(contract_field),"investor_labels":labels("Item")}


def futures_rows(rows, product, trading_date):
    if product not in {"TX","TMF"}: raise _error("taifex_product_invalid","Unsupported futures product")
    day = date.fromisoformat(trading_date).isoformat()
    output=[]; seen=set()
    sessions={"一般":"position","一般交易時段":"position","盤後":"after_market","盤後交易時段":"after_market"}
    for row in rows:
        if str(row.get("Contract", "")).strip()!=product: continue
        if _day(row.get("Date")) != day: continue
        if _required_fields(FUTURES) - set(row):
            raise _error("taifex_schema_mismatch","Futures source is missing required columns",{"missing_fields":sorted(_required_fields(FUTURES)-set(row))})
        contract=str(row.get("ContractMonth(Week)", "")).strip()
        # The frozen consumers use outright monthly contracts only.
        if not re.fullmatch(r"\d{6}",contract): continue
        try: datetime.strptime(contract,"%Y%m")
        except ValueError as exc: raise _error("taifex_contract_invalid","Invalid delivery month") from exc
        session=sessions.get(str(row.get("TradingSession", "")).strip())
        if session is None: raise _error("taifex_session_invalid","Unknown trading session")
        volume=int(_field_number(row,"Volume",integer=True))
        if volume==0: continue
        key=(day,product,contract,session)
        if key in seen: raise _error("taifex_duplicate_identity","Duplicate futures identity")
        seen.add(key)
        price_fields=(("open","Open"),("max","High"),("min","Low"),("close","Last"))
        unavailable=[dest for dest,src in price_fields if str(row[src]).strip() in {"","-","--","NULL","None"}]
        # Preserve provider-declared missing cells with an explicit marker and
        # the legacy numeric sentinel. This is not a usable zero price. Parity
        # still requires the primary to have exactly the same numeric values.
        prices={dest:_field_number(row,src,missing=0) for dest,src in price_fields}
        usable={key:value for key,value in prices.items() if key not in unavailable}
        if (any(value<=0 for value in usable.values())
            or "max" in usable and any(usable["max"]<usable[k] for k in ("open","close","min") if k in usable)
            or "min" in usable and any(usable["min"]>usable[k] for k in ("open","close") if k in usable)):
            raise _error("taifex_ohlc_invalid","OHLC integrity failed")
        output.append({"date":day,"futures_id":product,"contract_date":contract,"trading_session":session,**{k:_decimal_text(v) for k,v in prices.items()},"volume":volume,"settlement_price":_decimal_text(_field_number(row,"SettlementPrice",missing=0)),"open_interest":int(_field_number(row,"OpenInterest",integer=True,missing=0)),**({"unavailable_price_fields":unavailable} if unavailable else {})})
    if not output: raise _error("taifex_requested_date_unavailable","No complete outright futures rows for the requested date",_source_shape(rows,"Contract"))
    return sorted(output,key=lambda r:(r["contract_date"],r["trading_session"]))


def institutional_rows(futures, options, trading_date):
    day=date.fromisoformat(trading_date).isoformat(); output=[]; seen=set()
    for market, product, rows in (("futures","TX",futures),("options","TXO",options)):
        for row in rows:
            if INSTITUTIONAL_CONTRACTS.get(str(row.get("ContractCode", "")).strip()) != product: continue
            if str(row.get("Item", "")).strip() not in {"外資","外資及陸資"}: continue
            if _day(row.get("Date")) != day: continue
            expected=_required_fields(POSITIONS if market=="futures" else OPTIONS)
            if expected-set(row):
                raise _error("taifex_schema_mismatch","Institutional source is missing required columns",{"missing_fields":sorted(expected-set(row))})
            option=None
            if market=="options":
                option={"買權":"call","賣權":"put","CALL":"call","PUT":"put"}.get(str(row.get("CallPut", "")).strip())
                if option is None: raise _error("taifex_option_type_invalid","Unknown call/put identity")
            key=(market,option)
            if key in seen: raise _error("taifex_duplicate_identity","Duplicate institutional identity")
            seen.add(key)
            values={dest:_number(row.get(src),integer=True) for dest,src in (("long_deal_volume","TradingVolume(Long)"),("short_deal_volume","TradingVolume(Short)"),("long_open_interest","OpenInterest(Long)"),("short_open_interest","OpenInterest(Short)"))}
            output.append({"date":day,"market":market,"product":product,"option_type":option,"investor":"foreign",**values,"observation_status":"complete"})
    if seen != {("futures",None),("options","call"),("options","put")}:
        raise _error("taifex_institutional_incomplete","Requested date needs exactly TX futures, TXO call and TXO put for foreign investors",{"futures":_source_shape(futures,"ContractCode"),"options":_source_shape(options,"ContractCode"),"matched_identity_count":len(seen)})
    return sorted(output,key=lambda r:(r["market"],str(r["option_type"])))


def fetch(dataset, product, trading_date):
    if dataset=="futures-daily" and product in {"TX","TMF"}:
        return futures_rows(fetch_document(FUTURES),product,trading_date)
    if dataset=="institutional-derivatives" and product=="TX-INSTITUTIONAL":
        return institutional_rows(fetch_document(POSITIONS),fetch_document(OPTIONS),trading_date)
    raise _error("taifex_backup_contract_invalid","Unsupported backup dataset/product")


def compare(primary, backup, dataset, product, trading_date):
    """Compare exactly the fields used by the frozen consumers; never vote."""
    if dataset=="futures-daily":
        keys=("date","futures_id","contract_date","trading_session")
        values=("open","max","min","close","volume","settlement_price","open_interest")
        primary=[r for r in primary if r.get("date")==trading_date and r.get("futures_id")==product and re.fullmatch(r"\d{6}",str(r.get("contract_date",""))) and _number(r.get("volume"),integer=True)>0]
    elif dataset=="institutional-derivatives" and product=="TX-INSTITUTIONAL":
        keys=("date","market","product","option_type","investor")
        values=("long_deal_volume","short_deal_volume","long_open_interest","short_open_interest")
        primary=[r for r in primary if r.get("date")==trading_date and r.get("investor")=="foreign"]
    else: raise _error("taifex_backup_contract_invalid","Unsupported comparison contract")
    def index(rows):
        result={}
        for r in rows:
            key=tuple(r.get(k) for k in keys)
            if key in result: raise _error("source_duplicate_identity","Source comparison has duplicate keys")
            try:
                result[key]={field:_decimal_text(_decimal(r[field],integer=field not in {"open","max","min","close","settlement_price"})) for field in values}
            except KeyError as exc:
                raise _error("source_comparison_field_missing","A required comparison field is missing") from exc
        return result
    left,right=index(primary),index(backup)
    if not left or not right: raise _error("source_comparison_empty","Both sources must provide complete requested-date observations")
    missing=len(left.keys()-right.keys()); extra=len(right.keys()-left.keys())
    differences=[]
    for key in sorted(left.keys() & right.keys(),key=str):
        for field in values:
            if left[key][field]!=right[key][field]: differences.append({"identity":dict(zip(keys,key)),"field":field,"primary":left[key][field],"backup":right[key][field]})
    digest=lambda rows:hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()
    return {"matched":not missing and not extra and not differences,"primary_record_count":len(left),"backup_record_count":len(right),"missing_identity_count":missing,"extra_identity_count":extra,"different_field_count":len(differences),"differences":differences[:20],"primary_normalized_sha256":digest(sorted(left.items(),key=str)),"backup_normalized_sha256":digest(sorted(right.items(),key=str)),"compared_fields":list(values),"source_activation":False,"transaction_authority":False,"live_effect":"none"}
