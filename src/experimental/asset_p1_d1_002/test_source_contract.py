import unittest,io,zipfile,csv
from source_contract import *

def fixture(asset,month,starts):
    base=f"{asset}-1h-{month}";scale=1000 if timestamp_unit(month)=="ms" else 1
    data=io.StringIO(newline="");w=csv.writer(data,lineterminator="\n")
    for t in starts:w.writerow([t//scale,"100.0","102","99","101","1.20",(t+HOUR)//scale-1,"120","2","0","0","0"])
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        info=zipfile.ZipInfo(base+".csv",date_time=(2000,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;z.writestr(info,data.getvalue())
    raw=buf.getvalue();return raw,f"{sha(raw)}  {base}.zip\n".encode()

class SourceTest(unittest.TestCase):
    def test_units_and_checksum(self):
        for m in ("2024-12","2025-01"):
            t,_=bounds(m);payload=fixture("BTCUSDT",m,[t,t+HOUR])
            rows,p=parse_archive("BTCUSDT",m,*payload)
            self.assertEqual(rows[0]["open_time_us"],t);self.assertEqual(rows[0]["interval_end_us"],t+HOUR)
            self.assertEqual(rows[0]["open"],"100");self.assertEqual(p["source_timestamp_unit"],timestamp_unit(m))
            with self.assertRaises(ContractError):parse_archive("BTCUSDT",m,payload[0]+b"x",payload[1])
            with self.assertRaises(ContractError):parse_archive("ETHUSDT",m,*payload)
    def test_malformed_and_duplicate(self):
        t,_=bounds("2025-01")
        with self.assertRaises(ContractError):parse_archive("BTCUSDT","2025-01",*fixture("BTCUSDT","2025-01",[t,t]))
        with self.assertRaises(ContractError):parse_archive("BTCUSDT","2025-01",*fixture("BTCUSDT","2025-01",[t+1]))
        # Valid checksum with timestamp in wrong month, not inferred by magnitude.
        with self.assertRaises(ContractError):parse_archive("BTCUSDT","2025-01",*fixture("BTCUSDT","2025-01",[t-DAY]))
    def test_empty_bucket_and_island(self):
        t,_=bounds("2025-01")
        starts=[t+j*HOUR for j in range(16) if j not in (4,5,6,7,12)]
        rows,_=parse_archive("BTCUSDT","2025-01",*fixture("BTCUSDT","2025-01",starts))
        x=derive_window("BTCUSDT",t,t+16*HOUR,rows,"4h",dataset_version="TEST")
        self.assertEqual(len(x["audit"]),4);self.assertEqual(len(x["analytical"]),2)
        self.assertEqual(x["status"],"GAPS_REQUIRE_ADJUDICATION")
        self.assertIsNone(x["audit"][1]["open"]);self.assertFalse(x["audit"][3]["complete"])
        self.assertNotEqual(x["analytical"][0]["analysis_island_id"],x["analytical"][1]["analysis_island_id"])
        self.assertEqual(x["analytical"][0]["volume"],"4.8")
    def test_plan_and_no_acquisition(self):
        self.assertEqual([len(plan(p)) for p in CALENDAR],[16,8,8])
        self.assertEqual(plan("VAL")[0]["archives"][0]["month"],"2024-10")
        with self.assertRaises(ContractError):formal_acquisition()
    def test_fixture_cell_provenance(self):
        p=plan("VAL")[0];a=p["asset"]
        archive={m["month"]:fixture(a,m["month"],[bounds(m["month"])[0]]) for m in p["archives"]}
        r=fixture_cell("VAL",a,p["segment"],archive)
        self.assertEqual(r["manifest"]["mode"],"OFFLINE_REHEARSAL")
        self.assertEqual(len(r["manifest"]["provenance"]),len(p["archives"]))
        self.assertTrue(r["manifest"]["missing_native_open_times_us"])
        self.assertEqual(sha(canonical({k:v for k,v in r["manifest"].items() if k!="manifest_sha256"})),r["manifest"]["manifest_sha256"])
if __name__=="__main__":unittest.main()
