"""Minimal, dependency-free client for Trilium's ETAPI (REST API).

Spec: Trilium/apps/server/src/assets/etapi.openapi.yaml. Configure with TRILIUM_URL (default
http://localhost:8080) and TRILIUM_ETAPI_TOKEN. The token is sent only in the Authorization header
and is never included in errors or repr().

This client knows nothing of the user's rules, so it only reads unless TRILIUM_RAW_WRITES is 1. The guarded
commands in trilium_ai_toolkit.notes don't need the variable: they unlock the client once the rules are checked.
"""
import http.client
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

DEFAULT_URL = "http://localhost:8080"
RAW_WRITES = "TRILIUM_RAW_WRITES"
GET_THAT_WRITES = ("/calendar/", "/inbox/")  # these make the note they are asked for if it doesn't exist


class EtapiError(Exception):
    """An error response from ETAPI (or a transport failure, with status 0)."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"ETAPI {status} {code}: {message}")
        self.status, self.code, self.message = status, code, message


class WritesOff(EtapiError):
    """A change was refused before anything was sent."""

    def __init__(self, method: str, path: str):
        what = "it would create the note if there is none" if method == "GET" else "it changes Trilium"
        super().__init__(0, "RAW_WRITES_OFF", f"{method} {path} was not sent: {what}, and raw writes, which check no rules, are off. "
                         f"Use the guarded 'notes' commands. Only if the user agrees to a raw write, set {RAW_WRITES}=1 for that one command.")


class ConfigError(Exception):
    pass


def raw_writes_on() -> bool:
    return os.environ.get(RAW_WRITES) == "1"


def backup_name(reason: str) -> str:
    """The reason with a timestamp, so that no backup ever replaces another."""
    if not re.fullmatch(r"[a-z0-9-]{1,40}", reason):
        raise ValueError("Use only lowercase letters, digits and hyphens in the name, 40 at most.")
    return f"{reason}-{datetime.now():%Y-%m-%d-%H%M%S}"


def _bool(v):
    return None if v is None else ("true" if v else "false")


class EtapiClient:
    def __init__(self, url: str, token: str, timeout: float = 60):
        url = url.rstrip("/")
        self.base = url if url.endswith("/etapi") else url + "/etapi"
        self._token = token
        self.timeout = timeout
        self.can_write = raw_writes_on()

    def __repr__(self):
        return f"EtapiClient({self.base!r})"

    @classmethod
    def from_env(cls, timeout: float = 60):
        token = os.environ.get("TRILIUM_ETAPI_TOKEN")
        if not token:
            raise ConfigError("TRILIUM_ETAPI_TOKEN is not set. Create a token in Trilium (Options -> ETAPI) "
                              "and set it in the environment; never pass it on the command line.")
        return cls(os.environ.get("TRILIUM_URL") or DEFAULT_URL, token, timeout)

    # -- transport -----------------------------------------------------------------------------

    def request(self, method: str, path: str, query: dict = None, json_body=None, data: bytes = None,
                content_type: str = None, raw: bool = False):
        """Calls ETAPI. Returns parsed JSON, raw bytes (raw=True) or None for empty responses."""
        if not self.can_write and (method != "GET" or path.lower().startswith(GET_THAT_WRITES)):
            raise WritesOff(method, path)
        url = self.base + path
        query = {k: v for k, v in (query or {}).items() if v is not None}
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {"Authorization": self._token, "Accept": "application/json, */*"}
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            content_type = "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read()
                ctype = resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            raise self._error(e.code, e.read()) from None
        except (OSError, http.client.HTTPException) as e:
            reason = getattr(e, "reason", None) or e
            message = f"cannot reach {self.base}: {str(reason) or type(reason).__name__}"
            # Refused or unknown host: never sent. Anything else may have been carried out, so never repeat it blindly.
            if method != "GET" and not isinstance(reason, (ConnectionRefusedError, socket.gaierror)):
                message += ". This change may have been saved anyway: check before trying again"
            raise EtapiError(0, "CONNECTION_FAILED", message) from None
        if raw:
            return body
        if not body:
            return None
        if "json" in ctype:
            return json.loads(body)
        return body

    @staticmethod
    def _error(status: int, body: bytes):
        try:
            err = json.loads(body)
            return EtapiError(err.get("status", status), err.get("code", "HTTP_ERROR"), err.get("message", ""))
        except (ValueError, AttributeError):
            return EtapiError(status, "HTTP_ERROR", body.decode("utf-8", "replace")[:500])

    @staticmethod
    def _id(value: str) -> str:
        return urllib.parse.quote(str(value), safe="")

    def _content(self, path: str, content, binary: bool):
        if isinstance(content, str) and not binary:
            return self.request("PUT", path, data=content.encode("utf-8"), content_type="text/plain")
        if isinstance(content, str):
            content = content.encode("utf-8")
        return self.request("PUT", path, data=content, content_type="application/octet-stream")

    # -- app ----------------------------------------------------------------------------------------

    def app_info(self):
        return self.request("GET", "/app-info")

    def create_backup(self, name: str):
        """Writes backup-<name>.db in the server's backup directory, over an earlier one of that name: see backup_name."""
        return self.request("PUT", f"/backup/{self._id(name)}")

    # -- notes --------------------------------------------------------------------------------------

    def search_notes(self, search: str, fast_search: bool = None, include_archived: bool = None,
                     ancestor_note_id: str = None, ancestor_depth: str = None, order_by: str = None,
                     order_direction: str = None, limit: int = None, debug: bool = None):
        return self.request("GET", "/notes", query={
            "search": search, "fastSearch": _bool(fast_search), "includeArchivedNotes": _bool(include_archived),
            "ancestorNoteId": ancestor_note_id, "ancestorDepth": ancestor_depth, "orderBy": order_by,
            "orderDirection": order_direction, "limit": limit, "debug": _bool(debug)})

    def get_note(self, note_id: str):
        return self.request("GET", f"/notes/{self._id(note_id)}")

    def create_note(self, parent_note_id: str, title: str, type: str = "text", content: str = "", **extra):
        """extra: mime, notePosition, prefix, isExpanded, noteId, branchId, dateCreated, ... (spec names)."""
        body = {"parentNoteId": parent_note_id, "title": title, "type": type, "content": content}
        body.update({k: v for k, v in extra.items() if v is not None})
        return self.request("POST", "/create-note", json_body=body)

    def patch_note(self, note_id: str, **fields):
        return self.request("PATCH", f"/notes/{self._id(note_id)}", json_body=fields)

    def delete_note(self, note_id: str):
        return self.request("DELETE", f"/notes/{self._id(note_id)}")

    def undelete_note(self, note_id: str):
        return self.request("POST", f"/notes/{self._id(note_id)}/undelete")

    def get_note_content(self, note_id: str) -> bytes:
        return self.request("GET", f"/notes/{self._id(note_id)}/content", raw=True)

    def put_note_content(self, note_id: str, content, binary: bool = False):
        """str is sent as text/plain; bytes (or binary=True) as application/octet-stream."""
        return self._content(f"/notes/{self._id(note_id)}/content", content, binary)

    def export_subtree(self, note_id: str, format: str = "html") -> bytes:
        """ZIP of the subtree; format is html, markdown or share. Use "root" for the whole tree."""
        return self.request("GET", f"/notes/{self._id(note_id)}/export", query={"format": format}, raw=True)

    def import_zip(self, parent_note_id: str, zip_bytes: bytes):
        return self.request("POST", f"/notes/{self._id(parent_note_id)}/import", data=zip_bytes,
                            content_type="application/octet-stream")

    def create_revision(self, note_id: str, format: str = "html"):
        return self.request("POST", f"/notes/{self._id(note_id)}/revision", query={"format": format})

    def get_note_revisions(self, note_id: str):
        return self.request("GET", f"/notes/{self._id(note_id)}/revisions")

    def get_note_attachments(self, note_id: str):
        return self.request("GET", f"/notes/{self._id(note_id)}/attachments")

    def get_note_history(self, ancestor_note_id: str = None):
        return self.request("GET", "/notes/history", query={"ancestorNoteId": ancestor_note_id})

    def refresh_note_ordering(self, parent_note_id: str):
        return self.request("POST", f"/refresh-note-ordering/{self._id(parent_note_id)}")

    # -- revisions ----------------------------------------------------------------------------------

    def get_revision(self, revision_id: str):
        return self.request("GET", f"/revisions/{self._id(revision_id)}")

    def get_revision_content(self, revision_id: str) -> bytes:
        return self.request("GET", f"/revisions/{self._id(revision_id)}/content", raw=True)

    # -- branches -----------------------------------------------------------------------------------

    def create_branch(self, note_id: str, parent_note_id: str, **extra):
        """Places (clones) a note under another parent; extra: prefix, notePosition, isExpanded."""
        body = {"noteId": note_id, "parentNoteId": parent_note_id}
        body.update({k: v for k, v in extra.items() if v is not None})
        return self.request("POST", "/branches", json_body=body)

    def get_branch(self, branch_id: str):
        return self.request("GET", f"/branches/{self._id(branch_id)}")

    def patch_branch(self, branch_id: str, **fields):
        return self.request("PATCH", f"/branches/{self._id(branch_id)}", json_body=fields)

    def delete_branch(self, branch_id: str):
        return self.request("DELETE", f"/branches/{self._id(branch_id)}")

    # -- attributes ---------------------------------------------------------------------------------

    def create_attribute(self, note_id: str, type: str, name: str, value: str = "", **extra):
        """type is label or relation (relation value = target noteId); extra: isInheritable, position."""
        body = {"noteId": note_id, "type": type, "name": name, "value": value}
        body.update({k: v for k, v in extra.items() if v is not None})
        return self.request("POST", "/attributes", json_body=body)

    def get_attribute(self, attribute_id: str):
        return self.request("GET", f"/attributes/{self._id(attribute_id)}")

    def patch_attribute(self, attribute_id: str, **fields):
        return self.request("PATCH", f"/attributes/{self._id(attribute_id)}", json_body=fields)

    def delete_attribute(self, attribute_id: str):
        return self.request("DELETE", f"/attributes/{self._id(attribute_id)}")

    # -- attachments --------------------------------------------------------------------------------

    def create_attachment(self, owner_id: str, role: str, mime: str, title: str, content: str = "", **extra):
        """Text content only; upload binary files with put_attachment_content afterwards."""
        body = {"ownerId": owner_id, "role": role, "mime": mime, "title": title, "content": content}
        body.update({k: v for k, v in extra.items() if v is not None})
        return self.request("POST", "/attachments", json_body=body)

    def get_attachment(self, attachment_id: str):
        return self.request("GET", f"/attachments/{self._id(attachment_id)}")

    def patch_attachment(self, attachment_id: str, **fields):
        return self.request("PATCH", f"/attachments/{self._id(attachment_id)}", json_body=fields)

    def delete_attachment(self, attachment_id: str):
        return self.request("DELETE", f"/attachments/{self._id(attachment_id)}")

    def get_attachment_content(self, attachment_id: str) -> bytes:
        return self.request("GET", f"/attachments/{self._id(attachment_id)}/content", raw=True)

    def put_attachment_content(self, attachment_id: str, content, binary: bool = False):
        return self._content(f"/attachments/{self._id(attachment_id)}/content", content, binary)

    # -- calendar / inbox ---------------------------------------------------------------------------

    def get_inbox_note(self, date: str):
        """date: YYYY-MM-DD. The #inbox note if one exists, else that day's journal note, else root."""
        return self.request("GET", f"/inbox/{self._id(date)}")

    def get_day_note(self, date: str):
        return self.request("GET", f"/calendar/days/{self._id(date)}")

    def get_week_first_day_note(self, date: str):
        return self.request("GET", f"/calendar/week-first-day/{self._id(date)}")

    def get_week_note(self, week: str):
        """week: ISO 8601 week, e.g. 2025-W01."""
        return self.request("GET", f"/calendar/weeks/{self._id(week)}")

    def get_month_note(self, month: str):
        """month: YYYY-MM."""
        return self.request("GET", f"/calendar/months/{self._id(month)}")

    def get_year_note(self, year: str):
        return self.request("GET", f"/calendar/years/{self._id(year)}")
