import tempfile,unittest,threading,copy
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from source_contract import bounds,sha,canonical,ContractError
from test_source_contract import fixture
from dev_preparation import *

class DevPreparationTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        base=Path(self.tmp.name);self.root=base/"data";self.auth=base/"auth"
        self.root.mkdir(mode=0o700);self.auth.mkdir(mode=0o700)
        self.key=Ed25519PrivateKey.generate();self.code="a"*64;self.identity=scope_identity(self.code)
        self.a=RehearsalAuthority(self.auth,self.key,self.identity,create=True)
        self.run="c"*32;self.grant=signed(self.key,grant_body(self.identity,self.run,self.a.genesis,100,200))
        self.calls=[];self.elig=Path(os.environ.get("D1002_ELIGIBILITY_PATH",str(Path(__file__).parent/"eligibility_metadata.json"))).read_bytes()
    def transport(self,url,limit):
        self.calls.append(url);base=url.removesuffix(".CHECKSUM").rsplit("/",1)[1].removesuffix(".zip")
        a,_,y,m=base.split("-");month=y+"-"+m
        raw,check=fixture(a,month,[bounds(month)[0]])
        return 200,url,check if url.endswith(".CHECKSUM") else raw
    def run_it(self,**kw):
        args=dict(authority=self.a,grant=self.grant,root=self.root,eligibility=self.elig,transport=self.transport,code_id=self.code,now=lambda:150);args.update(kw)
        return rehearsal_dev(**args)
    def test_full_dev_scope_and_replay(self):
        out=self.run_it()
        self.assertEqual(len(out["manifest"]["archives"]),124);self.assertEqual(len(self.calls),248)
        self.assertEqual(set(self.calls),{p["url"]+suffix for p in dev_plan() for suffix in ("",".CHECKSUM")})
        self.assertEqual(len(list(out["directory"].iterdir())),250)
        self.assertEqual(self.a.read()["status"],"COMPLETE")
        self.assertEqual(verify(self.key.public_key(),out["receipt"])["manifest_sha256"],sha(canonical(out["manifest"])))
        with self.assertRaises(ContractError):self.run_it()
        self.assertEqual(len(self.calls),248)
    def test_scope_expiry_and_forgery_before_transport(self):
        cases=[signed(self.key,self.grant["body"]|{"phase":"VAL"}),
               signed(self.key,self.grant["body"]|{"phase":"HOLDOUT"}),
               signed(self.key,self.grant["body"]|{"expires":140}),
               signed(Ed25519PrivateKey.generate(),self.grant["body"]),
               signed(self.key,self.grant["body"]|{"previous_head":"0"*64})]
        for grant in cases:
            with self.assertRaises(ContractError):self.run_it(grant=grant)
        with self.assertRaises(ContractError):self.run_it(eligibility=b"bad")
        self.assertEqual(self.calls,[]);self.assertEqual(self.a.read()["status"],"READY")
    def test_redirect_failure_quarantine_and_no_retry(self):
        def redirected(url,limit):self.calls.append(url);return 200,url+"/redirect",b"bad"
        with self.assertRaises(ContractError):self.run_it(transport=redirected)
        self.assertEqual(self.a.read()["status"],"CLAIMED")
        self.assertTrue((self.root/(self.run+".pending")).is_dir())
        self.assertFalse((self.root/self.run).exists())
        with self.assertRaises(ContractError):self.run_it()
        self.assertEqual(len(self.calls),1)
    def test_wrong_checksum_and_storage_scope(self):
        with self.assertRaises(ContractError):self.run_it(root=self.auth)
        self.assertEqual(self.calls,[])
        def altered(url,limit):
            status,final,data=self.transport(url,limit)
            return status,final,data if url.endswith(".CHECKSUM") else data+b"x"
        with self.assertRaises(ContractError):self.run_it(transport=altered)
        self.assertEqual(self.a.read()["status"],"CLAIMED")
        self.assertFalse((self.root/self.run).exists())
    def test_concurrency_and_restart(self):
        results=[];barrier=threading.Barrier(2)
        def claim():
            a=RehearsalAuthority(self.auth,self.key,self.identity);barrier.wait()
            try:a.claim(self.grant,now=150);results.append("won")
            except ContractError:results.append("denied")
        t=[threading.Thread(target=claim) for _ in range(2)]
        for x in t:x.start()
        for x in t:x.join()
        self.assertCountEqual(results,["won","denied"])
        self.assertEqual(RehearsalAuthority(self.auth,self.key,self.identity).read()["status"],"CLAIMED")
        with self.assertRaises(ContractError):self.run_it()
        self.assertEqual(self.calls,[])
    def test_formal_entry_inert(self):
        with self.assertRaisesRegex(ContractError,"DISABLED"):formal_dev(transport=self.transport)
        self.assertEqual(self.calls,[])
    def test_size_limit_and_expiry_midflight(self):
        times=iter([150,150,201])
        with self.assertRaises(ContractError):self.run_it(now=lambda:next(times))
        self.assertEqual(len(self.calls),1);self.assertEqual(self.a.read()["status"],"CLAIMED")
    def test_size_limit_adapter(self):
        with self.assertRaises(ContractError):fetch_fixture(lambda u,l:(200,u,b"x"*5),"fixture",4)

if __name__=="__main__":unittest.main()
