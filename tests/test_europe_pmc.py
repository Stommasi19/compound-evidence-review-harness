import unittest

import httpx

from evidence_review.europe_pmc import EuropePMC, RetrievalError


def response(**updates):
    item = {"source": "MED", "id": "123", "title": "Example", "pmcid": "PMC123", "doi": "10.1234/test",
            "isOpenAccess": "Y", "abstractText": "<h4>Results</h4>Compound A and ERK were compared."}
    return httpx.Response(200, json={"hitCount": 1, "resultList": {"result": [{**item, **updates}]}})


ARTICLE = """<article><front><article-meta><article-id pub-id-type="pmc">123</article-id></article-meta></front>
<body><sec><p>Compound A showed <italic>no</italic> interaction with ERK.</p></sec></body></article>"""


class EuropePMCTests(unittest.TestCase):
    def test_search_and_open_with_inline_markup(self):
        def handle(request):
            if request.url.path.endswith("/search"):
                self.assertEqual(request.url.params["query"], "A & B")
                return response()
            self.assertTrue(request.url.path.endswith("/PMC123/fullTextXML"))
            return httpx.Response(200, text=ARTICLE)

        api = EuropePMC(httpx.MockTransport(handle))
        total, papers = api.search("A & B")
        self.assertEqual(total, 1)
        rows, gap = api.fetch(papers[0])
        self.assertIsNone(gap)
        self.assertEqual(rows[0].scope, "abstract")
        self.assertEqual(rows[1].text, "Compound A showed no interaction with ERK.")
        self.assertEqual(rows[1].scope, "full text")
        self.assertEqual(rows[1].passage_id, api.fetch(papers[0])[0][1].passage_id)

    def test_breaks_and_blocks_separate_words_but_inline_tags_do_not(self):
        abstract = "M-11<b>21</b><br/>Menin<div>Results</div>Summary<br>End"
        article = ARTICLE.replace("Compound A", "M-11<italic>21</italic><break/>Menin")
        api = EuropePMC(httpx.MockTransport(
            lambda req: response(abstractText=abstract) if req.url.params else httpx.Response(200, text=article)))
        rows, gap = api.fetch(api.search("test")[1][0])
        self.assertIsNone(gap)
        self.assertEqual(rows[0].text, "M-1121 Menin Results Summary End")
        self.assertEqual(rows[1].text, "M-1121 Menin showed no interaction with ERK.")

    def test_retry_timeout_once_and_label_abstract(self):
        attempts = []

        def handle(request):
            if request.url.path.endswith("/search"):
                return response()
            attempts.append(request)
            raise httpx.ReadTimeout("timeout")

        api = EuropePMC(httpx.MockTransport(handle))
        rows, gap = api.fetch(api.search("test")[1][0])
        self.assertEqual(len(attempts), 2)
        self.assertIn("timed out", gap)
        self.assertEqual(rows[0].scope, "abstract only")
        self.assertEqual(rows[0].text, "Results Compound A and ERK were compared.")

    def test_metadata_is_not_evidence(self):
        api = EuropePMC(httpx.MockTransport(lambda req: response(isOpenAccess="N", abstractText="")))
        rows, gap = api.fetch(api.search("test")[1][0])
        self.assertFalse(rows)
        self.assertIn("No abstract", gap)

    def test_unusable_full_text_does_not_replace_abstract(self):
        for xml in ("<invalid", ARTICLE.replace("123", "456"), '<!DOCTYPE a [<!ENTITY x "a">]><a>&x;</a>'):
            with self.subTest(xml=xml):
                api = EuropePMC(httpx.MockTransport(
                    lambda req: response() if req.url.params else httpx.Response(200, text=xml)))
                rows, gap = api.fetch(api.search("test")[1][0])
                self.assertIn("Abstract only", gap)
                self.assertEqual(rows[0].scope, "abstract only")

    def test_bad_or_rate_limited_search(self):
        for result in (httpx.Response(429), httpx.Response(200, text="invalid"),
                       response(pmcid="../secret"), httpx.Response(302, headers={"location": "https://invalid"})):
            with self.assertRaises(RetrievalError):
                EuropePMC(httpx.MockTransport(lambda req: result)).search("test")

    def test_invalid_counts_are_retrieval_errors(self):
        for count in ("false", "-0.3", "1e309", "-1", '"0"', "null"):
            with self.subTest(count=count), self.assertRaises(RetrievalError):
                data = '{"hitCount":' + count + ',"resultList":{}}'
                EuropePMC(httpx.MockTransport(lambda req: httpx.Response(200, text=data))).search("test")

    def test_non_string_ids_are_not_citable(self):
        for identifier in (None, True, 123, 1.5):
            with self.subTest(identifier=identifier), self.assertRaises(RetrievalError):
                EuropePMC(httpx.MockTransport(lambda req: response(id=identifier))).search("test")

    def test_partial_or_empty_result_list(self):
        empty = {"hitCount": 0, "resultList": {}}
        api = EuropePMC(httpx.MockTransport(lambda req: httpx.Response(200, json=empty)))
        self.assertEqual(api.search("none"), (0, []))
        mixed = response().json()
        mixed["hitCount"] = 3
        mixed["resultList"]["result"].append({"source": "MED", "id": None, "title": "Invalid"})
        mixed["resultList"]["result"].insert(0, {"source": "MED"})
        api = EuropePMC(httpx.MockTransport(lambda req: httpx.Response(200, json=mixed)))
        count, papers = api.search("mixed")
        self.assertEqual(count, 3)
        self.assertEqual([paper.paper_id for paper in papers], ["MED:123"])

    def test_server_error_preserves_abstract_without_retry(self):
        calls = []

        def handle(request):
            calls.append(request)
            if len(calls) == 1:
                return response()
            return httpx.Response(500, text="debug detail")

        api = EuropePMC(httpx.MockTransport(handle))
        rows, gap = api.fetch(api.search("test")[1][0])
        self.assertEqual(len(calls), 2)
        self.assertIn("HTTP 500", gap)
        self.assertNotIn("debug detail", gap)
        self.assertEqual(rows[0].scope, "abstract only")
