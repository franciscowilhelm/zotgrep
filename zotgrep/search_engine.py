"""
Search engine module for ZotGrep.

This module contains the core search logic that orchestrates Zotero metadata search,
PDF full-text search, and result processing.
"""

from dataclasses import dataclass
import re
from typing import Callable, List, Dict, Any, Optional, Tuple
from pyzotero import zotero

from .config import ZotGrepConfig
from .pdf_processor import PDFProcessor
from .local_files import read_stored_attachment
from .metadata_query import (
    PUBLICATION_FIELDS,
    TITLE_FIELDS,
    Condition,
    MetadataQuery,
    TextTerm,
    matches_condition,
    parse_metadata_query,
    quick_search_words,
)
from .text_analyzer import FullTextQuery, TextAnalyzer, parse_full_text_query
from .result_handler import ResultHandler


@dataclass
class MetadataFilters:
    item_types: List[str]
    collection: Optional[str]
    saved_search: Optional[str]
    tags: List[str]
    tag_match_mode: str
    publication_titles: List[str]


@dataclass
class ResolvedCollection:
    input_value: str
    key: str
    name: str


@dataclass
class SavedSearchResults:
    """The references found by a search saved in Zotero."""
    key: str
    name: str
    items: Dict[str, Dict[str, Any]]


class ZoteroSearchEngine:
    """Main search engine that orchestrates the search process."""
    COLLECTION_KEY_PATTERN = re.compile(r"^[A-Z0-9]{8}$", re.IGNORECASE)
    # Fields Zotero's titleCreatorYear quick search matches besides creators.
    _PHRASE_FIELDS = (
        *TITLE_FIELDS, *PUBLICATION_FIELDS,
        "date", "dateDecided", "dateEnacted", "issueDate",
        "shortTitle", "court", "citationKey",
    )
    # Pyzotero gives up on a request after 30 seconds, so fetch large result
    # sets in pages.
    _PAGE_SIZE = 1000
    # Saved search conditions that only notes, attachments, or annotations match.
    _CHILD_CONDITIONS = {
        "note", "fulltextContent", "fileTypeID", "attachmentStorageType", "lastRead",
        "annotationText", "annotationComment", "annotationType", "annotationColor",
        "annotationAuthor",
    }
    _NEGATED_OPERATORS = {"isNot", "doesNotContain", "isEmpty"}
    
    def __init__(self, config: ZotGrepConfig):
        """
        Initialize the search engine.
        
        Args:
            config: ZotGrep configuration object
        """
        self.config = config
        self.pdf_processor = PDFProcessor()
        self.text_analyzer = TextAnalyzer(config.context_sentence_window)
        self.result_handler = ResultHandler()
        self.zot_conn = None
        self.warnings: List[str] = []
        # How a query with conditions was understood, for display to the user.
        self.query_interpretation: Optional[str] = None
        # Called during the PDF search with the number of references done, their
        # total, the title of the current one, and the number of matches so far.
        self.on_progress: Optional[Callable[[int, int, str, int], None]] = None
        self.metadata_filters_for_output = self._build_metadata_filters_for_output(
            self._normalize_metadata_filters(),
            None,
        )
        
    def connect_to_zotero(self) -> bool:
        """
        Connect to Zotero API.
        
        Returns:
            True if connection successful, False otherwise
        """
        try:
            self.zot_conn = zotero.Zotero(
                self.config.zotero_user_id,
                self.config.library_type,
                self.config.zotero_api_key,
                local=True,
            )
            # Zotero listens on IPv4 loopback. On Windows, localhost may try
            # ::1 first and incur a connection failure delay on every request.
            self.zot_conn.endpoint = "http://127.0.0.1:23119/api"
            
            # Test connection
            self.zot_conn.top(limit=1)
            print("Successfully connected to Zotero API.")
            return True
            
        except Exception as e:
            print(f"Failed to connect to Zotero API: {e}")
            return False
    
    def search_zotero_and_full_text(self, metadata_search_terms: str,
                                   full_text_search_terms: List[str] | str,
                                   verbose: bool = False,
                                   include_abstract: bool = True,
                                   metadata_only: bool = False) -> List[Dict[str, Any]]:
        """
        Search Zotero metadata and full-text PDFs.
        
        Args:
            metadata_search_terms: Terms to search in Zotero metadata
            full_text_search_terms: Terms to search in PDF full text
            include_abstract: Whether to include item abstracts in results
            metadata_only: Whether to stop after metadata search
            verbose: If True, print detailed output. If False, print summary only.
            
        Returns:
            List of finding dictionaries
        """
        if not self.zot_conn:
            if not self.connect_to_zotero():
                return []
        
        full_text_query = self._normalize_full_text_query(full_text_search_terms)

        # Stage 1: Search Zotero metadata
        items = self._search_metadata(metadata_search_terms)
        if not items:
            return []
        
        print(f"Found {len(items)} references matching metadata search.")

        if metadata_only or full_text_query is None:
            if metadata_only:
                print("Metadata-only mode enabled. Skipping PDF/full-text processing.")
            else:
                print("No full-text terms supplied. Returning metadata-only results.")
            return self._build_metadata_results(items, include_abstract=include_abstract)
        
        # Stage 2: Search full text in PDFs
        all_findings = []
        
        for item_index, item in enumerate(items):
            item_data = item.get('data', {})
            item_title = item_data.get('title', 'N/A')
            item_key = item_data.get('key', 'N/A')
            
            print(f"\n[{item_index + 1}/{len(items)}] Processing: '{item_title}'")
            if self.on_progress:
                self.on_progress(item_index, len(items), item_title, len(all_findings))
            
            # Process PDFs for this item
            findings, summary_lines = self._process_item_pdfs(
                item_data,
                full_text_query,
                include_abstract=include_abstract,
                verbose=verbose
            )
            all_findings.extend(findings)
            if not verbose and summary_lines:
                for line in summary_lines:
                    print(line)
        
        return all_findings

    def _build_metadata_results(
        self,
        items: List[Dict[str, Any]],
        include_abstract: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Build metadata-only result rows from Zotero items.
        """
        return [
            self.result_handler.create_reference_result(
                item.get('data', {}),
                include_abstract=include_abstract
            )
            for item in items
        ]

    def _normalize_csv_filter(self, values: Optional[List[str]] | str) -> List[str]:
        if not values:
            return []

        raw_values = values.split(",") if isinstance(values, str) else values
        normalized: List[str] = []
        seen: set[str] = set()
        for value in raw_values:
            normalized_value = str(value).strip()
            if not normalized_value or normalized_value in seen:
                continue
            normalized.append(normalized_value)
            seen.add(normalized_value)
        return normalized

    def _normalize_metadata_filters(self) -> MetadataFilters:
        return MetadataFilters(
            item_types=self._normalize_csv_filter(self.config.item_type_filter or []),
            collection=(self.config.collection_filter or "").strip() or None,
            saved_search=(self.config.saved_search or "").strip() or None,
            tags=self._normalize_csv_filter(self.config.tag_filter or []),
            tag_match_mode=(self.config.tag_match_mode or "all").strip().lower() or "all",
            publication_titles=self._normalize_csv_filter(
                self.config.publication_title_filter or []
            ),
        )

    def _build_metadata_filters_for_output(
        self,
        filters: MetadataFilters,
        resolved_collection: Optional[ResolvedCollection],
        saved_search: Optional[SavedSearchResults] = None,
    ) -> Dict[str, Any]:
        collection_value: Optional[Dict[str, str]] = None
        if resolved_collection:
            collection_value = {
                "input": resolved_collection.input_value,
                "key": resolved_collection.key,
                "name": resolved_collection.name,
            }
        elif filters.collection:
            collection_value = {
                "input": filters.collection,
                "key": "",
                "name": "",
            }

        output = {
            "item_types": list(filters.item_types),
            "collection": collection_value,
            "tags": list(filters.tags),
            "tag_match_mode": filters.tag_match_mode,
            "publication_titles": list(filters.publication_titles),
        }
        if filters.saved_search:
            output["saved_search"] = {
                "input": filters.saved_search,
                "key": saved_search.key if saved_search else "",
                "name": saved_search.name if saved_search else "",
            }
        return output

    def _normalize_full_text_query(
        self,
        full_text_search_terms: List[str] | str,
    ) -> Optional[FullTextQuery]:
        if isinstance(full_text_search_terms, str) and not full_text_search_terms.strip():
            return None
        if isinstance(full_text_search_terms, list) and not any(
            term and term.strip() for term in full_text_search_terms
        ):
            return None
        return parse_full_text_query(full_text_search_terms)
    
    def _search_metadata(self, search_terms: str) -> List[Dict[str, Any]]:
        """
        Search Zotero metadata.
        
        Args:
            search_terms: Search terms for metadata
            
        Returns:
            List of Zotero items
        """
        mode_label = (
            "everything (title, author, year + indexed content)"
            if self.config.metadata_search_mode == "everything"
            else "title, author & year"
        )
        filters = self._normalize_metadata_filters()
        query: Optional[MetadataQuery] = None
        if search_terms.strip() or not filters.saved_search:
            print(
                f"--- Stage 1: Searching Zotero metadata for: '{search_terms}' [{mode_label}] ---"
            )
            query = self._parse_metadata_query(search_terms)
        else:
            self.query_interpretation = None
            print(f"--- Stage 1: Running saved Zotero search: '{filters.saved_search}' ---")

        try:
            resolved_collection = self._resolve_collection_filter(filters.collection)
            saved_search = (
                self._run_saved_search(filters.saved_search) if filters.saved_search else None
            )
            self.metadata_filters_for_output = self._build_metadata_filters_for_output(
                filters,
                resolved_collection,
                saved_search,
            )
            self._print_active_metadata_filters(self.metadata_filters_for_output)

            items = self._fetch_metadata_items(
                search_terms,
                query,
                filters,
                resolved_collection,
                saved_search,
            )

            if not (query and query.is_structured) and len(items) >= self.config.max_results_stage1:
                cli_warning, web_warning = self._build_stage1_limit_warnings(len(items))
                self.warnings.append(web_warning)
                print(f"  Warning: {cli_warning}")

            if not items:
                print("No references found matching metadata search terms.")
                
            return items
            
        except ValueError:
            raise
        except Exception as e:
            print(f"Error during Zotero metadata search: {e}")
            return []

    def _build_stage1_limit_warnings(
        self,
        item_count: int,
    ) -> Tuple[str, str]:
        cli_warning = (
            f"Metadata search returned {item_count} results, which equals the current "
            f"limit of {self.config.max_results_stage1}. Some matching references may "
            f"have been omitted. Consider raising --max-results or narrowing your query."
        )
        web_warning = (
            f"Metadata search returned {item_count} results, which equals the current "
            f"limit of {self.config.max_results_stage1}. Some matching references may "
            f"have been omitted. Consider raising the Max Results limit in Advanced Search Settings "
            f"or narrowing your query."
        )

        return cli_warning, web_warning

    def _parse_metadata_query(self, search_terms: str) -> MetadataQuery:
        """Parse the metadata query and report how its conditions were understood."""
        self.query_interpretation = None
        try:
            query = parse_metadata_query(search_terms)
            has_conditions = query.has_conditions
        except ValueError as exc:
            raise ValueError(
                f"The metadata query '{search_terms}' could not be parsed: {exc}"
            ) from exc
        if has_conditions:
            self.query_interpretation = str(query)
            print(f"Interpreted as: {self.query_interpretation}")
        return query

    def _fetch_metadata_items(
        self,
        search_terms: str,
        query: Optional[MetadataQuery],
        filters: MetadataFilters,
        resolved_collection: Optional[ResolvedCollection],
        saved_search: Optional[SavedSearchResults] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch Zotero metadata items for the given search terms.

        Plain words are sent to Zotero verbatim in a single search. Any other
        query is expanded to alternatives (OR of AND-groups) with one search
        each: free text is space-joined, since Zotero's quick search implicitly
        ANDs words, and conditions are checked on the returned items. Results
        are merged and deduplicated by item key. A saved search restricts all
        of them, or provides the results itself if there is no query.
        """
        if query is None or not query.is_structured:
            return self._fetch_metadata_items_for_query(
                search_terms.strip() if query is None else search_terms,
                filters,
                resolved_collection,
                saved_search=saved_search,
            )

        branches = query.alternatives()
        merged_items: List[Dict[str, Any]] = []
        seen_keys: set[str] = set()

        for branch in branches:
            branch_terms = [literal.value for literal in branch if isinstance(literal, TextTerm)]
            conditions = [literal for literal in branch if isinstance(literal, Condition)]
            branch_query = " ".join(branch_terms)
            branch_items = self._fetch_metadata_items_for_query(
                branch_query,
                filters,
                resolved_collection,
                branch_terms,
                conditions,
                saved_search,
            )
            if conditions:
                branch_query = " AND ".join(str(literal) for literal in branch)

            if len(branch_items) >= self.config.max_results_stage1:
                warning = (
                    f"Metadata sub-search '{branch_query}' returned {len(branch_items)} "
                    f"results, which equals the current limit of "
                    f"{self.config.max_results_stage1}; some matching references may "
                    f"have been omitted."
                )
                self.warnings.append(warning)
                print(f"  Warning: {warning}")

            for item in branch_items:
                item_key = item.get("data", {}).get("key")
                if item_key is not None and item_key in seen_keys:
                    continue
                if item_key is not None:
                    seen_keys.add(item_key)
                merged_items.append(item)

        print(
            f"Ran {len(branches)} metadata sub-search(es) for boolean query "
            f"'{search_terms}'; merged into {len(merged_items)} unique result(s)."
        )
        return merged_items

    def _fetch_metadata_items_for_query(
        self,
        query: str,
        filters: MetadataFilters,
        resolved_collection: Optional[ResolvedCollection],
        branch_terms: Optional[List[str]] = None,
        conditions: Optional[List[Condition]] = None,
        saved_search: Optional[SavedSearchResults] = None,
    ) -> List[Dict[str, Any]]:
        """
        Run one Zotero quick search and apply the active filters and result limit.

        Zotero applies ``limit`` after its own filtering, so it is only safe to
        send when nothing is filtered afterwards. Otherwise all matches are
        requested and the limit is applied here, so that filtered-out items
        cannot crowd out matching ones.
        """
        terms = branch_terms or []
        conditions = conditions or []
        limit = self.config.max_results_stage1
        filters_locally = bool(
            filters.tags
            or filters.publication_titles
            or len(filters.item_types) > 1
            or conditions
            or saved_search
            or self._phrase_terms_to_verify(terms)
        )
        kwargs = self._build_quick_search_parameters(query, conditions)

        item_types = [" || ".join(filters.item_types)] if filters.item_types else []
        item_types.extend(self._build_condition_parameters(conditions, "type"))
        # Attachments are left out unless a type was asked for.
        wants_type = filters.item_types or any(
            condition.field == "type" and condition.operator == "is" for condition in conditions
        )
        if not wants_type and not resolved_collection:
            item_types.insert(0, "-attachment")
        if item_types:
            # Repeated parameters are ANDed.
            kwargs["itemType"] = item_types[0] if len(item_types) == 1 else item_types

        tags = self._build_tag_parameter(filters.tags, filters.tag_match_mode)
        condition_tags = self._build_condition_parameters(conditions, "tag")
        if condition_tags:
            tags = [*([tags] if isinstance(tags, str) else tags or []), *condition_tags]
        if tags:
            kwargs["tag"] = tags

        arguments: Tuple[str, ...] = ()
        if resolved_collection:
            fetch, arguments = self.zot_conn.collection_items_top, (resolved_collection.key,)
        elif filters.item_types or "q" not in kwargs:
            fetch = self.zot_conn.top
        else:
            fetch = self.zot_conn.items

        if not filters_locally:
            return fetch(*arguments, limit=limit, **kwargs)
        if saved_search and not query:
            # Nothing to look up in Zotero: check the saved search's own results.
            items = [
                item for item in saved_search.items.values()
                if (wants_type or item.get("data", {}).get("itemType") != "attachment")
                and (
                    not resolved_collection
                    or resolved_collection.key in item.get("data", {}).get("collections", [])
                )
            ]
        else:
            items = self._fetch_all_pages(fetch, *arguments, **kwargs)
            if saved_search:
                items = [
                    item for item in items
                    if item.get("data", {}).get("key") in saved_search.items
                ]

        # With a tag or multi-type filter, Zotero's top-level endpoints also
        # return matching child items, which must not appear as references.
        # Conditions describe references too, so they never select child items.
        is_top_level = resolved_collection or filters.item_types
        if conditions or (is_top_level and len(filters.item_types) != 1):
            items = [item for item in items if not item.get("data", {}).get("parentItem")]

        items = [
            item for item in items
            if all(matches_condition(condition, item) for condition in conditions)
        ]
        items = self._verify_phrase_terms_client_side(items, terms)
        items = self._filter_items_by_item_type(items, filters.item_types)
        items = self._filter_items_by_tags(items, filters.tags, filters.tag_match_mode)
        items = self._filter_items_by_publication_title(items)
        return items[:limit]

    def _build_quick_search_parameters(
        self,
        query: str,
        conditions: List[Condition],
    ) -> Dict[str, Any]:
        """
        Build the ``q`` and ``qmode`` parameters.

        The API has no parameters for most conditions, so words that a
        condition implies are added to the quick search to avoid fetching far
        more items than needed.
        """
        mode = self.config.metadata_search_mode
        words = quick_search_words(conditions, mode)
        if not query and conditions:
            # Without free text, either mode is valid: use the one that narrows.
            for mode in ("titleCreatorYear", "everything"):
                words = quick_search_words(conditions, mode)
                if words:
                    break
        full_query = " ".join([query, *words]).strip()
        return {"q": full_query, "qmode": mode} if full_query or not conditions else {}

    def _fetch_all_pages(self, fetch: Any, *arguments: str, **kwargs: Any) -> List[Dict[str, Any]]:
        """Fetch all matching items, regardless of the result limit."""
        items: List[Dict[str, Any]] = []
        while True:
            if items:
                kwargs["start"] = len(items)
            page = fetch(*arguments, limit=self._PAGE_SIZE, **kwargs)
            items.extend(page)
            if len(page) < self._PAGE_SIZE:
                return items

    @classmethod
    def _build_condition_parameters(cls, conditions: List[Condition], field: str) -> List[str]:
        """Translate tag or item type conditions to Zotero's search syntax."""
        parameters: List[str] = []
        for condition in conditions:
            if condition.field != field or condition.operator not in {"is", "is not"}:
                continue
            parameter = cls._build_tag_parameter([condition.value], "all")
            if parameter:
                negation = "-" if condition.operator == "is not" else ""
                parameters.append(negation + parameter[0])
        return parameters

    @staticmethod
    def _build_tag_parameter(tags: List[str], match_mode: str) -> Optional[str | List[str]]:
        """
        Translate the tag filter to Zotero's ``tag`` search syntax.

        Repeated parameters are ANDed and ``||`` means OR. The result only
        narrows the request; exact matching still happens client-side.
        """
        # A literal "||" or leading "\\-" cannot be escaped, so leave such tags to
        # the local filter.
        expressible = [
            tag for tag in tags if "||" not in tag and not tag.startswith("\\-")
        ]
        if not expressible:
            return None

        def escape(value: str) -> str:
            # An unescaped leading "-" negates the condition.
            return "\\" + value if value.startswith("-") else value

        if match_mode == "any":
            if len(expressible) != len(tags):
                return None
            return escape(" || ".join(tags))
        return [escape(tag) for tag in expressible]

    def _phrase_terms_to_verify(self, terms: List[str]) -> List[str]:
        """Return the multi-word terms that must be verified client-side."""
        if self.config.metadata_search_mode != "titleCreatorYear":
            return []
        return [term for term in terms if re.search(r"\s", term)]

    def _verify_phrase_terms_client_side(
        self,
        items: List[Dict[str, Any]],
        branch_terms: List[str],
    ) -> List[Dict[str, Any]]:
        """
        Verify multi-word (phrase) terms client-side for a metadata sub-search branch.

        Zotero's ``q`` parameter matches individual words, not phrases, so a
        quick search for a quoted phrase like "career engagement" can return
        items that merely contain both words somewhere, not adjacent. This
        only matters in ``titleCreatorYear`` mode, where the fields Zotero
        matched against (see ``_PHRASE_FIELDS``, plus creators) are available on
        the item payload already returned. In ``everything`` mode the match
        may come from indexed full-text content that isn't present on the
        item payload, so verification is skipped there.

        A term is treated as a phrase candidate if it contains whitespace
        (multi-word terms only arise from quoted phrases in the boolean
        grammar). Items failing verification for any phrase term are dropped.
        """
        phrase_terms = self._phrase_terms_to_verify(branch_terms)
        if not phrase_terms:
            return items

        verified_items = []
        for item in items:
            if all(self._item_matches_phrase(item, term) for term in phrase_terms):
                verified_items.append(item)
        return verified_items

    def _item_matches_phrase(self, item: Dict[str, Any], phrase: str) -> bool:
        """Check whether a field searched by Title-Creator-Year mode contains a phrase."""
        # Metadata does not support the full-text engine's '*' wildcards.
        literal_phrase = r"\s+".join(re.escape(word) for word in phrase.split())
        if phrase[0].isalnum():
            literal_phrase = r"\b" + literal_phrase
        if phrase[-1].isalnum():
            literal_phrase += r"\b"
        pattern = re.compile(literal_phrase, re.IGNORECASE)
        data = item.get("data", {})

        if any(pattern.search(str(data.get(field) or "")) for field in self._PHRASE_FIELDS):
            return True

        for creator in data.get("creators", []):
            name_parts = [
                str(creator.get("firstName", "") or ""),
                str(creator.get("lastName", "") or ""),
            ]
            full_name = " ".join(part for part in name_parts if part).strip()
            if full_name and pattern.search(full_name):
                return True

            single_name = str(creator.get("name", "") or "")
            if single_name and pattern.search(single_name):
                return True

        return False

    def _resolve_collection_filter(
        self,
        collection_filter: Optional[str],
    ) -> Optional[ResolvedCollection]:
        if not collection_filter:
            return None

        candidate = collection_filter.strip()
        if self.COLLECTION_KEY_PATTERN.fullmatch(candidate):
            try:
                collection = self.zot_conn.collection(candidate)
            except Exception as exc:
                raise ValueError(f"Collection key '{candidate}' was not found.") from exc
            data = collection.get("data", {})
            return ResolvedCollection(
                input_value=collection_filter,
                key=data.get("key", candidate.upper()),
                name=data.get("name", ""),
            )

        collections = self.zot_conn.all_collections()
        normalized_candidate = candidate.lower()
        matches = [
            collection
            for collection in collections
            if (collection.get("data", {}).get("name", "").strip().lower() == normalized_candidate)
        ]
        if not matches:
            raise ValueError(
                f"Collection '{collection_filter}' was not found. Use an exact name or collection key."
            )
        if len(matches) > 1:
            keys = ", ".join(sorted(match.get("data", {}).get("key", "") for match in matches))
            raise ValueError(
                f"Collection name '{collection_filter}' is ambiguous. Use a collection key instead: {keys}."
            )

        match_data = matches[0].get("data", {})
        return ResolvedCollection(
            input_value=collection_filter,
            key=match_data.get("key", ""),
            name=match_data.get("name", candidate),
        )

    def _run_saved_search(self, name_or_key: str) -> SavedSearchResults:
        """Run a search saved in Zotero and return the references it finds."""
        searches = [search.get("data", {}) for search in self.zot_conn.searches(limit=None)]
        matches = [data for data in searches if data.get("key") == name_or_key.upper()] or [
            data for data in searches
            if data.get("name", "").strip().lower() == name_or_key.lower()
        ]
        if not matches:
            raise ValueError(
                f"Saved search '{name_or_key}' was not found. Use its exact name or key."
            )
        if len(matches) > 1:
            keys = ", ".join(sorted(data["key"] for data in matches))
            raise ValueError(
                f"Saved search name '{name_or_key}' is ambiguous. Use a key instead: {keys}."
            )

        search = matches[0]
        found = self._fetch_all_pages(self._request_saved_search_page, search["key"])
        references = self._collect_references(found, self._targets_child_items(search))
        if found and not references:
            warning = (
                f"Saved search '{search['name']}' found only notes, attachments, or annotations. "
                "In Zotero, change the search to return items."
            )
            self.warnings.append(warning)
            print(f"  Warning: {warning}")
        print(f"Saved search '{search['name']}' found {len(references)} reference(s).")
        return SavedSearchResults(search["key"], search["name"], references)

    def _request_saved_search_page(
        self, key: str, limit: int, start: int = 0,
    ) -> List[Dict[str, Any]]:
        """Request saved search results, which pyzotero has no method for."""
        connection = self.zot_conn
        response = connection.client.get(
            f"{connection.endpoint.rstrip('/')}/{connection.library_type}/"
            f"{connection.library_id}/searches/{key}/items",
            params={"format": "json", "limit": limit, "start": start},
            headers={"Zotero-API-Version": "3"},
            timeout=120,
        )
        response.raise_for_status()
        return response.json()

    def _targets_child_items(self, search: Dict[str, Any]) -> bool:
        """
        Check whether a saved search is about notes, attachments, or annotations.

        Then their parent items are the references it found. For other searches,
        child items match incidentally: "tag is not X" also finds every untagged
        PDF, whose parent item may well have the tag.
        """
        conditions = search.get("conditions") or []
        for condition in conditions:
            if condition.get("condition") == "resultLevel":
                return condition.get("operator") != "item"
        # Names can carry a mode, as in "fulltextContent/regexp".
        names = {str(condition.get("condition")).split("/")[0] for condition in conditions}
        operators = {condition.get("operator") for condition in conditions}
        return bool(names & self._CHILD_CONDITIONS) and not operators & self._NEGATED_OPERATORS

    def _collect_references(
        self, items: List[Dict[str, Any]], include_parents: bool,
    ) -> Dict[str, Dict[str, Any]]:
        """Return the top-level items by key, optionally adding parents of child items."""
        references: Dict[str, Dict[str, Any]] = {}
        seen = {item["data"]["key"] for item in items}
        while items:
            parents: List[str] = []
            for item in items:
                parent = item["data"].get("parentItem")
                if not parent:
                    references[item["data"]["key"]] = item
                elif include_parents and parent not in seen:
                    seen.add(parent)
                    parents.append(parent)
            items = []
            for index in range(0, len(parents), 50):
                keys = parents[index:index + 50]
                # Zotero also returns the children of the requested items.
                items.extend(
                    item for item in self._fetch_all_pages(
                        self.zot_conn.items, itemKey=",".join(keys)
                    )
                    if item["data"]["key"] in keys
                )
        # Most recently modified first, like Zotero's own results.
        return dict(sorted(
            references.items(),
            key=lambda entry: entry[1]["data"].get("dateModified") or "",
            reverse=True,
        ))

    def _print_active_metadata_filters(self, metadata_filters: Dict[str, Any]) -> None:
        if metadata_filters.get("item_types"):
            print(f"Item type filter: {', '.join(metadata_filters['item_types'])}")

        collection = metadata_filters.get("collection")
        if collection:
            collection_label = collection.get("name") or collection.get("input") or "N/A"
            collection_key = collection.get("key")
            if collection_key:
                print(f"Collection filter: {collection_label} [{collection_key}]")
            else:
                print(f"Collection filter: {collection_label}")

        if metadata_filters.get("tags"):
            print(
                f"Tag filter ({metadata_filters['tag_match_mode']}): "
                f"{', '.join(metadata_filters['tags'])}"
            )

        if metadata_filters.get("publication_titles"):
            print(
                "Publication title filter: "
                + ", ".join(metadata_filters["publication_titles"])
            )

    def _filter_items_by_publication_title(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Filter items by publication title (client-side).
        """
        filters = self._normalize_metadata_filters().publication_titles
        if not filters:
            return items

        if self.config.debug_publication_filter:
            print("Publication titles from matched metadata items:")
            for item in items:
                title = item.get('data', {}).get('title', 'N/A')
                pub_title = item.get('data', {}).get('publicationTitle', '') or ''
                print(f"  - {pub_title if pub_title else 'N/A'} | {title}")

        normalized_filters = [f.lower() for f in filters]
        filtered_items = []
        for item in items:
            pub_title = item.get('data', {}).get('publicationTitle', '') or ''
            pub_title_lower = pub_title.lower()
            if any(f in pub_title_lower for f in normalized_filters):
                filtered_items.append(item)

        print(f"Filtered {len(items)} items to {len(filtered_items)} by publication title.")
        return filtered_items

    def _filter_items_by_item_type(
        self,
        items: List[Dict[str, Any]],
        item_types: List[str],
    ) -> List[Dict[str, Any]]:
        if not item_types:
            return items

        filtered_items = [
            item
            for item in items
            if item.get("data", {}).get("itemType") in item_types
        ]
        print(f"Filtered {len(items)} items to {len(filtered_items)} by item type.")
        return filtered_items

    def _filter_items_by_tags(
        self,
        items: List[Dict[str, Any]],
        tags: List[str],
        tag_match_mode: str,
    ) -> List[Dict[str, Any]]:
        if not tags:
            return items

        filtered_items: List[Dict[str, Any]] = []
        tag_set = set(tags)
        for item in items:
            item_tags = {
                str(tag.get("tag", "")).strip()
                for tag in item.get("data", {}).get("tags", [])
                if str(tag.get("tag", "")).strip()
            }
            if tag_match_mode == "any":
                if item_tags.intersection(tag_set):
                    filtered_items.append(item)
                continue
            if tag_set.issubset(item_tags):
                filtered_items.append(item)

        print(
            f"Filtered {len(items)} items to {len(filtered_items)} by tags "
            f"({tag_match_mode})."
        )
        return filtered_items
    
    def _process_item_pdfs(self, item_data: Dict[str, Any],
                          full_text_query: FullTextQuery,
                          include_abstract: bool = False,
                          verbose: bool = False) -> Tuple[List[Dict[str, Any]], List[str]]:
        """
        Process PDFs for a single Zotero item.
        
        Args:
            item_data: Zotero item data
            full_text_terms: Terms to search in PDF text
            include_abstract: Whether to include item abstracts in results
            verbose: If True, print detailed output. If False, print summary only.
            
        Returns:
            Tuple: (List of findings for this item, List of summary lines)
        """
        item_key = item_data.get('key', 'N/A')
        item_title = item_data.get('title', 'N/A')
        
        try:
            attachments = self.zot_conn.children(item_key)
        except Exception as e:
            print(f"  Error fetching attachments for {item_key}: {e}")
            return [], []
        
        # Filter PDF attachments
        pdf_attachments = [
            att for att in attachments
            if self.pdf_processor.is_pdf_attachment(att.get('data', {}))
        ]
        
        if not pdf_attachments:
            print("  No processable PDF attachments found for this item.")
            return [], []
        
        findings = []
        found_text_in_item = False
        summary_counter = {}  # {filename: {term: count}}
        pdf_filenames = []
        
        for pdf_att in pdf_attachments:
            pdf_att_data = pdf_att.get('data', {})
            pdf_info = self.pdf_processor.get_pdf_info(pdf_att_data)
            pdf_filename = pdf_info.get('filename', 'N/A')
            pdf_filenames.append(pdf_filename)
            
            # Extract text from PDF
            text_by_page = self._extract_pdf_text(pdf_info, item_title)
            if not text_by_page:
                continue
            
            if not found_text_in_item:
                source_label = (
                    "Zotero index" if self.config.fulltext_source == "zotero-index" else "PDF(s)"
                )
                print(
                    f"  --- Stage 2: Searching {source_label} for '{item_title}' for: "
                    f"'{', '.join(full_text_query.leaf_terms)}' ---"
                )
                found_text_in_item = True
            
            # Search each page
            page_findings, page_counter = self._search_pdf_pages(
                text_by_page, full_text_query, item_data, pdf_info,
                include_abstract=include_abstract, verbose=verbose
            )
            findings.extend(page_findings)
            if not verbose:
                # Merge page_counter into summary_counter
                if pdf_filename not in summary_counter:
                    summary_counter[pdf_filename] = {}
                for term, count in page_counter.items():
                    summary_counter[pdf_filename][term] = summary_counter[pdf_filename].get(term, 0) + count
        
        summary_lines = []
        if not verbose and summary_counter:
            for pdf_filename, term_counts in summary_counter.items():
                for term, count in term_counts.items():
                    summary_lines.append(f"    Found '{term}' {count} times in '{pdf_filename}'.")
        
        return findings, summary_lines
    
    def _extract_text_from_zotero_index(self, pdf_key: str) -> Optional[Dict[int, str]]:
        """
        Fetch pre-indexed text from the Zotero API via fulltext_item().

        Returns a single-entry dict keyed on 0 (no page-level information is
        available from the Zotero index). Returns None if the index has no
        content for this attachment.
        """
        try:
            data = self.zot_conn.fulltext_item(pdf_key)
        except Exception as e:
            print(f"    Error fetching Zotero index for {pdf_key}: {e}")
            return None

        content = data.get("content", "")
        if not content or not content.strip():
            print(f"    Zotero index has no content for attachment {pdf_key}.")
            return None

        indexed_pages = data.get("indexedPages", "?")
        total_pages = data.get("totalPages", "?")
        print(f"    Zotero index: {indexed_pages}/{total_pages} pages indexed for {pdf_key}.")
        # Page key 0 signals "no page information available".
        return {0: content}

    def _extract_pdf_text(self, pdf_info: Dict[str, str], item_title: str) -> Optional[Dict[int, str]]:
        """
        Extract text from PDF based on its type (linked or imported).

        Args:
            pdf_info: PDF information dictionary
            item_title: Title of the parent item

        Returns:
            Dictionary mapping page numbers to text, or None if extraction fails
        """
        if self.config.fulltext_source == "zotero-index":
            return self._extract_text_from_zotero_index(pdf_info['key'])

        link_mode = pdf_info['link_mode']

        if link_mode == 'linked_file':
            if not pdf_info['path']:
                return None
            if not self.config.base_attachment_path:
                warning = (
                    f"Skipping linked PDF {pdf_info['key']}: "
                    "BASE_ATTACHMENT_PATH is not configured."
                )
                self.warnings.append(warning)
                print(f"    {warning}")
                return None
            
            text = self.pdf_processor.process_linked_pdf(
                self.config.base_attachment_path,
                pdf_info['path']
            )
            if text is None:
                self.warnings.append(
                    f"Skipped linked PDF {pdf_info['key']}: the file is missing, "
                    "unreadable, or could not be processed. Results may be incomplete."
                )
            return text
            
        elif link_mode in {'imported_file', 'imported_url'}:
            try:
                pdf_bytes_content = read_stored_attachment(self.zot_conn, pdf_info['key'])
                if not pdf_bytes_content:
                    return None
                
                return self.pdf_processor.process_imported_pdf(pdf_bytes_content)
                
            except FileNotFoundError:
                warning = (
                    f"Skipped stored PDF {pdf_info['key']}: its local file is missing. "
                    "Restore or sync the attachment in Zotero. Results may be incomplete."
                )
                self.warnings.append(warning)
                print(f"    {warning}")
                return None
            except Exception as e:
                warning = (
                    f"Could not read stored PDF {pdf_info['key']}: {e}. "
                    "Results may be incomplete."
                )
                self.warnings.append(warning)
                print(f"    {warning}")
                return None
        
        return None
    
    def _search_pdf_pages(self, text_by_page: Dict[int, str], full_text_query: FullTextQuery | List[str],
                         item_data: Dict[str, Any], pdf_info: Dict[str, str],
                         include_abstract: bool = False,
                         verbose: bool = False) -> Tuple[List[Dict[str, Any]], dict]:
        """
        Search for terms in PDF pages.
        
        Args:
            text_by_page: Dictionary mapping page numbers to text
            full_text_query: Parsed query or list of full-text terms
            item_data: Zotero item data
            pdf_info: PDF information dictionary
            include_abstract: Whether to include item abstracts in results
            verbose: If True, print detailed output. If False, only count for summary.
            
        Returns:
            Tuple: (List of findings, dict of {term: count})
        """
        query = parse_full_text_query(full_text_query)
        findings = []
        term_counter = {}  # {term: count}
        
        for page_num, page_text in text_by_page.items():
            if not page_text.strip():
                continue

            page_contexts = self.text_analyzer.build_page_contexts(
                page_text,
                query,
                language=item_data.get("language"),
            )
            if not page_contexts:
                continue

            # Create findings for each merged interval
            for interval_data in page_contexts:
                unhighlighted_ctx = interval_data['context_text_unhighlighted']
                terms_in_context = interval_data['terms_found']

                # Create highlighted context
                highlighted_ctx = self.text_analyzer.highlight_multiple_terms(
                    unhighlighted_ctx, terms_in_context, query=query
                )

                # Create finding
                finding = self.result_handler.create_finding(
                    item_data, pdf_info, page_num, terms_in_context,
                    unhighlighted_ctx, highlighted_ctx, include_abstract=include_abstract
                )

                findings.append(finding)

                # Print progress if verbose
                if verbose:
                    print(f"      Found '{', '.join(terms_in_context)}' on page {page_num} in '{pdf_info['filename']}'")
                # Count for summary if not verbose
                for term in terms_in_context:
                    term_counter[term] = term_counter.get(term, 0) + 1
        
        return findings, term_counter
    
    def get_search_summary(self, results: List[Dict[str, Any]]) -> str:
        """
        Get a summary of search results.
        
        Args:
            results: List of search results
            
        Returns:
            Summary string
        """
        return self.result_handler.format_result_summary(results)

    def get_metadata_filters_for_output(self) -> Dict[str, Any]:
        return dict(self.metadata_filters_for_output)


# Convenience function for backward compatibility
def search_zotero_and_full_text(zot_conn, base_attachment_dir: str,
                               metadata_search_terms: str, full_text_search_terms: List[str] | str,
                               max_results_stage1: int = 100, include_abstract: bool = True,
                               verbose: bool = False, metadata_only: bool = False) -> List[Dict[str, Any]]:
    """
    Search Zotero and full text (backward compatibility function).
    
    Args:
        zot_conn: Zotero connection object
        base_attachment_dir: Base directory for attachments
        metadata_search_terms: Metadata search terms
        full_text_search_terms: Full text search terms
        max_results_stage1: Maximum results for stage 1
        include_abstract: Whether to include item abstracts in results
        verbose: If True, print detailed output. If False, print summary only.
        metadata_only: Whether to stop after metadata search

    Returns:
        List of findings
    """
    from .config import ZotGrepConfig
    
    # Create config from parameters
    config = ZotGrepConfig(
        base_attachment_path=base_attachment_dir,
        max_results_stage1=max_results_stage1
    )
    
    # Create search engine and set connection
    engine = ZoteroSearchEngine(config)
    engine.zot_conn = zot_conn
    
    return engine.search_zotero_and_full_text(
        metadata_search_terms,
        full_text_search_terms,
        verbose=verbose,
        include_abstract=include_abstract,
        metadata_only=metadata_only
    )
