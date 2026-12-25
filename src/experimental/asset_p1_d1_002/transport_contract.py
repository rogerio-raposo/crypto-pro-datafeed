"""Network transport implementation prepared but disabled at entry.
No requests are made by import, tests, or the formal placeholder.
"""
from urllib.request import Request,build_opener,HTTPRedirectHandler,HTTPSHandler
from urllib.error import HTTPError
import ssl
from dev_preparation import dev_plan,ZIP_LIMIT,CHECKSUM_LIMIT,require

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def _scope(url,limit):
    allowed={p["url"]:ZIP_LIMIT for p in dev_plan()}
    allowed.update({p["url"]+".CHECKSUM":CHECKSUM_LIMIT for p in dev_plan()})
    require(url in allowed and limit==allowed[url],"DEV URL/limit outside frozen plan")

def _consume(response,url,limit):
    require(response.status==200 and response.geturl()==url,"HTTP status/redirect")
    require(response.headers.get("Content-Encoding","identity").lower()=="identity","unexpected content encoding")
    size=response.headers.get("Content-Length")
    if size is not None:
        require(size.isascii() and size.isdecimal() and 0<int(size)<=limit,"HTTP size")
    chunks=[];n=0
    while True:
        chunk=response.read(min(65536,limit+1-n))
        if not chunk:break
        n+=len(chunk);require(n<=limit,"stream size");chunks.append(chunk)
    require(n>0 and (size is None or n==int(size)),"empty/truncated HTTP body")
    return 200,url,b"".join(chunks)

def formal_https_transport(url,limit):
    # Hard stop at the entry point, before Request, opener, DNS or network.
    _scope(url,limit)
    raise RuntimeError("FORMAL_HTTPS_TRANSPORT_DISABLED")
    # Deliberately no active opener invocation in this increment.
    # Proposed deployment: HTTPSHandler(context=ssl.create_default_context()),
    # NoRedirect(), explicit environment proxy policy, timeout, overall deadline;
    # call _consume only after grant/authority claim and enforce exact URL.
