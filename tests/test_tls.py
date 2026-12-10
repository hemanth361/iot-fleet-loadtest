import ipaddress
import ssl

from cryptography import x509

from fleetsim.tls import client_context


def test_server_cert_covers_local_and_compose_names(certs):
    cert = x509.load_pem_x509_certificate(certs["cert"].read_bytes())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert ipaddress.ip_address("127.0.0.1") in san.get_values_for_type(x509.IPAddress)
    assert {"localhost", "mosquitto"} <= set(san.get_values_for_type(x509.DNSName))


def test_client_context_verifies_peer(certs):
    ctx = client_context(certs["ca"])
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
