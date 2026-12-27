"""
Metadata query syntax for ZotGrep.

Mirrors the commonly used part of Zotero 11's quick search syntax, which the
Zotero API does not expose:

    crispr by:smith after:2020 tag:"to read"
    creator is smith and (tag is methods or review)

Conditions, free text, and groups are joined with AND, OR, or a comma (OR).
AND binds tighter than OR, and adjacent parts are implicitly ANDed.
"""

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple, Union

MAX_ALTERNATIVES = 50

# Type-specific variants of Zotero's base fields.
TITLE_FIELDS = ("title", "caseName", "nameOfAct", "subject")
PUBLICATION_FIELDS = (
    "publicationTitle", "blogTitle", "bookTitle", "dictionaryTitle",
    "encyclopediaTitle", "forumTitle", "proceedingsTitle", "programTitle",
    "sessionTitle", "websiteTitle",
)
_ITEM_FIELDS = {
    "title": TITLE_FIELDS,
    "publication": PUBLICATION_FIELDS,
    "abstract": ("abstractNote",),
    "language": ("language",),
    "doi": ("DOI",),
    "isbn": ("ISBN",),
    "url": ("url",),
}
_CREATOR_FIELDS = {"creator", "author", "editor"}
_DATE_FIELDS = {"date", "date added", "date modified"}

# Query name -> field.
_FIELDS = {
    "creator": "creator", "author": "author", "editor": "editor",
    "title": "title",
    "publication title": "publication", "publication": "publication", "journal": "publication",
    "date": "date", "year": "date",
    "date added": "date added", "added": "date added",
    "date modified": "date modified", "modified": "date modified",
    "tag": "tag", "number of tags": "number of tags",
    "item type": "type", "type": "type",
    "abstract": "abstract", "language": "language", "lang": "language",
    "doi": "doi", "isbn": "isbn", "url": "url",
}
# Names that only make sense before a colon, with the operator they imply.
_COLON_FIELDS = {
    "by": ("creator", None), "in": ("publication", None),
    "before": ("date", "is before"),
    "after": ("date", "is after"), "since": ("date", "is after"),
}
# Zotero conditions that would otherwise silently be searched for as text.
_UNSUPPORTED_FIELDS = {
    "fulltext": "use the full-text search instead",
    "text": "use the full-text search instead",
    "collection": "use the collection filter instead",
    "note": "notes are not searched",
    "color": "annotations are not searched",
}
_PREFIX_TARGETS = {
    "doi": "doi", "isbn": "isbn", "url": "url", "abstract": "abstract",
    "tag": "tag", "tags": "tag",
}

_TEXT_OPERATORS = {
    "is not empty": "is not empty", "is empty": "is empty",
    "is not": "is not", "is": "is",
    "does not contain": "does not contain", "contains": "contains",
    "begins with": "begins with", "starts with": "begins with",
}
_RANGE_OPERATORS = {
    "is not between": "is not between", "not between": "is not between",
    "is between": "is between", "between": "is between", "from": "is between",
}
_DATE_OPERATORS = {
    **_RANGE_OPERATORS,
    "is not empty": "is not empty", "is empty": "is empty",
    "is in the last": "is in the last", "in the last": "is in the last",
    "within the last": "is in the last",
    "is before": "is before", "before": "is before",
    "is after": "is after", "after": "is after", "since": "is after",
    "is not": "is not", "is": "is",
}
_COUNT_OPERATORS = {
    **_RANGE_OPERATORS,
    "is greater than": "is after", "greater than": "is after",
    "is more than": "is after", "more than": "is after", ">": "is after",
    "is less than": "is before", "less than": "is before", "<": "is before",
    "is not": "is not", "is": "is",
}
_DISCRETE_OPERATORS = {"is not": "is not", "is": "is"}

ITEM_TYPES = (
    "annotation", "artwork", "attachment", "audioRecording", "bill", "blogPost",
    "book", "bookSection", "case", "computerProgram", "conferencePaper", "dataset",
    "dictionaryEntry", "document", "email", "encyclopediaArticle", "film", "forumPost",
    "hearing", "instantMessage", "interview", "journalArticle", "letter",
    "magazineArticle", "manuscript", "map", "newspaperArticle", "note", "patent",
    "podcast", "preprint", "presentation", "radioBroadcast", "report", "standard",
    "statute", "thesis", "tvBroadcast", "videoRecording", "webpage",
)
_TYPE_NAMES = {
    name: item_type
    for item_type in ITEM_TYPES
    for name in (item_type.lower(), re.sub(r"([A-Z])", r" \1", item_type).lower())
}
_TYPE_NAMES.update({"software": "computerProgram", "e-mail": "email", "web page": "webpage"})

_OPENING_QUOTES = {'"': '"', "\u201c": "\u201d"}
_WORD_RE = re.compile(r'[^\s(),"\u201c\u201d]+')
_DATE_RE = re.compile(r"(\d{4})(?:[-/](\d{1,2})(?:[-/](\d{1,2}))?)?$")
_YEARS_RE = re.compile(r"(\d{4})[-\u2013\u2014](\d{4})$")
_DURATION_RE = re.compile(r"(\d+)\s+(day|week|month|year)s?\b", re.IGNORECASE)


def _names_re(names, suffix: str) -> re.Pattern[str]:
    """Match any of the names, longest first, allowing any whitespace between words."""
    ordered = sorted(names, key=len, reverse=True)
    alternatives = "|".join(re.escape(name).replace(r"\ ", r"\s+") for name in ordered)
    return re.compile(rf"({alternatives}){suffix}", re.IGNORECASE)


_COLON_RE = _names_re([*_FIELDS, *_COLON_FIELDS, *_UNSUPPORTED_FIELDS], r":(?=\S)")
_FIELD_RE = _names_re(_FIELDS, r"\s+")
_PREFIX_RE = re.compile(
    r"(has|no)\s+(" + "|".join(sorted(_PREFIX_TARGETS, key=len, reverse=True)) + r")(?=[\s),]|$)",
    re.IGNORECASE,
)
_TYPE_RE = _names_re(_TYPE_NAMES, r"(?=[\s),]|$)")
_OPERATOR_TABLES = {
    id(table): _names_re(table, r"(?=\s|$|[),])")
    for table in (_TEXT_OPERATORS, _DATE_OPERATORS, _COUNT_OPERATORS, _DISCRETE_OPERATORS)
}


@dataclass(frozen=True)
class TextTerm:
    """A word or quoted phrase matched by Zotero's quick search."""

    value: str

    def __str__(self) -> str:
        return f'"{self.value}"' if re.search(r"\s", self.value) else self.value


@dataclass(frozen=True)
class Condition:
    """A test on one field, such as ``creator contains smith``."""

    field: str
    operator: str
    value: str = ""
    upper: str = ""

    def __str__(self) -> str:
        operator = self.operator
        if self.field == "number of tags":
            operator = {"is after": "is more than", "is before": "is less than"}.get(
                operator, operator
            )
        text = f"{self.field} {operator}"
        if self.value:
            text += f" {TextTerm(self.value) if operator != 'is in the last' else self.value}"
        if self.upper:
            text += f" and {self.upper}"
        return text


Literal = Union[TextTerm, Condition]


@dataclass(frozen=True)
class _Group:
    operator: str
    children: Tuple[Any, ...]


Node = Union[TextTerm, Condition, _Group]


@dataclass(frozen=True)
class MetadataQuery:
    """A parsed metadata query."""

    root: Node
    # False for plain words, which are passed to Zotero exactly as typed.
    is_structured: bool

    @property
    def has_conditions(self) -> bool:
        return any(
            isinstance(literal, Condition) for branch in self.alternatives() for literal in branch
        )

    def alternatives(self) -> List[Tuple[Literal, ...]]:
        """Return the query as an OR of AND-groups."""
        return _alternatives(self.root)

    def __str__(self) -> str:
        return _describe(self.root, top_level=True)


def _alternatives(node: Node) -> List[Tuple[Literal, ...]]:
    if not isinstance(node, _Group):
        return [(node,)]
    if node.operator == "OR":
        branches = [branch for child in node.children for branch in _alternatives(child)]
    else:
        branches = [()]
        for child in node.children:
            branches = [
                left + tuple(literal for literal in right if literal not in left)
                for left in branches
                for right in _alternatives(child)
            ]
            _check_alternatives(branches)
    _check_alternatives(branches)
    return branches


def _check_alternatives(branches: List[Any]) -> None:
    if len(branches) > MAX_ALTERNATIVES:
        raise ValueError(
            f"The query expands to more than {MAX_ALTERNATIVES} alternatives. Simplify it."
        )


def _describe(node: Node, top_level: bool = False) -> str:
    if not isinstance(node, _Group):
        return str(node)
    text = f" {node.operator} ".join(_describe(child) for child in node.children)
    return text if top_level else f"({text})"


def parse_metadata_query(query: str) -> MetadataQuery:
    """Parse a metadata query, raising ValueError if it is malformed."""
    return _Parser(query).parse()


class _Parser:
    def __init__(self, query: str):
        self.query = query or ""
        self.tokens = self._tokenize()
        self.position = 0

    # Tokenizing: strings are operators and parentheses, the rest are literals.

    def _tokenize(self) -> List[Union[str, Literal]]:
        tokens: List[Union[str, Literal]] = []
        self.has_quotes = False
        position = 0
        while True:
            position = self._skip_space(position)
            if position >= len(self.query):
                return tokens

            character = self.query[position]
            if character in "(),":
                tokens.append("OR" if character == "," else character)
                position += 1
                continue

            literal = self._read_condition(position)
            if literal is None and len(tokens) > 1 and tokens[-1] == "OR":
                previous = tokens[-2]
                if isinstance(previous, Condition):
                    literal = self._read_repeated_value(position, previous)
            if literal is not None:
                condition, position = literal
                tokens.append(condition)
                continue

            value, position, quoted = self._read_word(position)
            if not value.strip():
                raise ValueError("Quoted phrases cannot be empty.")
            self.has_quotes = self.has_quotes or quoted
            if not quoted and value.upper() in {"AND", "OR"}:
                tokens.append(value.upper())
            else:
                tokens.append(TextTerm(value.strip()))

    def _skip_space(self, position: int) -> int:
        while position < len(self.query) and self.query[position].isspace():
            position += 1
        return position

    def _read_word(self, position: int) -> Tuple[str, int, bool]:
        """Read a bare word or quoted phrase as (value, end, quoted)."""
        closing = _OPENING_QUOTES.get(self.query[position])
        if closing:
            end = self.query.find(closing, position + 1)
            if end == -1:
                raise ValueError("Unterminated quoted phrase.")
            return self.query[position + 1:end], end + 1, True
        match = _WORD_RE.match(self.query, position)
        if not match:
            # A stray closing quote; skip over it as its own word.
            return self.query[position], position + 1, False
        return match.group(), match.end(), False

    def _read_condition(self, position: int) -> Optional[Tuple[Condition, int]]:
        match = _PREFIX_RE.match(self.query, position)
        if match:
            # "has tag is x" is text followed by a condition of its own.
            after = self._skip_space(match.end())
            if not _OPERATOR_TABLES[id(_TEXT_OPERATORS)].match(self.query, after):
                operator = "is not empty" if match.group(1).lower() == "has" else "is empty"
                return Condition(_PREFIX_TARGETS[match.group(2).lower()], operator), match.end()

        match = _COLON_RE.match(self.query, position)
        if match:
            return self._read_colon_condition(_clean(match.group(1)), match.end())

        match = _FIELD_RE.match(self.query, position)
        if not match:
            return None
        field = _FIELDS[_clean(match.group(1))]
        table = _operators_for(field)
        operator_match = _OPERATOR_TABLES[id(table)].match(self.query, match.end())
        if not operator_match:
            return None
        name = _clean(operator_match.group(1))
        operator = table[name]
        if operator in {"is empty", "is not empty"}:
            return Condition(field, operator), operator_match.end()
        value_start = self._skip_space(operator_match.end())
        if value_start >= len(self.query) or self.query[value_start] in "(),":
            return None
        # Without a usable value, the words were just text ("year after year").
        return self._read_value(field, operator, value_start, "to" if name == "from" else "and")

    def _read_colon_condition(self, name: str, position: int) -> Tuple[Condition, int]:
        if name in _UNSUPPORTED_FIELDS:
            raise ValueError(
                f"'{name}:' is not supported here; {_UNSUPPORTED_FIELDS[name]}. "
                f"Put it in quotes to search for it as text."
            )
        field, operator = _COLON_FIELDS.get(name) or (_FIELDS[name], None)
        if operator is None:
            operator = (
                "is" if field in _DATE_FIELDS | {"tag", "type", "number of tags"} else "contains"
            )
        result = None
        if self.query[position] not in "(),":
            result = self._read_value(field, operator, position)
        if result is None:
            value = self._describe_value(position)
            if field == "type":
                raise ValueError(f"Unknown item type '{value}' after '{name}:'.")
            if field in _DATE_FIELDS:
                raise ValueError(
                    f"'{name}:{value}' needs a date such as 2020, 2020-05, or 2020-05-31."
                )
            if field == "number of tags":
                raise ValueError(f"'{name}:{value}' needs a whole number.")
            raise ValueError(f"'{name}:' needs a word or a quoted phrase.")
        return result

    def _describe_value(self, position: int) -> str:
        return self.query[position] if self.query[position] in "()," else self._read_word(position)[0]

    def _read_repeated_value(
        self, position: int, previous: Condition
    ) -> Optional[Tuple[Condition, int]]:
        """Read ``review`` in ``tag is methods or review`` as another tag."""
        if previous.operator in {"is empty", "is not empty"}:
            return None
        if self._read_word(position)[0].upper() in {"AND", "OR"}:
            return None
        operator = {"is between": "is", "is not between": "is not"}.get(
            previous.operator, previous.operator
        )
        return self._read_value(previous.field, operator, position)

    def _read_value(
        self, field: str, operator: str, position: int, separator: str = "and"
    ) -> Optional[Tuple[Condition, int]]:
        if field == "type":
            closing = _OPENING_QUOTES.get(self.query[position])
            if closing:
                value, end, _ = self._read_word(position)
                item_type = _TYPE_NAMES.get(_clean(value))
            else:
                match = _TYPE_RE.match(self.query, position)
                item_type = _TYPE_NAMES[_clean(match.group(1))] if match else None
                end = match.end() if match else position
            return (Condition(field, operator, item_type), end) if item_type else None

        if operator == "is in the last":
            match = _DURATION_RE.match(self.query, position)
            if not match or not 0 < int(match.group(1)) <= 9999:
                return None
            unit = match.group(2).lower()
            return Condition(field, operator, f"{match.group(1)} {unit}s"), match.end()

        if field in _DATE_FIELDS or field == "number of tags":
            return self._read_comparable(field, operator, position, separator)

        value, end, _ = self._read_word(position)
        value = value.strip()
        if not value:
            return None
        # Like Zotero, match within names: "creator is smith" means any Smith.
        if field in _CREATOR_FIELDS:
            operator = {"is": "contains", "is not": "does not contain"}.get(operator, operator)
        return Condition(field, operator, value), end

    def _read_comparable(
        self, field: str, operator: str, position: int, separator: str
    ) -> Optional[Tuple[Condition, int]]:
        def clean(value: str) -> Optional[str]:
            if field == "number of tags":
                return str(int(value)) if re.fullmatch(r"[0-9]{1,6}", value) else None
            return _parse_date(value)

        word, end, _ = self._read_word(position)
        word = word.strip()
        spelled = operator in {"is between", "is not between"}
        ends = None
        if spelled or operator in {"is", "is not"}:
            compact = word.split("..") if ".." in word else None
            years = _YEARS_RE.match(word)
            counts = re.fullmatch(r"(\d+)[-\u2013\u2014](\d+)", word)
            if compact and len(compact) == 2:
                ends = compact
            elif years:
                ends = years.groups()
            elif counts and field == "number of tags":
                ends = counts.groups()
            else:
                words = separator if spelled else "to"
                match = re.compile(rf"\s+(?:{words}|\.\.|[-\u2013\u2014])\s+", re.IGNORECASE).match(
                    self.query, end
                )
                following = _WORD_RE.match(self.query, match.end()) if match else None
                if following and clean(word) and clean(following.group()):
                    ends, end = (word, following.group()), following.end()

        if ends:
            lower, upper = clean(ends[0]), clean(ends[1])
            if not lower or not upper:
                return None
            is_reversed = (
                int(lower) > int(upper) if field == "number of tags"
                else lower > upper and not lower.startswith(upper)
            )
            if is_reversed:
                raise ValueError(f"The range {lower} to {upper} ends before it starts.")
            operator = "is not between" if operator in {"is not", "is not between"} else "is between"
            return Condition(field, operator, lower, upper), end

        value = clean(word)
        if spelled or value is None:
            return None
        return Condition(field, operator, value), end

    # Parsing

    def parse(self) -> MetadataQuery:
        if not self.tokens:
            raise ValueError("The query must provide at least one term.")
        is_structured = self.has_quotes or any(
            not isinstance(token, TextTerm) for token in self.tokens
        )
        root = self._parse_group("OR")
        if self.position < len(self.tokens):
            raise ValueError(self._PARENTHESES_ERROR)
        return MetadataQuery(root, is_structured)

    _PARENTHESES_ERROR = "Unbalanced parentheses. Quote text that contains parentheses."

    def _peek(self) -> Optional[Union[str, Literal]]:
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def _parse_group(self, operator: str) -> Node:
        parse_child = (lambda: self._parse_group("AND")) if operator == "OR" else self._parse_atom
        children = [parse_child()]
        while True:
            token = self._peek()
            if token == operator:
                self.position += 1
            elif operator == "OR" or token is None or token in ("OR", ")"):
                break
            children.append(parse_child())
        return children[0] if len(children) == 1 else _Group(operator, tuple(children))

    def _parse_atom(self) -> Node:
        token = self._peek()
        if token is None:
            raise ValueError("The query cannot end with an operator.")
        if token == ")":
            raise ValueError(self._PARENTHESES_ERROR)
        if token in ("AND", "OR"):
            raise ValueError(f"Expected a search term before '{token}'.")
        self.position += 1
        if token != "(":
            return token
        node = self._parse_group("OR")
        if self._peek() != ")":
            raise ValueError(self._PARENTHESES_ERROR)
        self.position += 1
        return node


def _clean(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def _operators_for(field: str) -> Dict[str, str]:
    if field in _DATE_FIELDS:
        return _DATE_OPERATORS
    if field == "number of tags":
        return _COUNT_OPERATORS
    if field == "type":
        return _DISCRETE_OPERATORS
    return _TEXT_OPERATORS


def _parse_date(value: str) -> Optional[str]:
    """Normalize a date to YYYY, YYYY-MM, or YYYY-MM-DD, or return None."""
    relative = {"today": 0, "yesterday": 1}.get(value.lower())
    if relative is not None:
        return (date.today() - timedelta(days=relative)).isoformat()
    match = _DATE_RE.match(value)
    if not match:
        return None
    year, month, day = match.groups()
    try:
        date(int(year), int(month or 1), int(day or 1))
    except ValueError:
        return None
    return "-".join([year, *(part.zfill(2) for part in (month, day) if part)])


# Evaluating conditions against items returned by the API


def _normalize(value: Any) -> str:
    """Fold case, accents, typographic quotes, and whitespace."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = re.sub("[\u2018\u2019\u02bc]", "'", text)
    text = re.sub("[\u201c\u201d]", '"', text)
    text = re.sub("[\u2010-\u2015]", "-", text)
    return " ".join(text.casefold().split())


def matches_condition(condition: Condition, item: Dict[str, Any]) -> bool:
    """Check whether an API item satisfies a condition."""
    if condition.field in _DATE_FIELDS:
        return _matches_date(condition, _item_date(condition.field, item))
    if condition.field == "number of tags":
        return _matches_count(condition, len(_item_values("tag", item)))
    return _matches_text(condition, _item_values(condition.field, item))


def _item_values(field: str, item: Dict[str, Any]) -> List[str]:
    data = item.get("data", {})
    if field in _CREATOR_FIELDS:
        names = []
        for creator in data.get("creators") or []:
            if field != "creator" and creator.get("creatorType") != field:
                continue
            first, last = creator.get("firstName") or "", creator.get("lastName") or ""
            if creator.get("name"):
                names.append(creator["name"])
            else:
                names.extend([f"{first} {last}", f"{last}, {first}"])
        values = names
    elif field == "tag":
        values = [tag.get("tag") for tag in data.get("tags") or []]
    elif field == "type":
        values = [data.get("itemType")]
    else:
        values = [data.get(name) for name in _ITEM_FIELDS[field]]
    return [value for value in map(_normalize, values) if value]


def _matches_text(condition: Condition, values: List[str]) -> bool:
    operator = condition.operator
    if operator == "is empty":
        return not values
    if operator == "is not empty":
        return bool(values)
    wanted = _normalize(condition.value)
    if operator in {"is", "is not"}:
        found = wanted in values
    elif operator == "begins with":
        found = any(value.startswith(wanted) for value in values)
    else:
        found = any(wanted in value for value in values)
    return found != (operator in {"is not", "does not contain"})


def _matches_count(condition: Condition, count: int) -> bool:
    lower = int(condition.value)
    if condition.operator == "is before":
        return count < lower
    if condition.operator == "is after":
        return count > lower
    found = lower <= count <= int(condition.upper or lower)
    return found != condition.operator.startswith("is not")


def _item_date(field: str, item: Dict[str, Any]) -> str:
    """Return an item date as YYYY-MM-DD, with 00 for unknown parts, or ''."""
    if field == "date":
        # Zotero's own reading of the free-form date field.
        parsed = str(item.get("meta", {}).get("parsedDate") or "")
        match = re.match(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", parsed)
        if not match or match.group(1) == "0000":
            return ""
        return "-".join(part or "00" for part in match.groups())

    raw = item.get("data", {}).get("dateAdded" if field == "date added" else "dateModified")
    try:
        # Stored in UTC, but people think in local dates.
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone().date().isoformat()
    except ValueError:
        return ""


def _matches_date(condition: Condition, item_date: str) -> bool:
    operator, lower, upper = condition.operator, condition.value, condition.upper
    if operator == "is empty":
        return not item_date
    if operator == "is not":
        return not item_date.startswith(lower)
    if not item_date:
        return False
    if operator == "is not empty":
        return True
    if operator == "is":
        return item_date.startswith(lower)
    # Comparisons use the precision that was typed: after 2020 starts in 2021.
    if operator == "is before":
        return item_date[:len(lower)] < lower
    if operator == "is after":
        return item_date[:len(lower)] > lower
    if operator == "is in the last":
        return item_date >= _duration_start(lower)
    in_range = item_date[:len(lower)] >= lower and item_date[:len(upper)] <= upper
    return in_range != (operator == "is not between")


def _duration_start(duration: str) -> str:
    amount_text, unit = duration.split()
    amount, today = int(amount_text), date.today()
    try:
        if unit in {"days", "weeks"}:
            return (today - timedelta(days=amount * (7 if unit == "weeks" else 1))).isoformat()
        months = today.year * 12 + today.month - 1 - amount * (12 if unit == "years" else 1)
        year, month = months // 12, months % 12 + 1
        day = min(today.day, calendar.monthrange(year, month)[1])
        return date(year, month, day).isoformat()
    except (ValueError, OverflowError):
        return "0001-01-01"


# Narrowing the API request

_POSITIVE_TEXT_OPERATORS = {"is", "contains", "begins with"}


def quick_search_words(conditions: List[Condition], mode: str) -> List[str]:
    """
    Return words that every item satisfying the conditions must match in the
    given quick search mode, so that Zotero can narrow down the results.
    """
    fields = _CREATOR_FIELDS | {"title", "publication"}
    if mode == "everything":
        fields = fields | {"abstract", "language", "doi", "isbn", "url"}
    words: List[str] = []
    for condition in conditions:
        if condition.field in fields and condition.operator in _POSITIVE_TEXT_OPERATORS:
            words.extend(re.findall(r"\w+", condition.value))
        elif (
            condition.field == "date" and condition.operator == "is"
            and mode == "titleCreatorYear"
        ):
            words.append(condition.value[:4])
    return list(dict.fromkeys(words))
