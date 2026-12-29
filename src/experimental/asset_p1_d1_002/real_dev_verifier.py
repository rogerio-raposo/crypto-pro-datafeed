"""Independent real DEV artifact reconstruction from immutable raw bytes.

Only frozen scope/canonical serialization are shared. Does not call the producer's
parse_archive, derive_window, prepare_dataset, verify_archive or gzip encoder.
No networking or authority state mutation.
"""
import csv
import gzip
import io
import json
import re
import zipfile
from decimal import Decimal
from real_dev_contract import (source_plan,names,require,ZIP_LIMIT,CHECKSUM_LIMIT,
                               RAW_CAP,DERIVED_CAP,PLAN_SHA,MODE)
from source_contract import (EXPERIMENT,ELIGIBILITY_SHA,HOUR,DAY,plan,bounds,
                             timestamp_unit,sha,canonical,validate_eligibility,ContractError)

MANIFEST="prepared-manifest.json"
MANIFEST_CAP=2*1024*1024

def _decimal(value):
    require(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?",value) is not None,"source decimal")
    return Decimal(value)

def _txt(x):
    v=format(x,"f")
    return ("0" if not x else v.rstrip("0").rstrip(".") if "." in v else v)

def _sum_exact(values):
    # Scaled integer summation, independent of decimal context and producer.
    seq=[Decimal(v).as_tuple() for v in values]
    if not seq:return "0"
    scale=max(0,*(-v.exponent for v in seq))
    n=sum(int("".join(map(str,v.digits)))*10**(v.exponent+scale) for v in seq)
    return _txt(Decimal((0,tuple(map(int,str(n))),-scale)))

def _parse(pair,raw,check):
    a,m=pair["asset"],pair["month"];zn,cn=names(pair)
    require(0<len(raw)<=ZIP_LIMIT and 0<len(check)<=CHECKSUM_LIMIT,"raw file bounds")
    try:
        fields=check.decode("utf-8").strip().split()
        require(len(fields)==2 and fields[0].lower()==sha(raw) and fields[1].lstrip("*")==zn,"checksum reconstruction")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            members=z.infolist()
            require(len(members)==1,"one member")
            member=members[0]
            require(member.filename==zn[:-4]+".csv" and not member.is_dir() and not member.flag_bits&1 and
                    0<member.file_size<=ZIP_LIMIT,"member bounds")
            with z.open(member) as f: data=f.read(ZIP_LIMIT+1)
            require(len(data)==member.file_size<=ZIP_LIMIT,"decompressed bounds")
        unit=timestamp_unit(m);scale=1000 if unit=="ms" else 1
        lower,upper=bounds(m); rows=[]
        for i,values in enumerate(csv.reader(io.StringIO(data.decode("utf-8"),newline=""),strict=True)):
            require(i<744 and len(values)==12,"hourly archive dimensions")
            require(all(re.fullmatch("[0-9]+",values[j]) for j in (0,6,8)),"integer fields")
            t=int(values[0])*scale;csrc=int(values[6])*scale
            require(lower<=t<upper and t%HOUR==0 and csrc==t+HOUR-scale and
                    (not rows or rows[-1]["open_time_us"]<t),"source ordering/unit/bounds")
            o,h,l,c,v,q=[_decimal(values[j]) for j in (1,2,3,4,5,7)]
            require(0<l<=min(o,c)<=max(o,c)<=h,"OHLC range")
            rows.append(dict(instrument=a,venue="Binance Spot",market_type="spot",timeframe="1h",
              open_time_us=t,interval_end_us=t+HOUR,source_close_time_us=csrc,source_timestamp_unit=unit,
              open=_txt(o),high=_txt(h),low=_txt(l),close=_txt(c),volume=_txt(v),quote_volume=_txt(q),
              trade_count=int(values[8]),data_origin="NATIVE",data_quality_flags=["ZERO_VOLUME"] if not v else []))
        require(rows,"empty raw archive")
    except (UnicodeError,csv.Error,zipfile.BadZipFile,OSError) as e:
        raise ContractError("invalid independent raw archive") from e
    return rows,dict(asset=a,month=m,source_timestamp_unit=unit,archive_sha256=sha(raw),
        checksum_document_sha256=sha(check),row_count=len(rows),archive_bytes=len(raw),checksum_bytes=len(check))

def _bucketize(a,prefix,end,rows,tf,version):
    step={"4h":4*HOUR,"1d":DAY}[tf]
    # Group observed bars by UTC bucket rather than walking native slots as producer.
    groups={}
    for x in rows:
        t=x["open_time_us"];b=(t//step)*step
        require(prefix<=t<end and x["interval_end_us"]<=end and prefix<=b<end,"causal bounds")
        groups.setdefault(b,[]).append(x)
    audit=[];analytical=[];gaps=[];island=0;prev=None
    for b in range(prefix,end,step):
        observed=sorted(groups.get(b,[]),key=lambda x:x["open_time_us"])
        present={x["open_time_us"] for x in observed}
        require(len(present)==len(observed),"duplicate native bar")
        missing=sorted(set(range(b,b+step,HOUR))-present)
        gaps.extend(missing);complete=not missing
        flags=sorted({f for x in observed for f in x["data_quality_flags"]}|({"MISSING_INTERVAL"} if missing else set()))
        row=dict(instrument=a,venue="Binance Spot",market_type="spot",timeframe=tf,source_timeframe="1h",
          dataset_version=version,open_time_us=b,interval_end_us=b+step,data_origin="DERIVED",complete=complete,
          data_quality_flags=flags,missing_native_open_times_us=missing,observed_native_bars=len(observed))
        if observed:
            row.update(open=observed[0]["open"],high=_txt(max(Decimal(x["high"]) for x in observed)),
              low=_txt(min(Decimal(x["low"]) for x in observed)),close=observed[-1]["close"],
              volume=_sum_exact(x["volume"] for x in observed),quote_volume=_sum_exact(x["quote_volume"] for x in observed),
              trade_count=sum(x["trade_count"] for x in observed))
        else:
            row.update(open=None,high=None,low=None,close=None,volume=None,quote_volume=None,trade_count=None)
        audit.append(row)
        if complete:
            if prev is None or prev+step!=b:island+=1
            analytical.append(row|{"analysis_island_id":f"{version}-{tf}-I{island:03d}"})
            prev=b
    return audit,analytical,gaps

def verify_preparation(raw_files,prepared,eligibility,*,run_id):
    require(isinstance(run_id,str) and re.fullmatch("[0-9a-f]{32}",run_id) is not None,"run identifier")
    validate_eligibility(eligibility)
    frozen=source_plan()
    require(set(raw_files)=={n for p in frozen for n in names(p)} and
            all(isinstance(v,bytes) for v in raw_files.values()),"raw inventory")
    raw_bytes=sum(map(len,raw_files.values()));require(0<raw_bytes<=RAW_CAP,"raw cap")
    require(len(prepared)==81 and MANIFEST in prepared and all(isinstance(v,bytes) for v in prepared.values()),"prepared inventory")
    require(0<len(prepared[MANIFEST])<=MANIFEST_CAP,"manifest cap")
    stored_bytes=sum(len(v) for k,v in prepared.items() if k!=MANIFEST)
    require(0<stored_bytes<=DERIVED_CAP,"stored cap")
    archive={};prov={}
    for pair in frozen:
        z,c=names(pair);k=(pair["asset"],pair["month"])
        archive[k],prov[k]=_parse(pair,raw_files[z],raw_files[c])
    seen=set();cells=[];gap_total=0;metadata=[]
    def compare(name,rows):
        require(name not in seen and name in prepared,"artifact inventory")
        seen.add(name);expected=b"".join(canonical(x) for x in rows);blob=prepared[name]
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(blob),mode="rb") as f:
                actual=f.read(len(expected)+1)
                require(actual==expected and f.read(1)==b"","canonical artifact mismatch")
        except (OSError,EOFError) as e:raise ContractError("invalid artifact gzip") from e
        item={"path":name,"rows":len(rows),"canonical_sha256":sha(expected),
              "stored_sha256":sha(blob),"stored_bytes":len(blob)}
        metadata.append(item);return item
    for w in plan("DEV"):
        a,seg=w["asset"],w["segment"];p,e,s=w["prefix_start_us"],w["end_us"],w["start_us"]
        ver=f"{EXPERIMENT}-DEV-{a}-{seg}-{run_id}";key=a+"-"+seg
        rows=sorted([x|{"dataset_version":ver} for m in w["archives"] for x in archive[a,m["month"]]
                     if p<=x["open_time_us"]<e],key=lambda x:x["open_time_us"])
        require(len({x["open_time_us"] for x in rows})==len(rows),"native duplicate")
        n=compare(key+"-native.jsonl.gz",rows);derived={};gap_lists=[]
        for tf in ("4h","1d"):
            audit,analytical,missing=_bucketize(a,p,e,rows,tf,ver)
            gap_lists.append(missing)
            derived[tf]={"audit":compare(key+"-"+tf+"-audit.jsonl.gz",audit),
                         "analytical":compare(key+"-"+tf+"-analytical.jsonl.gz",analytical),
                         "status":"GAPS_REQUIRE_ADJUDICATION" if missing else "COMPLETE",
                         "missing_count":len(missing),"missing_sha256":sha(canonical(missing)),
                         "scored_buckets":sum(x["open_time_us"]>=s for x in analytical)}
        missing=gap_lists[0]
        require(missing==gap_lists[1] and len(missing)==(e-p)//HOUR-len(rows),"gap conservation")
        gap_total+=len(missing)
        cells.append({"plan":w,"dataset_version":ver,"native":n,"derived":derived,
             "missing_native":len(missing),"missing_scored":sum(t>=s for t in missing),
             "provenance":[prov[a,m["month"]] for m in w["archives"]]})
    require(len(cells)==16 and len(seen)==80 and set(prepared)==seen|{MANIFEST},"exact artifact set")
    expected={"experiment":EXPERIMENT,"phase":"DEV","mode":MODE,
       "status":"GAPS_REQUIRE_ADJUDICATION" if gap_total else "PREPARED_PENDING_INDEPENDENT_VERIFICATION",
       "authorization_for_formal_execution":False,"run_id":run_id,"plan_sha256":PLAN_SHA,
       "eligibility_sha256":ELIGIBILITY_SHA,"raw_archive_count":len(prov),"native_count":16,
       "analytical_cell_count":32,"gap_occurrences":gap_total,"raw_bytes":raw_bytes,"prepared_bytes":stored_bytes,"cells":cells}
    require(prepared[MANIFEST]==canonical(expected),"manifest reconstruction mismatch")
    digest=sha(prepared[MANIFEST])
    metadata.append({"path":MANIFEST,"rows":0,"canonical_sha256":digest,"stored_sha256":digest,"stored_bytes":len(prepared[MANIFEST])})
    return {"manifest_sha256":digest,"archive_records":[prov[p["asset"],p["month"]] for p in frozen],
        "artifact_records":sorted(metadata,key=lambda x:x["path"]),"gap_occurrences":gap_total,
        "raw_bytes":raw_bytes,"prepared_bytes":stored_bytes+len(prepared[MANIFEST]),
        "status":"INDEPENDENT_PREPARATION_VERIFIED_WITH_GAPS" if gap_total else "INDEPENDENT_PREPARATION_VERIFIED",
        "authorization_for_formal_execution":False}
