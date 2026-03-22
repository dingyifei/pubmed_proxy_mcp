"""
Rate-limited NCBI E-utilities client.

Extracted from ncbi_server.py for use as a library. Provides:
- TokenBucket: Thread-safe token bucket rate limiter
- NCBIClient: NCBI E-utilities API wrapper with metadata, abstract,
  full-text, BibTeX generation, and CrossRef fallback
"""

import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

# ── Rate Limiter ─────────────────────────────────────────────────────────────


class TokenBucket:
    """Token bucket rate limiter. Thread-safe."""

    def __init__(self, rate=10.0, capacity=10):
        self.rate = rate
        self.capacity = capacity
        self.tokens = capacity
        self.lock = threading.Lock()
        self.last_refill = time.monotonic()

    def acquire(self):
        """Block until a token is available."""
        while True:
            with self.lock:
                now = time.monotonic()
                elapsed = now - self.last_refill
                self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
                self.last_refill = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
            time.sleep(0.05)


# ── NCBI Client ──────────────────────────────────────────────────────────────


class NCBIClient:
    BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    def __init__(self, api_key, bucket):
        self.api_key = api_key or ""
        self.bucket = bucket

    def _base_params(self):
        """Return base query params, including api_key only if set."""
        params = {}
        if self.api_key:
            params["api_key"] = self.api_key
        return params

    def _fetch(self, url):
        """Fetch URL with rate limiting."""
        self.bucket.acquire()
        req = Request(url, headers={"User-Agent": "iModulon-review/1.0"})
        try:
            with urlopen(req, timeout=30) as resp:
                return resp.read().decode("utf-8")
        except HTTPError as e:
            raise RuntimeError(f"NCBI HTTP {e.code}: {e.reason}")
        except URLError as e:
            raise RuntimeError(f"NCBI connection error: {e.reason}")

    def esummary(self, pmids):
        """Fetch summary for one or more PMIDs. Returns dict keyed by PMID."""
        id_str = ",".join(str(p) for p in pmids)
        params = urlencode(
            {
                "db": "pubmed",
                "id": id_str,
                "retmode": "json",
                **self._base_params(),
            }
        )
        url = f"{self.BASE}/esummary.fcgi?{params}"
        data = json.loads(self._fetch(url))
        result = data.get("result", {})
        return result

    def efetch_abstract(self, pmid):
        """Fetch abstract text for a single PMID."""
        params = urlencode(
            {
                "db": "pubmed",
                "id": str(pmid),
                "rettype": "abstract",
                "retmode": "xml",
                **self._base_params(),
            }
        )
        url = f"{self.BASE}/efetch.fcgi?{params}"
        xml_text = self._fetch(url)
        return self._parse_abstract(xml_text)

    def _parse_abstract(self, xml_text):
        """Extract abstract text from PubMed XML."""
        try:
            root = ET.fromstring(xml_text)
            article = root.find(".//PubmedArticle/MedlineCitation/Article")
            if article is None:
                return ""
            abstract_el = article.find("Abstract")
            if abstract_el is None:
                return ""
            parts = []
            for text_el in abstract_el.findall("AbstractText"):
                label = text_el.get("Label", "")
                text = "".join(text_el.itertext()).strip()
                if label:
                    parts.append(f"{label}: {text}")
                else:
                    parts.append(text)
            return " ".join(parts)
        except ET.ParseError:
            return ""

    def elink_pmid_to_pmc(self, pmid):
        """Convert PMID to PMCID via elink. Returns PMCID or None."""
        params = urlencode(
            {
                "dbfrom": "pubmed",
                "db": "pmc",
                "id": str(pmid),
                "retmode": "json",
                **self._base_params(),
            }
        )
        url = f"{self.BASE}/elink.fcgi?{params}"
        data = json.loads(self._fetch(url))
        try:
            linksets = data["linksets"][0].get("linksetdbs", [])
            for ls in linksets:
                if ls.get("dbto") == "pmc":
                    pmc_ids = ls.get("links", [])
                    if pmc_ids:
                        return f"PMC{pmc_ids[0]}"
        except (KeyError, IndexError):
            pass
        return None

    def efetch_fulltext(self, pmcid):
        """Fetch full-text XML from PMC."""
        numeric = pmcid.replace("PMC", "")
        params = urlencode(
            {
                "db": "pmc",
                "id": numeric,
                "rettype": "full",
                "retmode": "xml",
                **self._base_params(),
            }
        )
        url = f"{self.BASE}/efetch.fcgi?{params}"
        xml_text = self._fetch(url)
        return self._parse_fulltext(xml_text)

    def _parse_fulltext(self, xml_text):
        """Extract readable text from PMC XML."""
        try:
            root = ET.fromstring(xml_text)
            parts = []
            for sec in root.iter("sec"):
                title_el = sec.find("title")
                if title_el is not None:
                    title_text = "".join(title_el.itertext()).strip()
                    if title_text:
                        parts.append(f"\n## {title_text}\n")
                for p in sec.findall("p"):
                    text = "".join(p.itertext()).strip()
                    if text:
                        parts.append(text)
            if not parts:
                return "".join(root.itertext())
            return "\n\n".join(parts)
        except ET.ParseError:
            return xml_text

    def get_pmid_metadata(self, pmid):
        """Get full metadata for a single PMID."""
        summary = self.esummary([pmid])
        pmid_str = str(pmid)
        if pmid_str not in summary:
            return {"pmid": pmid_str, "valid": False, "error": "PMID not found"}

        info = summary[pmid_str]
        if "error" in info:
            return {"pmid": pmid_str, "valid": False, "error": info["error"]}

        authors = [a.get("name", "") for a in info.get("authors", [])]
        doi = ""
        for aid in info.get("articleids", []):
            if aid.get("idtype") == "doi":
                doi = aid.get("value", "")
                break

        abstract = self.efetch_abstract(pmid)

        return {
            "pmid": pmid_str,
            "valid": True,
            "title": info.get("title", ""),
            "authors": authors,
            "journal": info.get("fulljournalname", info.get("source", "")),
            "year": info.get("pubdate", "")[:4],
            "doi": doi,
            "abstract": abstract,
            "error": None,
        }

    def get_pmids_metadata(self, pmids):
        """Batch fetch metadata for multiple PMIDs."""
        summary = self.esummary(pmids)
        results = []
        for pmid in pmids:
            pmid_str = str(pmid)
            if pmid_str not in summary:
                results.append({"pmid": pmid_str, "valid": False, "error": "PMID not found"})
                continue
            info = summary[pmid_str]
            if "error" in info:
                results.append({"pmid": pmid_str, "valid": False, "error": info["error"]})
                continue
            authors = [a.get("name", "") for a in info.get("authors", [])]
            doi = ""
            for aid in info.get("articleids", []):
                if aid.get("idtype") == "doi":
                    doi = aid.get("value", "")
                    break
            abstract = self.efetch_abstract(pmid)
            results.append(
                {
                    "pmid": pmid_str,
                    "valid": True,
                    "title": info.get("title", ""),
                    "authors": authors,
                    "journal": info.get("fulljournalname", info.get("source", "")),
                    "year": info.get("pubdate", "")[:4],
                    "doi": doi,
                    "abstract": abstract,
                    "error": None,
                }
            )
        return results

    def get_fulltext(self, pmid):
        """Get full-text for a PMID (via PMC). Returns dict."""
        pmid_str = str(pmid)
        summary = self.esummary([pmid])
        if pmid_str not in summary or "error" in summary.get(pmid_str, {}):
            return {"pmid": pmid_str, "valid": False, "error": "PMID not found"}

        pmcid = self.elink_pmid_to_pmc(pmid)
        if not pmcid:
            return {
                "pmid": pmid_str,
                "pmcid": None,
                "valid": True,
                "full_text": None,
                "error": "Full text not available in PMC",
            }

        text = self.efetch_fulltext(pmcid)
        return {
            "pmid": pmid_str,
            "pmcid": pmcid,
            "valid": True,
            "full_text": text,
            "error": None,
        }

    # ── Citation Methods ─────────────────────────────────────────────────────

    def efetch_citation_xml(self, pmid):
        """Fetch PubMed XML for a single PMID (for BibTeX generation)."""
        params = urlencode(
            {
                "db": "pubmed",
                "id": str(pmid),
                "retmode": "xml",
                **self._base_params(),
            }
        )
        url = f"{self.BASE}/efetch.fcgi?{params}"
        return self._fetch(url)

    def _xml_to_bibtex(self, xml_text, pmid):
        """Parse PubMed XML and produce a BibTeX @article entry."""
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            raise RuntimeError(f"Failed to parse XML for PMID {pmid}")

        article = root.find(".//PubmedArticle/MedlineCitation/Article")
        if article is None:
            raise RuntimeError(f"No article data in XML for PMID {pmid}")

        # Authors
        authors = []
        author_list = article.find("AuthorList")
        if author_list is not None:
            for author in author_list.findall("Author"):
                last = author.findtext("LastName", "")
                initials = author.findtext("Initials", "")
                if last:
                    authors.append(f"{last}, {initials}" if initials else last)
        author_str = " and ".join(authors) if authors else "Unknown"

        # Title
        title_el = article.find("ArticleTitle")
        title = "".join(title_el.itertext()).strip() if title_el is not None else ""

        # Journal
        journal_el = article.find("Journal")
        journal_abbrev = ""
        year = ""
        volume = ""
        issue = ""
        if journal_el is not None:
            iso = journal_el.findtext("ISOAbbreviation", "")
            journal_abbrev = iso if iso else journal_el.findtext("Title", "")
            ji = journal_el.find("JournalIssue")
            if ji is not None:
                volume = ji.findtext("Volume", "")
                issue = ji.findtext("Issue", "")
                pub_date = ji.find("PubDate")
                if pub_date is not None:
                    year = pub_date.findtext("Year", "")
                    if not year:
                        medline = pub_date.findtext("MedlineDate", "")
                        if medline:
                            year = medline[:4]

        # Pages
        pages = article.findtext("Pagination/MedlinePgn", "")

        # DOI
        doi = ""
        medline_cit = root.find(".//PubmedArticle/MedlineCitation")
        if medline_cit is not None:
            pmd = root.find(".//PubmedArticle/PubmedData")
            if pmd is not None:
                for aid in pmd.findall(".//ArticleId"):
                    if aid.get("IdType") == "doi":
                        doi = (aid.text or "").strip()
                        break

        # Build BibTeX
        citekey = f"pmid_{pmid}"
        fields = [f"  author = {{{author_str}}}"]
        fields.append(f"  title = {{{{{title}}}}}")
        if journal_abbrev:
            fields.append(f"  journal = {{{journal_abbrev}}}")
        if year:
            fields.append(f"  year = {{{year}}}")
        if volume:
            fields.append(f"  volume = {{{volume}}}")
        if issue:
            fields.append(f"  number = {{{issue}}}")
        if pages:
            fields.append(f"  pages = {{{pages}}}")
        if doi:
            fields.append(f"  doi = {{{doi}}}")
        fields.append(f"  pmid = {{{pmid}}}")

        return "@article{" + citekey + ",\n" + ",\n".join(fields) + "\n}"

    def esearch(
        self,
        query,
        retstart=0,
        retmax=20,
        sort="relevance",
        datetype="",
        mindate="",
        maxdate="",
    ):
        """Search PubMed with full query syntax.

        Args:
            query: PubMed query string (supports field tags, boolean operators)
            retstart: Index of first result to return (pagination offset)
            retmax: Maximum number of results (1-10000, default 20)
            sort: Sort order — "relevance", "pub_date", "author", "journal"
            datetype: Date field to filter — "pdat" (publication), "edat" (Entrez)
            mindate: Start date (YYYY/MM/DD or YYYY)
            maxdate: End date (YYYY/MM/DD or YYYY)

        Returns:
            dict with {count, retstart, retmax, pmids}
        """
        retmax = max(1, min(int(retmax), 10000))
        retstart = max(0, int(retstart))

        params = {
            "db": "pubmed",
            "term": query,
            "retmode": "json",
            "retstart": str(retstart),
            "retmax": str(retmax),
            **self._base_params(),
        }
        if sort and sort != "relevance":
            params["sort"] = sort
        if datetype:
            params["datetype"] = datetype
        if mindate:
            params["mindate"] = mindate
        if maxdate:
            params["maxdate"] = maxdate

        url = f"{self.BASE}/esearch.fcgi?{urlencode(params)}"
        data = json.loads(self._fetch(url))
        result = data.get("esearchresult", {})
        return {
            "count": int(result.get("count", 0)),
            "retstart": retstart,
            "retmax": retmax,
            "pmids": result.get("idlist", []),
        }

    def esearch_doi_to_pmid(self, doi):
        """Search NCBI for a DOI and return the PMID, or None."""
        params = urlencode(
            {
                "db": "pubmed",
                "term": f"{doi}[doi]",
                "retmode": "json",
                **self._base_params(),
            }
        )
        url = f"{self.BASE}/esearch.fcgi?{params}"
        data = json.loads(self._fetch(url))
        id_list = data.get("esearchresult", {}).get("idlist", [])
        return id_list[0] if id_list else None

    def esearch_title_to_pmid(self, title):
        """Search PubMed by title and return the first PMID, or None."""
        clean = title[:120]
        params = urlencode(
            {
                "db": "pubmed",
                "term": f"{clean}[Title]",
                "retmode": "json",
                **self._base_params(),
            }
        )
        url = f"{self.BASE}/esearch.fcgi?{params}"
        data = json.loads(self._fetch(url))
        id_list = data.get("esearchresult", {}).get("idlist", [])
        return id_list[0] if id_list else None

    def fetch_crossref_bibtex(self, doi, crossref_bucket):
        """Fetch metadata from CrossRef and generate BibTeX."""
        crossref_bucket.acquire()
        encoded_doi = quote(doi, safe="")
        url = f"https://api.crossref.org/works/{encoded_doi}"
        req = Request(
            url,
            headers={
                "User-Agent": "iModulon-review/1.0 (mailto:curation@example.com)",
            },
        )
        try:
            with urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except HTTPError as e:
            raise RuntimeError(f"CrossRef HTTP {e.code}: {e.reason}")
        except URLError as e:
            raise RuntimeError(f"CrossRef connection error: {e.reason}")

        work = data.get("message", {})
        # Authors
        authors = []
        for a in work.get("author", []):
            family = a.get("family", "")
            given = a.get("given", "")
            if family:
                authors.append(f"{family}, {given}" if given else family)
        author_str = " and ".join(authors) if authors else "Unknown"

        # Title
        titles = work.get("title", [])
        title = titles[0] if titles else ""

        # Journal
        containers = work.get("container-title", [])
        journal = containers[0] if containers else ""

        # Year
        date_parts = work.get("published-print", work.get("published-online", {}))
        parts = date_parts.get("date-parts", [[]])[0] if date_parts else []
        year = str(parts[0]) if parts else ""

        # Volume, issue, pages
        volume = work.get("volume", "")
        issue_val = work.get("issue", "")
        pages = work.get("page", "")

        # Citekey: sanitize DOI
        sanitized = re.sub(r"[^a-zA-Z0-9]", "_", doi)
        citekey = f"doi_{sanitized}"

        fields = [f"  author = {{{author_str}}}"]
        fields.append(f"  title = {{{{{title}}}}}")
        if journal:
            fields.append(f"  journal = {{{journal}}}")
        if year:
            fields.append(f"  year = {{{year}}}")
        if volume:
            fields.append(f"  volume = {{{volume}}}")
        if issue_val:
            fields.append(f"  number = {{{issue_val}}}")
        if pages:
            fields.append(f"  pages = {{{pages}}}")
        fields.append(f"  doi = {{{doi}}}")

        return "@article{" + citekey + ",\n" + ",\n".join(fields) + "\n}"


# ── Proxied Client ───────────────────────────────────────────────────────────


class ProxiedNCBIClient(NCBIClient):
    """NCBIClient that routes fetches through a rate-limiting proxy server."""

    def __init__(self, api_key, server_url):
        # No local rate limiting — the proxy server handles it
        super().__init__(api_key, TokenBucket(rate=1000, capacity=1000))
        self.server_url = server_url.rstrip("/")

    def _fetch(self, url):
        """Fetch via the proxy server instead of directly from NCBI."""
        encoded = quote(url, safe="")
        proxy_url = f"{self.server_url}/fetch?url={encoded}"
        req = Request(proxy_url, headers={"User-Agent": "pubmed-proxy-cli/1.0"})
        try:
            with urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8")
        except HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Proxy error {e.code}: {body}")
        except URLError as e:
            raise RuntimeError(f"Cannot connect to proxy at {self.server_url}: {e.reason}")


def check_proxy_running(url="http://127.0.0.1:8765"):
    """Check if the proxy server is running. Returns True/False."""
    try:
        with urlopen(f"{url}/health", timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False
