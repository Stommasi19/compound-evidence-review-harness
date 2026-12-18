"""Bounded Europe PMC reads. Search results locate papers; only passages can be cited."""

from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
from typing import Literal, Protocol
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
import httpx
from pydantic import BaseModel, ConfigDict, Field

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
PAGE_SIZE = 5
MAX_BYTES = 8_000_000


class Paper(BaseModel):
    model_config = ConfigDict(frozen=True)
    paper_id: str = Field(pattern=r"^[A-Z]{2,8}:[A-Za-z0-9._-]+$")
    title: str = Field(min_length=1)
    doi: str | None = None
    pmcid: str | None = Field(default=None, pattern=r"^PMC[0-9]+$")
    open_access: bool
    abstract: str = ""
    retrieved_at: datetime

    @property
    def url(self) -> str:
        return "https://europepmc.org/article/" + self.paper_id.replace(":", "/")


class Passage(BaseModel):
    model_config = ConfigDict(frozen=True)
    paper_id: str
    scope: Literal["abstract only", "abstract", "full text"]
    section: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=1800)
    retrieved_at: datetime

    @property
    def passage_id(self) -> str:
        # The same text at the same location survives another retrieval, but edits get new IDs.
        payload = json.dumps([self.paper_id, self.scope, self.section, self.text])
        return "epmc-" + hashlib.sha256(payload.encode()).hexdigest()[:24]


class LiteratureProvider(Protocol):
    def search(self, query: str) -> tuple[int, list[Paper]]: ...
    def fetch(self, paper: Paper) -> tuple[list[Passage], str | None]: ...


class RetrievalError(Exception):
    """A public-safe explanation of a failed literature request."""


class _Abstract(HTMLParser):
    blocks = {"p", "div", "li", "ul", "ol", "section", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "br" or tag in self.blocks:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self.blocks:
            self.parts.append(" ")


def _passages(paper: Paper, body: bytes | None, *, abstract_only: bool = True) -> list[Passage]:
    chunks = []
    if body is None:
        parser = _Abstract()
        parser.feed(paper.abstract)
        parser.close()
        scope = "abstract only" if abstract_only else "abstract"
        chunks.append(("Abstract", "".join(parser.parts)))
    else:
        scope = "full text"
        root = ElementTree.fromstring(body)
        ids = [node.text for node in root.findall("./front/article-meta/article-id")
               if node.get("pub-id-type") in {"pmc", "pmcid", "pmc-uid"}]
        if not ids or paper.pmcid not in [f"PMC{(value or '').strip().removeprefix('PMC')}" for value in ids]:
            raise RetrievalError("Could not confirm the full text's PMCID.")
        # itertext skips empty JATS breaks but preserves inline formatting within words.
        for line_break in root.findall("./body//break"):
            line_break.text = " "
        for n, paragraph in enumerate(root.findall("./body//p"), 1):
            chunks.append((f"Body paragraph {n}", "".join(paragraph.itertext())))

    passages = []
    timestamp = paper.retrieved_at if body is None else datetime.now(timezone.utc)
    for location, content in chunks:
        text = " ".join(content.split())
        part = 1
        while text:
            cut = len(text) if len(text) <= 1800 else text.rfind(" ", 0, 1801)
            if cut < 1:
                cut = 1800
            label = location if part == 1 and cut == len(text) else f"{location}, part {part}"
            passages.append(Passage(paper_id=paper.paper_id, section=label, text=text[:cut],
                                    scope=scope, retrieved_at=timestamp))
            text = text[cut:].lstrip()
            part += 1
    return passages


class EuropePMC:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport

    def _read(self, path: str, params: dict | None = None) -> bytes:
        # Never follow links supplied by the agent or a paper. Retry a full-text timeout once.
        attempts = 2 if path.endswith("/fullTextXML") else 1
        with httpx.Client(transport=self.transport, timeout=6, follow_redirects=False) as client:
            for attempt in range(attempts):
                try:
                    with client.stream("GET", BASE + path, params=params) as response:
                        response.raise_for_status()
                        data = bytearray()
                        for block in response.iter_bytes():
                            if len(data) + len(block) > MAX_BYTES:
                                raise RetrievalError("Europe PMC response exceeded the size limit.")
                            data.extend(block)
                        return bytes(data)
                except httpx.TimeoutException:
                    if attempt + 1 == attempts:
                        raise RetrievalError(f"Europe PMC timed out after {attempts} attempt(s).") from None
                except httpx.HTTPStatusError as exc:
                    raise RetrievalError(f"Europe PMC returned HTTP {exc.response.status_code}.") from None
                except httpx.HTTPError:
                    raise RetrievalError("Could not reach Europe PMC.") from None

    def search(self, query: str) -> tuple[int, list[Paper]]:
        data = self._read("search", {"query": query, "format": "json", "pageSize": PAGE_SIZE, "resultType": "core"})
        try:
            result = json.loads(data)
            retrieved = datetime.now(timezone.utc)
            count = result["hitCount"]
            hits = result["resultList"].get("result", [])
            if type(count) is not int or not isinstance(hits, list) or count < len(hits):
                raise ValueError("Inconsistent result count")
            papers = []
            for item in hits[:PAGE_SIZE]:
                try:
                    if not isinstance(item["id"], str) or not isinstance(item["source"], str):
                        continue
                    papers.append(Paper(
                        paper_id=f"{item['source']}:{item['id']}", title=item["title"], doi=item.get("doi"),
                        pmcid=item.get("pmcid"), open_access=item.get("isOpenAccess") == "Y",
                        abstract=item.get("abstractText") or "", retrieved_at=retrieved,
                    ))
                except (KeyError, TypeError, ValueError, AttributeError):
                    # Keep usable hits. The MCP response discloses how many results were omitted.
                    continue
            if count and not papers:
                raise ValueError("No valid records")
            return count, papers
        except (KeyError, TypeError, ValueError, AttributeError):
            raise RetrievalError("Invalid Europe PMC search response.") from None

    def fetch(self, paper: Paper) -> tuple[list[Passage], str | None]:
        gap = "No open full text available through Europe PMC."
        if paper.open_access and paper.pmcid:
            try:
                passages = _passages(paper, self._read(f"{paper.pmcid}/fullTextXML"))
                if passages:
                    return _passages(paper, None, abstract_only=False) + passages, None
                gap = "No body paragraphs returned."
            except RetrievalError as exc:
                gap = str(exc)
            except (ParseError, DefusedXmlException, LookupError, ValueError):
                gap = "Full text was unreadable."
        abstract = _passages(paper, None)
        detail = "Abstract only." if abstract else "No abstract available."
        return abstract, f"{gap} {detail} Check the original publication for missing details."
