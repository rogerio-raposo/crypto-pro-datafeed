import io, unittest, zipfile, calendar, hashlib, gzip, json, os
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone
import real_dev_contract as r
from source_contract import ContractError,HOUR,DAY,plan
class Response(io.BytesIO):
    status=200
    def __init__(self,url,data,headers=None):
        super().__init__(data);self.url=url;self.headers=headers or {}
    def geturl(self):return self.url
def fixture(row):
    name=r.names(row)[0]
    year,month=map(int,row["month"].split("-"))
    stamp=calendar.timegm(datetime(year,month,1,tzinfo=timezone.utc).utctimetuple())*1000
    data=f"{stamp},100,102,99,101,1,{stamp+3599999},120,2,0,0,0\n".encode()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_STORED) as z:z.writestr(zipfile.ZipInfo(name[:-4]+".csv"),data)
    raw=buf.getvalue()
    return raw,(r.sha(raw)+"  "+name+"\n").encode()
class TestRealPrep(unittest.TestCase):
    def test_frozen_scope(self):
        p=r.source_plan()
        self.assertEqual(len(p),124)
        self.assertEqual(len(plan("DEV")),16)
        self.assertEqual(sum((x["end_us"]-x["prefix_start_us"])//HOUR for x in plan("DEV")),104544)
        for u in [p[0]["url"]+"?redirect=1",p[0]["url"].replace("2020-10","2025-01"),p[0]["url"].replace("https:","http:")]:
            with self.assertRaises(ContractError):r.bounds_for_url(u)
        with self.assertRaises(RuntimeError):r.formal_https_transport()
    def test_response_bounds(self):
        u=r.source_plan()[0]["url"]
        self.assertEqual(r.check_body(Response(u,b"abc",{"Content-Length":"3"}),u,clock=lambda:0,deadline=1),b"abc")
        for x in [Response(u,b"abcd"),Response(u,b"ab",{"Content-Length":"3"}),Response(u,b"a",{"Content-Encoding":"gzip"}),Response(u+"x",b"abc")]:
            with self.assertRaises(ContractError):r.check_body(x,u,clock=lambda:0,deadline=1,cap=3)
        with self.assertRaises(ContractError):r.check_body(Response(u,b"a"),u,clock=lambda:2,deadline=1)
    def test_archive_rejects(self):
        p=r.source_plan()[0];raw,check=fixture(p)
        self.assertEqual(len(r.verify_archive(p,raw,check)[0]),1)
        for a,b in [(raw,b"0"*64),(raw+b"corrupt",check),(b"bad",check)]:
            with self.assertRaises(ContractError):r.verify_archive(p,a,b)
    def test_full_synthetic_preparation(self):
        src={}
        for p in r.source_plan():
            for n,b in zip(r.names(p),fixture(p)):src[n]=b
        eligibility=Path(os.environ["D1002_ELIGIBILITY_PATH"])
        raw=eligibility.read_bytes()
        out,manifest=r.prepare_dataset(src,raw,run_id="1"*32)
        self.assertEqual((manifest["native_count"],manifest["analytical_cell_count"],len(out)),(16,32,81))
        self.assertEqual(manifest["status"],"GAPS_REQUIRE_ADJUDICATION")
        self.assertFalse(manifest["authorization_for_formal_execution"])
        self.assertGreater(manifest["gap_occurrences"],0)
        self.assertEqual(out,r.prepare_dataset(src,raw,run_id="1"*32)[0])
        for cell in manifest["cells"]:
            self.assertEqual(cell["derived"]["4h"]["missing_sha256"],cell["derived"]["1d"]["missing_sha256"])
            for tf in ("4h","1d"):
                ar=cell["derived"][tf]["audit"]
                decoded=[json.loads(line) for line in gzip.decompress(out[ar["path"]]).splitlines()]
                missing=[v for b in decoded for v in b["missing_native_open_times_us"]]
                self.assertEqual(r.sha(r.canonical(missing)),cell["derived"][tf]["missing_sha256"])
            item=cell["native"]
            self.assertEqual(r.sha(gzip.decompress(out[item["path"]])),item["canonical_sha256"])
        del src[next(iter(src))]
        with self.assertRaises(ContractError):r.prepare_dataset(src,raw,run_id="1"*32)
if __name__=="__main__":unittest.main()
