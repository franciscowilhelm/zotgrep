import unittest
from datetime import date, timedelta

from zotgrep.metadata_query import (
    Condition,
    matches_condition,
    parse_metadata_query,
    quick_search_words,
)


def item(parsed_date=None, **data):
    return {"data": data, "meta": {"parsedDate": parsed_date} if parsed_date else {}}


def matches(query, candidate):
    """Evaluate a query consisting only of conditions."""
    return any(
        all(matches_condition(condition, candidate) for condition in branch)
        for branch in parse_metadata_query(query).alternatives()
    )


class TestParsing(unittest.TestCase):
    def assert_reads_as(self, cases):
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertEqual(str(parse_metadata_query(query)), expected)

    def alternatives(self, query):
        return [[str(part) for part in branch] for branch in parse_metadata_query(query).alternatives()]

    def test_examples_from_the_zotero_11_announcement(self):
        self.assert_reads_as({
            "crispr journal:science year:2018":
                "crispr AND publication contains science AND date is 2018",
            "creator is smith and (tag is methods or review)":
                "creator contains smith AND (tag is methods OR tag is review)",
            'crispr by:smith after:2020 tag:"to read"':
                'crispr AND creator contains smith AND date is after 2020 AND tag is "to read"',
            "year:1970-2000": "date is between 1970 and 2000",
            "added between 2024-02 and 2024-06": "date added is between 2024-02 and 2024-06",
            "number of tags between 2 and 5": "number of tags is between 2 and 5",
        })

    def test_operators(self):
        self.assert_reads_as({
            "title is not empty": "title is not empty",
            "title starts with career": "title begins with career",
            "journal does not contain nature": "publication does not contain nature",
            "author is not smith": "author does not contain smith",
            "year is before 2020": "date is before 2020",
            "date since 2020-5-1": "date is after 2020-05-01",
            "year from 2010 to 2015": "date is between 2010 and 2015",
            "year is 2010 to 2015": "date is between 2010 and 2015",
            "year:2010..2015": "date is between 2010 and 2015",
            "year is not between 2010 and 2015": "date is not between 2010 and 2015",
            "added in the last 2 weeks": "date added is in the last 2 weeks",
            "number of tags > 3": "number of tags is more than 3",
            "has doi no tags": "doi is not empty AND tag is empty",
            "BY:smith": "creator contains smith",
        })

    def test_item_types(self):
        self.assert_reads_as({
            "type:journalArticle": "type is journalArticle",
            "type:journal article career": "type is journalArticle AND career",
            'item type is not "Book Section"': "type is not bookSection",
            "type:book or book section": "type is book OR type is bookSection",
        })

    def test_values_repeat_after_or_and_comma(self):
        self.assert_reads_as({
            "tag:a or b, c": "tag is a OR tag is b OR tag is c",
            "year:2018 or 2020-2022": "date is 2018 OR date is between 2020 and 2022",
            "year:2018 or career": "date is 2018 OR career",
            "tag:a or by:smith": "tag is a OR creator contains smith",
            "tag:a and b": "tag is a AND b",
        })

    def test_text_that_only_resembles_conditions(self):
        for query in (
            "career engagement",
            "Language: A Biological Model",
            "year after year",
            "https://example.org/a:b",
            "smith since 2020",
            "O'Brien",
        ):
            with self.subTest(query=query):
                self.assertFalse(parse_metadata_query(query).is_structured)
        self.assertEqual(self.alternatives('"by:smith"'), [["by:smith"]])

    def test_boolean_expansion(self):
        cases = {
            "a, b": [["a"], ["b"]],
            "a AND b AND c": [["a", "b", "c"]],
            "a and b or c AND d": [["a", "b"], ["c", "d"]],
            "a AND b AND a": [["a", "b"]],
            "career engagement OR motivation": [["career", "engagement"], ["motivation"]],
            '"career engagement", x': [['"career engagement"'], ["x"]],
            "(a or b) and (c or d)": [["a", "c"], ["a", "d"], ["b", "c"], ["b", "d"]],
            "x (a or (b c))": [["x", "a"], ["x", "b", "c"]],
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertEqual(self.alternatives(query), expected)

    def test_errors(self):
        cases = {
            "": "at least one term",
            "a AND": "cannot end with an operator",
            "AND a": "before 'AND'",
            "a, , b": "before 'OR'",
            '"open': "Unterminated",
            '""': "cannot be empty",
            "(a or b": "Unbalanced parentheses",
            "a)": "Unbalanced parentheses",
            "()": "Unbalanced parentheses",
            "type:foo": "Unknown item type 'foo'",
            "after:spring": "needs a date",
            "year:2020-13": "needs a date",
            "year:2020-2010": "ends before it starts",
            "tag:(a or b)": "needs a word or a quoted phrase",
            "fulltext:x": "full-text search",
        }
        for query, message in cases.items():
            with self.subTest(query=query), self.assertRaisesRegex(ValueError, message):
                parse_metadata_query(query)

    def test_rejects_queries_with_too_many_alternatives(self):
        group = "(" + " or ".join("abcdefgh") + ")"
        with self.assertRaisesRegex(ValueError, "more than 50 alternatives"):
            parse_metadata_query(f"{group} {group.upper()}").alternatives()


class TestMatching(unittest.TestCase):
    def assert_matches(self, candidate, yes=(), no=()):
        for queries, expected in ((yes, True), (no, False)):
            for query in queries:
                with self.subTest(query=query):
                    self.assertEqual(matches(query, candidate), expected)

    def test_text_fields_ignore_case_and_accents(self):
        self.assert_matches(
            item(
                title="Café O\u2019Brien", bookTitle="Handbook of Careers", DOI="10.1/ABC",
                creators=[
                    {"creatorType": "author", "firstName": "Jörg", "lastName": "Müller"},
                    {"creatorType": "editor", "name": "Research Group"},
                ],
                tags=[{"tag": "To Read"}],
            ),
            yes=[
                "title:cafe", 'title:"o\'brien"', "journal:careers", "doi:10.1/abc", "has doi",
                'by:"jorg muller"', 'by:"muller, jorg"', "author is muller", "editor:research",
                'tag:"to read"', "tag contains read", "no abstract", "creator is not smith",
            ],
            no=[
                "editor:muller", "tag:read", "no tags", "title does not contain café",
                "creator is not müller", "has abstract",
            ],
        )

    def test_dates_compare_at_the_typed_precision(self):
        self.assert_matches(
            item("2020-05-17"),
            yes=[
                "year:2020", "date:2020-05", "after:2019", "before:2021", "after:2020-04",
                "year:2018-2020", "date between 2020-05 and 2020-06", "year is not 2019",
                "date is not between 2021 and 2022",
            ],
            no=[
                "after:2020", "before:2020", "year:2021", "after:2020-05", "date:2020-05-16",
                "year is not between 2019 and 2021",
            ],
        )
        self.assert_matches(
            item("2020"), yes=["year:2020", "after:2019"], no=["date:2020-05", "after:2020-01"]
        )
        self.assert_matches(
            item(), yes=["date is empty", "year is not 2020"], no=["before:2030", "after:1900"]
        )

    def test_recent_dates(self):
        recent = (date.today() - timedelta(days=5)).isoformat() + "T12:00:00Z"
        self.assert_matches(
            item(dateAdded=recent, dateModified="invalid"),
            yes=["added in the last 1 week", "added in the last 9999 years", "added before today"],
            no=["added in the last 2 days", "modified in the last 1 year"],
        )

    def test_counts(self):
        self.assert_matches(
            item(tags=[{"tag": "a"}, {"tag": "b"}]),
            yes=["number of tags is 2", "number of tags between 2 and 10", "number of tags > 1"],
            no=["number of tags > 2", "number of tags is not 2", "number of tags less than 2"],
        )


class TestQuickSearchWords(unittest.TestCase):
    def test_only_uses_words_the_mode_searches(self):
        conditions = [
            Condition("creator", "contains", "O'Brien"),
            Condition("title", "does not contain", "draft"),
            Condition("abstract", "contains", "career"),
            Condition("date", "is", "2020-05"),
            Condition("date", "is after", "2019"),
        ]

        self.assertEqual(
            quick_search_words(conditions, "titleCreatorYear"), ["O", "Brien", "2020"]
        )
        self.assertEqual(quick_search_words(conditions, "everything"), ["O", "Brien", "career"])


if __name__ == "__main__":
    unittest.main()
