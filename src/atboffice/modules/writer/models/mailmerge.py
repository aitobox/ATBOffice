# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word 2003 / Quire Mail Merge engine, data models, and document generator.

Supports:
- Tabular data sources (.csv, .tsv, .txt, or typed in-memory address list).
- Standard Word recipient filtering (included/excluded) and column sorting.
- MERGEFIELD dynamic instruction parsing, alias matching, and formatting switches.
- Word classic address block and greeting line generation.
- Blank-line suppression for missing address data.
- Batch merging to a multi-section Document with nextPage breaks or PDF export.
"""

from __future__ import annotations

import copy
import csv
import io
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    NoteRefItem,
    Paragraph,
    Row,
    RunItem,
    Story,
    Table,
    TextItem,
    _next_nid,
    next_note_id,
    reindex,
)
from atboffice.modules.writer.models.field import (
    apply_field_formatting,
    parse_field_instruction,
    update_fields,
)
from atboffice.modules.writer.models.merge_rules import (
    evaluate_if,
    questions,
    rule_kind,
)
from atboffice.modules.writer.models.properties import RunProperties, SectionProperties

if TYPE_CHECKING:
    pass

# Standard 13 Word Address List fields
ADDRESS_FIELDS: list[str] = [
    "Title",
    "First Name",
    "Last Name",
    "Company Name",
    "Address Line 1",
    "Address Line 2",
    "City",
    "State",
    "ZIP Code",
    "Country",
    "Home Phone",
    "Work Phone",
    "E-mail Address",
]

# Field alias mapping for fuzzy matching
FIELD_ALIASES: dict[str, list[str]] = {
    "firstname": ["first", "fname", "givenname", "firstname", "first_name"],
    "lastname": ["last", "lname", "surname", "familyname", "lastname", "last_name"],
    "addressline1": ["address", "address1", "street", "addressline1", "address_line_1"],
    "addressline2": ["address2", "suite", "apt", "addressline2", "address_line_2"],
    "zipcode": ["zip", "postalcode", "postcode", "zipcode", "zip_code"],
    "state": ["province", "region", "state"],
    "city": ["city", "town"],
    "country": ["country", "nation"],
    "companyname": ["company", "organization", "org", "companyname", "company_name"],
    "title": ["salutation", "prefix", "title"],
    "emailaddress": ["email", "e-mail", "mail", "emailaddress", "email_address"],
    "homephone": ["phone", "home", "homephone", "home_phone"],
    "workphone": ["work", "officephone", "workphone", "work_phone"],
}


# Word's ADDRESSBLOCK / GREETINGLINE templates: ``<<text _TOKEN_ text>>`` segments are
# kept only when the token's field has a value; ``_BEFORE_`` / ``_AFTER_`` are literals.
ADDRESS_TEMPLATE = (
    "<<_TITLE0_ >><<_FIRST0_>><< _LAST0_>>\n<<_COMPANY_>>\n<<_STREET1_>>\n<<_STREET2_>>"
    "\n<<_CITY_>><<, _STATE_>><< _POSTAL_>>\n<<_COUNTRY_>>"
)
TEMPLATE_TOKENS: dict[str, str] = {
    "TITLE0": "Title",
    "FIRST0": "First Name",
    "LAST0": "Last Name",
    "COMPANY": "Company Name",
    "STREET1": "Address Line 1",
    "STREET2": "Address Line 2",
    "CITY": "City",
    "STATE": "State",
    "POSTAL": "ZIP Code",
    "COUNTRY": "Country",
}
_REF_RE = re.compile(r"^\s*REF\s+(\w+)", re.IGNORECASE)
_MERGE_FIELD_RE = re.compile(
    r"^(MERGEFIELD|MERGEREC|MERGESEQ|ADDRESSBLOCK|GREETINGLINE)\b", re.IGNORECASE
)
_SEGMENT_RE = re.compile(r"<<(.*?)>>", re.DOTALL)
_TOKEN_RE = re.compile(r"_([A-Z0-9]+)_")


def greeting_instruction(greeting: str = "Dear", salutation: str = ",") -> str:
    """GREETINGLINE field code in Word's format, e.g. ``Dear Mr. Smith,``."""
    fmt = f"<<_BEFORE_ {greeting} >><<_TITLE0_ >><<_FIRST0_ >><<_LAST0_>><<_AFTER_ {salutation}>>"
    fallback = f"{greeting} Sir or Madam{salutation}"
    return f'GREETINGLINE \\f "{fmt}" \\l 1033 \\e "{fallback}"'


ADDRESS_INSTRUCTION = "ADDRESSBLOCK \\c 2 \\l 1033"


def norm_field_name(name: str) -> str:
    """Normalize field name for comparison (lowercased alphanumeric)."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def parse_delimited(text: str) -> list[list[str]]:
    """Parse delimited text (CSV, TSV, semicolon-separated) with robust dialect detection."""
    if not text:
        return []

    # Strip UTF-8 BOM if present
    text = text.lstrip("\ufeff")

    # Determine delimiter from the first non-empty line
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    first_line = lines[0]
    tab_count = first_line.count("\t")
    semi_count = first_line.count(";")
    comma_count = first_line.count(",")

    if tab_count > comma_count and tab_count >= semi_count:
        delim = "\t"
    elif semi_count > comma_count and semi_count > tab_count:
        delim = ";"
    else:
        delim = ","

    # Use Python csv reader with strict quotes handling
    reader = csv.reader(io.StringIO(text), delimiter=delim, skipinitialspace=True)
    rows: list[list[str]] = []
    for row in reader:
        # Filter out completely empty lines
        if any(cell.strip() for cell in row):
            rows.append([cell.strip() for cell in row])

    return rows


def load_data_source_from_csv(file_path: str | Path) -> MailMergeDataSource:
    """Read CSV/TSV file from disk and return a MailMergeDataSource."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    # Try utf-8 first, then gbk/latin-1 fallback
    content = ""
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            content = path.read_text(encoding=enc)
            break
        except (UnicodeDecodeError, LookupError):
            continue

    rows = parse_delimited(content)
    if not rows:
        raise ValueError("The data source contains no records.")

    fields = [col if col else f"Field{i + 1}" for i, col in enumerate(rows[0])]
    data_rows = rows[1:]

    return MailMergeDataSource(
        name=path.name,
        fields=fields,
        rows=data_rows,
        included=set(range(len(data_rows))),
    )


@dataclass
class MailMergeDataSource:
    """Tabular data source containing merge fields and recipient records."""

    name: str = "Data Source"
    fields: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    included: set[int] = field(default_factory=set)
    is_typed: bool = False
    # Match Fields: Word's name for a field -> the column that has it, "" for none.
    # Names left out are matched by name (#961).
    field_map: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.included and self.rows:
            self.included = set(range(len(self.rows)))

    def active_records(self) -> list[int]:
        """Return indices of rows included in the merge, in current order."""
        return [i for i in range(len(self.rows)) if i in self.included]

    def find_field_index(self, name: str) -> int:
        """Find index of field matching name or its standard aliases."""
        k = norm_field_name(name)
        for known, column in self.field_map.items():
            if norm_field_name(known) == k:
                return self.fields.index(column) if column in self.fields else -1

        # 1. Exact match
        for i, f in enumerate(self.fields):
            if norm_field_name(f) == k:
                return i

        # 2. Alias lookup
        aliases = FIELD_ALIASES.get(k, [])
        for i, f in enumerate(self.fields):
            if norm_field_name(f) in aliases:
                return i

        # 3. Reverse alias lookup: does known key match an alias of name?
        for canonical, alias_list in FIELD_ALIASES.items():
            if k in alias_list:
                for i, f in enumerate(self.fields):
                    if norm_field_name(f) == canonical or norm_field_name(f) in alias_list:
                        return i

        # 4. Substring contains match
        for i, f in enumerate(self.fields):
            fn = norm_field_name(f)
            if k in fn or fn in k:
                return i

        return -1

    def get_value(self, record_index: int, field_name: str) -> str:
        """Retrieve formatted value for field_name at record_index."""
        if not (0 <= record_index < len(self.rows)):
            return ""
        row = self.rows[record_index]
        idx = self.find_field_index(field_name)
        if 0 <= idx < len(row):
            return str(row[idx])
        return ""

    def find_record(self, text: str, field_name: str = "", after: int = -1) -> int:
        """Position among the included records of the next one that has ``text`` (#961).

        Looks in every field, or only in ``field_name``. The search starts behind position
        ``after`` and goes on from the first record; -1 when no record has the text.
        """
        wanted = text.strip().casefold()
        records = self.active_records()
        if not wanted or not records:
            return -1
        column = self.fields.index(field_name) if field_name in self.fields else None
        for step in range(1, len(records) + 1):
            position = (after + step) % len(records)
            row = self.rows[records[position]]
            cells = row if column is None else row[column : column + 1]
            if any(wanted in str(cell).casefold() for cell in cells):
                return position
        return -1

    def sort_by(self, column_index: int, descending: bool = False) -> None:
        """Sort rows by column value."""
        if not (0 <= column_index < len(self.fields)):
            return

        def _sort_key(item: tuple[int, list[str]]) -> tuple[int, Any]:
            val = item[1][column_index] if column_index < len(item[1]) else ""
            try:
                num = float(val)
                return (0, num)
            except ValueError:
                return (1, val.lower())

        indexed_rows = list(enumerate(self.rows))
        indexed_rows.sort(key=_sort_key, reverse=descending)

        # Remap included indices
        old_to_new = {old_idx: new_idx for new_idx, (old_idx, _) in enumerate(indexed_rows)}
        new_included = {old_to_new[i] for i in self.included if i in old_to_new}

        self.rows = [row for _, row in indexed_rows]
        self.included = new_included


class MailMergeEngine:
    """Evaluation engine, live preview coordinator, and batch document generator."""

    def __init__(
        self,
        data_source: MailMergeDataSource | None = None,
        doc_type: str = "letters",
    ) -> None:
        self.data_source: MailMergeDataSource | None = data_source
        self.current_record: int = 0
        self.preview: bool = False
        self.doc_type: str = doc_type  # letters, envelopes, labels, directory
        self.highlight: bool = False  # Highlight Merge Fields, a setting of the view
        self.answers: dict[str, str] = {}  # what the ASK fields were answered, by bookmark

    def set_data_source(self, ds: MailMergeDataSource) -> None:
        """Attach a new data source and reset record cursor."""
        self.data_source = ds
        self.current_record = 0

    def active_record_count(self) -> int:
        """Total number of active records."""
        if not self.data_source:
            return 0
        return len(self.data_source.active_records())

    def value(self, field_name: str, record_index: int | None = None) -> str:
        """Resolve value of a field for the given or current record."""
        if not self.data_source:
            return ""
        recs = self.data_source.active_records()
        if not recs:
            return ""

        if record_index is None:
            r_idx = recs[min(max(0, self.current_record), len(recs) - 1)]
        else:
            r_idx = recs[min(max(0, record_index), len(recs) - 1)]

        return self.data_source.get_value(r_idx, field_name)

    def evaluate_merge_instruction(
        self,
        instr: str,
        record_index: int | None = None,
    ) -> str:
        """Evaluate a field instruction (MERGEFIELD, MERGEREC, MERGESEQ)."""
        rule = rule_kind(instr)
        if rule == "IF":
            position = self.current_record if record_index is None else record_index
            return evaluate_if(instr, lambda code: self.evaluate_merge_instruction(code, position))
        if rule:
            return "«Next Record»" if rule == "NEXT" and record_index is None else ""

        f = parse_field_instruction(instr)
        t = f.type.upper()

        if t in ("MERGEREC", "MERGESEQ"):
            rec_num = (self.current_record if record_index is None else record_index) + 1
            if t == "MERGEREC" and record_index is not None and self.data_source is not None:
                rec_num = self.data_source.active_records()[record_index] + 1  # its row
            return str(rec_num)

        if t in ("ADDRESSBLOCK", "GREETINGLINE"):
            if not self.preview and record_index is None:
                return "«AddressBlock»" if t == "ADDRESSBLOCK" else "«GreetingLine»"
            if t == "ADDRESSBLOCK":
                text, _named = self._fill_template(ADDRESS_TEMPLATE, record_index)
                lines = [ln.strip() for ln in text.split("\n")]
                return "\n".join(ln for ln in lines if ln)  # blank-line suppression
            fmt = f.sw.get(r"\f")
            text, named = self._fill_template(
                fmt if isinstance(fmt, str) else greeting_instruction().split('"')[1],
                record_index,
            )
            fallback = f.sw.get(r"\e")
            if not named and isinstance(fallback, str):
                return fallback
            return " ".join(text.split())

        if t == "MERGEFIELD":
            field_name = f.args[0] if f.args else ""
            if not self.preview and record_index is None:
                # Design mode: render placeholder «FieldName»
                clean_name = field_name if field_name else "Field"
                return f"«{clean_name}»"

            val = self.value(field_name, record_index=record_index)

            # Switches: \b "prefix", \f "suffix"
            prefix = ""
            suffix = ""
            if val:
                b_sw = f.sw.get(r"\b")
                if isinstance(b_sw, str):
                    prefix = b_sw
                f_sw = f.sw.get(r"\f")
                if isinstance(f_sw, str):
                    suffix = f_sw

            result_text = f"{prefix}{val}{suffix}" if val else ""
            # Apply formatting switches (\* Upper, etc.)
            filtered_fmt = [fmt for fmt in f.fmt if "MERGEFORMAT" not in fmt.upper()]
            if filtered_fmt:
                result_text = apply_field_formatting(result_text, filtered_fmt)

            return result_text

        return ""

    def _fill_template(self, template: str, record_index: int | None) -> tuple[str, bool]:
        """Expand ``<<..._TOKEN_...>>`` segments; also whether any named field had a value."""
        named = False

        def segment(m: re.Match[str]) -> str:
            nonlocal named
            inner = m.group(1)
            tm = _TOKEN_RE.search(inner)
            if tm is None:
                return inner
            before, after = inner[: tm.start()], inner[tm.end() :]
            tok = tm.group(1)
            if tok in ("BEFORE", "AFTER"):
                return (before + after).lstrip()
            field_name = TEMPLATE_TOKENS.get(tok)
            val = self.value(field_name, record_index=record_index) if field_name else ""
            if not val:
                return ""
            named = True
            return f"{before}{val}{after}"

        return _SEGMENT_RE.sub(segment, template), named

    def toggle_preview(self, doc: Document) -> bool:
        """Toggle preview mode on/off and refresh all fields in the document."""
        self.preview = not self.preview
        doc.mailmerge_engine = self  # type: ignore[attr-defined]
        update_fields(doc)
        return self.preview

    def go(self, doc: Document, record_index: int) -> int:
        """Navigate to specific record index and update document fields."""
        n = self.active_record_count()
        if n == 0:
            return 0
        self.current_record = min(max(0, record_index), n - 1)
        if not self.preview:
            self.preview = True
        doc.mailmerge_engine = self  # type: ignore[attr-defined]
        update_fields(doc)
        return self.current_record

    def step(self, doc: Document, delta: int) -> int:
        """Step record cursor by delta (-1 or +1)."""
        return self.go(doc, self.current_record + delta)

    def insert_field(
        self,
        p: Paragraph,
        offset: int,
        field_name: str,
        r_pr: RunProperties | None = None,
    ) -> None:
        """Insert a MERGEFIELD construct into a paragraph."""
        from atboffice.modules.writer.models.document import split_at

        safe_name = field_name.replace(" ", "_")
        instr = f"MERGEFIELD {safe_name}"
        cached = self.evaluate_merge_instruction(instr)

        idx = split_at(p, offset)
        items: list[RunItem] = [
            FieldBeginItem(field_type="MERGEFIELD", instr=instr, r_pr=r_pr),
            FieldSeparateItem(r_pr=r_pr),
            TextItem(text=cached, r_pr=r_pr),
            FieldEndItem(r_pr=r_pr),
        ]
        p.runs[idx:idx] = items

    def _field_runs(self, instr: str, r_pr: RunProperties | None) -> list[RunItem]:
        from atboffice.modules.writer.models.field import field_result_runs

        ftype = instr.split(None, 1)[0]
        return [
            FieldBeginItem(field_type=ftype, instr=instr, r_pr=r_pr),
            FieldSeparateItem(r_pr=r_pr),
            *field_result_runs(self.evaluate_merge_instruction(instr), r_pr),
            FieldEndItem(r_pr=r_pr),
        ]

    def insert_greeting_line(
        self,
        p: Paragraph,
        offset: int,
        greeting: str = "Dear",
        salutation: str = ",",
        r_pr: RunProperties | None = None,
    ) -> None:
        """Insert a Word GREETINGLINE field (``Dear Mr. Smith,``) at ``offset`` of ``p``."""
        from atboffice.modules.writer.models.document import split_at

        idx = split_at(p, offset)
        p.runs[idx:idx] = self._field_runs(greeting_instruction(greeting, salutation), r_pr)

    def insert_address_block_field(
        self, p: Paragraph, offset: int, r_pr: RunProperties | None = None
    ) -> None:
        """Insert a Word ADDRESSBLOCK field at ``offset`` of ``p``.

        In preview and merge it expands to the recipient's address lines, without the
        lines whose fields are empty.
        """
        from atboffice.modules.writer.models.document import split_at

        idx = split_at(p, offset)
        p.runs[idx:idx] = self._field_runs(ADDRESS_INSTRUCTION, r_pr)

    def insert_address_block(
        self,
        doc: Document,
        insert_after_p: Paragraph,
        r_pr: RunProperties | None = None,
    ) -> list[Paragraph]:
        """Insert a new paragraph holding an ADDRESSBLOCK field after ``insert_after_p``."""
        from atboffice.modules.writer.models.document import info, reindex

        p = Paragraph(p_pr=copy.deepcopy(insert_after_p.p_pr))
        self.insert_address_block_field(p, 0, r_pr)
        inf = info(doc, insert_after_p)
        cont = inf["cont"] if inf else doc.main
        blocks = cont if isinstance(cont, list) else cont.blocks
        if insert_after_p in blocks:
            blocks.insert(blocks.index(insert_after_p) + 1, p)
        else:
            blocks.append(p)
        reindex(doc)
        return [p]

    def _answer_of(self, instr: str) -> str | None:
        """The answer a REF field shows when an ASK field asks for its bookmark, or None."""
        match = _REF_RE.match(instr)
        return self.answers.get(match.group(1)) if match is not None else None

    def _is_merged(self, instr: str) -> bool:
        """Whether a merge puts the data of the recipient in place of the field."""
        return bool(
            _MERGE_FIELD_RE.match(instr) or rule_kind(instr) or self._answer_of(instr) is not None
        )

    def _holds_merge_field(self, blocks: list[Any]) -> bool:
        for block in blocks:
            if isinstance(block, Table):
                if any(self._holds_merge_field(c.blocks) for row in block.rows for c in row.cells):
                    return True
            elif any(
                isinstance(item, FieldBeginItem)
                and self._is_merged((item.instr or item.field_type).strip())
                for item in block.runs
            ):
                return True
        return False

    def _clone_and_merge_paragraph(
        self,
        src_p: Paragraph,
        record: list[int],
    ) -> Paragraph:
        """Clone paragraph and replace all MERGEFIELD runs with concrete evaluated TextItems.

        ``record`` holds the position of the record among the included ones; a NEXT rule
        moves it on for the rest of the letter.
        """
        new_p = Paragraph(
            p_pr=copy.deepcopy(src_p.p_pr),
            r_pr=copy.deepcopy(src_p.r_pr),
            sect=copy.deepcopy(src_p.sect) if src_p.sect else None,
        )
        if hasattr(src_p, "_was_address_block"):
            new_p._was_address_block = src_p._was_address_block  # type: ignore[attr-defined]

        out_runs: list[RunItem] = []
        fb_item: FieldBeginItem | None = None

        for it in src_p.runs:
            if isinstance(it, FieldBeginItem):
                instr = (it.instr or it.field_type).strip()
                if self._is_merged(instr):
                    fb_item = it
                    continue
                out_runs.append(copy.deepcopy(it))
            elif isinstance(it, FieldSeparateItem) and fb_item is not None:
                continue
            elif isinstance(it, FieldEndItem) and fb_item is not None:
                # Evaluate and append merged TextItem
                instr = (fb_item.instr or fb_item.field_type).strip()
                answer = self._answer_of(instr)
                if answer is not None:
                    val = answer
                elif record[0] >= self.active_record_count():
                    val = ""  # a NEXT rule went past the last record
                else:
                    val = self.evaluate_merge_instruction(instr, record_index=record[0])
                if rule_kind(instr) == "NEXT":
                    record[0] += 1
                if val:
                    from atboffice.modules.writer.models.field import field_result_runs

                    out_runs.extend(field_result_runs(val, copy.deepcopy(fb_item.r_pr)))
                fb_item = None
            elif fb_item is not None:
                # Skip cached field results inside fb...fe
                continue
            else:
                out_runs.append(copy.deepcopy(it))

        new_p.runs = out_runs
        return new_p

    def build_merged_document(self, src_doc: Document) -> Document | None:
        """Generate a complete merged document across all active recipient records."""
        if not self.data_source:
            return None
        active_recs = self.data_source.active_records()
        if not active_recs:
            return None

        # Build target document
        merged_doc = Document()
        merged_doc.styles = copy.deepcopy(src_doc.styles)
        merged_doc.numbering = copy.deepcopy(src_doc.numbering)
        merged_doc.defaults = copy.deepcopy(src_doc.defaults)
        merged_doc.settings = copy.deepcopy(src_doc.settings)
        merged_doc.hf = copy.deepcopy(src_doc.hf)
        merged_doc.sect = copy.deepcopy(src_doc.sect)
        merged_doc.props = copy.deepcopy(src_doc.props)
        orig_title = src_doc.props.get("title") or "Document"
        merged_doc.props["title"] = f"{orig_title} (merged)"

        merged_doc.bibliography = copy.deepcopy(src_doc.bibliography)
        merged_doc.background = copy.deepcopy(src_doc.background)
        merged_doc.theme_colors = dict(src_doc.theme_colors)
        # Pictures, headers and what Quire has no model for live in the file it was read from.
        merged_doc.keep = dict(src_doc.keep)
        merged_doc.note_separators = dict(src_doc.note_separators)
        for name in ("_source_pkg", "_doc_format"):
            if hasattr(src_doc, name):
                setattr(merged_doc, name, getattr(src_doc, name))

        for question in questions(src_doc):
            self.answers.setdefault(question.bookmark, question.default)

        # A letter gets its own copy of each header and footer that shows its data.
        personal = {}
        if self.doc_type != "directory":
            personal = {
                hf_id: story
                for hf_id, story in src_doc.hf.items()
                if self._holds_merge_field(story.blocks)
            }
        for hf_id in personal:
            del merged_doc.hf[hf_id]
        taken = _hf_ids(src_doc)

        merged: list[Any] = []
        source = _source_blocks(src_doc)
        record = [0]
        while record[0] < len(active_recs):
            position = record[0]
            blocks = self._merge_blocks(source, record)
            _own_notes(src_doc, merged_doc, blocks)

            # In letters mode, a section break ends the letter of each recipient.
            record[0] += 1
            if self.doc_type != "directory" and record[0] < len(active_recs):
                last = blocks[-1] if blocks else None
                if not isinstance(last, Paragraph) or last.sect is not None:
                    last = Paragraph()
                    blocks.append(last)
                last.sect = copy.deepcopy(src_doc.sect)
            if personal:
                own_sects = [b.sect for b in blocks if isinstance(b, Paragraph) and b.sect]
                if record[0] >= len(active_recs):
                    own_sects.append(merged_doc.sect)
                self._own_headers(merged_doc, own_sects, personal, position, taken)
            if merged and self.doc_type != "directory":
                # The type of a section says how it starts itself, so the first one of a
                # letter puts it on a new page; those after it start as in the letter.
                own = (b.sect for b in blocks if isinstance(b, Paragraph) and b.sect is not None)
                first = next(own, merged_doc.sect)
                if first.sect_type not in ("nextPage", "oddPage", "evenPage"):
                    first.sect_type = "nextPage"
            merged.extend(blocks)

        merged_doc.main.blocks = merged or [Paragraph()]
        reindex(merged_doc)
        return merged_doc

    def _own_headers(
        self,
        merged: Document,
        sects: list[SectionProperties],
        personal: dict[str, Story],
        position: int,
        taken: set[str],
    ) -> None:
        """Give the sections of one letter their own ``personal`` headers and footers.

        ``position`` is that of the recipient, ``taken`` the ids that are in use.
        """

        def add(kind: str, story: Story) -> str:
            number = len(taken) + 1
            while f"rId_{kind}_{number}" in taken:
                number += 1
            story.id = f"rId_{kind}_{number}"
            taken.add(story.id)
            merged.hf[story.id] = story
            return story.id

        # A section without a header shows that of the section before it. The first one of
        # a letter has none to show, so it must not go on with the data of the last letter.
        for sect in sects[1:] if position else []:
            for kind, refs in sect.refs.items():
                first = sects[0].refs.setdefault(kind, {})
                for page_type in [t for t in refs if t not in first]:
                    name = "header" if kind == "hdr" else "footer"
                    first[page_type] = add(kind, Story(kind=name, blocks=[Paragraph()]))

        copies: dict[str, str] = {}
        for sect in sects:
            for kind, refs in sect.refs.items():
                for page_type, hf_id in refs.items():
                    story = personal.get(hf_id)
                    if story is None:
                        continue
                    if hf_id not in copies:
                        # A record of its own: a header does not move the letter on.
                        blocks = self._merge_blocks(story.blocks, [position]) or [Paragraph()]
                        copies[hf_id] = add(kind, replace(story, blocks=blocks, paras=[]))
                    refs[page_type] = copies[hf_id]

    def _merge_blocks(self, blocks: list[Any], record: list[int]) -> list[Any]:
        """``blocks`` with the data of the record, tables and their cells included."""
        out: list[Any] = []
        for block in blocks:
            if isinstance(block, Table):
                out.append(self._merge_table(block, record))
                continue
            merged_p = self._clone_and_merge_paragraph(block, record)
            # Blank-line suppression: an address line without a value takes no room.
            if getattr(merged_p, "_was_address_block", False):
                if not "".join(r.text for r in merged_p.runs if isinstance(r, TextItem)).strip():
                    continue
            out.append(merged_p)
        return out

    def _merge_table(self, table: Table, record: list[int]) -> Table:
        new = copy.deepcopy(table)
        for row in new.rows:
            for cell in row.cells:
                goes_on = _has_next_rule(cell.blocks)
                blocks = self._merge_blocks(cell.blocks, record)
                if goes_on and record[0] >= self.active_record_count():
                    blocks = []  # a label after the last recipient stays empty
                cell.blocks = blocks or [Paragraph()]
        # The copies need ids of their own, like the paragraphs.
        return Table(
            tbl_pr=new.tbl_pr,
            grid=new.grid,
            rows=[
                Row(
                    tr_pr=row.tr_pr,
                    cells=[
                        Cell(tc_pr=c.tc_pr, blocks=c.blocks, sdts=c.sdts, sdte=c.sdte)
                        for c in row.cells
                    ],
                    sdts=row.sdts,
                    sdte=row.sdte,
                )
                for row in new.rows
            ],
            sdts=new.sdts,
            sdte=new.sdte,
        )


def _source_blocks(doc: Document) -> list[Any]:
    """The blocks of the body; the paragraphs when a caller filled in only those."""
    inside = {id(block) for block in doc.blocks}
    if any(id(p) not in inside for p in doc.main.paras):
        return list(doc.main.paras)
    return doc.main.blocks


def _hf_ids(doc: Document) -> set[str]:
    """The ids a new header cannot have: those of the stories and of the source package."""
    ids = set(doc.hf)
    package = getattr(doc, "_source_pkg", None)
    if package is not None:
        main_part = doc.keep.get("main_part") or "word/document.xml"
        ids.update(rel.id for rel in package.get_relationships(main_part))
    return ids


def _has_next_rule(blocks: list[Any]) -> bool:
    return any(
        rule_kind(getattr(item, "instr", "")) == "NEXT"
        for block in blocks
        if isinstance(block, Paragraph)
        for item in block.runs
    )


def _fresh_ids(blocks: list[Any]) -> None:
    """New ids for copied blocks: a paragraph is found by its id, so no two share one (#1089)."""
    for block in blocks:
        block.id = _next_nid()
        if isinstance(block, Table):
            for row in block.rows:
                row.id = _next_nid()
                for cell in row.cells:
                    cell.id = _next_nid()
                    _fresh_ids(cell.blocks)


def _own_notes(src: Document, merged: Document, blocks: list[Any]) -> None:
    """Give each letter its own footnotes and endnotes, and leave out the comments."""
    for block in blocks:
        if isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    _own_notes(src, merged, cell.blocks)
            continue
        block.runs = [item for item in block.runs if item.t not in ("cs", "ce", "cr")]
        for item in block.runs:
            if not isinstance(item, NoteRefItem):
                continue
            old, new = (src.en, merged.en) if item.kind == "en" else (src.fn, merged.fn)
            story = old.get(str(item.note_id))
            if story is not None:
                item.note_id = next_note_id(merged, item.kind)
                new[item.note_id] = copy.deepcopy(story)
                _fresh_ids(new[item.note_id].blocks)
