import calendar, io, os, unittest, zipfile
from email.message import Message
from pathlib import Path
from unittest.mock import patch, Mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import real_dev_acquirer as a
import real_dev_transport as t
from real_dev_verifier import verify_preparation
import real_dev_contract as r
from source_contract import ContractError, canonical, EXPERIMENT, ELIGIBILITY_SHA, sha

def fixture(p):
    z,c=r.names(p)
    y,m=map(int,p["month"].split("-"))
    stamp=calendar.timegm((y,m,1,0,0,0))*1000
    rows=[]
    for hour in range(48):
        if hour==28: continue
        s=stamp+hour*3600000
        v="0" if hour==4 else "0.0000000137"
        rows.append(f"{s},100.01,102.02,99.03,101.04,{v},{s+3599999},{v},2,0,0,0\n")
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_STORED) as f:
        f.writestr(zipfile.ZipInfo(z[:-4]+".csv"),"".join(rows))
    raw=buf.getvalue()
    return raw,(sha(raw)+"  "+z+"\n").encode()

class Storage:
    def __init__(self):self.objects={}
    def assert_scope(self,s,p):return p==r.source_plan()
    def inventory(self,p):return {k:len(v) for k,v in self.objects.items() if k.startswith(p)}
    def put_once(self,k,v):
        if k in self.objects:raise ContractError("overwrite")
        self.objects[k]=v

class TestPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elig=Path(os.environ["D1002_ELIGIBILITY_PATH"]).read_bytes()
        cls.raw={};cls.urls={}
        for p in r.source_plan():
            z,c=r.names(p);raw,check=fixture(p)
            cls.raw.update({z:raw,c:check})
            cls.urls.update({p["url"]:raw,p["url"]+".CHECKSUM":check})
    def setUp(self):
        self.key=Ed25519PrivateKey.generate()
        pub=self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
        self.pin=patch.object(a,"PUBLIC_PIN",pub);self.pin.start();self.addCleanup(self.pin.stop)
        self.scope=dict(epoch_id="REAL-DEV-TEST",run_id="1"*32,experiment=EXPERIMENT,
            mode=a.AUTHORITY_MODE,phase="DEV",is_authorization=True,formal_execution_authorized=False,
            plan_sha=r.PLAN_SHA,eligibility_sha=ELIGIBILITY_SHA,code_sha="2"*64,
            signing_pub=pub,audience="DEV_PREPARATION_ONLY",seed_git_sha="3"*40)
        self.scope.update(scope_sha=a.scope_hash(self.scope),seed_head=a.seed_hash(self.scope))
        body=self.scope|dict(not_before=900,expires=4400)
        self.grant=dict(body=body,signature=self.key.sign(canonical(body)).hex())
        self.auth=Mock(spec=["assert_genesis","claim"]);self.auth.assert_genesis.return_value=True
        self.auth.claim.side_effect=a.expected_claim
        self.storage=Storage();self.calls=[]
        self.budget=dict(plan="free",egress_available=a.HEADROOM_EGRESS,
                         object_storage_available=a.HEADROOM_STORAGE,paid_spend_blocked=True)
    def transport(self,url,cap,*,deadline):
        self.assertEqual(self.auth.claim.call_count,1)
        self.assertLessEqual(len(self.urls[url]),cap)
        self.assertEqual(deadline,1800)
        self.calls.append(url)
        return self.urls[url]
    def run_candidate(self,**kwargs):
        args=dict(scope=self.scope,grant=self.grant,code_sha="2"*64,eligibility=self.elig,
                  authority=self.auth,storage=self.storage,transport=self.transport,budget=self.budget,
                  wall=lambda:1000,mono=lambda:0)
        return a.acquire_candidate(**(args|kwargs))
    def test_full_pipeline(self):
        res=self.run_candidate()
        self.assertEqual(len(self.calls),248);self.assertEqual(len(set(self.calls)),248)
        self.assertEqual(len(self.storage.objects),329)
        root=a.prefix(self.scope)
        raw={k[len(root+"raw/"):]:v for k,v in self.storage.objects.items() if k.startswith(root+"raw/")}
        out={k[len(root+"prepared/"):]:v for k,v in self.storage.objects.items() if k.startswith(root+"prepared/")}
        self.assertEqual(raw,self.raw)
        ver=verify_preparation(raw,out,self.elig,run_id=self.scope["run_id"])
        for k in ("archive_records","artifact_records","raw_bytes","prepared_bytes","manifest_sha256"):
            self.assertEqual(res[k],ver[k],k)
        self.assertGreater(ver["gap_occurrences"],0)
        self.assertEqual(ver["status"],"INDEPENDENT_PREPARATION_VERIFIED_WITH_GAPS")
        self.assertFalse(ver["authorization_for_formal_execution"])
        native=next(k for k in out if k.endswith("native.jsonl.gz"))
        for change in ({native:b"bad"},{"prepared-manifest.json":b"{}"}):
            with self.assertRaises(ContractError):verify_preparation(raw,out|change,self.elig,run_id=self.scope["run_id"])
        with self.assertRaises(ContractError):verify_preparation(raw,out,self.elig,run_id="5"*32)
        with self.assertRaises(ContractError):verify_preparation(raw|{next(iter(raw)):b"bad"},out,self.elig,run_id=self.scope["run_id"])
        with self.assertRaises(ContractError):verify_preparation(raw,{k:v for k,v in out.items() if k!=native},self.elig,run_id=self.scope["run_id"])
        with self.assertRaises(ContractError):self.run_candidate()
        self.assertEqual(self.auth.claim.call_count,1)
    def test_preclaim_denials(self):
        for kw in (dict(grant=self.grant|{"signature":"0"*128}),dict(wall=lambda:4401),
                   dict(wall=lambda:3000),dict(budget=self.budget|{"egress_available":1}),
                   dict(code_sha="4"*64),dict(scope=self.scope|{"phase":"VAL"}),
                   dict(scope=self.scope|{"seed_head":"0"*64})):
            with self.assertRaises(ContractError):self.run_candidate(**kw)
        self.assertEqual(self.auth.claim.call_count,0)
        self.assertEqual(self.calls,[])
        self.assertFalse(self.storage.objects)
    def test_authority_and_storage_denials(self):
        self.auth.assert_genesis.return_value=False
        with self.assertRaises(ContractError):self.run_candidate()
        self.auth.assert_genesis.return_value=True
        self.storage.objects[a.prefix(self.scope)+"unexpected"]=b"x"
        with self.assertRaises(ContractError):self.run_candidate()
        self.storage.objects.clear();self.auth.claim.side_effect=None;self.auth.claim.return_value="0"*64
        with self.assertRaises(ContractError):self.run_candidate()
        self.assertEqual(self.auth.claim.call_count,1);self.assertFalse(self.calls)
    def test_failure_no_retries_or_stage(self):
        fail=Mock(side_effect=ContractError("network failure"))
        with self.assertRaises(ContractError):self.run_candidate(transport=fail)
        self.assertEqual(fail.call_count,1);self.assertFalse(self.storage.objects)
        with self.assertRaises(ContractError):a.real_execution()

class Response(io.BytesIO):
    def __init__(self,b,headers=(),status=200):
        super().__init__(b);self.status=status;self.headers=Message()
        for k,v in headers:self.headers[k]=v
        self.reads=0
    def read1(self,n):self.reads+=1;return super().read1(n)

class TestTransport(unittest.TestCase):
    def setUp(self):
        self.url=r.source_plan()[0]["url"]
    def direct(self,resp,cap=3):
        with patch.object(t.http.client,"HTTPSConnection") as maker:
            conn=maker.return_value;conn.getresponse.return_value=resp
            try:return t._direct_get(self.url,cap,10,clock=lambda:0)
            finally:
                self.assertEqual(maker.call_args.args,(t.HOST,443))
                ctx=maker.call_args.kwargs["context"]
                self.assertTrue(ctx.check_hostname)
                self.assertEqual(ctx.verify_mode,t.ssl.CERT_REQUIRED)
                self.assertEqual(conn.request.call_count,1)
                self.assertEqual(conn.request.call_args.args[0],"GET")
                self.assertEqual(conn.request.call_args.kwargs["headers"]["Accept-Encoding"],"identity")
                conn.close.assert_called_once()
    def test_valid_headers(self):
        self.assertEqual(self.direct(Response(b"abc",[("Content-Length","3")])),b"abc")
        self.assertEqual(self.direct(Response(b"abc",[("Transfer-Encoding","chunked")])),b"abc")
    def test_reject_responses(self):
        for resp in (Response(b"abc",status=301),Response(b"abc",[("Content-Length","3")]*2),
          Response(b"abc",[("Content-Encoding","gzip")]),
          Response(b"abc",[("Transfer-Encoding","chunked"),("Content-Length","3")]),
          Response(b"abcd"),Response(b"ab",[("Content-Length","3")]),Response(b"abc",[("Content-Length","4")])):
            with self.assertRaises(ContractError):self.direct(resp)
        self.assertRaises(ContractError,t._request_spec,self.url+"?x=1",3)
    def test_watchdog(self):
        with patch.object(t.multiprocessing,"get_context") as ctx:
            proc=ctx.return_value.Process.return_value
            proc.is_alive.side_effect=[True,True,False,False]
            with self.assertRaises(ContractError):t.bounded_get_candidate(self.url,3,deadline=90,clock=lambda:0)
            proc.terminate.assert_called_once();proc.kill.assert_called_once()
            self.assertEqual(proc.join.call_args_list[0].args,(45,))
