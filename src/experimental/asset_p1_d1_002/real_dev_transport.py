"""Candidate fixed-host HTTPS reader. No deployed acquisition entry point.

The parent watchdog bounds the entire request, including DNS, TLS handshake,
headers and reads. No ambient proxy, redirect, retry, compression or cookies.
The orchestration adapter is deliberately not enabled by this module.
"""
import http.client
import multiprocessing
import os
import ssl
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from real_dev_contract import bounds_for_url, require

HOST = "data.binance.vision"
PORT = 443
REQUEST_SECONDS = 45
IO_SECONDS = 10

def _request_spec(url, cap):
    limit = bounds_for_url(url)
    require(type(cap) is int and 0 < cap <= limit, "request cap")
    p = urlsplit(url)
    require(p.scheme == "https" and p.netloc == HOST and not p.query and not p.fragment
            and not p.username and not p.password and p.path.startswith("/data/spot/monthly/klines/"),
            "fixed origin")
    return p.path, cap

def _direct_get(url, cap, deadline, *, clock=time.monotonic):
    path, cap = _request_spec(url, cap)
    remaining = deadline-clock()
    require(remaining > 0, "request deadline")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile="/etc/ssl/certs/ca-certificates.crt")
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    require(ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED, "TLS verification")
    # http.client uses direct sockets, no urllib handlers or environment proxies.
    conn = http.client.HTTPSConnection(HOST, PORT, timeout=min(IO_SECONDS,remaining), context=ctx)
    try:
        conn.connect()
        sock = conn.sock
        require(sock is not None and clock() < deadline, "TLS deadline")
        remaining=deadline-clock()
        require(remaining>0,"TLS deadline")
        sock.settimeout(min(IO_SECONDS,remaining))
        conn.request("GET", path, headers={"Accept-Encoding":"identity","Connection":"close",
                                          "User-Agent":"CPS-Asset-DEV-preparation/1"})
        resp = conn.getresponse()
        try:
            require(resp.status == 200 and clock() < deadline, "HTTP status/deadline")
            # Reject ambiguous lengths or encodings. Transfer-Encoding chunked is allowed
            # only with no Content-Length; HTTPResponse handles framing.
            lengths = resp.headers.get_all("Content-Length") or []
            enc = resp.headers.get_all("Content-Encoding") or []
            transfer = resp.headers.get_all("Transfer-Encoding") or []
            require(len(lengths)<=1 and len(enc)<=1 and len(transfer)<=1, "ambiguous HTTP headers")
            require(not enc or enc[0].strip().lower()=="identity", "encoded body")
            require(not transfer or (transfer[0].strip().lower()=="chunked" and not lengths), "transfer framing")
            declared=None
            if lengths:
                n=lengths[0]
                require(n.isascii() and n.isdecimal() and len(n)<=10, "invalid length")
                declared=int(n);require(0<declared<=cap,"declared length exceeds cap")
            out=bytearray()
            while True:
                remaining=deadline-clock()
                require(remaining>0,"body deadline")
                sock.settimeout(min(IO_SECONDS,remaining))
                part=resp.read1(min(65536,cap+1-len(out)))
                require(isinstance(part,bytes) and clock()<deadline,"body response/deadline")
                if not part: break
                out.extend(part)
                require(len(out)<=cap,"body cap")
            require(out and (declared is None or len(out)==declared),"empty or incomplete body")
            return bytes(out)
        finally:
            resp.close()
    finally:
        conn.close()

def _worker(url,cap,seconds,target):
    try:
        data=_direct_get(url,cap,time.monotonic()+seconds)
        # In the isolated parent-created private directory, exclusive file only.
        fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as f:f.write(data)
    except Exception:
        # no raw error/body, URL, response headers or environment in logs
        raise SystemExit(2)

def bounded_get_candidate(url,cap,*,deadline,clock=time.monotonic):
    """Internal candidate adapter. Future runner must validate a signed,
    single-use claim and scope before handing this function to acquisition.
    Not wired to any live workflow in this increment.
    """
    _request_spec(url,cap)
    seconds=min(REQUEST_SECONDS,deadline-clock())
    require(seconds>0,"overall acquisition deadline")
    with tempfile.TemporaryDirectory(prefix="cps-realdev-") as root:
        target=Path(root)/"body"
        proc=multiprocessing.get_context("spawn").Process(
            target=_worker,args=(url,cap,seconds,str(target)),daemon=True)
        proc.start()
        try:
            proc.join(max(0,min(seconds,deadline-clock())))
            if proc.is_alive():
                proc.terminate();proc.join(2)
                if proc.is_alive():proc.kill();proc.join(2)
                require(False,"request watchdog deadline")
            require(proc.exitcode==0 and clock()<deadline and target.is_file()
                    and not target.is_symlink(),"request failed or expired")
            require(0<target.stat().st_size<=cap,"worker body cap")
            data=target.read_bytes()
            require(0<len(data)<=cap and clock()<deadline,"worker result deadline/cap")
            return data
        finally:
            if proc.is_alive():proc.kill();proc.join(2)
            if not proc.is_alive():proc.close()
