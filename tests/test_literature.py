from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import httpx

from evidence_review.config import public_repository
from evidence_review.contracts import Verdict
from evidence_review.europe_pmc import EuropePMC, Paper, Passage
from evidence_review.investigations import Challenge, Investigations
from evidence_review.literature import LiteratureRepository, extract
from evidence_review.mcp_server import create_server
from examples.investigate import describe, initial_revision, recheck

QUERY = "Example AND Target"
PAIR = {"compound": "Example", "protein": "Target"}


class LiteratureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        self.verifier = Mock()
        self.verifier.assess.return_value = Verdict(status="supported", reason="Explicit.", verifier="Codex")
        self.repository = public_repository()
        self.server = create_server(repository=self.repository, verifier=self.verifier,
                                    public_queries=(QUERY,), provider=EuropePMC(httpx.MockTransport(self.handle)))
        self.calls = []

    def handle(self, request):
        self.requests.append(request)
        hit = {"source": "MED", "id": "123", "title": "Paper", "doi": "10.1234/test",
               "abstractText": "Example and Target were compared. " * 240}
        return httpx.Response(200, json={"hitCount": 12, "resultList": {"result": [hit]}})

    async def call(self, tool, **args):
        _, result = await self.server.call_tool(tool, args)
        self.calls.append({"tool": tool, "arguments": args, "result": result})
        return result

    async def open_paper(self):
        hits = await self.call("search_literature", query=QUERY)
        self.assertTrue(hits["limited"])
        self.assertNotIn("abstract", hits["papers"][0])
        page = await self.call("get_paper", paper_id=hits["papers"][0]["paper_id"])
        self.assertIn("Abstract only", page["gap"])
        return page

    async def test_approved_queries_only_and_no_guessed_sources(self):
        self.assertIn("error", await self.call("search_literature", query=QUERY + " PRIVATE"))
        self.assertIn("error", await self.call("get_paper", paper_id="MED:123"))
        self.assertIn("error", await self.call("extract_evidence", passage_id="invented", **PAIR))
        self.assertFalse(self.requests)
        page = await self.open_paper()
        self.assertEqual(self.requests[0].url.params["query"], QUERY)
        second = await self.call("get_paper", paper_id="MED:123", offset=page["next_offset"])
        self.assertIsNone(second["next_offset"])
        self.assertEqual(len(page["passages"]) + len(second["passages"]), page["total_passages"])
        self.assertIn("error", await self.call("extract_evidence", passage_id=page["passages"][0]["passage_id"],
                                                compound="Exam", protein="Target"))
        await self.call("search_literature", query=QUERY)
        self.assertEqual(len(self.requests), 1)

    async def test_passage_is_citable_but_cannot_establish_binding(self):
        passage = (await self.open_paper())["passages"][0]
        self.assertEqual((await self.call("search_evidence", **PAIR))["records"], [])
        extraction = await self.call("extract_evidence", passage_id=passage["passage_id"], **PAIR)
        row = extraction["record"]
        self.assertEqual(row["observation"], passage["text"])
        self.assertEqual((await self.call("search_evidence", **PAIR))["records"], [row])
        self.assertEqual((await self.call("get_source", evidence_id=row["evidence_id"]))["record"], row)
        self.assertIsNone(self.repository.get(row["evidence_id"]))
        check = {"statement": "Example and Target were compared.", "evidence_ids": [row["evidence_id"]]}
        verdict = await self.call("verify_claim", claim_kind="direct_binding", **check, **PAIR)
        self.assertEqual(verdict["status"], "insufficient")
        self.verifier.assess.assert_not_called()
        reported = await self.call("verify_claim", claim_kind="reported_assay_observation", **check, **PAIR)
        self.assertTrue(reported["publishable"])
        self.assertEqual(reported["evidence"], [row])
        self.verifier.assess.assert_called_once()

    def test_explicit_aliases_match_both_repositories_without_relaxing_extraction(self):
        paper = Paper(paper_id="MED:123", title="Paper", open_access=False, retrieved_at=datetime.now(timezone.utc))
        for compound, name, alias in (("M-1121", "Menin", "MEN1"), ("Afatinib", "ERK", "MAPK1/3")):
            full = f"{name} ({alias})"
            for label in (name, alias, full):
                passage = Passage(paper_id=paper.paper_id, scope="abstract", section="Abstract",
                                  text=f"{compound} and {label} were tested.", retrieved_at=paper.retrieved_at)
                row = extract(paper, passage, compound, label)
                repo = LiteratureRepository(self.repository, [row])
                for query in (name, alias, full):
                    local = self.repository.search(compound, query)
                    self.assertEqual(len(local), 2)
                    self.assertEqual(repo.search(compound, query), local + [row])
                self.assertEqual(repo.search(compound, "MAPK1"), [])
                self.assertEqual(repo.search("Unrelated", name), [])
                other = row.model_copy(update={"compound": "Other"})
                elsewhere = LiteratureRepository(self.repository, [other])
                self.assertEqual(elsewhere.literature_for("other", alias), [] if label == name else [other])
                if label == name:
                    with self.assertRaises(ValueError):
                        extract(paper, passage, compound, alias)

    async def test_search_returns_first_snapshot_and_flags_content_changes_only(self):
        first = Paper(paper_id="MED:123", title="First", abstract="Example and Target were tested.",
                      open_access=False, retrieved_at=datetime(2025, 1, 1, tzinfo=timezone.utc))
        later = first.model_copy(update={"retrieved_at": datetime(2025, 1, 2, tzinfo=timezone.utc)})
        provider = EuropePMC()
        provider.search = Mock(side_effect=[(1, [hit]) for hit in (
            first, later, later.model_copy(update={"abstract": "Correction."}),
            later.model_copy(update={"title": "Second"}),
        )])
        queries = ("first", "again", "abstract", "title")
        self.server = create_server(repository=self.repository, verifier=self.verifier,
                                    public_queries=queries, provider=provider)
        for query in queries:
            result = await self.call("search_literature", query=query)
            self.assertEqual(result["papers"], [first.model_dump(mode="json", exclude={"abstract"})])
            if query in ("abstract", "title"):
                self.assertIn(first.paper_id, result["gap"])
            else:
                self.assertNotIn("gap", result)
        passage = (await self.call("get_paper", paper_id=first.paper_id))["passages"][0]
        self.assertEqual(passage["text"], first.abstract)
        self.assertEqual(passage["retrieved_at"], result["papers"][0]["retrieved_at"])

    async def test_service_failure_is_distinct_from_no_hits(self):
        for status in (503, 200):
            provider = EuropePMC(httpx.MockTransport(lambda req: httpx.Response(
                status, json={"hitCount": 0, "resultList": {"result": []}})))
            self.server = create_server(repository=self.repository, verifier=self.verifier,
                                        public_queries=(QUERY,), provider=provider)
            result = await self.call("search_literature", query=QUERY)
            self.assertEqual(result["papers"], [])
            self.assertEqual("gap" in result, status == 503)
            self.assertIn("records", await self.call("search_evidence", **PAIR))

    async def test_saved_paper_survives_recheck_and_rejects_edited_recordings(self):
        passages = (await self.open_paper())["passages"]
        first = await self.call("extract_evidence", passage_id=passages[0]["passage_id"], **PAIR)
        await self.call("verify_claim", claim_kind="reported_assay_observation", **PAIR,
                        statement="Example and Target were compared.", evidence_ids=[first["record"]["evidence_id"]])
        # A later extraction must not silently appear in the original verifier's context.
        await self.call("extract_evidence", passage_id=passages[1]["passage_id"], **PAIR)
        run = {"format": "codex-mcp-v1", "question": "What was compared?", "calls": self.calls, "answer": "See C1."}
        revision = initial_revision(run, [])
        self.assertTrue(revision.findings["C1"].pending)
        self.assertIn(passages[2]["passage_id"], describe(revision))
        self.assertIn("4 of 5 passages", describe(revision))
        with TemporaryDirectory() as tmp, patch("examples.investigate.CodexVerifier", return_value=self.verifier):
            path = Path(tmp) / "evidence.db"
            store = Investigations(path)
            store.start(revision)
            decision = Challenge(selected=["C1"], judgment="Revisit", reasoning="Consider both passages.")
            recheck(store, revision.investigation_id, 1, decision)
            saved = Investigations(path).read(revision.investigation_id)
            self.assertFalse(saved.findings["C1"].pending)
            self.assertEqual(len(saved.findings["C1"].context_ids), 2)
            self.assertEqual(saved.literature_calls, revision.literature_calls)
            self.assertEqual(saved.evidence, revision.evidence)
            self.assertEqual(len(self.requests), 1)
        for field in ("text", "paper_id", "passage_id"):
            edited = deepcopy(run)
            edited["calls"][1]["result"]["passages"][0][field] = "changed"
            with self.assertRaises(ValueError):
                initial_revision(edited, [])
        for field in ("observation", "assay_type", "source_locator", "evidence_id"):
            edited = deepcopy(run)
            edited["calls"][2]["result"]["record"][field] = "changed"
            with self.assertRaises(ValueError):
                initial_revision(edited, [])
        for index in (0, 1, 2):
            edited = deepcopy(run)
            del edited["calls"][index]
            with self.assertRaises(ValueError):
                initial_revision(edited, [])
