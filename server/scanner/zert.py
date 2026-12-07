"""Eigene Zertifikate für die Handy-Seite (#70). Die Live-Kamera gibt es im Browser nur über https.

Beim ersten Start erzeugt der PC eine eigene Zertifizierungsstelle (CA). Ihr Schlüssel verlässt den PC nie. Sie darf
nur Adressen im Heimnetz beglaubigen (Namensbeschränkung): Selbst wenn jemand ihren Schlüssel stähle, könnte er damit
keine echte Webseite fälschen. Damit unterschreibt der PC ein Server-Zertifikat für seine Adressen im Heimnetz und
erneuert es, wenn sich die Adresse ändert oder es bald abläuft. Wer die CA einmal auf dem Handy installiert, sieht keine
Warnung mehr, sonst tippt man die Warnung einmal weg.
"""
import datetime
import ipaddress
import os
import socket

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

HOME_NETS = [ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.0/8')]
SERVER_DAYS = 397  # iPhones nehmen Server-Zertifikate mit höchstens 825 Tagen, Browser mit 398
RENEW_DAYS = 30


def local_ips():
    """IPv4-Adressen des PCs im Heimnetz, die wichtigste zuerst (die Route ins Internet)"""
    out = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1', 9))  # schickt nichts, wählt nur die Netzwerkkarte
            out.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        out += [a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    seen = []
    for ip in out:
        if ip not in seen and any(ipaddress.ip_address(ip) in n for n in HOME_NETS):
            seen.append(ip)
    return [ip for ip in seen if not ip.startswith('127.')] or ['127.0.0.1']


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _write(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)


def _pem_key(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def make_ca(name):
    key = _key()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Kartenscanner %s' % name),
                         x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Kartenscanner (nur Heimnetz)')])
    permitted = [x509.IPAddress(n) for n in HOME_NETS] + [x509.DNSName('kartenscanner.invalid')]
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(_now() - datetime.timedelta(days=1)).not_valid_after(_now() + datetime.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                                         encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.NameConstraints(permitted_subtrees=permitted, excluded_subtrees=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    return key, cert


def make_server(ca_key, ca_cert, ips):
    key = _key()
    cert = (x509.CertificateBuilder()
            # ohne Punkt: sonst prüfen manche Prüfer den Namen als DNS-Namen gegen die Namensbeschränkung der CA
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Kartenscanner')]))
            .issuer_name(ca_cert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(_now() - datetime.timedelta(days=1))
            .not_valid_after(_now() + datetime.timedelta(days=SERVER_DAYS))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]),
                           critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=True,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return key, cert


def ensure(folder, ips=None):
    """CA und Server-Zertifikat im Ordner anlegen oder erneuern -> {'cert', 'key', 'ca'} (Pfade)"""
    os.makedirs(folder, exist_ok=True)
    ips = ips or local_ips()
    p = {n: os.path.join(folder, n) for n in ('ca.key', 'ca.crt', 'server.key', 'server.crt')}
    if not (os.path.exists(p['ca.key']) and os.path.exists(p['ca.crt'])):
        ca_key, ca_cert = make_ca(socket.gethostname()[:40] or 'PC')
        _write(p['ca.key'], _pem_key(ca_key))
        _write(p['ca.crt'], ca_cert.public_bytes(serialization.Encoding.PEM))
        if os.path.exists(p['server.crt']):
            os.remove(p['server.crt'])
    with open(p['ca.key'], 'rb') as f:
        ca_key = serialization.load_pem_private_key(f.read(), None)
    with open(p['ca.crt'], 'rb') as f:
        ca_cert = x509.load_pem_x509_certificate(f.read())
    if _needs_new(p['server.crt'], ca_cert, ips):
        key, cert = make_server(ca_key, ca_cert, ips)
        _write(p['server.key'], _pem_key(key))
        _write(p['server.crt'], cert.public_bytes(serialization.Encoding.PEM))
    return {'cert': p['server.crt'], 'key': p['server.key'], 'ca': p['ca.crt']}


def _needs_new(path, ca_cert, ips):
    try:
        with open(path, 'rb') as f:
            cert = x509.load_pem_x509_certificate(f.read())
        have = {str(ip) for ip in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                .get_values_for_type(x509.IPAddress)}
        return (cert.issuer != ca_cert.subject or not set(ips) <= have
                or cert.not_valid_after_utc - _now() < datetime.timedelta(days=RENEW_DAYS))
    except (OSError, ValueError, x509.ExtensionNotFound):
        return True


def ca_der(folder):
    """CA im DER-Format zum Installieren auf dem Handy"""
    with open(os.path.join(folder, 'ca.crt'), 'rb') as f:
        return x509.load_pem_x509_certificate(f.read()).public_bytes(serialization.Encoding.DER)
