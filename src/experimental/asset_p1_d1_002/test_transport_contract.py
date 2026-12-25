import io,unittest
from dev_preparation import dev_plan,ZIP_LIMIT,CHECKSUM_LIMIT,ContractError
from transport_contract import _scope,_consume,formal_https_transport,NoRedirect
class Response(io.BytesIO):
    def __init__(self,url,body,headers=None,status=200):
        super().__init__(body);self.url=url;self.headers=headers or {};self.status=status
    def geturl(self):return self.url
class TransportTest(unittest.TestCase):
    def test_disabled_and_scope(self):
        url=dev_plan()[0]["url"]
        with self.assertRaisesRegex(RuntimeError,"DISABLED"):formal_https_transport(url,ZIP_LIMIT)
        for bad in (url.replace("data.binance.vision","elsewhere.example"),url.replace("2020-10","2025-01"),url+"?x=1"):
            with self.assertRaises(ContractError):_scope(bad,ZIP_LIMIT)
        with self.assertRaises(ContractError):_scope(url,CHECKSUM_LIMIT)
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,"",{},url))
    def test_streaming_body_boundaries(self):
        u=dev_plan()[0]["url"]
        self.assertEqual(_consume(Response(u,b"abc",{"Content-Length":"3"}),u,3),(200,u,b"abc"))
        for r in (Response(u,b"abcd"),Response(u,b"ab",{"Content-Length":"3"}),Response(u,b"abc",{"Content-Length":"4"}),Response(u+"x",b"abc"),Response(u,b"abc",status=302),Response(u,b"abc",{"Content-Encoding":"gzip"}),Response(u,b"")):
            with self.assertRaises(ContractError):_consume(r,u,3)
if __name__=="__main__":unittest.main()
