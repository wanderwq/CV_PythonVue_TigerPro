"""Pinned peer CMS envelopes for the disconnected SE7 installer and HTTP relay."""
import hashlib
import json
import ssl
import subprocess
from pathlib import Path


def identity(cert):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(cert).read_text())).hexdigest()[:32]


def cms(blob, *args):
    result = subprocess.run(["/usr/bin/openssl","cms",*map(str,args)], input=blob,
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=45)
    if result.returncode:
        raise ValueError("设备身份或交付文件校验失败")
    return result.stdout


def pack(home, peer, data):
    raw=json.dumps(data,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
    encrypted=cms(raw,"-encrypt","-binary","-aes-256-cbc","-outform","DER",peer)
    return cms(encrypted,"-sign","-binary","-nodetach","-signer",home/"cert.pem",
               "-inkey",home/"key.pem","-md","sha256","-outform","DER")


def unpack(home, peer, blob):
    encrypted=cms(blob,"-verify","-binary","-inform","DER","-nointern","-certfile",peer,
                  "-CAfile",peer,"-purpose","any","-partial_chain")
    raw=cms(encrypted,"-decrypt","-binary","-inform","DER","-recip",home/"cert.pem","-inkey",home/"key.pem")
    obj=json.loads(raw)
    if type(obj)!=dict:
        raise ValueError("消息格式错误")
    return obj
