"""DEV real preparation candidate, OFFLINE validation only.
No network operations or formal D1 evaluation. Storage/authority adapters not active.
"""
import gzip, io, json, hashlib, time, re, zipfile
from pathlib import Path
from datetime import datetime, timezone
from source_contract import (EXPERIMENT, ELIGIBILITY_SHA, HOUR, DAY, plan, parse_archive,
                             derive_window, canonical, jsonl, sha, validate_eligibility, ContractError)
BASE="https://data.binance.vision/data/spot/monthly/klines"
MODE="DEV_REAL_PREPARATION_ONLY"
ZIP_LIMIT=20*1024*1024
CHECKSUM_LIMIT=4096
RAW_CAP=128*1024*1024
DERIVED_CAP=256*1024*1024
PAIR_COUNT=124
PLAN_SHA="f3aa6cc60aef887b949babbced7ac737b02bdaf8576b36b029edc9e8007a6c57"
def require(ok,msg):
    if not ok:raise ContractError(msg)
def source_plan():
    pairs=sorted({(r["asset"],m["month"]) for r in plan("DEV") for m in r["archives"]})
    out=[{"asset":a,"month":m,"url":f"{BASE}/{a}/1h/{a}-1h-{m}.zip"} for a,m in pairs]
    require(len(out)==PAIR_COUNT and sha(canonical(out))==PLAN_SHA,"frozen DEV plan")
    return out
def names(r):
    fn=r["url"].rsplit("/",1)[-1]
    return (fn,fn+".CHECKSUM")
def bounds_for_url(url):
    allow={r["url"]:ZIP_LIMIT for r in source_plan()}
    allow.update({r["url"]+".CHECKSUM":CHECKSUM_LIMIT for r in source_plan()})
    require(url in allow,"DEV origin/phase/URL scope")
    return allow[url]
def check_body(response,url,*,clock,deadline,cap=None):
    """Consume a response object from a future TLS-only adapter. No opener here."""
    limit=bounds_for_url(url)
    if cap is not None:limit=min(limit,cap)
    require(limit>0 and clock()<deadline,"deadline or budget exhausted")
    require(response.status==200 and response.geturl()==url,"HTTP status/redirect")
    require(response.headers.get("Content-Encoding","identity").lower()=="identity","encoded response")
    size=response.headers.get("Content-Length")
    require(size is None or (size.isascii() and size.isdecimal() and 0<int(size)<=limit),"HTTP size")
    out=bytearray()
    reader=getattr(response,"read1",response.read)
    while True:
        require(clock()<deadline,"HTTP deadline")
        part=reader(min(65536,limit+1-len(out)))
        require(clock()<deadline and isinstance(part,bytes),"HTTP deadline/response")
        if not part:break
        out.extend(part); require(len(out)<=limit,"HTTP stream cap")
    require(out and (size is None or len(out)==int(size)),"empty/truncated response")
    return bytes(out)
def verify_archive(r,raw,check):
    require(r in source_plan() and 0<len(raw)<=ZIP_LIMIT and 0<len(check)<=CHECKSUM_LIMIT,"archive scope/size")
    zname,cname=names(r)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            members=z.infolist()
            require(len(members)==1 and members[0].filename==zname[:-4]+".csv" and not members[0].is_dir() and 0<members[0].file_size<=ZIP_LIMIT and not members[0].flag_bits&1,"ZIP member/size/encryption")
    except (zipfile.BadZipFile,OSError) as exc:raise ContractError("invalid ZIP container") from exc
    rows,prov=parse_archive(r["asset"],r["month"],raw,check)
    require(0<len(rows)<=744,"hourly month row bound")
    return rows,prov|{"archive_bytes":len(raw),"checksum_bytes":len(check)}
def gzip_bytes(raw):
    # Stable zero timestamp and no original filename; no compression algorithm in canonical data digest.
    b=io.BytesIO()
    with gzip.GzipFile(fileobj=b,mode="wb",filename="",mtime=0,compresslevel=6) as z:z.write(raw)
    return b.getvalue()
def prepare_dataset(source_files,eligibility,*,run_id):
    """Exact received raw file mapping; returns private artifact bytes, not an authorized dataset."""
    require(isinstance(run_id,str) and re.fullmatch("[0-9a-f]{32}",run_id),"run identifier")
    validate_eligibility(eligibility)
    pl=source_plan()
    require(set(source_files)=={n for r in pl for n in names(r)},"source inventory")
    require(all(isinstance(b,bytes) for b in source_files.values()) and sum(map(len,source_files.values()))<=RAW_CAP,"total raw cap")
    rows_by={};provenance={}
    for r in pl:
        key=(r["asset"],r["month"])
        z,c=names(r);rows_by[key],provenance[key]=verify_archive(r,source_files[z],source_files[c])
    files={};cells=[];gaps=0;size=0
    def emit(name,rows):
        nonlocal size
        require(name not in files,"duplicate artifact")
        raw=jsonl(rows);blob=gzip_bytes(raw);size+=len(blob)
        require(size<=DERIVED_CAP,"total prepared cap")
        files[name]=blob
        return {"path":name,"rows":len(rows),"canonical_sha256":sha(raw),"stored_sha256":sha(blob),"stored_bytes":len(blob)}
    for w in plan("DEV"):
        a,seg=w["asset"],w["segment"]
        prefix,end,score=w["prefix_start_us"],w["end_us"],w["start_us"]
        version=f"{EXPERIMENT}-DEV-{a}-{seg}-{run_id}"
        native=[x|{"dataset_version":version} for m in w["archives"] for x in rows_by[a,m["month"]] if prefix<=x["open_time_us"]<end]
        require(all(x["interval_end_us"]<=end for x in native),"native future interval")
        key=a+"-"+seg
        n=emit(key+"-native.jsonl.gz",native)
        audit={};gap_times={}
        for tf in ("4h","1d"):
            d=derive_window(a,prefix,end,native,tf,dataset_version=version)
            step=4*HOUR if tf=="4h" else DAY
            require(len(d["audit"])==(end-prefix)//step and all(x["interval_end_us"]<=end and x["open_time_us"]>=prefix for x in d["audit"]),"derived bounds")
            gap_times[tf]=d["missing_native_open_times_us"]
            audit[tf]={"audit":emit(key+"-"+tf+"-audit.jsonl.gz",d["audit"]),"analytical":emit(key+"-"+tf+"-analytical.jsonl.gz",d["analytical"]),"status":d["status"],"missing_count":len(gap_times[tf]),"missing_sha256":sha(canonical(gap_times[tf])),"scored_buckets":sum(x["open_time_us"]>=score for x in d["analytical"])}
        missing=gap_times["4h"]
        require(missing==gap_times["1d"] and len(missing)==(end-prefix)//HOUR-len(native),"gap conservation")
        gaps+=len(missing)
        cells.append({"plan":w,"dataset_version":version,"native":n,"derived":audit,"missing_native":len(missing),"missing_scored":sum(x>=score for x in missing),"provenance":[provenance[a,m["month"]] for m in w["archives"]]})
    require(len(cells)==16 and len(files)==80,"16 native + 32 audit + 32 analytical")
    manifest={"experiment":EXPERIMENT,"phase":"DEV","mode":MODE,"status":"GAPS_REQUIRE_ADJUDICATION" if gaps else "PREPARED_PENDING_INDEPENDENT_VERIFICATION","authorization_for_formal_execution":False,"run_id":run_id,"plan_sha256":PLAN_SHA,"eligibility_sha256":ELIGIBILITY_SHA,"raw_archive_count":len(provenance),"native_count":16,"analytical_cell_count":32,"gap_occurrences":gaps,"raw_bytes":sum(map(len,source_files.values())),"prepared_bytes":size,"cells":cells}
    m=canonical(manifest);require(len(m)<=2*1024*1024,"manifest cap")
    files["prepared-manifest.json"]=m
    return files,manifest
def formal_https_transport(*args,**kwargs):
    raise RuntimeError("REAL_DEV_TRANSPORT_NOT_DEPLOYED")
