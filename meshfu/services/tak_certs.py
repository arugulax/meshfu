"""Certificates for the TAK gateway: this server's own small authority, its server certificate, and a certificate
for each TAK device, wrapped as the data package a TAK client imports to connect.

Everything is made here and kept in the data folder (tak/), private to the account that runs the program. The
packages use the password TAK clients expect by default for imported stores; the files are what must be kept safe."""
import datetime, io, ipaddress, os, re, zipfile

P12_PASSWORD = "atakatak"
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,40}$")


def _crypto():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    return x509, hashes, serialization, rsa, pkcs12, ExtendedKeyUsageOID, NameOID


def _write(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


class Certs:
    def __init__(self, folder):
        self.dir = folder
        self.ca_key, self.ca_pem = os.path.join(folder, "ca.key"), os.path.join(folder, "ca.pem")
        self.srv_key, self.srv_pem = os.path.join(folder, "server.key"), os.path.join(folder, "server.pem")

    def _name(self, cn):
        x509, *_, NameOID = _crypto()
        return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "MeshFu"), x509.NameAttribute(NameOID.COMMON_NAME, cn)])

    def _cert(self, subject, key, issuer_name, issuer_key, days, ca=False, server=None, client=False):
        x509, hashes, _, _, _, EKU, _ = _crypto()
        now = datetime.datetime.now(datetime.timezone.utc)
        b = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=days))
             .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
             .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False))
        if ca:
            b = b.add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False, key_encipherment=False,
                                              data_encipherment=False, key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
        else:
            b = b.add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True, key_cert_sign=False, crl_sign=False, content_commitment=False,
                                              data_encipherment=False, key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
        if server:
            names = []
            for h in server:
                try:
                    names.append(x509.IPAddress(ipaddress.ip_address(h)))
                except ValueError:
                    names.append(x509.DNSName(h))
            b = b.add_extension(x509.SubjectAlternativeName(names), critical=False).add_extension(x509.ExtendedKeyUsage([EKU.SERVER_AUTH]), critical=False)
        if client:
            b = b.add_extension(x509.ExtendedKeyUsage([EKU.CLIENT_AUTH]), critical=False)
        return b.sign(issuer_key, hashes.SHA256())

    def _load(self):
        x509, _, ser, *_ = _crypto()
        return ser.load_pem_private_key(open(self.ca_key, "rb").read(), None), x509.load_pem_x509_certificate(open(self.ca_pem, "rb").read())

    def ensure(self, hosts):
        """Make the authority and the server certificate if they are not there, or if the server's names changed."""
        x509, _, ser, rsa, *_ = _crypto()
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        pem = lambda k: k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
        if not os.path.isfile(self.ca_key):
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            cert = self._cert(self._name("MeshFu TAK authority"), key, self._name("MeshFu TAK authority"), key, 3650, ca=True)
            _write(self.ca_key, pem(key))
            _write(self.ca_pem, cert.public_bytes(ser.Encoding.PEM))
        hosts = sorted({h for h in hosts if h and h != "0.0.0.0"} | {"127.0.0.1", "localhost"})
        mark = os.path.join(self.dir, "server.names")
        if not os.path.isfile(self.srv_key) or (open(mark).read() if os.path.isfile(mark) else "") != ",".join(hosts):
            ca_key, ca_cert = self._load()
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            cert = self._cert(self._name(hosts[0]), key, ca_cert.subject, ca_key, 825, server=hosts)
            _write(self.srv_key, pem(key))
            _write(self.srv_pem, cert.public_bytes(ser.Encoding.PEM))
            _write(mark, ",".join(hosts).encode())

    def server_context(self):
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.srv_pem, self.srv_key)
        ctx.load_verify_locations(self.ca_pem)
        ctx.verify_mode = ssl.CERT_REQUIRED      # only devices holding a certificate made here get in
        return ctx

    def client_package(self, name, host, port):
        """The data package for one TAK device: its own certificate, the authority to trust, and the connection settings."""
        x509, _, ser, rsa, pkcs12, *_ = _crypto()
        if not NAME_OK.match(name or ""):
            raise ValueError("A device name can contain only letters, digits, spaces, dots, dashes and underscores.")
        ca_key, ca_cert = self._load()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cert = self._cert(self._name(name), key, ca_cert.subject, ca_key, 825, client=True)
        # the older store format, which every TAK client still reads
        enc = ser.BestAvailableEncryption(P12_PASSWORD.encode())
        try:
            from cryptography.hazmat.primitives import hashes
            enc = (ser.PrivateFormat.PKCS12.encryption_builder().kdf_rounds(50000).key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC)
                   .hmac_hash(hashes.SHA1()).build(P12_PASSWORD.encode()))
        except Exception:
            pass
        client_p12 = pkcs12.serialize_key_and_certificates(name.encode(), key, cert, None, enc)
        trust_p12 = pkcs12.serialize_key_and_certificates(b"meshfu-ca", None, None, [ca_cert], enc)
        safe = name.replace(" ", "_")
        pref = ('<?xml version="1.0" standalone="yes"?><preferences><preference version="1" name="cot_streams"><entry key="count" class="class java.lang.Integer">1</entry>'
                '<entry key="description0" class="class java.lang.String">MeshFu</entry><entry key="enabled0" class="class java.lang.Boolean">true</entry>'
                '<entry key="connectString0" class="class java.lang.String">%s:%d:ssl</entry></preference><preference version="1" name="com.atakmap.app_preferences">'
                '<entry key="caLocation" class="class java.lang.String">cert/truststore.p12</entry><entry key="caPassword" class="class java.lang.String">%s</entry>'
                '<entry key="certificateLocation" class="class java.lang.String">cert/%s.p12</entry><entry key="clientPassword" class="class java.lang.String">%s</entry>'
                '</preference></preferences>' % (host, port, P12_PASSWORD, safe, P12_PASSWORD))
        manifest = ('<MissionPackageManifest version="2"><Configuration><Parameter name="uid" value="meshfu-%s"/><Parameter name="name" value="MeshFu %s"/>'
                    '<Parameter name="onReceiveDelete" value="true"/></Configuration><Contents><Content ignore="false" zipEntry="cert/config.pref"/>'
                    '<Content ignore="false" zipEntry="cert/truststore.p12"/><Content ignore="false" zipEntry="cert/%s.p12"/></Contents></MissionPackageManifest>' % (safe, name, safe))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("MANIFEST/manifest.xml", manifest)
            z.writestr("cert/config.pref", pref)
            z.writestr("cert/truststore.p12", trust_p12)
            z.writestr("cert/%s.p12" % safe, client_p12)
        return buf.getvalue()
