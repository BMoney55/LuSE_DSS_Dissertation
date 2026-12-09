"""ZCAS University BSc Dissertation Word (.docx) Builder.

Converts Markdown chapters (Front Matter, List of Abbreviations & Definitions,
Chapters 1-5, IEEE References, and Appendices A-B) via Pandoc and applies
strict ZCAS University formatting using python-docx:
  - A4 (210 x 297 mm), 1.25 in left margin, 1.0 in top/right/bottom margins
  - Times New Roman 12 pt black body text, 1.5 line spacing, justified, 6 pt after
  - Separate Front Matter section (Unnumbered Outer Cover Page, Inner Title Page,
    Declaration with Plagiarism Check & Supervisor Approval, strictly 1-page
    single-spaced Times New Roman 12 pt Abstract, Acknowledgements, native Word
    TOC, List of Tables, List of Figures, and List of Abbreviations & Definitions
    of Key Terms) with lowercase Roman numerals (i, ii, iii...), followed by a
    Next-Page Section Break resetting page numbering to Arabic (1, 2, 3...) on
    Page 1 of Chapter 1
  - Programmatic zero-bold safeguard guaranteeing zero bold runs inside normal
    body paragraphs, list items, or non-header table cells (bold strictly on
    titles, headings, subheadings, captions, and table headers)
  - Chapter/Appendix headings on new pages (14 pt bold uppercase), Headings 2-4
    (12 pt bold, keep_with_next=True)
  - Multi-line Consolas 9.0 pt single-spaced left-aligned shaded code blocks
  - Auto-fitted 6.0 in academic tables (10 pt, or 8.5 pt for 9+ col appendix
    tables; 1.15 spacing, repeating #EAEAEA header row, cantSplit rows,
    keep_with_next captions with SEQ Table fields)
  - Centered aspect-preserving figures (<= 6.0 in W x 6.8 in H, keep_with_next)
    with single centered 10.5 pt bold/italic captions with SEQ Figure fields
  - 0.4 in hanging-indent IEEE references (left-aligned, 1.15 spacing, 4 pt after)
  - Exports individual chapters + combined LuSE_DSS_Complete_Dissertation_ZCAS.docx
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Mm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
CHAPTERS_DIR = ROOT / "chapters"
OUT_DIR = ROOT / "exports"
REF_DOC = ROOT / "zcas_reference.docx"

ABBREV_MD = CHAPTERS_DIR / "abbreviations_definitions.md"
APPENDICES_MD = CHAPTERS_DIR / "appendices.md"

# Main body + back-matter Markdown files (placed after Front Matter section break)
CHAPTER_SPECS: list[tuple[Path, str]] = [
    (CHAPTERS_DIR / "ch1_final.md", "Chapter_1_ZCAS.docx"),
    (CHAPTERS_DIR / "ch2_final.md", "Chapter_2_ZCAS.docx"),
    (CHAPTERS_DIR / "ch3_final.md", "Chapter_3_ZCAS.docx"),
    (CHAPTERS_DIR / "ch4_final.md", "Chapter_4_ZCAS.docx"),
    (CHAPTERS_DIR / "ch5_final.md", "Chapter_5_ZCAS.docx"),
    (CHAPTERS_DIR / "references_master.md", "References_ZCAS.docx"),
    (APPENDICES_MD, "Appendices_ZCAS.docx"),
]
COMBINED_OUT_NAME = "LuSE_DSS_Complete_Dissertation_ZCAS.docx"

# ZCAS University layout settings
PAGE_WIDTH_MM = 210
PAGE_HEIGHT_MM = 297
LEFT_MARGIN_IN = 1.25
OTHER_MARGIN_IN = 1.0
CONTENT_WIDTH_IN = 6.0       # A4 8.27 in - 1.25 in - 1.0 in = 6.02 in
MAX_FIG_WIDTH_IN = 6.0
MAX_FIG_HEIGHT_IN = 6.8
EMU_PER_INCH = 914_400

BODY_FONT = "Times New Roman"
CODE_FONT = "Consolas"

DISSERTATION_TITLE = (
    "Development of a Deep Learning-Based Investment Decision Support System "
    "for Novice Investors on the Lusaka Securities Exchange (LuSE)"
)
FRONT_MATTER_ANCHOR = "[[ZCAS_FRONT_MATTER_ANCHOR]]"

PANDOC_FROM = "markdown+pipe_tables+tex_math_dollars+raw_attribute-implicit_figures"

# XML namespaces used for drawing/extent manipulation
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

TABLE_CAPTION_RE = re.compile(r"^(Table\s+(?:\d+|[A-Z])\.)(\d+)(:\s*)(.+)$")
FIGURE_CAPTION_RE = re.compile(r"^(Figure\s+(?:\d+|[A-Z])\.)(\d+)(:\s*)(.+)$")
IEEE_REF_RE = re.compile(r"^\[\d+\]\s+")
ALGO_TITLE_RE = re.compile(r"^(?:Algorithm\s+\d+|Listing\s+\d+\.\d+):")

# Exact front-matter heading/title texts allowed to carry bold formatting
ALLOWED_BOLD_FM_TEXTS: frozenset[str] = frozenset({
    DISSERTATION_TITLE.upper(),
    "JEREMIAH BANDA",
    "ZCAS UNIVERSITY",
    "SCHOOL OF COMPUTING, TECHNOLOGY AND APPLIED SCIENCES",
    "BACHELOR OF SCIENCE IN CYBER SECURITY",
    "LUSAKA, ZAMBIA",
    "2026",
    "DECLARATION",
    "Supervisor Approval",
    "ABSTRACT",
    "ACKNOWLEDGEMENTS",
    "TABLE OF CONTENTS",
    "LIST OF TABLES",
    "LIST OF FIGURES",
})


# =============================================================================
# Pandoc Discovery
# =============================================================================
def find_pandoc() -> str:
    """Locate pandoc executable, refreshing from standard Windows install paths if needed."""
    found = shutil.which("pandoc")
    if found:
        return found

    candidates = [
        Path.home() / "AppData" / "Local" / "Pandoc" / "pandoc.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Pandoc" / "pandoc.exe",
        Path(r"C:\Program Files\Pandoc\pandoc.exe"),
        Path(r"C:\Program Files (x86)\Pandoc\pandoc.exe"),
    ]
    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue

    try:
        import winreg  # type: ignore

        reg_paths: list[str] = []
        for hive, subkey in (
            (winreg.HKEY_CURRENT_USER, r"Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ):
            try:
                with winreg.OpenKey(hive, subkey) as k:
                    val, _ = winreg.QueryValueEx(k, "Path")
                    if val:
                        reg_paths.extend(val.split(os.pathsep))
            except OSError:
                pass
        for folder in reg_paths:
            cand = Path(folder.strip()) / "pandoc.exe"
            try:
                if cand.is_file():
                    return str(cand)
            except OSError:
                continue
    except ImportError:
        pass

    sys.exit(
        "ERROR: pandoc is not installed or not accessible on PATH. "
        "Install via: winget install --id JohnMacFarlane.Pandoc -e"
    )


# =============================================================================
# Low-Level OOXML Helpers
# =============================================================================
def _set_rfonts(element, font_name: str) -> None:
    rPr = element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    for attr in ("ascii", "hAnsi", "cs", "eastAsia"):
        rFonts.set(qn(f"w:{attr}"), font_name)


def _configure_section_page(section) -> None:
    section.page_width = Mm(PAGE_WIDTH_MM)
    section.page_height = Mm(PAGE_HEIGHT_MM)
    section.left_margin = Inches(LEFT_MARGIN_IN)
    section.right_margin = Inches(OTHER_MARGIN_IN)
    section.top_margin = Inches(OTHER_MARGIN_IN)
    section.bottom_margin = Inches(OTHER_MARGIN_IN)
    section.header_distance = Inches(0.5)
    section.footer_distance = Inches(0.5)


def _insert_in_order(parent, child, after_tags: tuple[str, ...]) -> None:
    """Insert `child` right before the first element in `parent` whose local tag is in `after_tags`."""
    after_qns = {qn(f"w:{t}") for t in after_tags}
    for existing in list(parent):
        if existing.tag in after_qns:
            existing.addprevious(child)
            return
    parent.append(child)


def _set_section_pg_num_type(section, *, fmt: str, start: int | None = 1) -> None:
    """Set w:pgNumType on a section in exact OOXML CT_SectPr schema order."""
    sectPr = section._sectPr
    old = sectPr.find(qn("w:pgNumType"))
    if old is not None:
        sectPr.remove(old)
    pg_num = OxmlElement("w:pgNumType")
    pg_num.set(qn("w:fmt"), fmt)
    if start is not None:
        pg_num.set(qn("w:start"), str(start))
    _insert_in_order(
        sectPr,
        pg_num,
        ("cols", "formProt", "vAlign", "noEndnote", "titlePg",
         "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings", "sectPrChange"),
    )


def _enable_update_fields_on_open(doc: Document) -> None:
    """Add <w:updateFields w:val='true'/> to word/settings.xml so Word refreshes TOC/LOT/LOF."""
    settings_el = doc.settings.element
    existing = settings_el.find(qn("w:updateFields"))
    if existing is None:
        existing = OxmlElement("w:updateFields")
        settings_el.append(existing)
    existing.set(qn("w:val"), "true")


def _append_field_runs(
    paragraph,
    instr_text: str,
    *,
    cached_text: str = "",
    font_name: str = BODY_FONT,
    size_pt: float = 12.0,
    bold: bool = False,
    italic: bool = False,
    color_rgb: RGBColor = RGBColor(0, 0, 0),
    dirty: bool = True,
) -> None:
    """Insert a complete native Word OOXML complex field into `paragraph`."""
    def _styled_run(text: str = ""):
        r = paragraph.add_run(text)
        r.font.name = font_name
        r.font.size = Pt(size_pt)
        r.font.bold = bold
        r.font.italic = italic
        r.font.color.rgb = color_rgb
        _set_rfonts(r._r, font_name)
        return r

    r_begin = _styled_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    if dirty:
        fld_begin.set(qn("w:dirty"), "true")
    r_begin._r.append(fld_begin)

    r_instr = _styled_run()
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instr_text} "
    r_instr._r.append(instr)

    r_sep = _styled_run()
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    r_sep._r.append(fld_sep)

    if cached_text:
        _styled_run(cached_text)

    r_end = _styled_run()
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r_end._r.append(fld_end)


def _set_footer_page_number(footer) -> None:
    """Configure a clean bottom-center Times New Roman 12 pt PAGE field in `footer`."""
    for p in list(footer.paragraphs)[1:]:
        p._element.getparent().remove(p._element)
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.text = ""
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    _append_field_runs(p, "PAGE", cached_text="", size_pt=12.0, dirty=True)


def _clear_footer(footer) -> None:
    for p in list(footer.paragraphs)[1:]:
        p._element.getparent().remove(p._element)
    if footer.paragraphs:
        footer.paragraphs[0].text = ""


def _add_paragraph_bottom_border(paragraph, color: str = "000000", sz: str = "12") -> None:
    pPr = paragraph._p.get_or_add_pPr()
    old = pPr.find(qn("w:pBdr"))
    if old is not None:
        pPr.remove(old)
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="6" w:color="{color}"/>'
        f"</w:pBdr>"
    )
    _insert_in_order(
        pPr,
        pBdr,
        ("shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
         "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN",
         "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind",
         "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc", "rPr", "sectPr"),
    )


def _style_paragraph_style(
    doc: Document,
    style_name: str,
    *,
    font_name: str = BODY_FONT,
    size_pt: float = 12.0,
    bold: bool | None = None,
    italic: bool | None = None,
    color_rgb: RGBColor = RGBColor(0, 0, 0),
    line_spacing: float = 1.5,
    align: WD_ALIGN_PARAGRAPH | None = None,
    space_before: float = 0.0,
    space_after: float = 6.0,
    keep_with_next: bool | None = None,
) -> None:
    if style_name not in doc.styles:
        return
    style = doc.styles[style_name]
    style.font.name = font_name
    style.font.size = Pt(size_pt)
    style.font.color.rgb = color_rgb
    if bold is not None:
        style.font.bold = bold
    if italic is not None:
        style.font.italic = italic
    _set_rfonts(style.element, font_name)

    pf = style.paragraph_format
    pf.line_spacing = line_spacing
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    if align is not None:
        pf.alignment = align
    if keep_with_next is not None:
        pf.keep_with_next = keep_with_next


# =============================================================================
# Step 1: Build Pandoc ZCAS Reference Template
# =============================================================================
def build_zcas_reference_doc(ref_path: Path, pandoc_bin: str) -> None:
    """Export Pandoc's base reference.docx and apply ZCAS University style rules."""
    subprocess.run(
        [pandoc_bin, "-o", str(ref_path), "--print-default-data-file", "reference.docx"],
        check=True,
    )
    doc = Document(ref_path)

    for section in doc.sections:
        _configure_section_page(section)

    # Body & list styles
    for name in ("Normal", "Body Text", "First Paragraph", "List Paragraph"):
        _style_paragraph_style(
            doc, name,
            size_pt=12.0, bold=False, line_spacing=1.5,
            align=WD_ALIGN_PARAGRAPH.JUSTIFY, space_before=0.0, space_after=6.0,
        )
    _style_paragraph_style(
        doc, "Compact",
        size_pt=12.0, bold=False, line_spacing=1.5,
        align=WD_ALIGN_PARAGRAPH.JUSTIFY, space_before=0.0, space_after=3.0,
    )

    # Heading hierarchy
    _style_paragraph_style(
        doc, "Heading 1", size_pt=14.0, bold=True, line_spacing=1.5,
        align=WD_ALIGN_PARAGRAPH.CENTER, space_before=0.0, space_after=12.0,
        keep_with_next=True,
    )
    _style_paragraph_style(
        doc, "Heading 2", size_pt=12.0, bold=True, line_spacing=1.5,
        align=WD_ALIGN_PARAGRAPH.LEFT, space_before=12.0, space_after=6.0,
        keep_with_next=True,
    )
    _style_paragraph_style(
        doc, "Heading 3", size_pt=12.0, bold=True, italic=False, line_spacing=1.5,
        align=WD_ALIGN_PARAGRAPH.LEFT, space_before=10.0, space_after=4.0,
        keep_with_next=True,
    )
    _style_paragraph_style(
        doc, "Heading 4", size_pt=12.0, bold=True, italic=True, line_spacing=1.5,
        align=WD_ALIGN_PARAGRAPH.LEFT, space_before=8.0, space_after=4.0,
        keep_with_next=True,
    )

    # Code style (single-spaced, left-aligned, Consolas 9 pt)
    if "Source Code" not in doc.styles:
        sc_new = doc.styles.add_style("Source Code", WD_STYLE_TYPE.PARAGRAPH)
        sc_new.base_style = doc.styles["Normal"]
    _style_paragraph_style(
        doc, "Source Code",
        font_name=CODE_FONT, size_pt=9.0, bold=False,
        color_rgb=RGBColor(31, 35, 40),
        line_spacing=1.0, align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before=0.0, space_after=0.0,
    )
    sc = doc.styles["Source Code"]
    sc.paragraph_format.left_indent = Inches(0.25)
    sc.paragraph_format.right_indent = Inches(0.25)

    # Inline verbatim code character style
    if "Verbatim Char" in doc.styles:
        vc = doc.styles["Verbatim Char"]
        vc.font.name = CODE_FONT
        vc.font.size = Pt(10.0)
        vc.font.color.rgb = RGBColor(20, 24, 31)
        _set_rfonts(vc.element, CODE_FONT)

    # Captions, block quotes, and crisp TOC/LOT/LOF styles
    for name in ("Image Caption", "Table Caption", "Caption"):
        _style_paragraph_style(
            doc, name, size_pt=10.5, bold=True, line_spacing=1.15,
            align=WD_ALIGN_PARAGRAPH.CENTER, space_before=4.0, space_after=8.0,
        )
    for toc_name in ("TOC 1", "TOC 2", "TOC 3", "Table of Figures"):
        if toc_name not in doc.styles:
            ts = doc.styles.add_style(toc_name, WD_STYLE_TYPE.PARAGRAPH)
            ts.base_style = doc.styles["Normal"]
        _style_paragraph_style(
            doc, toc_name, size_pt=11.0, bold=False, line_spacing=1.15,
            align=WD_ALIGN_PARAGRAPH.LEFT, space_before=0.0, space_after=2.0,
        )
    _style_paragraph_style(
        doc, "Block Text", size_pt=11.0, italic=True, line_spacing=1.15,
        align=WD_ALIGN_PARAGRAPH.JUSTIFY, space_before=6.0, space_after=6.0,
    )

    _enable_update_fields_on_open(doc)
    doc.save(ref_path)


# =============================================================================
# Step 2: Insert ZCAS Front Matter (Outer Cover, Inner Title, Declaration,
#         1-Page Single-Spaced Abstract, Acknowledgements, TOC, LOT, LOF)
# =============================================================================
def _insert_fm_para(
    anchor,
    text: str = "",
    *,
    size_pt: float = 12.0,
    bold: bool = False,
    italic: bool = False,
    align: WD_ALIGN_PARAGRAPH = WD_ALIGN_PARAGRAPH.JUSTIFY,
    line_spacing: float = 1.5,
    space_before: float = 0.0,
    space_after: float = 6.0,
    color_rgb: RGBColor = RGBColor(0, 0, 0),
    page_break_before: bool = False,
):
    p = anchor.insert_paragraph_before("")
    p.alignment = align
    pf = p.paragraph_format
    pf.line_spacing = line_spacing
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.page_break_before = page_break_before
    if text:
        r = p.add_run(text)
        r.font.name = BODY_FONT
        r.font.size = Pt(size_pt)
        r.font.bold = bold
        r.font.italic = italic
        r.font.color.rgb = color_rgb
        _set_rfonts(r._r, BODY_FONT)
    return p


def _insert_page_break(anchor) -> None:
    p = anchor.insert_paragraph_before("")
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    p.add_run().add_break(WD_BREAK.PAGE)


def _insert_zcas_front_matter(doc: Document) -> bool:
    """Replace FRONT_MATTER_ANCHOR with complete ZCAS University front-matter pages."""
    anchor = None
    for p in doc.paragraphs:
        if p.text.strip() == FRONT_MATTER_ANCHOR:
            anchor = p
            break
    if anchor is None:
        return False

    # -------------------------------------------------------------------------
    # PAGE 1: OUTER COVER PAGE (Unnumbered via different_first_page_header_footer)
    # -------------------------------------------------------------------------
    _insert_fm_para(
        anchor, "ZCAS UNIVERSITY",
        size_pt=16.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=36.0, space_after=48.0,
    )
    p_outer_top = _insert_fm_para(
        anchor, "", size_pt=6.0, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.0, space_before=12.0, space_after=18.0,
    )
    _add_paragraph_bottom_border(p_outer_top, color="000000", sz="12")

    _insert_fm_para(
        anchor, DISSERTATION_TITLE.upper(),
        size_pt=15.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=10.0, space_after=14.0,
    )

    p_outer_bot = _insert_fm_para(
        anchor, "", size_pt=6.0, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.0, space_before=0.0, space_after=64.0,
    )
    _add_paragraph_bottom_border(p_outer_bot, color="000000", sz="12")

    _insert_fm_para(
        anchor, "By",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=12.0, space_after=8.0,
    )
    _insert_fm_para(
        anchor, "JEREMIAH BANDA",
        size_pt=14.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=96.0,
    )
    _insert_fm_para(
        anchor, "ZCAS UNIVERSITY",
        size_pt=13.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=12.0, space_after=6.0,
    )
    _insert_fm_para(
        anchor, "2026",
        size_pt=13.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=0.0,
    )

    # -------------------------------------------------------------------------
    # PAGE 2: INNER TITLE PAGE (Exact ZCAS BSc Cyber Security submission wording)
    # -------------------------------------------------------------------------
    _insert_page_break(anchor)
    _insert_fm_para(
        anchor, "ZCAS UNIVERSITY",
        size_pt=16.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.15, space_before=18.0, space_after=4.0,
    )
    _insert_fm_para(
        anchor, "SCHOOL OF COMPUTING, TECHNOLOGY AND APPLIED SCIENCES",
        size_pt=12.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.15, space_before=0.0, space_after=36.0,
    )

    p_inner_top = _insert_fm_para(
        anchor, "", size_pt=6.0, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.0, space_before=6.0, space_after=14.0,
    )
    _add_paragraph_bottom_border(p_inner_top, color="000000", sz="12")

    _insert_fm_para(
        anchor, DISSERTATION_TITLE.upper(),
        size_pt=14.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=6.0, space_after=10.0,
    )

    p_inner_bot = _insert_fm_para(
        anchor, "", size_pt=6.0, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.0, space_before=0.0, space_after=30.0,
    )
    _add_paragraph_bottom_border(p_inner_bot, color="000000", sz="12")

    _insert_fm_para(
        anchor, "By",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=4.0,
    )
    _insert_fm_para(
        anchor, "JEREMIAH BANDA",
        size_pt=13.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=4.0,
    )
    _insert_fm_para(
        anchor, "Student Number: [Student Number]",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=28.0,
    )
    _insert_fm_para(
        anchor,
        "A dissertation submitted to ZCAS University in partial fulfilment of the "
        "requirements for the award of the degree of",
        size_pt=12.0, bold=False, italic=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=6.0,
    )
    _insert_fm_para(
        anchor, "BACHELOR OF SCIENCE IN CYBER SECURITY",
        size_pt=13.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=36.0,
    )
    _insert_fm_para(
        anchor, "Supervisor: [Supervisor Name]",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=42.0,
    )
    _insert_fm_para(
        anchor, "ZCAS UNIVERSITY",
        size_pt=12.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=2.0,
    )
    _insert_fm_para(
        anchor, "LUSAKA, ZAMBIA",
        size_pt=12.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=4.0,
    )
    _insert_fm_para(
        anchor, "2026",
        size_pt=12.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=0.0,
    )

    # -------------------------------------------------------------------------
    # PAGE 3: DECLARATION (Name, Student Number, ZCAS text, Plagiarism Check,
    #         Signature, Date, Supervisor Approval)
    # -------------------------------------------------------------------------
    _insert_page_break(anchor)
    _insert_fm_para(
        anchor, "DECLARATION",
        size_pt=14.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=18.0,
    )
    _insert_fm_para(
        anchor, "Name: Jeremiah Banda",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=1.5, space_before=0.0, space_after=4.0,
    )
    _insert_fm_para(
        anchor, "Student Number: [Student Number]",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=1.5, space_before=0.0, space_after=16.0,
    )
    _insert_fm_para(
        anchor,
        f'I hereby declare that this dissertation entitled "{DISSERTATION_TITLE}" is my '
        f'own original work submitted to ZCAS University in partial fulfilment of the '
        f'requirements for the award of the degree of Bachelor of Science in Cyber Security. '
        f'All published works, primary Lusaka Securities Exchange market archives, Zambian '
        f'statutes, and open-source software libraries consulted in this study have been '
        f'properly acknowledged in IEEE citation style. This work has not been submitted '
        f'previously, in whole or in part, for any other degree, diploma, or professional '
        f'qualification at ZCAS University or any other institution.',
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=1.5, space_before=0.0, space_after=18.0,
    )
    _insert_fm_para(
        anchor, "Plagiarism Check: ______ %",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=1.5, space_before=0.0, space_after=12.0,
    )
    _insert_fm_para(
        anchor, "Signature: _______________________________     Date: _____________________",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=1.5, space_before=4.0, space_after=28.0,
    )
    _insert_fm_para(
        anchor, "Supervisor Approval",
        size_pt=12.0, bold=True, align=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=1.5, space_before=6.0, space_after=8.0,
    )
    _insert_fm_para(
        anchor,
        "I confirm that this dissertation was prepared under my supervision and is approved "
        "for submission to ZCAS University for examination.",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=1.5, space_before=0.0, space_after=12.0,
    )
    _insert_fm_para(
        anchor, "Supervisor Name: [Supervisor Name]",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=1.5, space_before=0.0, space_after=8.0,
    )
    _insert_fm_para(
        anchor, "Signature: _______________________________     Date: _____________________",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=1.5, space_before=4.0, space_after=0.0,
    )

    # -------------------------------------------------------------------------
    # PAGE 4: ABSTRACT (STRICTLY ONE PAGE ONLY, Times New Roman 12 pt,
    #         SINGLE SPACING = 1.0, plain English, zero bold in body, zero URLs)
    # -------------------------------------------------------------------------
    _insert_page_break(anchor)
    _insert_fm_para(
        anchor, "ABSTRACT",
        size_pt=14.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.0, space_before=0.0, space_after=10.0,
    )
    _insert_fm_para(
        anchor,
        "Ordinary retail participation on the Lusaka Securities Exchange (LuSE) remains low "
        "despite growing smartphone trading sign-ups, because 53.9% of Zambian adults lack "
        "foundational financial literacy while local webpages display raw daily prices without "
        "plain-language risk context. First-time savers therefore face three compounding "
        "hazards: thin trading that leaves stale closing prices unchanged for days, impulsive "
        "buying driven by short-term rallies, and roughly 3% to 4% round-trip brokerage fees "
        "over a three-business-day (T+3) settlement cycle. Foreign artificial-intelligence "
        "stock platforms exclude Zambia behind foreign-currency paywalls, whereas regional "
        "African academic scripts stop at offline mathematical errors without beginner web "
        "interfaces or after-fee testing.",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=1.0, space_before=0.0, space_after=6.0,
    )
    _insert_fm_para(
        anchor,
        "Guided by Design Science Research Methodology and Iterative Prototyping, this study "
        "designs, secures, deploys, and candidly evaluates a free, zero-login decision-support "
        "web application built with Python, SQLite, and Streamlit Community Cloud (hosted link "
        "in Appendix A), supported by offline Google Colab model benchmarking and automated "
        "weekday updates from the exchange's public daily table. Auditing 1,030 archived "
        "Stockbrokers Zambia bulletins parsed 1,028 files (99.81%) and established 1,022 "
        "continuous post-March-2019 trading days (8,176 daily records) across Zambia's eight "
        "most liquid Kwacha Main Board counters (Tier 1), paired with 16 descriptive-only "
        "counters (Tier 2, with machine-learning predictions strictly withheld and US-dollar "
        "REIZUSD labelled in USD) inside a normalized six-table SQLite database enforcing "
        "publication-date joins and clean broker-ratio fallback. Security follows a "
        "proportionate CIA Triad and STRIDE architecture prioritizing data integrity and "
        "availability while eliminating personal-data storage under Zambia's Data Protection "
        "Act (2021): HTTPS/TLS transport, read-only parameterized queries, bounded user "
        "inputs, weight-only PyTorch loading blocking OWASP A08 pickle code execution, "
        "SHA-256 holiday deduplication, and automated 30% single-day price-jump quarantine, "
        "while purposefully omitting unnecessary user logins and at-rest encryption of public "
        "prices.",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=1.0, space_before=0.0, space_after=6.0,
    )
    _insert_fm_para(
        anchor,
        "Empirical evaluation showed pervasive thin trading (61.94% to 88.85% zero-return "
        "days inside Tier 1) and confirmed that four plain-English indicators—buying pressure, "
        "price stability, price versus 20-day average, and relative trading volume—provide "
        "82.35% of the deployed 20-day PyTorch GRU model's decision signal. Selected strictly "
        "on unseen validation ranking skill (ROC AUC 0.6560; Brier 0.2074), the compact GRU "
        "beat the Majority baseline (Test AUC 0.5495 vs. 0.5000) and heavier LSTM (0.4981), "
        "while controlled universe ablation proved full-board training hurts 7 of 8 liquid "
        "stocks via Simpson's Paradox flat prices and 35.0% unexecutable buy signals. "
        "Candidly, after 3.5% round-trip fees, active signals (+0.70% GRU; +10.61% Random "
        "Forest) trailed passive Buy-and-Hold (+45.80%) during the 2025–2026 rally while "
        "limiting drawdowns and exposing how rapid 5-day trading loses 62.21 percentage points "
        "to fees. All 20 of 20 executed automated software and security tests passed (1 "
        "optional fixture skipped) alongside five passing Jakob Nielsen heuristic walkthroughs, "
        "proving the tool's core value as an honest, risk-aware educational aid for Zambian "
        "beginners.",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=1.0, space_before=0.0, space_after=8.0,
    )
    _insert_fm_para(
        anchor,
        "Keywords: Lusaka Securities Exchange (LuSE), Investment Decision Support System, "
        "Deep Learning, PyTorch GRU, Thin Trading, Plain-English Explainability, "
        "Cybersecurity, Zero-PII Architecture, SQLite, Zambia.",
        size_pt=12.0, bold=False, italic=True, align=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=1.0, space_before=2.0, space_after=0.0,
    )

    # -------------------------------------------------------------------------
    # PAGE 5: ACKNOWLEDGEMENTS (Dedicated page)
    # -------------------------------------------------------------------------
    _insert_page_break(anchor)
    _insert_fm_para(
        anchor, "ACKNOWLEDGEMENTS",
        size_pt=14.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=16.0,
    )
    _insert_fm_para(
        anchor,
        "First and foremost, I thank Almighty God for strength, clarity, and perseverance "
        "throughout my undergraduate studies and the completion of this dissertation.",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=1.5, space_before=0.0, space_after=8.0,
    )
    _insert_fm_para(
        anchor,
        "I extend my sincere gratitude to my project supervisor, [Supervisor Name], for "
        "patient academic guidance, constructive feedback, and insistence on rigorous "
        "empirical honesty and secure system design from the initial proposal through final "
        "evaluation. I am also grateful to the lecturers and staff of the School of "
        "Computing, Technology and Applied Sciences at ZCAS University for equipping me with "
        "the cybersecurity, software engineering, and analytical foundations that made this "
        "project possible.",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=1.5, space_before=0.0, space_after=8.0,
    )
    _insert_fm_para(
        anchor,
        "My deepest appreciation goes to my family for their unwavering encouragement, "
        "prayers, and sacrifices throughout my degree programme. Finally, I thank my friends "
        "and classmates for their camaraderie, thoughtful discussions, and support during "
        "long hours of research, coding, and testing.",
        size_pt=12.0, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=1.5, space_before=0.0, space_after=0.0,
    )

    # -------------------------------------------------------------------------
    # PAGE 6: TABLE OF CONTENTS (Native Word field)
    # -------------------------------------------------------------------------
    _insert_page_break(anchor)
    _insert_fm_para(
        anchor, "TABLE OF CONTENTS",
        size_pt=14.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=12.0,
    )
    p_toc = anchor.insert_paragraph_before("")
    p_toc.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_toc.paragraph_format.line_spacing = 1.5
    p_toc.paragraph_format.space_after = Pt(6)
    _append_field_runs(
        p_toc,
        'TOC \\o "1-3" \\h \\z \\u',
        cached_text=(
            "[Table of Contents — updates automatically in Microsoft Word, "
            "or right-click and select 'Update Field'.]"
        ),
        size_pt=11.0,
        italic=True,
        color_rgb=RGBColor(90, 90, 90),
        dirty=True,
    )

    # -------------------------------------------------------------------------
    # PAGE 7: LIST OF TABLES (Native Word field)
    # -------------------------------------------------------------------------
    _insert_page_break(anchor)
    _insert_fm_para(
        anchor, "LIST OF TABLES",
        size_pt=14.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=12.0,
    )
    p_lot = anchor.insert_paragraph_before("")
    p_lot.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_lot.paragraph_format.line_spacing = 1.5
    p_lot.paragraph_format.space_after = Pt(6)
    _append_field_runs(
        p_lot,
        'TOC \\h \\z \\c "Table"',
        cached_text=(
            "[List of Tables — updates automatically in Microsoft Word, "
            "or right-click and select 'Update Field'.]"
        ),
        size_pt=11.0,
        italic=True,
        color_rgb=RGBColor(90, 90, 90),
        dirty=True,
    )

    # -------------------------------------------------------------------------
    # PAGE 8: LIST OF FIGURES (Native Word field)
    # -------------------------------------------------------------------------
    _insert_page_break(anchor)
    _insert_fm_para(
        anchor, "LIST OF FIGURES",
        size_pt=14.0, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=1.5, space_before=0.0, space_after=12.0,
    )
    p_lof = anchor.insert_paragraph_before("")
    p_lof.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_lof.paragraph_format.line_spacing = 1.5
    p_lof.paragraph_format.space_after = Pt(6)
    _append_field_runs(
        p_lof,
        'TOC \\h \\z \\c "Figure"',
        cached_text=(
            "[List of Figures — updates automatically in Microsoft Word, "
            "or right-click and select 'Update Field'.]"
        ),
        size_pt=11.0,
        italic=True,
        color_rgb=RGBColor(90, 90, 90),
        dirty=True,
    )

    # Page break right before List of Abbreviations (which follows anchor in FM section)
    _insert_page_break(anchor)

    # Remove placeholder anchor cleanly
    anchor._element.getparent().remove(anchor._element)
    return True


# =============================================================================
# Step 3: Post-Processing (Code Blocks, Headings, Tables, Figures, References)
# =============================================================================
def _is_code_paragraph(p) -> bool:
    style_name = (p.style.name if p.style else "") or ""
    pPr = p._p.find(qn("w:pPr"))
    pStyle_val = ""
    if pPr is not None:
        ps = pPr.find(qn("w:pStyle"))
        if ps is not None:
            pStyle_val = ps.get(qn("w:val"), "")
    return style_name in ("Source Code", "SourceCode") or pStyle_val in ("SourceCode", "Source Code")


def _extract_code_lines_from_paragraph(p) -> list[str]:
    """Extract logical lines from a Pandoc code paragraph (splitting on <w:br/> or newlines)."""
    lines: list[str] = [""]
    for elem in p._p.iter():
        tag = elem.tag
        if tag == qn("w:t") and elem.text is not None:
            parts = elem.text.split("\n")
            lines[-1] += parts[0]
            for extra in parts[1:]:
                lines.append(extra)
        elif tag == qn("w:tab"):
            lines[-1] += "    "
        elif tag in (qn("w:br"), qn("w:cr")):
            lines.append("")
    return lines


def _apply_code_para_styling(p, *, is_first: bool, is_last: bool) -> None:
    pf = p.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pf.line_spacing = 1.0
    pf.space_before = Pt(4 if is_first else 0)
    pf.space_after = Pt(8 if is_last else 0)
    pf.left_indent = Inches(0.25)
    pf.right_indent = Inches(0.25)
    pf.first_line_indent = Inches(0)
    pf.widow_control = True

    pPr = p._p.get_or_add_pPr()
    for tag in ("w:shd", "w:pBdr"):
        old = pPr.find(qn(tag))
        if old is not None:
            pPr.remove(old)

    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        '  <w:top w:val="single" w:sz="4" w:space="6" w:color="D0D7DE"/>'
        '  <w:bottom w:val="single" w:sz="4" w:space="6" w:color="D0D7DE"/>'
        '  <w:left w:val="single" w:sz="4" w:space="8" w:color="D0D7DE"/>'
        '  <w:right w:val="single" w:sz="4" w:space="8" w:color="D0D7DE"/>'
        '  <w:between w:val="none"/>'
        "</w:pBdr>"
    )
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="F6F8FA"/>')
    _insert_in_order(
        pPr, pBdr,
        ("shd", "tabs", "spacing", "ind", "contextualSpacing", "jc", "rPr", "sectPr"),
    )
    _insert_in_order(
        pPr, shd,
        ("tabs", "spacing", "ind", "contextualSpacing", "jc", "rPr", "sectPr"),
    )

    for run in p.runs:
        run.font.name = CODE_FONT
        run.font.size = Pt(9.0)
        run.font.bold = False
        run.font.italic = False
        run.font.color.rgb = RGBColor(31, 35, 40)
        _set_rfonts(run._r, CODE_FONT)
        for t in run._r.findall(qn("w:t")):
            t.set(qn("xml:space"), "preserve")


def _format_code_blocks(doc: Document) -> None:
    """Split any single-paragraph Pandoc code blocks into multi-line paragraphs and style cleanly."""
    for p in list(doc.paragraphs):
        if not _is_code_paragraph(p):
            continue
        lines = _extract_code_lines_from_paragraph(p)
        if len(lines) > 1:
            style_obj = p.style
            for line_text in lines:
                new_p = p.insert_paragraph_before("", style=style_obj)
                r = new_p.add_run(line_text if line_text != "" else " ")
                for t in r._r.findall(qn("w:t")):
                    t.set(qn("xml:space"), "preserve")
            p._element.getparent().remove(p._element)
        else:
            if p.text == "":
                r = p.add_run(" ")
                for t in r._r.findall(qn("w:t")):
                    t.set(qn("xml:space"), "preserve")

    paras = list(doc.paragraphs)
    n = len(paras)
    i = 0
    while i < n:
        if not _is_code_paragraph(paras[i]):
            i += 1
            continue
        start = i
        while i < n and _is_code_paragraph(paras[i]):
            i += 1
        end = i - 1

        if start > 0 and ALGO_TITLE_RE.match(paras[start - 1].text.strip()):
            paras[start - 1].paragraph_format.keep_with_next = True
            paras[start - 1].paragraph_format.space_before = Pt(10)
            paras[start - 1].paragraph_format.space_after = Pt(4)

        for idx in range(start, end + 1):
            _apply_code_para_styling(
                paras[idx],
                is_first=(idx == start),
                is_last=(idx == end),
            )


def _format_headings_and_rules(doc: Document, *, has_front_matter: bool = False) -> None:
    """Style Heading 1-4 cleanly, ensure chapters start on new pages without blank pages, strip bare HR rules."""
    seen_body_h1 = False
    for p in list(doc.paragraphs):
        style_name = (p.style.name if p.style else "") or ""

        # Remove empty markdown horizontal-rule paragraphs (`---`)
        if p.text.strip() == "" and not p._p.findall(f".//{{{W_NS}}}drawing"):
            pPr = p._p.find(qn("w:pPr"))
            if pPr is not None and pPr.find(qn("w:pBdr")) is not None and pPr.find(qn("w:sectPr")) is None:
                if not p._p.findall(f".//{{{W_NS}}}br") and not p._p.findall(f".//{{{W_NS}}}fldChar"):
                    p._element.getparent().remove(p._element)
                    continue

        if style_name == "Heading 1":
            upper_txt = p.text.strip().upper()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(12)
            p.paragraph_format.line_spacing = 1.5

            if has_front_matter and upper_txt.startswith("LIST OF ABBREVIATIONS"):
                # Already preceded by explicit page break after List of Figures
                p.paragraph_format.page_break_before = False
            elif has_front_matter and upper_txt.startswith("CHAPTER 1:"):
                # Already preceded by Next-Page Section Break from Front Matter
                p.paragraph_format.page_break_before = False
                seen_body_h1 = True
            else:
                p.paragraph_format.page_break_before = seen_body_h1
                seen_body_h1 = True

            for r in p.runs:
                r.text = r.text.upper()
                r.font.name = BODY_FONT
                r.font.size = Pt(14)
                r.font.bold = True
                r.font.color.rgb = RGBColor(0, 0, 0)
                _set_rfonts(r._r, BODY_FONT)

        elif style_name in ("Heading 2", "Heading 3", "Heading 4"):
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.line_spacing = 1.5
            for r in p.runs:
                r.font.name = BODY_FONT
                r.font.size = Pt(12)
                r.font.bold = True
                if style_name == "Heading 4":
                    r.font.italic = True
                r.font.color.rgb = RGBColor(0, 0, 0)
                _set_rfonts(r._r, BODY_FONT)


def _rebuild_seq_caption(
    p,
    *,
    prefix: str,
    number_str: str,
    sep: str,
    title: str,
    seq_name: str,
    reset_to_one: bool,
    align: WD_ALIGN_PARAGRAPH,
    size_pt: float,
    title_italic: bool,
    keep_with_next: bool,
    space_before: float,
    space_after: float,
) -> None:
    """Rebuild a Table/Figure caption paragraph with a real Word SEQ field so LOT/LOF auto-populate."""
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)

    p.alignment = align
    pf = p.paragraph_format
    pf.line_spacing = 1.15
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.keep_with_next = keep_with_next
    pf.left_indent = Inches(0)
    pf.first_line_indent = Inches(0)

    r_pre = p.add_run(prefix)
    r_pre.font.name = BODY_FONT
    r_pre.font.size = Pt(size_pt)
    r_pre.font.bold = True
    r_pre.font.color.rgb = RGBColor(0, 0, 0)
    _set_rfonts(r_pre._r, BODY_FONT)

    seq_instr = f"SEQ {seq_name} \\* ARABIC" + (" \\r 1" if reset_to_one else "")
    _append_field_runs(
        p,
        seq_instr,
        cached_text=number_str,
        font_name=BODY_FONT,
        size_pt=size_pt,
        bold=True,
        italic=False,
        color_rgb=RGBColor(0, 0, 0),
        dirty=True,
    )

    r_sep = p.add_run(sep)
    r_sep.font.name = BODY_FONT
    r_sep.font.size = Pt(size_pt)
    r_sep.font.bold = True
    r_sep.font.color.rgb = RGBColor(0, 0, 0)
    _set_rfonts(r_sep._r, BODY_FONT)

    r_title = p.add_run(title)
    r_title.font.name = BODY_FONT
    r_title.font.size = Pt(size_pt)
    r_title.font.bold = not title_italic
    r_title.font.italic = title_italic
    r_title.font.color.rgb = RGBColor(0, 0, 0)
    _set_rfonts(r_title._r, BODY_FONT)


def _format_tables_and_captions(doc: Document) -> None:
    """Auto-fit tables to 6.0 in with clean ZCAS borders, shading, cantSplit, and SEQ Table captions."""
    seen_table_chapters: set[str] = set()

    for p in doc.paragraphs:
        txt = p.text.strip()
        m = TABLE_CAPTION_RE.match(txt)
        if not m:
            continue
        prefix, num_str, sep, title = m.groups()
        reset = prefix not in seen_table_chapters
        seen_table_chapters.add(prefix)
        _rebuild_seq_caption(
            p,
            prefix=prefix,
            number_str=num_str,
            sep=sep,
            title=title,
            seq_name="Table",
            reset_to_one=reset,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            size_pt=10.5,
            title_italic=False,
            keep_with_next=True,
            space_before=10.0,
            space_after=4.0,
        )

    total_dxa = int(round(CONTENT_WIDTH_IN * 1440))  # 8640 dxa = 6.0 in
    for table in doc.tables:
        table.autofit = False
        tblPr = table._tbl.tblPr
        num_cols = len(table.columns)
        is_wide = num_cols >= 9
        cell_font_pt = 8.5 if is_wide else 10.0
        lr_mar = "50" if is_wide else "85"

        for tag in ("w:tblW", "w:tblLayout", "w:tblBorders", "w:tblCellMar", "w:jc"):
            old = tblPr.find(qn(tag))
            if old is not None:
                tblPr.remove(old)

        _insert_in_order(
            tblPr,
            parse_xml(f'<w:tblW {nsdecls("w")} w:w="{total_dxa}" w:type="dxa"/>'),
            ("jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook"),
        )
        _insert_in_order(
            tblPr,
            parse_xml(f'<w:jc {nsdecls("w")} w:val="center"/>'),
            ("tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook"),
        )
        _insert_in_order(
            tblPr,
            parse_xml(
                f'<w:tblBorders {nsdecls("w")}>'
                '  <w:top w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
                '  <w:bottom w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
                '  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
                '  <w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
                "</w:tblBorders>"
            ),
            ("shd", "tblLayout", "tblCellMar", "tblLook"),
        )
        _insert_in_order(
            tblPr,
            parse_xml(f'<w:tblLayout {nsdecls("w")} w:type="fixed"/>'),
            ("tblCellMar", "tblLook"),
        )
        _insert_in_order(
            tblPr,
            parse_xml(
                f'<w:tblCellMar {nsdecls("w")}>'
                '  <w:top w:w="55" w:type="dxa"/>'
                '  <w:bottom w:w="55" w:type="dxa"/>'
                f'  <w:left w:w="{lr_mar}" w:type="dxa"/>'
                f'  <w:right w:w="{lr_mar}" w:type="dxa"/>'
                "</w:tblCellMar>"
            ),
            ("tblLook",),
        )

        col_weights = [1.0] * num_cols
        for c_idx in range(num_cols):
            lengths = []
            for r in table.rows:
                if c_idx < len(r.cells):
                    lengths.append(len(r.cells[c_idx].text.strip()))
            if lengths:
                p75 = sorted(lengths)[int(0.75 * (len(lengths) - 1))]
                hdr_len = lengths[0]
                score = max(hdr_len * 0.9, p75 ** 0.68)
                col_weights[c_idx] = max(score, 5.0 if is_wide else 6.0)
        w_sum = sum(col_weights)
        min_col = 520 if is_wide else max(int(total_dxa * 0.085), 720)
        raw_widths = [max(min_col, int(total_dxa * (wt / w_sum))) for wt in col_weights]
        scale = total_dxa / sum(raw_widths)
        col_widths = [int(round(w * scale)) for w in raw_widths]
        col_widths[-1] += total_dxa - sum(col_widths)

        old_grid = table._tbl.find(qn("w:tblGrid"))
        if old_grid is not None:
            table._tbl.remove(old_grid)
        new_grid = OxmlElement("w:tblGrid")
        for cw in col_widths:
            gc = OxmlElement("w:gridCol")
            gc.set(qn("w:w"), str(cw))
            new_grid.append(gc)
        tblPr.addnext(new_grid)

        for r_idx, row in enumerate(table.rows):
            trPr = row._tr.get_or_add_trPr()
            if trPr.find(qn("w:cantSplit")) is None:
                trPr.append(OxmlElement("w:cantSplit"))
            if r_idx == 0 and trPr.find(qn("w:tblHeader")) is None:
                trPr.append(OxmlElement("w:tblHeader"))

            for c_idx, cell in enumerate(row.cells):
                tcPr = cell._tc.get_or_add_tcPr()
                old_tcW = tcPr.find(qn("w:tcW"))
                if old_tcW is not None:
                    tcPr.remove(old_tcW)
                tcPr.append(parse_xml(f'<w:tcW {nsdecls("w")} w:w="{col_widths[c_idx]}" w:type="dxa"/>'))

                if r_idx == 0:
                    for tag in ("w:tcBorders", "w:shd"):
                        old = tcPr.find(qn(tag))
                        if old is not None:
                            tcPr.remove(old)
                    _insert_in_order(
                        tcPr,
                        parse_xml(
                            f'<w:tcBorders {nsdecls("w")}>'
                            '  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="404040"/>'
                            "</w:tcBorders>"
                        ),
                        ("shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"),
                    )
                    _insert_in_order(
                        tcPr,
                        parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="EAEAEA"/>'),
                        ("noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"),
                    )

                for p in cell.paragraphs:
                    p.paragraph_format.line_spacing = 1.15
                    p.paragraph_format.space_before = Pt(2)
                    p.paragraph_format.space_after = Pt(2)
                    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    for run in p.runs:
                        run.font.name = BODY_FONT
                        run.font.size = Pt(cell_font_pt)
                        run.font.color.rgb = RGBColor(0, 0, 0)
                        if r_idx == 0:
                            run.font.bold = True
                        else:
                            run.font.bold = False
                        _set_rfonts(run._r, BODY_FONT)


def _format_figures_and_captions(doc: Document) -> None:
    """Resize embedded figures cleanly (<= 6.0 in W x 6.8 in H), center with keep_with_next, and style single captions."""
    max_w_emu = int(MAX_FIG_WIDTH_IN * EMU_PER_INCH)
    max_h_emu = int(MAX_FIG_HEIGHT_IN * EMU_PER_INCH)
    seen_fig_chapters: set[str] = set()

    for p in doc.paragraphs:
        drawings = p._p.findall(f".//{{{W_NS}}}drawing")
        if drawings:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.line_spacing = 1.0
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.left_indent = Inches(0)
            p.paragraph_format.first_line_indent = Inches(0)

            for drawing in drawings:
                extent = drawing.find(f".//{{{WP_NS}}}extent")
                if extent is None:
                    continue
                cx = int(extent.get("cx", "0"))
                cy = int(extent.get("cy", "0"))
                if cx <= 0 or cy <= 0:
                    continue

                scale = min(max_w_emu / cx, max_h_emu / cy)
                new_cx = int(round(cx * scale))
                new_cy = int(round(cy * scale))
                extent.set("cx", str(new_cx))
                extent.set("cy", str(new_cy))

                for pic_sppr in drawing.findall(f".//{{{PIC_NS}}}spPr"):
                    a_ext = pic_sppr.find(f".//{{{A_NS}}}ext")
                    if a_ext is not None:
                        a_ext.set("cx", str(new_cx))
                        a_ext.set("cy", str(new_cy))
            continue

        txt = p.text.strip()
        m = FIGURE_CAPTION_RE.match(txt)
        if m:
            prefix, num_str, sep, title = m.groups()
            reset = prefix not in seen_fig_chapters
            seen_fig_chapters.add(prefix)
            _rebuild_seq_caption(
                p,
                prefix=prefix,
                number_str=num_str,
                sep=sep,
                title=title,
                seq_name="Figure",
                reset_to_one=reset,
                align=WD_ALIGN_PARAGRAPH.CENTER,
                size_pt=10.5,
                title_italic=True,
                keep_with_next=False,
                space_before=2.0,
                space_after=10.0,
            )


def _format_references(doc: Document) -> None:
    """Apply 0.4 in hanging indent, left alignment, 1.15 spacing, 4 pt after to every IEEE reference."""
    in_refs = False
    for p in doc.paragraphs:
        txt = p.text.strip()
        style_name = (p.style.name if p.style else "") or ""
        if style_name == "Heading 1":
            in_refs = (txt.upper() == "REFERENCES")
            continue
        if not in_refs or not IEEE_REF_RE.match(txt):
            continue
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf = p.paragraph_format
        pf.left_indent = Inches(0.4)
        pf.first_line_indent = Inches(-0.4)
        pf.line_spacing = 1.15
        pf.space_before = Pt(0)
        pf.space_after = Pt(4)
        for r in p.runs:
            r.font.name = BODY_FONT
            r.font.size = Pt(12.0)
            r.font.color.rgb = RGBColor(0, 0, 0)
            _set_rfonts(r._r, BODY_FONT)


def _enforce_body_typography(doc: Document) -> None:
    """Guarantee black Times New Roman on regular body/list runs (preserving code & math)."""
    for p in doc.paragraphs:
        if _is_code_paragraph(p):
            continue
        style_name = (p.style.name if p.style else "") or ""
        if style_name.startswith("Heading") or IEEE_REF_RE.match(p.text.strip()):
            continue
        for r in p.runs:
            r_style = (r.style.name if r.style else "") or ""
            if r_style in ("Verbatim Char", "VerbatimChar"):
                r.font.name = CODE_FONT
                r.font.size = Pt(10.0)
                r.font.color.rgb = RGBColor(20, 24, 31)
                _set_rfonts(r._r, CODE_FONT)
            elif r.font.name is None:
                r.font.name = BODY_FONT
                _set_rfonts(r._r, BODY_FONT)


def _run_is_bold(run) -> bool:
    if run.font.bold is True:
        return True
    rPr = run._r.find(qn("w:rPr"))
    if rPr is not None:
        b = rPr.find(qn("w:b"))
        if b is not None:
            val = b.get(qn("w:val"))
            if val is None or val.lower() not in ("0", "false", "off"):
                return True
    return False


def _verify_zero_body_bold(doc: Document, label: str) -> None:
    """Programmatic safeguard verifying ZERO bold runs exist in body paragraphs, list items, or table data cells."""
    violations: list[str] = []

    for idx, p in enumerate(doc.paragraphs):
        txt = p.text.strip()
        if not txt:
            continue
        style_name = (p.style.name if p.style else "") or ""
        # Allowed bold elements: Headings 1-4, Table/Figure captions, and explicit Front Matter titles/headings
        if (
            style_name.startswith("Heading")
            or TABLE_CAPTION_RE.match(txt)
            or FIGURE_CAPTION_RE.match(txt)
            or txt in ALLOWED_BOLD_FM_TEXTS
        ):
            continue
        for r in p.runs:
            if r.text.strip() and _run_is_bold(r):
                violations.append(
                    f"Paragraph #{idx} (style={style_name!r}): bold run {r.text.strip()[:60]!r} in {txt[:90]!r}"
                )

    for t_idx, table in enumerate(doc.tables):
        for r_idx, row in enumerate(table.rows):
            if r_idx == 0:
                continue  # Header row bold is standard ZCAS table formatting
            for c_idx, cell in enumerate(row.cells):
                for p in cell.paragraphs:
                    for r in p.runs:
                        if r.text.strip() and _run_is_bold(r):
                            violations.append(
                                f"Table #{t_idx + 1} row {r_idx + 1} col {c_idx + 1}: bold run {r.text.strip()[:50]!r}"
                            )

    if violations:
        details = "\n  - ".join(violations[:15])
        raise RuntimeError(
            f"ZERO-BOLD SAFEGUARD FAILED for {label}: found {len(violations)} bold run(s) "
            f"inside body/list/table-data text:\n  - {details}"
        )


def _configure_sections_and_page_numbers(doc: Document, *, has_front_matter: bool) -> None:
    """Configure A4 margins and page numbering for front matter (Roman) and body (Arabic)."""
    for section in doc.sections:
        _configure_section_page(section)

    if has_front_matter and len(doc.sections) >= 2:
        fm_sec = doc.sections[0]
        body_sec = doc.sections[1]

        # Front matter: outer cover unnumbered, inner title..abbreviations lowercase Roman numerals
        fm_sec.different_first_page_header_footer = True
        _clear_footer(fm_sec.first_page_footer)
        _set_footer_page_number(fm_sec.footer)
        _set_section_pg_num_type(fm_sec, fmt="lowerRoman", start=1)

        # Body (Chapters 1-5 + References + Appendices): Arabic 1, 2, 3... starting on Page 1 of Chapter 1
        body_sec.different_first_page_header_footer = False
        body_sec.footer.is_linked_to_previous = False
        body_sec.header.is_linked_to_previous = False
        _set_footer_page_number(body_sec.footer)
        _set_section_pg_num_type(body_sec, fmt="decimal", start=1)
    else:
        for section in doc.sections:
            section.different_first_page_header_footer = False
            _set_footer_page_number(section.footer)
            _set_section_pg_num_type(section, fmt="decimal", start=1)


def post_process_docx(docx_path: Path, *, add_front_matter: bool = False) -> None:
    doc = Document(docx_path)

    has_fm = False
    if add_front_matter:
        has_fm = _insert_zcas_front_matter(doc)

    _format_headings_and_rules(doc, has_front_matter=has_fm)
    _format_code_blocks(doc)
    _format_tables_and_captions(doc)
    _format_figures_and_captions(doc)
    _format_references(doc)
    _enforce_body_typography(doc)
    _configure_sections_and_page_numbers(doc, has_front_matter=has_fm)
    _enable_update_fields_on_open(doc)
    _verify_zero_body_bold(doc, label=docx_path.name)

    doc.save(docx_path)


CODEBLOCK_LUA_FILTER = (
    'function CodeBlock(el)\n'
    '  return pandoc.Div({el}, pandoc.Attr("", {}, {["custom-style"] = "Source Code"}))\n'
    'end\n'
)


def run_pandoc(
    md_path: Path,
    out_docx: Path,
    ref_path: Path,
    pandoc_bin: str,
    lua_filter_path: Path,
    *,
    add_front_matter: bool = False,
) -> None:
    cmd = [
        pandoc_bin,
        str(md_path),
        "-o",
        str(out_docx),
        f"--from={PANDOC_FROM}",
        "--syntax-highlighting=none",
        f"--lua-filter={lua_filter_path}",
        f"--reference-doc={ref_path}",
        f"--resource-path=.;{ROOT};{CHAPTERS_DIR};{ROOT / 'figures'};{ROOT / 'experiments' / 'universe_ablation' / 'figures'}",
    ]
    subprocess.run(cmd, check=True, cwd=str(ROOT))
    post_process_docx(out_docx, add_front_matter=add_front_matter)


def main() -> None:
    pandoc_bin = find_pandoc()

    required_files = [ABBREV_MD, *(md for md, _ in CHAPTER_SPECS)]
    missing = [str(md) for md in required_files if not md.is_file()]
    if missing:
        sys.exit(
            "ERROR: Missing required Markdown files:\n  - "
            + "\n  - ".join(missing)
        )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    build_zcas_reference_doc(REF_DOC, pandoc_bin)
    print(f"Built ZCAS Word template: {REF_DOC.name} (using {pandoc_bin})")

    with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False, encoding="utf-8") as lf:
        lf.write(CODEBLOCK_LUA_FILTER)
        lua_filter_path = Path(lf.name)

    try:
        # 1. Export each individual chapter / references / appendices / abbreviations file
        individual_specs = [(ABBREV_MD, "Abbreviations_Definitions_ZCAS.docx"), *CHAPTER_SPECS]
        for md_path, out_name in individual_specs:
            out_path = OUT_DIR / out_name
            run_pandoc(md_path, out_path, REF_DOC, pandoc_bin, lua_filter_path, add_front_matter=False)
            print(f"Exported: {out_path.relative_to(ROOT)} [zero-bold verified]")

        # 2. Export combined ZCAS dissertation:
        #    Front Matter (Outer Cover..LOF + Abbreviations/Definitions)
        #    -> Next-Page Section Break (Arabic Page 1)
        #    -> Chapters 1-5 + References + Appendices A-B
        abbrev_md = ABBREV_MD.read_text(encoding="utf-8").strip()
        front_matter_prefix = (
            f"{FRONT_MATTER_ANCHOR}\n\n"
            f"{abbrev_md}\n\n"
            "```{=openxml}\n"
            '<w:p><w:pPr><w:sectPr><w:type w:val="nextPage"/></w:sectPr></w:pPr></w:p>\n'
            "```\n\n"
        )
        body_md = "\n\n".join(md.read_text(encoding="utf-8").strip() for md, _ in CHAPTER_SPECS)
        combined_md = front_matter_prefix + body_md + "\n"

        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as tmp:
            tmp.write(combined_md)
            tmp_path = Path(tmp.name)

        try:
            combined_out = OUT_DIR / COMBINED_OUT_NAME
            try:
                run_pandoc(tmp_path, combined_out, REF_DOC, pandoc_bin, lua_filter_path, add_front_matter=True)
                print(f"Exported combined dissertation: {combined_out.relative_to(ROOT)} [zero-bold verified]")
            except (PermissionError, subprocess.CalledProcessError) as exc:
                fallback_out = OUT_DIR / COMBINED_OUT_NAME.replace(".docx", "_updated.docx")
                run_pandoc(tmp_path, fallback_out, REF_DOC, pandoc_bin, lua_filter_path, add_front_matter=True)
                print(
                    f"Notice: {combined_out.name} is open/locked ({exc}); "
                    f"exported combined dissertation to {fallback_out.relative_to(ROOT)} [zero-bold verified]"
                )
        finally:
            tmp_path.unlink(missing_ok=True)
    finally:
        lua_filter_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
