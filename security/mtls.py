import grpc

CA_CERT = "/run/secrets/ca.crt"

SERVER_CERT = "/run/secrets/python-server.crt"

SERVER_KEY = "/run/secrets/python-server.key"


def create_server_credentials():

    with open(CA_CERT, "rb") as f:
        ca_cert = f.read()

    with open(SERVER_CERT, "rb") as f:
        server_cert = f.read()

    with open(SERVER_KEY, "rb") as f:
        server_key = f.read()

    credentials = grpc.ssl_server_credentials(
        private_key_certificate_chain_pairs=[
            (server_key, server_cert)
        ],
        root_certificates=ca_cert,
        require_client_auth=True,
    )

    return credentials