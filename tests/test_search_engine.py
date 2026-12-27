import importlib
import sys
import types
import unittest
from unittest.mock import Mock, patch

def _install_dependency_stubs():
    if "pyzotero" not in sys.modules:
        pyzotero_module = types.ModuleType("pyzotero")
        zotero_module = types.ModuleType("zotero")

        class DummyZotero:
            pass

        zotero_module.Zotero = DummyZotero
        pyzotero_module.zotero = zotero_module
        sys.modules["pyzotero"] = pyzotero_module
        sys.modules["pyzotero.zotero"] = zotero_module

    if "pypdfium2" not in sys.modules:
        pdfium_module = types.ModuleType("pypdfium2")

        class PdfDocument:
            def __init__(self, *_args, **_kwargs):
                pass

            def __iter__(self):
                return iter([])

            def close(self):
                return None

        pdfium_module.PdfDocument = PdfDocument
        sys.modules["pypdfium2"] = pdfium_module


_install_dependency_stubs()

from zotgrep.config import ZotGrepConfig
from zotgrep.text_analyzer import FullTextQuery, parse_full_text_query


class TestZoteroSearchEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.search_engine_module = importlib.import_module("zotgrep.search_engine")

    def test_connection_uses_ipv4_before_first_request(self):
        engine = self.search_engine_module.ZoteroSearchEngine(ZotGrepConfig())
        connection = Mock()
        connection.endpoint = "http://localhost:23119/api"

        def check_endpoint(**kwargs):
            self.assertEqual(connection.endpoint, "http://127.0.0.1:23119/api")
            self.assertEqual(kwargs, {"limit": 1})
            return []

        connection.top.side_effect = check_endpoint
        with patch.object(self.search_engine_module.zotero, "Zotero", return_value=connection) as factory:
            self.assertTrue(engine.connect_to_zotero())
        self.assertTrue(factory.call_args.kwargs["local"])
        connection.top.assert_called_once()

    def test_connection_failure_is_reported(self):
        engine = self.search_engine_module.ZoteroSearchEngine(ZotGrepConfig())
        connection = Mock()
        connection.top.side_effect = ConnectionError("Zotero is unavailable")
        with patch.object(self.search_engine_module.zotero, "Zotero", return_value=connection):
            self.assertFalse(engine.connect_to_zotero())

    def test_unquoted_metadata_alternative_keeps_words_in_separate_fields(self):
        engine = self.search_engine_module.ZoteroSearchEngine(ZotGrepConfig())
        engine.zot_conn = Mock()
        item = {"data": {"key": "ITEM1", "title": "Career development",
                         "creators": [{"name": "Engagement Institute"}]}}
        engine.zot_conn.items.side_effect = [[item], []]

        self.assertEqual(engine._search_metadata("career engagement OR motivation"), [item])
        self.assertEqual(engine.zot_conn.items.call_args_list[0].kwargs["q"], "career engagement")

    def test_quoted_and_unquoted_versions_of_same_words_keep_distinct_semantics(self):
        engine = self.search_engine_module.ZoteroSearchEngine(ZotGrepConfig())
        engine.zot_conn = Mock()
        item = {"data": {"key": "ITEM1", "title": "Career development and engagement"}}
        engine.zot_conn.items.side_effect = [[item], [item]]

        self.assertEqual(engine._search_metadata('"career engagement" OR career engagement'), [item])

    def test_metadata_phrase_asterisk_is_literal(self):
        engine = self.search_engine_module.ZoteroSearchEngine(ZotGrepConfig())
        self.assertFalse(engine._item_matches_phrase(
            {"data": {"title": "Career engagement"}}, "career engage*"))
        self.assertTrue(engine._item_matches_phrase(
            {"data": {"title": "Career engage*"}}, "career engage*"))

    def test_stored_pdf_uses_file_download_for_imported_url(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.endpoint = "http://127.0.0.1:23119/api"
        engine.zot_conn.library_type = "users"
        engine.zot_conn.library_id = "0"
        engine.zot_conn.request = None
        response = Mock(status_code=200, content=b"%PDF-1.7")
        engine.zot_conn.client.get.return_value = response
        engine.pdf_processor.process_imported_pdf = Mock(return_value={1: "page text"})

        result = engine._extract_pdf_text(
            {
                "key": "PDF123",
                "filename": "paper.pdf",
                "link_mode": "imported_url",
                "path": "",
            },
            "Test Item",
        )

        self.assertEqual(result, {1: "page text"})
        self.assertFalse(engine.zot_conn.client.get.call_args.kwargs["follow_redirects"])
        engine.pdf_processor.process_imported_pdf.assert_called_once_with(b"%PDF-1.7")

    def test_missing_stored_pdf_is_a_visible_warning(self):
        engine = self.search_engine_module.ZoteroSearchEngine(ZotGrepConfig())
        with patch.object(self.search_engine_module, "read_stored_attachment", side_effect=FileNotFoundError):
            result = engine._extract_pdf_text(
                {"key": "MISSING1", "link_mode": "imported_file"}, "Missing paper")
        self.assertIsNone(result)
        self.assertIn("local file is missing", engine.warnings[0])
        self.assertIn("Results may be incomplete", engine.warnings[0])

    def test_unreadable_stored_pdf_is_not_reported_as_missing(self):
        engine = self.search_engine_module.ZoteroSearchEngine(ZotGrepConfig())
        with patch.object(self.search_engine_module, "read_stored_attachment", side_effect=PermissionError("Access denied")):
            result = engine._extract_pdf_text(
                {"key": "DENIED01", "link_mode": "imported_file"}, "Unreadable paper")
        self.assertIsNone(result)
        self.assertIn("Access denied", engine.warnings[0])
        self.assertNotIn("file is missing", engine.warnings[0])

    def test_linked_pdf_without_base_path_is_skipped(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.pdf_processor.process_linked_pdf = Mock()

        result = engine._extract_pdf_text(
            {
                "key": "PDF123",
                "filename": "paper.pdf",
                "link_mode": "linked_file",
                "path": "attachments:paper.pdf",
            },
            "Test Item",
        )

        self.assertIsNone(result)
        engine.pdf_processor.process_linked_pdf.assert_not_called()

    def test_search_pdf_pages_passes_item_language_to_tokenizer(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.text_analyzer.build_page_contexts = Mock(return_value=[])

        findings, counter = engine._search_pdf_pages(
            text_by_page={1: "alpha sentence"},
            full_text_query=parse_full_text_query("alpha"),
            item_data={"language": "de-DE"},
            pdf_info={"key": "PDF123", "filename": "paper.pdf"},
        )

        self.assertEqual(findings, [])
        self.assertEqual(counter, {})
        called_query = engine.text_analyzer.build_page_contexts.call_args.args[1]
        self.assertIsInstance(called_query, FullTextQuery)
        self.assertEqual(called_query.leaf_terms, ["alpha"])
        self.assertEqual(
            engine.text_analyzer.build_page_contexts.call_args.kwargs,
            {"language": "de-DE"},
        )

    def test_search_engine_accepts_raw_full_text_query_string(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine._search_metadata = Mock(return_value=[{"data": {"title": "Title", "key": "ITEM1"}}])
        engine._process_item_pdfs = Mock(return_value=([], []))

        engine.search_zotero_and_full_text("alpha", "beta OR gamma")

        called_query = engine._process_item_pdfs.call_args.args[1]
        self.assertIsInstance(called_query, FullTextQuery)
        self.assertEqual(called_query.leaf_terms, ["beta", "gamma"])

    def test_plain_metadata_search_uses_items_endpoint(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.return_value = [{"data": {"key": "ITEM1", "itemType": "journalArticle"}}]

        items = engine._search_metadata("alpha")

        self.assertEqual(len(items), 1)
        engine.zot_conn.items.assert_called_once_with(
            q="alpha",
            itemType="-attachment",
            limit=100,
            qmode="titleCreatorYear",
        )
        engine.zot_conn.top.assert_not_called()
        engine.zot_conn.collection_items_top.assert_not_called()

    def test_item_type_filter_routes_search_via_top_level_items(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="", item_type_filter=["journalArticle"])
        )
        engine.zot_conn = Mock()
        engine.zot_conn.top.return_value = [
            {"data": {"key": "ITEM1", "itemType": "journalArticle"}},
        ]

        items = engine._search_metadata("alpha")

        self.assertEqual(len(items), 1)
        engine.zot_conn.top.assert_called_once_with(
            q="alpha",
            limit=100,
            qmode="titleCreatorYear",
            itemType="journalArticle",
        )
        engine.zot_conn.items.assert_not_called()

    def test_collection_filter_routes_search_via_collection_top_items(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="", collection_filter="ABCD1234")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.collection.return_value = {
            "data": {"key": "ABCD1234", "name": "Focused Review"}
        }
        engine.zot_conn.collection_items_top.return_value = [
            {"data": {"key": "ITEM1", "itemType": "journalArticle"}},
        ]

        items = engine._search_metadata("alpha")

        self.assertEqual(len(items), 1)
        engine.zot_conn.collection.assert_called_once_with("ABCD1234")
        engine.zot_conn.collection_items_top.assert_called_once_with(
            "ABCD1234",
            q="alpha",
            limit=100,
            qmode="titleCreatorYear",
        )
        engine.zot_conn.items.assert_not_called()

    def test_collection_and_item_type_filters_route_with_server_side_item_type(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(
                base_attachment_path="",
                collection_filter="Focused Review",
                item_type_filter=["journalArticle"],
            )
        )
        engine.zot_conn = Mock()
        engine.zot_conn.all_collections.return_value = [
            {"data": {"key": "ABCD1234", "name": "Focused Review"}},
        ]
        engine.zot_conn.collection_items_top.return_value = [
            {"data": {"key": "ITEM1", "itemType": "journalArticle"}},
        ]

        items = engine._search_metadata("alpha")

        self.assertEqual(len(items), 1)
        engine.zot_conn.collection_items_top.assert_called_once_with(
            "ABCD1234",
            q="alpha",
            limit=100,
            qmode="titleCreatorYear",
            itemType="journalArticle",
        )

    def test_collection_resolution_succeeds_by_unique_name(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="", collection_filter="Focused Review")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.all_collections.return_value = [
            {"data": {"key": "ABCD1234", "name": "Focused Review"}},
        ]

        resolved = engine._resolve_collection_filter("Focused Review")

        self.assertEqual(resolved.key, "ABCD1234")
        self.assertEqual(resolved.name, "Focused Review")

    def test_collection_resolution_rejects_missing_name(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.all_collections.return_value = []

        with self.assertRaisesRegex(ValueError, "was not found"):
            engine._resolve_collection_filter("Missing Collection")

    def test_collection_resolution_rejects_ambiguous_name(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.all_collections.return_value = [
            {"data": {"key": "ABCD1234", "name": "Focused Review"}},
            {"data": {"key": "WXYZ9876", "name": "Focused Review"}},
        ]

        with self.assertRaisesRegex(ValueError, "ambiguous"):
            engine._resolve_collection_filter("Focused Review")

    def test_tag_filter_supports_all_matching(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(
                base_attachment_path="",
                tag_filter=["alpha", "beta"],
                tag_match_mode="all",
            )
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.return_value = [
            {"data": {"key": "ITEM1", "itemType": "journalArticle", "tags": [{"tag": "alpha"}, {"tag": "beta"}]}},
            {"data": {"key": "ITEM2", "itemType": "journalArticle", "tags": [{"tag": "alpha"}]}},
        ]

        items = engine._search_metadata("alpha")

        self.assertEqual([item["data"]["key"] for item in items], ["ITEM1"])

    def test_tag_filter_supports_any_matching(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(
                base_attachment_path="",
                tag_filter=["alpha", "beta"],
                tag_match_mode="any",
            )
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.return_value = [
            {"data": {"key": "ITEM1", "itemType": "journalArticle", "tags": [{"tag": "alpha"}]}},
            {"data": {"key": "ITEM2", "itemType": "journalArticle", "tags": [{"tag": "beta"}]}},
            {"data": {"key": "ITEM3", "itemType": "journalArticle", "tags": [{"tag": "gamma"}]}},
        ]

        items = engine._search_metadata("alpha")

        self.assertEqual([item["data"]["key"] for item in items], ["ITEM1", "ITEM2"])

    def test_publication_title_filter_is_applied_client_side(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(
                base_attachment_path="",
                publication_title_filter=["Human Resource Management Review"],
            )
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.return_value = [
            {
                "data": {
                    "key": "ITEM1",
                    "itemType": "journalArticle",
                    "publicationTitle": "Human Resource Management Review",
                }
            },
            {
                "data": {
                    "key": "ITEM2",
                    "itemType": "journalArticle",
                    "publicationTitle": "Academy of Management Journal",
                }
            },
        ]

        items = engine._search_metadata("review")

        self.assertEqual([item["data"]["key"] for item in items], ["ITEM1"])
        engine.zot_conn.items.assert_called_once_with(
            q="review",
            itemType="-attachment",
            limit=1000,
            qmode="titleCreatorYear",
        )

    def _engine(self, **config):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="", **config)
        )
        engine.zot_conn = Mock()
        return engine

    @staticmethod
    def _item(key, item_type="journalArticle", tags=(), **data):
        return {
            "data": {
                "key": key,
                "itemType": item_type,
                "tags": [{"tag": tag} for tag in tags],
                **data,
            }
        }

    @staticmethod
    def _keys(items):
        return [item["data"]["key"] for item in items]

    def test_limit_is_applied_after_publication_filter(self):
        engine = self._engine(
            max_results_stage1=1,
            publication_title_filter=["Human Resource Management Review"],
        )
        engine.zot_conn.items.return_value = [
            self._item("ITEM1", publicationTitle="Academy of Management Journal"),
            self._item("ITEM2", publicationTitle="Human Resource Management Review"),
            self._item("ITEM3", publicationTitle="Human Resource Management Review"),
        ]

        items = engine._search_metadata("review")

        self.assertEqual(self._keys(items), ["ITEM2"])
        self.assertEqual(engine.zot_conn.items.call_args.kwargs["limit"], 1000)
        self.assertEqual(len(engine.warnings), 1)
        self.assertNotIn("client-side", engine.warnings[0])

    def test_no_limit_warning_when_few_items_survive_filtering(self):
        engine = self._engine(max_results_stage1=2, tag_filter=["alpha"])
        engine.zot_conn.items.return_value = [
            self._item("ITEM1", tags=["Alpha"]),
            self._item("ITEM2", tags=["Alpha"]),
            self._item("ITEM3", tags=["alpha"]),
        ]

        self.assertEqual(self._keys(engine._search_metadata("review")), ["ITEM3"])
        self.assertEqual(engine.warnings, [])

    def test_limit_is_applied_after_phrase_verification(self):
        engine = self._engine(max_results_stage1=1)
        engine.zot_conn.items.return_value = [
            self._item("ITEM1", title="Engagement in a career"),
            self._item("ITEM2", title="Career engagement"),
        ]

        self.assertEqual(self._keys(engine._search_metadata('"career engagement"')), ["ITEM2"])

    def test_tags_are_sent_to_zotero(self):
        cases = [
            (["a b", "c"], "all", ["a b", "c"]),
            (["a", "b"], "any", "a || b"),
            (["-draft"], "all", ["\\-draft"]),
            (["-draft", "b"], "any", "\\-draft || b"),
            (["x||y", "b"], "all", ["b"]),
            (["x||y", "b"], "any", None),
            (["\\-x"], "all", None),
        ]
        for tags, mode, expected in cases:
            with self.subTest(tags=tags, mode=mode):
                engine = self._engine(tag_filter=tags, tag_match_mode=mode)
                engine.zot_conn.items.return_value = [self._item("ITEM1", tags=tags)]

                self.assertEqual(self._keys(engine._search_metadata("review")), ["ITEM1"])
                kwargs = engine.zot_conn.items.call_args.kwargs
                self.assertEqual(kwargs.get("tag"), expected)
                self.assertEqual(kwargs["limit"], 1000)

    def test_multiple_item_types_are_sent_to_zotero(self):
        engine = self._engine(item_type_filter=["book", "bookSection"])
        engine.zot_conn.top.return_value = [self._item("ITEM1", "book")]

        self.assertEqual(self._keys(engine._search_metadata("review")), ["ITEM1"])
        engine.zot_conn.top.assert_called_once_with(
            q="review",
            limit=1000,
            qmode="titleCreatorYear",
            itemType="book || bookSection",
        )

    def test_top_level_search_drops_child_items_matched_by_tag(self):
        engine = self._engine(collection_filter="ABCD1234", tag_filter=["alpha"])
        engine.zot_conn.collection.return_value = {"data": {"key": "ABCD1234", "name": "C"}}
        engine.zot_conn.collection_items_top.return_value = [
            self._item("ITEM1", tags=["alpha"]),
            self._item("NOTE1", "note", tags=["alpha"], parentItem="ITEM1"),
        ]

        self.assertEqual(self._keys(engine._search_metadata("review")), ["ITEM1"])

    def test_phrase_verification_checks_all_quick_search_fields(self):
        phrase = "Vocational Behavior"
        for field in ("publicationTitle", "bookTitle", "shortTitle", "court", "caseName"):
            with self.subTest(field=field):
                engine = self._engine()
                engine.zot_conn.items.return_value = [
                    self._item("ITEM1", **{field: f"Journal of {phrase}"}),
                    self._item("ITEM2", **{field: "Behavior, Vocational"}),
                ]

                self.assertEqual(self._keys(engine._search_metadata(f'"{phrase}"')), ["ITEM1"])

    def test_conditions_are_sent_and_checked(self):
        engine = self._engine(max_results_stage1=1)
        smith = [{"creatorType": "author", "firstName": "Ann", "lastName": "Smith"}]
        old, match, child, extra = (
            self._item("ITEM1", tags=["To Read"], creators=smith),
            self._item("ITEM2", tags=["To Read"], creators=smith),
            self._item("ITEM3", tags=["To Read"], creators=smith, parentItem="ITEM1"),
            self._item("ITEM4", tags=["To Read"], creators=smith),
        )
        for item, parsed in ((old, "2020-12"), (match, "2021"), (child, "2021"), (extra, "2022")):
            item["meta"] = {"parsedDate": parsed}
        engine.zot_conn.items.return_value = [old, child, match, extra]

        items = engine._search_metadata(
            'crispr by:smith after:2020 tag:"to read" type is not book'
        )

        self.assertEqual(self._keys(items), ["ITEM2"])
        engine.zot_conn.items.assert_called_once_with(
            q="crispr smith",
            qmode="titleCreatorYear",
            limit=1000,
            itemType=["-attachment", "-book"],
            tag=["to read"],
        )
        self.assertIn("creator contains smith", engine.query_interpretation)
        self.assertEqual(len(engine.warnings), 1)
        self.assertIn("date is after 2020", engine.warnings[0])

    def test_conditions_without_text_choose_a_narrow_request(self):
        cases = [
            ("by:smith", "items", {"q": "smith", "qmode": "titleCreatorYear"}),
            ("abstract:career", "items", {"q": "career", "qmode": "everything"}),
            ("after:2020", "top", {}),
            ("type:book", "top", {"itemType": "book"}),
        ]
        for query, endpoint, expected in cases:
            with self.subTest(query=query):
                engine = self._engine()
                getattr(engine.zot_conn, endpoint).return_value = []

                engine._search_metadata(query)

                getattr(engine.zot_conn, endpoint).assert_called_once_with(
                    **{"limit": 1000, "itemType": "-attachment", **expected}
                )

    def test_conditions_combine_with_filters(self):
        engine = self._engine(
            collection_filter="ABCD1234",
            item_type_filter=["book", "report"],
            tag_filter=["a", "b"],
            tag_match_mode="any",
        )
        engine.zot_conn.collection.return_value = {"data": {"key": "ABCD1234", "name": "C"}}
        engine.zot_conn.collection_items_top.return_value = [
            self._item("ITEM1", "book", tags=["a", "c"]),
            self._item("ITEM2", "book", tags=["a"]),
        ]

        self.assertEqual(self._keys(engine._search_metadata("x tag:c")), ["ITEM1"])
        engine.zot_conn.collection_items_top.assert_called_once_with(
            "ABCD1234", q="x", qmode="titleCreatorYear", limit=1000,
            itemType="book || report", tag=["a || b", "c"],
        )

    def test_grouped_query_searches_each_alternative(self):
        engine = self._engine()
        engine.zot_conn.items.side_effect = [
            [self._item("ITEM1")],
            [self._item("ITEM1"), self._item("ITEM2")],
        ]

        self.assertEqual(self._keys(engine._search_metadata("(a or b) c")), ["ITEM1", "ITEM2"])
        self.assertEqual(
            [call.kwargs["q"] for call in engine.zot_conn.items.call_args_list], ["a c", "b c"]
        )
        self.assertIsNone(engine.query_interpretation)

    def test_unlimited_searches_are_fetched_in_pages(self):
        engine = self._engine()
        engine._PAGE_SIZE = 2
        library = [self._item(f"ITEM{n}", DOI="10.1/x") for n in range(5)]
        engine.zot_conn.top.side_effect = (
            lambda start=0, limit=None, **_: library[start:start + limit]
        )

        self.assertEqual(len(engine._search_metadata("has doi")), 5)
        self.assertEqual(engine.zot_conn.top.call_count, 3)

    def _saved_search_engine(self, found, conditions=(), **config):
        """Build an engine whose Zotero has one saved search returning the found items."""
        engine = self._engine(**{"saved_search": "To Review", **config})
        engine.zot_conn.searches.return_value = [
            {"data": {"key": "SRCH0001", "name": "To review", "conditions": list(conditions)}},
            {"data": {"key": "SRCH0002", "name": "Twice"}},
            {"data": {"key": "SRCH0003", "name": "twice"}},
        ]
        engine._request_saved_search_page = Mock(return_value=found)
        return engine

    def test_saved_search_runs_without_a_query(self):
        for name in ("to review", "srch0001"):
            with self.subTest(name=name):
                engine = self._saved_search_engine(
                    [
                        self._item("ITEM1", dateModified="2024-01-01T00:00:00Z"),
                        self._item("ITEM2", dateModified="2025-01-01T00:00:00Z"),
                        self._item("PDF1", "attachment", parentItem="ITEM1"),
                        self._item("PDF2", "attachment"),
                    ],
                    saved_search=name,
                )

                self.assertEqual(self._keys(engine._search_metadata("")), ["ITEM2", "ITEM1"])
                engine.zot_conn.items.assert_not_called()
                self.assertEqual(
                    engine.get_metadata_filters_for_output()["saved_search"],
                    {"input": name, "key": "SRCH0001", "name": "To review"},
                )

    def test_saved_search_combines_with_query_and_filters(self):
        found = [
            self._item("ITEM1", tags=["a"], collections=["ABCD1234"], title="Career"),
            self._item("ITEM2", tags=["a"], collections=[], title="Career"),
            self._item("ITEM3", tags=["b"], collections=["ABCD1234"], title="Work"),
        ]
        cases = [
            ("title:career", {}, ["ITEM1", "ITEM2"]),
            ("", {"tag_filter": ["b"]}, ["ITEM3"]),
            ("", {"collection_filter": "ABCD1234"}, ["ITEM1", "ITEM3"]),
            ("", {"max_results_stage1": 1}, ["ITEM1"]),
        ]
        for query, config, expected in cases:
            with self.subTest(query=query, config=config):
                engine = self._saved_search_engine(found, **config)
                engine.zot_conn.collection.return_value = {"data": {"key": "ABCD1234"}}

                self.assertEqual(self._keys(engine._search_metadata(query)), expected)
                engine.zot_conn.items.assert_not_called()

        for query in ("career", "career or work"):
            with self.subTest(query=query):
                engine = self._saved_search_engine(found[:1])
                engine.zot_conn.items.return_value = [self._item("ITEM9"), found[0]]

                self.assertEqual(self._keys(engine._search_metadata(query)), ["ITEM1"])

    def test_saved_search_on_child_items_finds_their_parents(self):
        annotation = self._item("NOTE1", "annotation", parentItem="PDF1")
        library = {
            "PDF1": self._item("PDF1", "attachment", parentItem="ITEM1"),
            "ITEM1": self._item("ITEM1"),
        }
        text = {"condition": "annotationText", "operator": "contains", "value": "x"}
        not_tagged = {"condition": "tag", "operator": "isNot", "value": "x"}
        cases = [
            ([text], ["ITEM1"]),
            ([{"condition": "fulltextContent/regexp", "operator": "contains"}], ["ITEM1"]),
            ([{"condition": "resultLevel", "operator": "annotation"}, not_tagged], ["ITEM1"]),
            ([not_tagged], []),
            ([text, not_tagged], []),
        ]
        for conditions, expected in cases:
            with self.subTest(conditions=conditions):
                engine = self._saved_search_engine([annotation], conditions)
                engine.zot_conn.items.side_effect = lambda itemKey, **_: [
                    library[key] for key in itemKey.split(",")
                ] + [annotation]

                self.assertEqual(self._keys(engine._search_metadata("")), expected)
                self.assertEqual(len(engine.warnings), 0 if expected else 1)

    def test_reports_progress_for_each_reference(self):
        engine = self._engine()
        engine._search_metadata = Mock(
            return_value=[self._item("ITEM1", title="One"), self._item("ITEM2", title="Two")]
        )
        engine._process_item_pdfs = Mock(return_value=([{}, {}], []))
        engine.on_progress = Mock()

        engine.search_zotero_and_full_text("career", "term")

        self.assertEqual(
            [call.args for call in engine.on_progress.call_args_list],
            [(0, 2, "One", 0), (1, 2, "Two", 2)],
        )

    def test_saved_search_errors(self):
        for name, message in (("missing", "was not found"), ("Twice", "SRCH0002, SRCH0003")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, message):
                self._saved_search_engine([], saved_search=name)._search_metadata("")

    def test_operator_free_metadata_query_makes_single_call(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.return_value = [
            {"data": {"key": "ITEM1", "itemType": "journalArticle"}},
        ]

        items = engine._search_metadata("career engagement")

        self.assertEqual([item["data"]["key"] for item in items], ["ITEM1"])
        engine.zot_conn.items.assert_called_once_with(
            q="career engagement",
            itemType="-attachment",
            limit=100,
            qmode="titleCreatorYear",
        )

    def test_comma_query_makes_two_calls_and_unions_deduped_results(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.side_effect = [
            [
                {"data": {"key": "ITEM1", "itemType": "journalArticle", "title": "Career engagement study"}},
                {
                    "data": {
                        "key": "ITEM2",
                        "itemType": "journalArticle",
                        "title": "Career engagement and career orientation",
                    }
                },
            ],
            [
                {
                    "data": {
                        "key": "ITEM2",
                        "itemType": "journalArticle",
                        "title": "Career engagement and career orientation",
                    }
                },
                {"data": {"key": "ITEM3", "itemType": "journalArticle", "title": "Career orientation study"}},
            ],
        ]

        items = engine._search_metadata('"career engagement", "career orientation"')

        self.assertEqual(
            [item["data"]["key"] for item in items],
            ["ITEM1", "ITEM2", "ITEM3"],
        )
        self.assertEqual(engine.zot_conn.items.call_count, 2)
        first_call_kwargs = engine.zot_conn.items.call_args_list[0].kwargs
        second_call_kwargs = engine.zot_conn.items.call_args_list[1].kwargs
        self.assertEqual(first_call_kwargs["q"], "career engagement")
        self.assertEqual(second_call_kwargs["q"], "career orientation")

    def test_and_query_makes_one_call_with_space_joined_terms(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.return_value = [
            {"data": {"key": "ITEM1", "itemType": "journalArticle"}},
        ]

        items = engine._search_metadata("alpha AND beta")

        self.assertEqual([item["data"]["key"] for item in items], ["ITEM1"])
        engine.zot_conn.items.assert_called_once_with(
            q="alpha beta",
            itemType="-attachment",
            limit=100,
            qmode="titleCreatorYear",
        )

    def test_mixed_and_or_query_produces_two_branches(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.side_effect = [
            [{"data": {"key": "ITEM1", "itemType": "journalArticle"}}],
            [{"data": {"key": "ITEM2", "itemType": "journalArticle"}}],
        ]

        items = engine._search_metadata("a AND b, c")

        self.assertEqual(
            [item["data"]["key"] for item in items],
            ["ITEM1", "ITEM2"],
        )
        self.assertEqual(engine.zot_conn.items.call_count, 2)
        first_call_kwargs = engine.zot_conn.items.call_args_list[0].kwargs
        second_call_kwargs = engine.zot_conn.items.call_args_list[1].kwargs
        self.assertEqual(first_call_kwargs["q"], "a b")
        self.assertEqual(second_call_kwargs["q"], "c")

    def test_branch_hitting_limit_adds_warning_naming_branch(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="", max_results_stage1=1)
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.side_effect = [
            [{"data": {"key": "ITEM1", "itemType": "journalArticle"}}],
            [],
        ]

        engine._search_metadata("alpha, beta")

        self.assertEqual(len(engine.warnings), 1)
        self.assertIn("alpha", engine.warnings[0])
        self.assertIn("equals the current limit of 1", engine.warnings[0])

    def test_phrase_verification_drops_non_matching_item_in_title_creator_year_mode(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.return_value = [
            {
                "data": {
                    "key": "ITEM1",
                    "itemType": "journalArticle",
                    "title": "A study of career engagement",
                    "creators": [],
                    "date": "2020",
                }
            },
            {
                "data": {
                    "key": "ITEM2",
                    "itemType": "journalArticle",
                    "title": "Unrelated title",
                    "creators": [{"firstName": "Career", "lastName": "Smith"}],
                    "date": "2020",
                }
            },
        ]

        items = engine._search_metadata('"career engagement"')

        self.assertEqual([item["data"]["key"] for item in items], ["ITEM1"])

    def test_phrase_verification_skipped_in_everything_mode(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="", metadata_search_mode="everything")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.items.return_value = [
            {
                "data": {
                    "key": "ITEM1",
                    "itemType": "journalArticle",
                    "title": "Unrelated title",
                    "creators": [],
                    "date": "2020",
                }
            },
        ]

        items = engine._search_metadata('"career engagement"')

        self.assertEqual([item["data"]["key"] for item in items], ["ITEM1"])

    def test_boolean_query_routes_via_collection_items_top_when_collection_resolved(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="", collection_filter="ABCD1234")
        )
        engine.zot_conn = Mock()
        engine.zot_conn.collection.return_value = {
            "data": {"key": "ABCD1234", "name": "Focused Review"}
        }
        engine.zot_conn.collection_items_top.side_effect = [
            [{"data": {"key": "ITEM1", "itemType": "journalArticle"}}],
            [{"data": {"key": "ITEM2", "itemType": "journalArticle"}}],
        ]

        items = engine._search_metadata("alpha, beta")

        self.assertEqual(
            [item["data"]["key"] for item in items],
            ["ITEM1", "ITEM2"],
        )
        self.assertEqual(engine.zot_conn.collection_items_top.call_count, 2)
        engine.zot_conn.items.assert_not_called()
        first_call = engine.zot_conn.collection_items_top.call_args_list[0]
        second_call = engine.zot_conn.collection_items_top.call_args_list[1]
        self.assertEqual(first_call.args[0], "ABCD1234")
        self.assertEqual(first_call.kwargs["q"], "alpha")
        self.assertEqual(second_call.args[0], "ABCD1234")
        self.assertEqual(second_call.kwargs["q"], "beta")

    def test_unparseable_boolean_query_raises_value_error(self):
        engine = self.search_engine_module.ZoteroSearchEngine(
            ZotGrepConfig(base_attachment_path="")
        )
        engine.zot_conn = Mock()

        with self.assertRaisesRegex(ValueError, "could not be parsed"):
            engine._search_metadata('alpha, "unterminated')
