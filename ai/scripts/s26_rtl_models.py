"""Stage the benchmark's fixed model set over Samsung RTL's Android debug bridge."""

import base64
import secrets
import shutil
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread


def stage_rtl(adb, files, package, include_generalization, openssl):
    paths = {"/" + name: path for _, path, name, _ in files}
    port = 18765
    token = secrets.token_hex(24)

    class Files(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):  # noqa: N802
            if not secrets.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + token
            ):
                self.send_error(403)
                return
            path = paths.get(self.path)
            if path is None:
                self.send_error(404)
                return
            with path.open("rb") as model:
                self.send_response(200)
                self.send_header("Content-Length", str(path.stat().st_size))
                self.end_headers()
                shutil.copyfileobj(model, self.wfile, 1024 * 1024)

    with TemporaryDirectory() as tmp:
        cert = Path(tmp) / "cert.pem"
        key = Path(tmp) / "key.pem"
        subprocess.run(
            [
                openssl,
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                str(key),
                "-out",
                str(cert),
            ],
            check=True,
            capture_output=True,
        )
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        public_cert = base64.b64encode(
            ssl.PEM_cert_to_DER_cert(cert.read_text("ascii"))
        ).decode("ascii")
        with HTTPServer(("127.0.0.1", port), Files) as server:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            thread = Thread(target=server.serve_forever, daemon=True)
            tcp = "tcp:" + str(port)
            subprocess.run([*adb, "reverse", "--no-rebind", tcp, tcp], check=True)
            thread.start()
            try:
                result = subprocess.check_output(
                    [
                        *adb,
                        "shell",
                        "am",
                        "instrument",
                        "-w",
                        "-e",
                        "serverCertificate",
                        public_cert,
                        "-e",
                        "transferToken",
                        token,
                        "-e",
                        "includeGeneralization",
                        str(include_generalization).lower(),
                        package + "/.BenchmarkModels",
                    ],
                    text=True,
                    timeout=7200,
                )
                if (
                    "BENCH_FIXTURES_VERIFIED" not in result
                    or "INSTRUMENTATION_CODE: -1" not in result
                ):
                    raise RuntimeError(
                        "Benchmark model installation failed: " + result.strip()
                    )
            finally:
                server.shutdown()
                thread.join()
                subprocess.run([*adb, "reverse", "--remove", tcp], check=True)
