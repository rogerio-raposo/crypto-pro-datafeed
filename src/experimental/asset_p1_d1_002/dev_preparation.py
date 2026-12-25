"""DEV-only, offline acquisition rehearsal. No HTTP implementation.
A formal entry point fails before invoking storage, authority or transport.
The mock authority must be replaced by an isolated operational service.
"""
import os,stat,sqlite3,zipfile,io,json
from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone
from cryptography.exceptions import InvalidSignature
from source_contract import (EXPERIMENT,ELIGIBILITY_SHA,plan,sha,canonical,
                             validate_eligibility,parse_archive,ContractError)

MODE="OFFLINE_REHEARSAL"
BASE="https://data.binance.vision/data/spot/monthly/klines"
ZIP_LIMIT=20*1024*1024
CHECKSUM_LIMIT=4096
UNCOMPRESSED_LIMIT=20*1024*1024

def require(ok,msg):
    if not ok:raise ContractError(msg)

def dev_plan():
    pairs=sorted({(p["asset"],m["month"]) for p in plan("DEV") for m in p["archives"]})
    require(len(pairs)==124,"DEV scope")
    return [{"asset":a,"month":m,"url":f"{BASE}/{a}/1h/{a}-1h-{m}.zip"} for a,m in pairs]

def signed(key,body):
    return {"body":body,"signature":key.sign(canonical(body)).hex()}

def verify(public,envelope):
    try:
        require(set(envelope)=={"body","signature"},"signature envelope")
        public.verify(bytes.fromhex(envelope["signature"]),canonical(envelope["body"]))
        return envelope["body"]
    except (InvalidSignature,ValueError,TypeError,KeyError) as e:raise ContractError("signature invalid") from e

def scope_identity(code_id):
    require(isinstance(code_id,str) and len(code_id)==64 and all(c in "0123456789abcdef" for c in code_id),"code digest")
    return {"experiment":EXPERIMENT,"mode":MODE,"phase":"DEV","plan_sha256":sha(canonical(dev_plan())),
            "eligibility_sha256":ELIGIBILITY_SHA,"code_sha256":code_id,"audience":"DEV_PREPARATION_ONLY"}

def epoch():
    return int(datetime.now(timezone.utc).timestamp())

def grant_body(identity,run_id,head,not_before,expires):
    return identity|{"run_id":run_id,"previous_head":head,"not_before":not_before,"expires":expires}

def safe_id(x):
    return isinstance(x,str) and len(x)==32 and all(c in "0123456789abcdef" for c in x)

def private_dir(path):
    p=Path(path)
    require(p.is_absolute() and p.resolve()==p and p.is_dir(),"private absolute directory needed")
    info=p.stat()
    require(info.st_uid==os.getuid() and stat.S_IMODE(info.st_mode)==0o700,"private owner-only directory needed")
    return p

class RehearsalAuthority:
    """Local stand-in for isolated append-only authority; test keys only.
    Independent DB, atomic CAS, signed terminal receipt, no auto-resume.
    """
    def __init__(self,root,key,identity,*,create=False):
        self.root=private_dir(root);self.path=self.root/"authority.sqlite";self.key=key;self.identity=identity
        self.genesis=sha(canonical(identity|{"state":"GENESIS"}))
        if create:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
            with closing(self._db()) as db,db:
                db.executescript("CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1),head TEXT, status TEXT, run TEXT, receipt TEXT);")
                db.execute("INSERT INTO state VALUES(1,?,'READY',NULL,NULL)",(self.genesis,))
        require(self.path.is_file() and not self.path.is_symlink() and stat.S_IMODE(self.path.stat().st_mode)==0o600,"authority file")
    def _db(self):return sqlite3.connect(self.path,timeout=10)
    def claim(self,envelope,*,now):
        body=verify(self.key.public_key(),envelope)
        require(set(body)==set(self.identity)|{"run_id","previous_head","not_before","expires"} and all(body.get(k)==v for k,v in self.identity.items()),"grant scope")
        require(safe_id(body["run_id"]) and type(body["not_before"])==type(body["expires"])==int and body["not_before"]<=now<body["expires"] and 0<body["expires"]-body["not_before"]<=3600,"grant time/id")
        with closing(self._db()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            head,status,_,_=db.execute("SELECT head,status,run,receipt FROM state WHERE id=1").fetchone()
            require(status=="READY" and head==body["previous_head"]==self.genesis,"stale/replayed grant or incomplete prior run")
            new=sha(canonical({"previous":head,"grant":envelope,"state":"CLAIMED"}))
            db.execute("UPDATE state SET head=?, status='CLAIMED',run=? WHERE id=1",(new,body["run_id"]))
        return new
    def finish(self,run,head,manifest_sha,*,now):
        with closing(self._db()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            require(db.execute("SELECT head,status,run FROM state WHERE id=1").fetchone()==(head,"CLAIMED",run),"invalid terminal transition")
            body=self.identity|{"run_id":run,"previous_head":head,"manifest_sha256":manifest_sha,"completed_at":now,"status":"REHEARSAL_COMPLETE"}
            result=signed(self.key,body)
            db.execute("UPDATE state SET head=?,status='COMPLETE',receipt=? WHERE id=1",(sha(canonical(result)),canonical(result).decode()))
        return result
    def read(self):
        with closing(self._db()) as db:
            head,status,run,receipt=db.execute("SELECT head,status,run,receipt FROM state WHERE id=1").fetchone()
        return {"head":head,"status":status,"run_id":run,"receipt":json.loads(receipt) if receipt else None}

def write_once(path,data):
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(data);f.flush();os.fsync(f.fileno())

def sync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def fetch_fixture(transport,url,limit):
    # Adapter is fixture-only. A real transport must enforce TLS, exact host,
    # no redirects and streaming size limits *before* buffering.
    status,final_url,body=transport(url,limit)
    require(status==200 and final_url==url and isinstance(body,bytes) and 0<len(body)<=limit,"transport status/redirect/size")
    return body

def rehearsal_dev(*,authority,grant,root,eligibility,transport,code_id,now=epoch):
    identity=scope_identity(code_id)
    require(authority.identity==identity,"authority identity")
    validate_eligibility(eligibility)
    root=private_dir(root)
    require(root!=authority.root and root not in authority.root.parents and authority.root not in root.parents,"authority/storage separation")
    body=verify(authority.key.public_key(),grant)
    require(safe_id(body.get("run_id")),"run identity")
    run=body["run_id"]
    # Claim before any source access, exclusive staging. Any failure leaves
    # CLAIMED (or COMPLETE with missing publication); never auto-retry.
    head=authority.claim(grant,now=now())
    stage=root/(run+".pending");stage.mkdir(mode=0o700)
    rows=[]
    for p in dev_plan():
        require(body["not_before"]<=now()<body["expires"],"grant expired during run")
        checksum=fetch_fixture(transport,p["url"]+".CHECKSUM",CHECKSUM_LIMIT)
        require(body["not_before"]<=now()<body["expires"],"grant expired during run")
        archive=fetch_fixture(transport,p["url"],ZIP_LIMIT)
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            require(len(z.infolist())==1 and z.infolist()[0].file_size<=UNCOMPRESSED_LIMIT,"ZIP size/scope")
        _,prov=parse_archive(p["asset"],p["month"],archive,checksum)
        filename=p["url"].rsplit("/",1)[1]
        write_once(stage/filename,archive);write_once(stage/(filename+".CHECKSUM"),checksum)
        rows.append(p|prov|{"filename":filename,"archive_bytes":len(archive),"checksum_bytes":len(checksum)})
    manifest=identity|{"run_id":run,"grant_sha256":sha(canonical(grant)),"claim_head":head,"archives":rows,"status":"REHEARSAL_SOURCE_ONLY"}
    raw=canonical(manifest);write_once(stage/"manifest.json",raw);sync_dir(stage)
    # Finish in authority first. If crash before rename, no eligible artifact.
    finished=now()
    require(body["not_before"]<=finished<body["expires"],"grant expired before completion")
    receipt=authority.finish(run,head,sha(raw),now=finished)
    write_once(stage/"receipt.json",canonical(receipt));sync_dir(stage)
    dest=root/run
    require(not dest.exists(),"destination exists")
    stage.rename(dest);sync_dir(root)
    return {"manifest":manifest,"receipt":receipt,"directory":dest}

def formal_dev(*args,**kwargs):
    raise ContractError("FORMAL_DEV_PREPARATION_DISABLED")
