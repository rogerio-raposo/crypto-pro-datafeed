"""Pure D1-002 source/preparation contract, offline fixture use only.
No network imports, workflow or real archive acquisition. Metadata availability
does not establish integrity. New experiment; legacy builders unchanged.
"""
import csv,io,json,zipfile,hashlib,re
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal,localcontext
from itertools import product

EXPERIMENT="ASSET-P1-D1-002"
SERIALIZATION="asset-p1-canonical-json-v0.1.0"
HOUR=3600000000;DAY=24*HOUR;PREFIX_DAYS=90
ASSETS=("BTCUSDT","ETHUSDT","SOLUSDT","XRPUSDT")
CALENDAR={
 "DEV":{"2021H1":("2021-01-01","2021-07-01"),"2022JUNNOV":("2022-06-01","2022-12-01"),"2023H1":("2023-01-01","2023-07-01"),"2023H2":("2023-07-01","2024-01-01")},
 "VAL":{"2025H1":("2025-01-01","2025-07-01"),"2025H2":("2025-07-01","2026-01-01")},
 "HOLDOUT":{"2026JANMAY":("2026-01-01","2026-06-01"),"2026JUNOCT":("2026-06-01","2026-11-01")}
}
ELIGIBILITY_SHA="fd04e9067ad55e94a8b787b6c0443b4bd68ac71701b826252a2829dd0cfed4ad"
class ContractError(ValueError):pass

def sha(data):return hashlib.sha256(data).hexdigest()
def canonical(obj):return (json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)+"\n").encode()
def jsonl(rows):return b"".join(canonical(r) for r in rows)
def us(d):return (d-date(1970,1,1)).days*DAY
def next_month(d):return (d.replace(day=28)+timedelta(days=4)).replace(day=1)
def months(start,end):
    d=start.replace(day=1)
    while d<end:
        yield d.strftime("%Y-%m");d=next_month(d)
def bounds(month):
    d=date.fromisoformat(month+"-01")
    if d.strftime("%Y-%m")!=month:raise ContractError("invalid month")
    return us(d),us(next_month(d))
def timestamp_unit(month):
    bounds(month)
    return "ms" if month<"2025-01" else "us"

def plan(phase):
    if phase not in CALENDAR:raise ContractError("unknown phase")
    rows=[]
    for a,(seg,(s,e)) in product(ASSETS,CALENDAR[phase].items()):
        start=date.fromisoformat(s);end=date.fromisoformat(e);prefix=start-timedelta(days=PREFIX_DAYS)
        rows.append({"asset":a,"segment":seg,"phase":phase,"start_us":us(start),"end_us":us(end),
                     "prefix_start_us":us(prefix),"archives":[{"month":m,"unit":timestamp_unit(m)} for m in months(prefix,end)]})
    return rows

def validate_eligibility(raw):
    if sha(raw)!=ELIGIBILITY_SHA:raise ContractError("frozen eligibility digest mismatch")
    x=json.loads(raw);roles={}
    for phase in CALENDAR:
        for row in plan(phase):
            for entry in row["archives"]:
                m=entry["month"];start,_=bounds(m)
                roles.setdefault(m,set()).add(phase+("_PREFIX" if start<row["start_us"] else "_SCORE"))
    expected={(a,m) for a in ASSETS for m in roles};actual={(r["asset"],r["month"]) for r in x["rows"]}
    if x["experiment_id"]!=EXPERIMENT or x["method"]!="HTTP_HEAD_ONLY" or x["prefix_days"]!=PREFIX_DAYS or len(actual)!=len(x["rows"]) or actual!=expected or x["archive_count"]!=len(expected) or x["head_requests_minimum"]!=2*len(expected) or not x["all_eligible"]:raise ContractError("eligibility scope mismatch")
    for r in x["rows"]:
        if r["roles"]!=sorted(roles[r["month"]]) or not r["eligible"] or not all(200<=r[k]<300 for k in ("zip_status","checksum_status")):raise ContractError("eligibility row mismatch")
    return {"experiment":EXPERIMENT,"status":"METADATA_ONLY","unique_archives":len(expected),"head_checks_minimum":2*len(expected),
            "phase_archive_counts":{p:len({(r["asset"],m["month"]) for r in plan(p) for m in r["archives"]}) for p in CALENDAR},"eligibility_sha256":sha(raw)}

def dec(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?",value):raise ContractError("noncanonical source decimal")
    d=Decimal(value)
    if not d.is_finite() or d<0:raise ContractError("invalid decimal")
    return d
def text(d):
    if d==0:return "0"
    s=format(d,"f")
    return s.rstrip("0").rstrip(".") if "." in s else s
def total(values):
    vals=list(values)
    with localcontext() as ctx:
        ctx.prec=max(28,max((v.adjusted() for v in vals),default=0)-min((v.as_tuple().exponent for v in vals),default=0)+len(str(len(vals)))+3)
        return sum(vals,Decimal(0))

def parse_archive(asset,month,archive,checksum):
    """Pure bytes-to-records, caller controls acquisition; fixtures only in this
    increment. Exact ZIP member identity and published checksum text."""
    if asset not in ASSETS:raise ContractError("asset not in frozen scope")
    base=f"{asset}-1h-{month}";unit=timestamp_unit(month);scale=1000 if unit=="ms" else 1
    if not isinstance(checksum,bytes):raise ContractError("checksum document must be bytes")
    fields=checksum.decode("utf-8").strip().split()
    if len(fields)!=2 or fields[1].lstrip("*")!=base+".zip" or not re.fullmatch(r"[0-9a-fA-F]{64}",fields[0]) or fields[0].lower()!=sha(archive):raise ContractError("checksum/name mismatch")
    start,end=bounds(month);rows=[]
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            if z.namelist()!=[base+".csv"]:raise ContractError("unexpected ZIP member identity")
            with z.open(base+".csv") as stream:
                reader=csv.reader(io.TextIOWrapper(stream,encoding="utf-8",newline=""),strict=True)
                for row in reader:
                    if len(row)!=12:raise ContractError("invalid kline column count")
                    if any(not re.fullmatch(r"[0-9]+",row[j]) for j in (0,6,8)):raise ContractError("invalid integer timestamp/trades")
                    t=int(row[0])*scale;close=int(row[6])*scale
                    if not start<=t<end or t%HOUR or close!=t+HOUR-scale:raise ContractError("timestamp month/unit/boundary mismatch")
                    if rows and t<=rows[-1]["open_time_us"]:raise ContractError("duplicate or nonchronological source row")
                    o,h,l,c,v,q=map(dec,[row[i] for i in (1,2,3,4,5,7)])
                    if min(o,h,l,c)<=0 or h<max(o,c) or l>min(o,c) or l>h:raise ContractError("invalid OHLC")
                    rows.append({"instrument":asset,"venue":"Binance Spot","market_type":"spot","timeframe":"1h",
                                 "open_time_us":t,"interval_end_us":t+HOUR,"source_close_time_us":close,"source_timestamp_unit":unit,
                                 "open":text(o),"high":text(h),"low":text(l),"close":text(c),"volume":text(v),"quote_volume":text(q),
                                 "trade_count":int(row[8]),"data_origin":"NATIVE","data_quality_flags":["ZERO_VOLUME"] if v==0 else []})
    except (zipfile.BadZipFile,csv.Error,UnicodeError) as e:raise ContractError("invalid ZIP/CSV") from e
    if not rows:raise ContractError("empty archive")
    return rows,{"asset":asset,"month":month,"source_timestamp_unit":unit,"archive_sha256":sha(archive),"checksum_document_sha256":sha(checksum),"row_count":len(rows)}

def derive_window(asset,start,end,native,tf,*,dataset_version):
    """Full target bucket audit; missing even at bounds is explicit.
    Only complete buckets reach the analytical stream; no gap bridge."""
    step={"4h":4*HOUR,"1d":DAY}.get(tf)
    if not step or start>=end or start%step or end%step or not dataset_version:raise ContractError("invalid target window")
    prev=None;by={}
    for x in native:
        t=x["open_time_us"]
        if x["instrument"]!=asset or x["timeframe"]!="1h" or x["interval_end_us"]!=t+HOUR or t%HOUR or (prev is not None and t<=prev) or not start<=t<end:raise ContractError("native cell scope")
        prev=t;by[t]=x
    audit=[];analysis=[];island=0;last=None;gaps=[]
    for t in range(start,end,step):
        ts=list(range(t,t+step,HOUR));group=[by[x] for x in ts if x in by];missing=[x for x in ts if x not in by];gaps.extend(missing)
        complete=not missing
        r={"instrument":asset,"venue":"Binance Spot","market_type":"spot","timeframe":tf,"source_timeframe":"1h",
           "dataset_version":dataset_version,"open_time_us":t,"interval_end_us":t+step,"data_origin":"DERIVED","complete":complete,
           "data_quality_flags":sorted({f for g in group for f in g["data_quality_flags"]}|({"MISSING_INTERVAL"} if missing else set())),
           "missing_native_open_times_us":missing,"observed_native_bars":len(group)}
        if group:
            r.update(open=group[0]["open"],high=text(max(dec(x["high"]) for x in group)),low=text(min(dec(x["low"]) for x in group)),close=group[-1]["close"],
                     volume=text(total(dec(x["volume"]) for x in group)),quote_volume=text(total(dec(x["quote_volume"]) for x in group)),trade_count=sum(x["trade_count"] for x in group))
        else:r.update(open=None,high=None,low=None,close=None,volume=None,quote_volume=None,trade_count=None)
        audit.append(r)
        if not complete:continue
        if last is None or t!=last+step:island+=1
        analysis.append(r|{"analysis_island_id":f"{dataset_version}-{tf}-I{island:03d}"});last=t
    return {"audit":audit,"analytical":analysis,"missing_native_open_times_us":gaps,"audit_sha256":sha(jsonl(audit)),
            "analytical_sha256":sha(jsonl(analysis)),"status":"GAPS_REQUIRE_ADJUDICATION" if gaps else "COMPLETE"}

def fixture_cell(phase,asset,segment,archives):
    """Exact full 90d maximum prefix + scored window, source bytes injected
    solely for offline rehearsal. Missing intervals exposed, not approved.
    No acquisition and no formal artifact packaging."""
    p=next((r for r in plan(phase) if r["asset"]==asset and r["segment"]==segment),None)
    if p is None or set(archives)!={m["month"] for m in p["archives"]}:raise ContractError("archive plan mismatch")
    native=[];provenance=[]
    for q in p["archives"]:
        rows,a=parse_archive(asset,q["month"],*archives[q["month"]]);provenance.append(a)
        native.extend(x for x in rows if p["prefix_start_us"]<=x["open_time_us"]<p["end_us"])
    version=f"{EXPERIMENT}-{phase}-{asset}-{segment}-REHEARSAL"
    native=[x|{"dataset_version":version} for x in native]
    out={tf:derive_window(asset,p["prefix_start_us"],p["end_us"],native,tf,dataset_version=version) for tf in ("4h","1d")}
    if out["4h"]["missing_native_open_times_us"]!=out["1d"]["missing_native_open_times_us"]:raise ContractError("resample gap mismatch")
    manifest={"experiment":EXPERIMENT,"mode":"OFFLINE_REHEARSAL","serialization":SERIALIZATION,"plan":p,"provenance":provenance,"native_sha256":sha(jsonl(native)),
              "missing_native_open_times_us":out["4h"]["missing_native_open_times_us"],"derived":{tf:{k:v[k] for k in ("audit_sha256","analytical_sha256","status")} for tf,v in out.items()}}
    return {"manifest":manifest|{"manifest_sha256":sha(canonical(manifest))},"native":native,"derived":out}

def formal_acquisition(*args,**kwargs):
    raise ContractError("FORMAL_ACQUISITION_DISABLED")
