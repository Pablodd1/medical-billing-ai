# ============================================
# FILE: scripts/test_oa_connection.py
# PURPOSE: Safe Office Ally Communication & Authentication Diagnostic
#          Reads credentials strictly from .env / environment variables.
# ============================================

import os
import sys
import socket
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

import paramiko
import requests


def test_sftp():
    host = os.environ.get("OA_SFTP_HOST", "ftp10.officeally.com")
    port = int(os.environ.get("OA_SFTP_PORT", "22"))
    username = os.environ.get("OA_SFTP_USERNAME", "")
    password = os.environ.get("OA_SFTP_PASSWORD", "")

    print(f"=== [1] Testing Office Ally SFTP ({host}:{port}) ===")
    print(f"Username configured: {username[:4]}*** (len={len(username)}), Password len={len(password)}")

    try:
        ip = socket.gethostbyname(host)
        print(f"  [OK] DNS resolved: {host} -> {ip}")
    except Exception as e:
        print(f"  [FAIL] DNS resolution failed: {e}")
        return False

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(10)
    try:
        sock.connect((host, port))
        print(f"  [OK] TCP socket connected to {host}:{port}")
    except Exception as e:
        print(f"  [FAIL] TCP connection failed: {e}")
        return False

    transport = None
    try:
        transport = paramiko.Transport(sock)
        transport.start_client(timeout=10)
        print(f"  [OK] SSH handshake succeeded. Remote server banner: {transport.remote_version}")
        transport.auth_password(username=username, password=password)
        print("  [OK] SFTP Password Authentication SUCCEEDED!")
        sftp = paramiko.SFTPClient.from_transport(transport)
        root_items = sftp.listdir(".")
        print(f"  [OK] Remote root directory listing: {root_items}")
        for sub in ("/inbound", "/outbound", "inbound", "outbound"):
            try:
                items = sftp.listdir(sub)
                print(f"  [OK] Directory '{sub}' accessible ({len(items)} items): {items[:10]}")
            except Exception as sub_e:
                print(f"  [INFO] Directory '{sub}' check: {sub_e}")
        sftp.close()
        return True
    except paramiko.AuthenticationException as auth_err:
        print(f"  [AUTH FAIL] SFTP Authentication rejected by {host}: {auth_err}")
        return False
    except Exception as e:
        print(f"  [ERROR] SFTP error: {type(e).__name__}: {e}")
        return False
    finally:
        if transport:
            transport.close()


def test_realtime_soap():
    username = os.environ.get("OA_SFTP_USERNAME", "")
    password = os.environ.get("OA_SFTP_PASSWORD", "")
    print("\n=== [2] Testing Office Ally Real-Time CORE / SOAP Endpoints ===")
    urls = [
        "https://wsd.officeally.com/TransactionService/rtx.svc",
        "https://wsd.officeally.com/TransactionService/RealtimeTransaction.asmx",
    ]
    for url in urls:
        try:
            r = requests.get(url, timeout=10)
            print(f"  [OK] {url} reachable -> HTTP {r.status_code} ({len(r.text)} bytes)")
        except Exception as e:
            print(f"  [WARN] {url} -> {e}")

    # Test a CAQH CORE Connectivity Rule SOAP ping to rtx.svc
    soap_url = "https://wsd.officeally.com/TransactionService/rtx.svc"
    soap_env = f"""<?xml version="1.0" encoding="utf-8"?>
<soapenv:Envelope xmlns:soapenv="http://www.w3.org/2003/05/soap-envelope"
                  xmlns:cor="http://www.caqh.org/SOAP/WSDL/CORERule2.2.0.xsd"
                  xmlns:wsse="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">
  <soapenv:Header>
    <wsse:Security soapenv:mustUnderstand="true">
      <wsse:UsernameToken>
        <wsse:Username>{username}</wsse:Username>
        <wsse:Password>{password}</wsse:Password>
      </wsse:UsernameToken>
    </wsse:Security>
  </soapenv:Header>
  <soapenv:Body>
    <cor:COREEnvelopeRealTimeRequest>
      <PayloadType>X12_270_Request_005010X279A1</PayloadType>
      <ProcessingMode>RealTime</ProcessingMode>
      <PayloadID>TEST-PING-0001</PayloadID>
      <TimeStamp>2026-11-10T16:15:00Z</TimeStamp>
      <SenderID>{username}</SenderID>
      <ReceiverID>OFFALLY</ReceiverID>
      <CORERuleVersion>2.2.0</CORERuleVersion>
      <Payload>ISA*00*          *00*          *ZZ*{username.ljust(15)[:15]}*30*330897513      *261110*1115*^*00501*000000001*0*T*:~</Payload>
    </cor:COREEnvelopeRealTimeRequest>
  </soapenv:Body>
</soapenv:Envelope>"""
    try:
        headers = {"Content-Type": 'application/soap+xml; charset=utf-8; action="RealTimeTransaction"'}
        resp = requests.post(soap_url, data=soap_env.encode("utf-8"), headers=headers, timeout=15)
        print(f"  [SOAP Response] HTTP {resp.status_code}")
        print(f"  [SOAP Full Body]:\n{resp.text}")
    except Exception as e:
        print(f"  [SOAP Error]: {e}")


def test_other_oa_endpoints():
    print("\n=== [3] Checking Office Ally Service Center (https://sc.officeally.com) ===")
    try:
        r = requests.get("https://sc.officeally.com", timeout=10, allow_redirects=True)
        print(f"  [WEB] https://sc.officeally.com -> HTTP {r.status_code} | Auth URL: {r.url[:140]}")
    except Exception as e:
        print(f"  [WEB] https://sc.officeally.com -> {e}")


if __name__ == "__main__":
    test_sftp()
    test_realtime_soap()
    test_other_oa_endpoints()
