"""Write a localhost self-signed cert into the shared TLS volume.

Used by the cert-init compose service. FreeSWITCH expects wss.pem to be the
certificate and private key concatenated.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path


CNF = """[req]
distinguished_name = dn
x509_extensions = v3_req
prompt = no
[dn]
CN = 127.0.0.1
[v3_req]
subjectAltName = DNS:localhost,IP:127.0.0.1
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
"""


def main() -> int:
    dest = Path(os.environ.get("CERTS_DIR", "/certs"))
    dest.mkdir(parents=True, exist_ok=True)
    wss = dest / "wss.pem"
    if wss.exists() and wss.stat().st_size > 0 and os.environ.get("FORCE_CERT") != "1":
        print(f"certificate already present at {wss}")
        return 0

    key = dest / "privkey.pem"
    crt = dest / "server.crt"
    cnf = dest / "openssl.cnf"
    cnf.write_text(CNF, encoding="utf-8")
    subprocess.check_call(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-sha256",
            "-days",
            "825",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(crt),
            "-config",
            str(cnf),
            "-extensions",
            "v3_req",
        ]
    )
    wss.write_bytes(crt.read_bytes() + b"\n" + key.read_bytes())
    for name in ("agent.pem", "dtls-srtp.pem", "tls.pem"):
        (dest / name).write_bytes(wss.read_bytes())
    (dest / "cafile.pem").write_bytes(crt.read_bytes())
    os.chmod(wss, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP)
    print(f"wrote {wss}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
