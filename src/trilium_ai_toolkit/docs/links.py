"""Checks that every link in a generated llms file resolves (HTTP HEAD, falling back to GET)."""
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LINK = re.compile(r"^- \[(?:[^\]\\]|\\.)*\]\((\S+?)\)", re.M)


def links_in(file: Path):
    return LINK.findall(file.read_text(encoding="utf-8"))


def _status(url):
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": "trilium-ai-toolkit-linkcheck"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status
        except urllib.error.HTTPError as e:
            if method == "GET" or e.code not in (403, 405):
                return e.code
        except Exception as e:  # network errors are reported, not raised
            if method == "GET":
                return f"{type(e).__name__}: {e}"


def check(urls, workers: int = 16):
    """Returns a list of (url, status) for every URL that did not return 200."""
    urls = sorted(set(urls))
    with ThreadPoolExecutor(workers) as pool:
        results = list(zip(urls, pool.map(_status, urls)))
    return [(u, s) for u, s in results if s != 200]
