import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from trilium_ai_toolkit import cli
from trilium_ai_toolkit.etapi import RAW_WRITES, ConfigError, EtapiClient, EtapiError

TOKEN = "test-token-123"


class FakeEtapi:
    """Records requests; responds from a {(method, path): (status, body, content_type)} table."""

    def __init__(self):
        self.requests = []
        self.routes = {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                path, _, query = self.path.partition("?")
                fake.requests.append({"method": self.command, "path": path, "query": query,
                                      "headers": dict(self.headers), "body": body})
                status, payload, ctype = fake.routes.get((self.command, path), (404, {
                    "status": 404, "code": "NOT_FOUND", "message": f"no route {path}"}, None))
                if isinstance(payload, (dict, list)):
                    payload, ctype = json.dumps(payload).encode(), "application/json; charset=utf-8"
                self.send_response(status)
                if ctype:
                    self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(payload or b"")))
                self.end_headers()
                self.wfile.write(payload or b"")

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def fake(monkeypatch):
    f = FakeEtapi()
    monkeypatch.setenv("TRILIUM_URL", f.url)
    monkeypatch.setenv("TRILIUM_ETAPI_TOKEN", TOKEN)
    yield f
    f.server.shutdown()


@pytest.fixture
def raw_writes(monkeypatch):
    monkeypatch.setenv(RAW_WRITES, "1")


def test_requests_carry_token_and_etapi_prefix_and_encode_query(fake):
    fake.routes[("GET", "/etapi/notes")] = (200, {"results": []}, None)
    client = EtapiClient(fake.url + "/etapi/", TOKEN)
    client.search_notes("#todo title *= 'a b'", fast_search=True, include_archived=False, limit=5)
    req = fake.requests[-1]
    assert req["headers"]["Authorization"] == TOKEN
    assert req["query"] == ("search=%23todo+title+%2A%3D+%27a+b%27&fastSearch=true"
                            "&includeArchivedNotes=false&limit=5")
    assert TOKEN not in repr(client)


def test_text_and_binary_content_use_matching_content_types(fake, raw_writes):
    fake.routes[("PUT", "/etapi/notes/abc/content")] = (204, b"", None)
    client = EtapiClient.from_env()
    client.put_note_content("abc", "<p>héllo</p>")
    client.put_note_content("abc", b"\x00\x01")
    text, binary = fake.requests[-2:]
    assert (text["headers"]["Content-Type"], text["body"]) == ("text/plain", "<p>héllo</p>".encode())
    assert (binary["headers"]["Content-Type"], binary["body"]) == ("application/octet-stream", b"\x00\x01")


def test_error_body_becomes_etapi_error(fake):
    fake.routes[("GET", "/etapi/notes/abc")] = (400, {"status": 400, "code": "NOTE_IS_PROTECTED", "message": "nope"},
                                               None)
    with pytest.raises(EtapiError) as e:
        EtapiClient.from_env().get_note("abc")
    assert (e.value.status, e.value.code, e.value.message) == (400, "NOTE_IS_PROTECTED", "nope")


def test_missing_token_is_a_config_error(monkeypatch):
    monkeypatch.delenv("TRILIUM_ETAPI_TOKEN", raising=False)
    with pytest.raises(ConfigError):
        EtapiClient.from_env()


def test_delete_without_yes_is_a_dry_run(fake, raw_writes, capsys):
    fake.routes[("GET", "/etapi/notes/abc")] = (200, {"noteId": "abc", "title": "Plans", "childNoteIds": ["x"]}, None)
    fake.routes[("DELETE", "/etapi/notes/abc")] = (204, b"", None)
    assert cli.main(["etapi", "note", "delete", "abc"]) == 2
    assert [r["method"] for r in fake.requests] == ["GET"]
    assert "'Plans' (1 children)" in json.loads(capsys.readouterr().out)["wouldDo"]
    assert cli.main(["etapi", "note", "delete", "abc", "--yes"]) == 0
    assert fake.requests[-1]["method"] == "DELETE"


def test_cli_reports_errors_as_json_on_stderr_without_token(fake, capsys):
    assert cli.main(["etapi", "note", "get", "missing"]) == 1
    err = capsys.readouterr().err
    assert json.loads(err)["error"]["code"] == "NOT_FOUND"
    assert TOKEN not in err


def test_attachment_create_uploads_file_bytes(fake, raw_writes, tmp_path):
    fake.routes[("POST", "/etapi/attachments")] = (201, {"attachmentId": "att1"}, None)
    fake.routes[("PUT", "/etapi/attachments/att1/content")] = (204, b"", None)
    fake.routes[("GET", "/etapi/attachments/att1")] = (200, {"attachmentId": "att1", "contentLength": 3}, None)
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PD")
    assert cli.main(["etapi", "attachment", "create", "--owner", "n1", "--mime", "application/pdf",
                     "--title", "r.pdf", "--file", str(pdf)]) == 0
    create, upload = fake.requests[0], fake.requests[1]
    assert json.loads(create["body"]) == {"ownerId": "n1", "role": "file", "mime": "application/pdf",
                                          "title": "r.pdf", "content": ""}
    assert (upload["headers"]["Content-Type"], upload["body"]) == ("application/octet-stream", b"%PD")
