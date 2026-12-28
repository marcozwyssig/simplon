"""A small stand-in for the network's package server, run in a container by `test_packageserver_e2e` (si#1054).

It hands on what npmjs, Maven Central, the Gradle plugin portal and nuget.org answer, below the addresses Nexus uses, and writes its own
address into npm's and NuGet's lists as Nexus does. It keeps only the files the kernel asks for, loaded before it answers, as the real server has
them: a slow internet is not to look like a server that is gone. `mode` in its directory says what it does: `spoil` changes one byte
of every package, `probe` gives only the files the kernel asks for. Every path it was asked for stands in `asked`.
"""
import http.server
import json
import pathlib
import ssl
import sys
import urllib.error
import urllib.request

HERE, ADDRESS, PROBES = pathlib.Path(sys.argv[1]), sys.argv[2], json.loads(sys.argv[3])
UPSTREAM = {"npm": "https://registry.npmjs.org/", "maven-central": "https://repo.maven.apache.org/maven2/",
            "gradle-plugins": "https://plugins.gradle.org/m2/", "nuget": "https://api.nuget.org/"}
PACKAGES = (".tgz", ".jar", ".nupkg")


def upstream(name, path):
    if name == "nuget":
        return UPSTREAM[name] + ("v3/index.json" if path == "index.json" else path.replace("v3/content/0/", "v3-flatcontainer/"))
    return UPSTREAM[name] + path


def load(url, accept="*/*"):
    try:
        request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "forward"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, answer.read(), answer.headers.get("Content-Type", "")
    except urllib.error.HTTPError as error:
        return error.code, b"", "text/plain"


PROBED = {name: load(upstream(name, PROBES[name])) for name in UPSTREAM}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open(HERE / "asked", "a") as asked:
            asked.write(self.path + "\n")
        _, _, name, path = self.path.split("/", 3)
        mode = (HERE / "mode").read_text() if (HERE / "mode").exists() else ""
        own = f"{ADDRESS}/repository/{name}/"
        if path == PROBES[name] and PROBED[name][0] == 200:
            code, body, kind = PROBED[name]
        elif mode == "probe":
            code, body, kind = 500, b"stopped here", "text/plain"
        else:
            code, body, kind = load(upstream(name, path), self.headers.get("Accept", "*/*"))
        if code == 200 and path.endswith(PACKAGES) and mode == "spoil" and path not in PROBES.values():
            at = 9 if path.endswith(".tgz") else len(body) - 1  # gzip's note of the system: the archive stays whole, only its hash is wrong
            body = body[:at] + bytes([body[at] ^ 1]) + body[at + 1:]
        elif code == 200 and name == "npm" and not path.endswith(PACKAGES):
            body = body.replace(UPSTREAM[name].encode(), own.encode())
        elif code == 200 and name == "nuget" and path == "index.json":
            body = body.replace(b"https://api.nuget.org/v3-flatcontainer/", f"{own}v3/content/0/".encode())
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, *_):
        pass


httpd = http.server.ThreadingHTTPServer(("0.0.0.0", int(ADDRESS.rpartition(":")[2])), Handler)
if ADDRESS.startswith("https:"):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(HERE / "cert.pem", HERE / "key.pem")
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
(HERE / "ready").touch()
httpd.serve_forever()
