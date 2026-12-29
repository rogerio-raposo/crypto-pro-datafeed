"""Offline-tested acquisition coordinator candidate, not deployed.

Uses CP60 SQL claim formula and frozen contract. The real entry point remains
disabled until trusted authority, S3, SQL, anchor and budget adapters are wired.
"""
import re
import time
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from real_dev_contract import (source_plan,names,require,verify_archive,prepare_dataset,
                               RAW_CAP,ZIP_LIMIT,CHECKSUM_LIMIT,PLAN_SHA)
from source_contract import EXPERIMENT,ELIGIBILITY_SHA,canonical,sha,validate_eligibility,ContractError
AUTHORITY_MODE="REAL_DEV_PREPARATION_ONLY" # SQL/control; artifact mode kept unchanged in producer.
PUBLIC_PIN="47a9429d2777e360b99173e873bd9c1fe60b56ffcd5e70bf3623cabe8437b150"
MAX_ACQUIRE_SECONDS=1800
HEADROOM_EGRESS=2*1024**3
HEADROOM_STORAGE=1024**3
SCOPE_FIELDS={"epoch_id","run_id","experiment","mode","phase","is_authorization",
    "formal_execution_authorized","plan_sha","eligibility_sha","code_sha","signing_pub","audience"}
def hx(s,n):return isinstance(s,str) and re.fullmatch(f"[0-9a-f]{{{n}}}",s) is not None
def prefix(scope):return "d1-002-real-dev/"+scope["run_id"]+"/"
def scope_hash(scope):return sha(canonical({k:scope[k] for k in SCOPE_FIELDS}))
def seed_hash(scope):return sha(canonical({"kind":"REAL_DEV_GENESIS","scope_sha":scope_hash(scope)}))
def check_scope(s,code_sha):
    require(type(s) is dict and set(s)==SCOPE_FIELDS|{"scope_sha","seed_head","seed_git_sha"},"exact scope fields")
    require(isinstance(s["epoch_id"],str) and re.fullmatch(r"REAL-DEV-[A-Z0-9-]{1,48}",s["epoch_id"]) is not None and
            hx(s["run_id"],32) and hx(code_sha,64) and hx(s["seed_git_sha"],40),"scope IDs")
    require(s["experiment"]==EXPERIMENT and s["mode"]==AUTHORITY_MODE and s["phase"]=="DEV" and
            s["is_authorization"] is True and s["formal_execution_authorized"] is False and
            s["plan_sha"]==PLAN_SHA and s["eligibility_sha"]==ELIGIBILITY_SHA and s["code_sha"]==code_sha and
            s["signing_pub"]==PUBLIC_PIN and s["audience"]=="DEV_PREPARATION_ONLY","scope values")
    require(s["scope_sha"]==scope_hash(s) and s["seed_head"]==seed_hash(s),"scope and genesis digest")
    return s
def check_grant(s,g,now):
    require(type(g) is dict and set(g)=={"body","signature"} and hx(g["signature"],128),"grant envelope")
    b=g["body"]
    require(type(b) is dict and set(b)==set(s)|{"not_before","expires"} and all(b[k]==v for k,v in s.items()),"grant scope")
    require(type(b["not_before"]) is type(b["expires"]) is int and type(now) is int and
            b["not_before"]<=now<b["expires"] and 0<b["expires"]-b["not_before"]<=3600,"grant validity")
    try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC_PIN)).verify(bytes.fromhex(g["signature"]),canonical(b))
    except (InvalidSignature,ValueError) as e:raise ContractError("grant signature") from e
    return sha(canonical(g))
def expected_claim(s,grant_sha):
    require(hx(grant_sha,64),"grant digest")
    return sha(("REAL-DEV-CLAIM|"+"|".join([s["epoch_id"],s["run_id"],s["scope_sha"],s["seed_head"],
                                          s["seed_git_sha"],grant_sha])).encode("utf-8"))
def check_budget(b):
    require(type(b) is dict and set(b)=={"plan","egress_available","object_storage_available","paid_spend_blocked"} and
        b["plan"]=="free" and b["paid_spend_blocked"] is True and
        type(b["egress_available"]) is int and b["egress_available"]>=HEADROOM_EGRESS and
        type(b["object_storage_available"]) is int and b["object_storage_available"]>=HEADROOM_STORAGE,"budget headroom")

def acquire_candidate(*,scope,grant,code_sha,eligibility,authority,storage,transport,budget,
                      wall=lambda:int(time.time()),mono=time.monotonic):
    """Adapter contract: trusted authority verifies pinned genesis and claims
    atomically; trusted storage verifies exact SQL scope and fresh prefix.
    Transport must return bytes with bounded fixed-origin implementation. All
    live implementations remain unwired. No retries or resumption permitted.
    """
    s=check_scope(scope,code_sha);validate_eligibility(eligibility);check_budget(budget)
    now=wall();gsha=check_grant(s,grant,now);expires=grant["body"]["expires"]
    require(expires-now>MAX_ACQUIRE_SECONDS,"insufficient grant lifetime")
    deadline=mono()+MAX_ACQUIRE_SECONDS
    require(authority.assert_genesis(s) is True,"external genesis")
    require(storage.assert_scope(s,source_plan()) is True and storage.inventory(prefix(s))=={},"storage scope/prefix")
    require(wall()<expires and mono()<deadline,"claim deadline")
    claimed=authority.claim(s,gsha)
    require(claimed==expected_claim(s,gsha),"claim response")
    def active():
        require(grant["body"]["not_before"]<=wall()<expires and mono()<deadline,"acquisition deadline")
    src={};raw_total=0;archive_records=[]
    # No raw egress to object store until exact full acquisition has passed parser.
    for p in source_plan():
        zn,cn=names(p)
        for name,url,limit in [(cn,p["url"]+".CHECKSUM",CHECKSUM_LIMIT),(zn,p["url"],ZIP_LIMIT)]:
            active()
            cap=min(limit,RAW_CAP-raw_total)
            require(cap>0,"raw total cap")
            body=transport(url,cap,deadline=deadline)
            active();require(isinstance(body,bytes) and 0<len(body)<=cap,"transport cap")
            require(name not in src,"duplicate source")
            src[name]=body;raw_total+=len(body)
        _,record=verify_archive(p,src[zn],src[cn]);archive_records.append(record)
    active()
    prepared,manifest=prepare_dataset(src,eligibility,run_id=s["run_id"])
    active()
    # Same names as SQL artifact contract; separate raw/derived paths within private prefix.
    objects={prefix(s)+"raw/"+k:v for k,v in src.items()}|{prefix(s)+"prepared/"+k:v for k,v in prepared.items()}
    require(len(objects)==329,"248 raw + 81 prepared")
    require(storage.inventory(prefix(s))=={},"prefix changed")
    for key in sorted(objects):
        active()
        storage.put_once(key,objects[key]) # fail closed; no automatic retry
    active()
    require(storage.inventory(prefix(s))=={k:len(v) for k,v in objects.items()},"final inventory")
    meta={}
    for cell in manifest["cells"]:
        for item in [cell["native"]]+[cell["derived"][tf][kind] for tf in ("4h","1d") for kind in ("audit","analytical")]:
            require(item["path"] not in meta,"duplicate metadata")
            meta[item["path"]]=item
    raw_manifest=prepared["prepared-manifest.json"];dig=sha(raw_manifest)
    meta["prepared-manifest.json"]={"path":"prepared-manifest.json","rows":0,"canonical_sha256":dig,
                                   "stored_sha256":dig,"stored_bytes":len(raw_manifest)}
    return {"run_id":s["run_id"],"grant_sha256":gsha,"claim_head":claimed,"manifest_sha256":dig,
       "archive_records":archive_records,"artifact_records":sorted(meta.values(),key=lambda x:x["path"]),
       "raw_bytes":raw_total,"prepared_bytes":sum(map(len,prepared.values())),
       "status":"STAGED_PENDING_INDEPENDENT_VERIFICATION","authorization_for_formal_execution":False}

def real_execution(*args,**kwargs):
    raise ContractError("LIVE_REAL_DEV_ADAPTERS_NOT_DEPLOYED")
