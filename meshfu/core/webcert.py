"""https for the page without buying a certificate: MeshFu makes its own.

It makes a small certificate authority once (good for ten years) and, signed by it, the certificate the web server
shows (good for 800 days, made again by itself when it nears its end or when the server's names change). A device
that installs the authority's certificate once trusts this server from then on, renewals included; a device that
does not will be asked by its browser to accept the server's certificate.

Everything is kept in <data folder>/web-tls/, private to the account that runs the program.
"""
import datetime, ipaddress, os, socket

CA_DAYS, SERVER_DAYS, RENEW_BEFORE = 3650, 800, 30


def _write(path, data, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def names_for(host, extra=""):
    """Every name and address a browser might use for this server."""
    out = ["localhost", "127.0.0.1"]
    if host and host not in ("0.0.0.0", "::"):
        out.append(host)
    try:
        hn = socket.gethostname()
        out.append(hn)
        for info in socket.getaddrinfo(hn, None):
            out.append(info[4][0])
    except OSError:
        pass
    try:                                         # the address this machine uses to reach others (no packet is sent)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        out.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    out += [n.strip() for n in (extra or "").replace(",", " ").split() if n.strip()]
    return sorted(set(n for n in out if n and "%" not in n))


def ensure(data_dir, host, extra=""):
    """Make what is missing or about to run out. Returns (certificate file, key file, authority certificate file)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    folder = os.path.join(data_dir, "web-tls")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    ca_key_p, ca_pem_p, key_p, pem_p = (os.path.join(folder, n) for n in ("ca.key", "ca.pem", "server.key", "server.pem"))
    now = datetime.datetime.now(datetime.timezone.utc)
    pem = lambda c: c.public_bytes(serialization.Encoding.PEM)
    key_pem = lambda k: k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())

    if not (os.path.isfile(ca_key_p) and os.path.isfile(ca_pem_p)):
        ca_key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MeshFu local authority %s" % now.strftime("%Y-%m-%d"))])
        ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=CA_DAYS))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False, key_encipherment=False,
                                           data_encipherment=False, key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False).sign(ca_key, hashes.SHA256()))
        _write(ca_key_p, key_pem(ca_key))
        _write(ca_pem_p, pem(ca), 0o644)
        for old in (key_p, pem_p):
            if os.path.exists(old):
                os.remove(old)
    with open(ca_key_p, "rb") as f:
        ca_key = serialization.load_pem_private_key(f.read(), None)
    with open(ca_pem_p, "rb") as f:
        ca = x509.load_pem_x509_certificate(f.read())

    want = names_for(host, extra)
    fresh = False
    if os.path.isfile(pem_p) and os.path.isfile(key_p):
        with open(pem_p, "rb") as f:
            cur = x509.load_pem_x509_certificate(f.read())
        try:
            san = cur.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            have = sorted(set([str(v) for v in san.get_values_for_type(x509.IPAddress)] + san.get_values_for_type(x509.DNSName)))
        except x509.ExtensionNotFound:
            have = []
        fresh = set(want) <= set(have) and cur.not_valid_after_utc - now > datetime.timedelta(days=RENEW_BEFORE)
    if not fresh:
        key = ec.generate_private_key(ec.SECP256R1())
        alt = []
        for n in want:
            try:
                alt.append(x509.IPAddress(ipaddress.ip_address(n)))
            except ValueError:
                alt.append(x509.DNSName(n))
        cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MeshFu")])).issuer_name(ca.subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=SERVER_DAYS))
                .add_extension(x509.SubjectAlternativeName(alt), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False, key_cert_sign=False, crl_sign=False, content_commitment=False,
                                             data_encipherment=False, key_agreement=True, encipher_only=False, decipher_only=False), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False).sign(ca_key, hashes.SHA256()))
        _write(key_p, key_pem(key))
        _write(pem_p, pem(cert) + pem(ca), 0o644)
    return pem_p, key_p, ca_pem_p
