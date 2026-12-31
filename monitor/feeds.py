"""Filing and press-release pollers. Each returns the items it currently sees; the journal removes repeats."""
from __future__ import annotations

import datetime as dt
import email.utils
import json
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET_XML
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .clock import now_utc
from .http_client import HttpClient, Response
from .filing_text import html_to_text

# Bounded concurrency for filing-document downloads (all requests still pass the shared sec.gov rate limiter).
DOC_FETCH_WORKERS = 4
_DOC_POOL = ThreadPoolExecutor(max_workers=DOC_FETCH_WORKERS, thread_name_prefix="sec-doc")

log = logging.getLogger("monitor.feeds")
ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}


@dataclass
class Item:
    source: str            # dedup namespace, "sec" or "press"
    item_id: str           # accession number / guid
    origin: str            # which poller found it first
    form: str
    title: str
    url: str
    published: dt.datetime | None
    detected: dt.datetime
    reliability: str       # official | official_headline
    extra: dict = field(default_factory=dict)


def acc_nodash(acc: str) -> str:
    return acc.replace("-", "")


# --------------------------------------------------------------------------- SEC
class SecFeeds:
    def __init__(self, http: HttpClient, cik: str, www_base: str = "https://www.sec.gov",
                 data_base: str = "https://data.sec.gov"):
        self.http = http
        self.cik = cik.zfill(10)
        self.cik_int = str(int(cik))
        self.www = www_base.rstrip("/")
        self.atom_url = (f"{self.www}/cgi-bin/browse-edgar?action=getcompany&CIK={self.cik}"
                         f"&type=&dateb=&owner=include&count=20&output=atom")
        self.sub_url = f"{data_base.rstrip('/')}/submissions/CIK{self.cik}.json"
        self.last_server_date: float | None = None
        self.fast_timeout = 3.0

    def poll_atom(self) -> tuple[list[Item], Response]:
        # Normal response ~0.25 s; a short timeout keeps one stalled read from freezing the 1 s loop.
        r = self.http.get(self.atom_url, conditional=False, timeout=self.fast_timeout)
        detected = now_utc()
        self.last_server_date = r.server_date or self.last_server_date
        root = ET_XML.fromstring(r.body)
        items = []
        for e in root.findall("a:entry", ATOM_NS):
            c = e.find("a:content", ATOM_NS)
            if c is None:
                continue
            acc = (c.findtext("a:accession-number", namespaces=ATOM_NS) or "").strip()
            form = (c.findtext("a:filing-type", namespaces=ATOM_NS) or "").strip()
            href = (c.findtext("a:filing-href", namespaces=ATOM_NS) or "").strip()
            upd = e.findtext("a:updated", namespaces=ATOM_NS)
            pub = dt.datetime.fromisoformat(upd) if upd else None
            name = (c.findtext("a:form-name", namespaces=ATOM_NS) or "").strip()
            if acc:
                items.append(Item("sec", acc, "sec_atom", form, f"{form} - {name}", href, pub, detected, "official",
                                  {"filer_cik": self.cik_int}))
        return items, r

    def poll_submissions(self, limit: int = 40, conditional: bool = True) -> tuple[list[Item], Response]:
        r = self.http.get(self.sub_url, conditional=conditional,
                          timeout=self.fast_timeout + 1 if limit <= 40 else 15)
        detected = now_utc()
        self.last_server_date = r.server_date or self.last_server_date
        if r.not_modified:
            return [], r
        d = json.loads(r.body)
        rec = d["filings"]["recent"]
        items = []
        for i in range(min(limit, len(rec["accessionNumber"]))):
            acc = rec["accessionNumber"][i]
            form = rec["form"][i]
            adt = rec["acceptanceDateTime"][i]
            pub = dt.datetime.fromisoformat(adt.replace("Z", "+00:00")) if adt else None
            prim = rec["primaryDocument"][i]
            url = f"{self.www}/Archives/edgar/data/{self.cik_int}/{acc_nodash(acc)}/{prim}"
            items.append(Item("sec", acc, "sec_submissions", form, f"{form} {rec['primaryDocDescription'][i]}", url,
                              pub, detected, "official",
                              {"items": rec.get("items", [""] * 99)[i], "primary": prim,
                               "filer_cik": self.cik_int, "filing_date": rec["filingDate"][i]}))
        return items, r

    def _get_doc(self, url: str):
        r = self.http.get(url, conditional=False, max_bytes=12_000_000)
        raw = r.text()
        return html_to_text(raw) if "<" in raw[:5000] else raw

    def fetch_filing_docs(self, acc: str, filer_cik: str | None = None, form: str = "",
                          max_docs: int = 6, primary_url: str | None = None) -> list[dict]:
        """Fetch primary document + relevant exhibits. Returns [{type, url, text}] in index order.
        primary_url (known from the submissions feed) is downloaded IN PARALLEL with the index; the exhibits are
        downloaded concurrently (DOC_FETCH_WORKERS). The selection of documents is unchanged (index-driven)."""
        cik = filer_cik or self.cik_int
        base = f"{self.www}/Archives/edgar/data/{cik}/{acc_nodash(acc)}/"
        pre = _DOC_POOL.submit(self._get_doc, primary_url) if primary_url else None
        try:
            idx = self.http.get(base + f"{acc}-index.htm", conditional=False).text()
        except Exception:
            if pre is not None:
                pre.cancel()
            raise
        rows = re.findall(r'(?is)<tr[^>]*>(.*?)</tr>', idx)
        docs = []
        for row in rows:
            cells = re.findall(r'(?is)<td[^>]*>(.*?)</td>', row)
            if len(cells) < 4:
                continue
            m = re.search(r'href="([^"]+)"', cells[2])
            if not m:
                continue
            href = m.group(1)
            dtype = re.sub(r"<[^>]+>", "", cells[3]).strip().upper()
            if "ix?doc=" in href:
                href = href.split("ix?doc=")[-1]
            url = urllib.parse.urljoin(self.www + "/", href)
            docs.append((dtype, url))
        if not docs:
            return []
        wanted = []
        primary_type = form.upper()
        for dtype, url in docs:
            low = url.lower()
            if not (low.endswith(".htm") or low.endswith(".html") or low.endswith(".txt") or low.endswith(".xml")):
                continue
            if dtype.startswith(("EX-101", "GRAPHIC", "ZIP", "EX-104")) or low.endswith("-index.htm"):
                continue
            if dtype == primary_type or dtype.startswith(("EX-99", "EX-10", "EX-2.", "EX-3.", "EX-7.")) or not wanted:
                wanted.append((dtype, url))
        norm = lambda u: urllib.parse.urlsplit(u).path.lower()          # noqa: E731
        futs = []
        for dtype, url in wanted[:max_docs]:
            if pre is not None and primary_url and norm(url) == norm(primary_url):
                futs.append((dtype, url, pre, True))
                pre = None
            else:
                futs.append((dtype, url, _DOC_POOL.submit(self._get_doc, url), False))
        if pre is not None:
            pre.cancel()                       # the index did not select that URL: ignore the prefetch
        out = []
        for dtype, url, f, prefetched in futs:
            try:
                text = f.result()
            except Exception as e:
                if not prefetched:             # one attempt per document, then skip it
                    log.warning("doc fetch failed %s: %s", url, e)
                    continue
                try:                           # the prefetch may have raced the filing's dissemination: once more
                    text = self._get_doc(url)
                except Exception as e2:
                    log.warning("doc fetch failed %s: %s / %s", url, e, e2)
                    continue
            out.append({"type": dtype, "url": url, "text": text})
        return out


# --------------------------------------------------------------------------- RSS
def _rss_items(body: bytes):
    root = ET_XML.fromstring(body)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        guid = (it.findtext("guid") or link or title).strip()
        pd = it.findtext("pubDate")
        try:
            pub = email.utils.parsedate_to_datetime(pd) if pd else None
        except Exception:
            pub = None
        src = it.find("source")
        yield title, link, guid, pub, (src.text if src is not None else ""), (it.findtext("description") or "")


class PressReleaseRss:
    def __init__(self, http: HttpClient, url: str):
        self.http = http
        self.url = url

    def poll(self) -> list[Item]:
        r = self.http.get(self.url, conditional=True)
        detected = now_utc()
        if r.not_modified:
            return []
        out = []
        for title, link, guid, pub, _src, desc in _rss_items(r.body):
            out.append(Item("press", guid, "press_rss", "PRESS RELEASE", title, link, pub, detected, "official_headline",
                            {"description": html_to_text(desc) if desc else ""}))
        return out
