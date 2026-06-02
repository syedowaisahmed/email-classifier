import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

from fpdf import FPDF, XPos, YPos

from shah_cli.storage.database import (
    ClassificationRecord,
    EmailRecord,
    get_all_classifications,
    get_all_emails,
)

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
WHITE      = (255, 255, 255)
BLACK      = (30,  30,  30)
LIGHT_GREY = (245, 245, 245)
MID_GREY   = (180, 180, 180)
DARK_GREY  = (90,  90,  90)

URGENT_COL  = (220,  50,  50)
HIGH_COL    = (230, 140,   0)
MEDIUM_COL  = (30,  130, 200)
LOW_COL     = (140, 140, 140)

ACTIONABLE_COL  = (40,  167,  69)
IMPORTANT_COL   = (155,  89, 182)
INVITATION_COL  = (52,  152, 219)
INFO_COL        = (149, 165, 166)

_RANK_COLOUR: dict[str, tuple] = {
    "urgent": URGENT_COL,
    "high":   HIGH_COL,
    "medium": MEDIUM_COL,
    "low":    LOW_COL,
}
_CATEGORY_COLOUR: dict[str, tuple] = {
    "actionable": ACTIONABLE_COL,
    "important":  IMPORTANT_COL,
    "invitation": INVITATION_COL,
    "info_only":  INFO_COL,
}


def _rank_badge_colour(rank: str) -> tuple:
    return _RANK_COLOUR.get(rank, LOW_COL)


def _category_badge_colour(category: str) -> tuple:
    return _CATEGORY_COLOUR.get(category, INFO_COL)


def _safe(text: str) -> str:
    """Normalise text to latin-1 safe characters for fpdf2 core fonts."""
    _REPLACEMENTS = {
        "—": "-",   # em dash
        "–": "-",   # en dash
        "‒": "-",   # figure dash
        "‘": "'",   # left single quote
        "’": "'",   # right single quote
        "“": '"',   # left double quote
        "”": '"',   # right double quote
        "…": "...", # horizontal ellipsis
        "•": "*",   # bullet
        "·": ".",   # middle dot
        " ": " ",   # non-breaking space
        "​": "",    # zero-width space
        "­": "",    # soft hyphen
    }
    text = unicodedata.normalize("NFKD", text)
    for char, replacement in _REPLACEMENTS.items():
        text = text.replace(char, replacement)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _fit(pdf: FPDF, text: str, max_w: float) -> str:
    """Truncate text so it renders within max_w mm at the current font.

    Uses fpdf2's actual string-width measurement, so it's accurate
    regardless of font size or character mix.
    """
    if not text:
        return ""
    safe = _safe(text)
    if pdf.get_string_width(safe) <= max_w:
        return safe
    ellipsis = "..."
    ew = pdf.get_string_width(ellipsis)
    while safe and pdf.get_string_width(safe) + ew > max_w:
        safe = safe[:-1]
    return (safe + ellipsis) if safe else ""


# ---------------------------------------------------------------------------
# PDF class
# ---------------------------------------------------------------------------

class ShahReport(FPDF):
    """Custom FPDF subclass with header and footer on every page."""

    def __init__(self, generated_at: datetime, report_id: str):
        super().__init__(orientation="L", unit="mm", format="A4")
        self.generated_at = generated_at
        self.report_id = report_id
        self.set_margins(12, 12, 12)
        # Disable auto page break — we manage page breaks manually so rows
        # never get split across pages by an unexpected automatic trigger.
        self.set_auto_page_break(auto=False)

    def normalize_text(self, text: str) -> str:
        return super().normalize_text(_safe(text))

    def header(self):
        self.set_font("Helvetica", "B", 9)
        self.set_text_color(*DARK_GREY)
        self.cell(0, 6, "shah-cli | Email Intelligence Report", align="L",
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(*MID_GREY)
        self.line(self.l_margin, self.get_y(),
                  self.w - self.r_margin, self.get_y())
        self.ln(2)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "", 7)
        self.set_text_color(*MID_GREY)
        self.cell(0, 5,
                  f"Generated {self.generated_at.strftime('%Y-%m-%d %H:%M')}  |  "
                  f"ID {self.report_id}  |  Page {self.page_no()}",
                  align="C")

    def section_title(self, title: str):
        self.set_fill_color(52, 152, 219)
        self.rect(self.l_margin, self.get_y(), 2, 7, "F")
        self.set_x(self.l_margin + 4)
        self.set_font("Helvetica", "B", 12)
        self.set_text_color(*BLACK)
        self.cell(0, 7, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)

    def badge(self, text: str, colour: tuple, width: float = 22):
        self.set_fill_color(*colour)
        self.set_text_color(*WHITE)
        self.set_font("Helvetica", "B", 7)
        self.cell(width, 5, text.upper(), align="C", fill=True,
                  new_x=XPos.RIGHT, new_y=YPos.TOP)
        self.set_text_color(*BLACK)

    def kpi_block(self, label: str, value: str, colour: tuple):
        self.set_fill_color(*colour)
        self.set_text_color(*WHITE)
        self.set_font("Helvetica", "B", 18)
        self.cell(38, 10, value, align="C", fill=True,
                  new_x=XPos.RIGHT, new_y=YPos.TOP)
        self.set_fill_color(240, 240, 240)
        self.set_text_color(*DARK_GREY)
        self.set_font("Helvetica", "", 8)
        self.cell(38, 10, label, align="C", fill=True,
                  new_x=XPos.RIGHT, new_y=YPos.TOP)

    def page_bottom(self) -> float:
        """Y coordinate of the last usable line before the footer margin."""
        return self.h - self.b_margin - 14   # 14mm footer zone


# ---------------------------------------------------------------------------
# Report builder
# ---------------------------------------------------------------------------

def _cover_page(pdf: ShahReport, total: int, generated_at: datetime,
                report_id: str, by_cat: dict, by_rank: dict):
    pdf.add_page()

    pdf.ln(8)
    pdf.set_font("Helvetica", "B", 28)
    pdf.set_text_color(30, 100, 180)
    pdf.cell(0, 12, "shah-cli", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", "", 14)
    pdf.set_text_color(*DARK_GREY)
    pdf.cell(0, 8, "Email Intelligence Report", align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*MID_GREY)
    pdf.cell(0, 6,
             f"Generated: {generated_at.strftime('%A, %B %d %Y at %H:%M')}   |   "
             f"Report ID: {report_id}   |   Total emails: {total}",
             align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(8)

    pdf.set_draw_color(*MID_GREY)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(8)

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(*BLACK)
    pdf.cell(0, 6, "Breakdown by Category", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    categories = [
        ("Actionable",  by_cat.get("actionable", 0), ACTIONABLE_COL),
        ("Important",   by_cat.get("important",  0), IMPORTANT_COL),
        ("Invitation",  by_cat.get("invitation", 0), INVITATION_COL),
        ("Info Only",   by_cat.get("info_only",  0), INFO_COL),
    ]
    for label, value, colour in categories:
        pdf.kpi_block(label, str(value), colour)
        pdf.set_x(pdf.get_x() + 4)
    pdf.ln(14)

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(*BLACK)
    pdf.cell(0, 6, "Breakdown by Priority", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    ranks = [
        ("Urgent", by_rank.get("urgent", 0), URGENT_COL),
        ("High",   by_rank.get("high",   0), HIGH_COL),
        ("Medium", by_rank.get("medium", 0), MEDIUM_COL),
        ("Low",    by_rank.get("low",    0), LOW_COL),
    ]
    for label, value, colour in ranks:
        pdf.kpi_block(label, str(value), colour)
        pdf.set_x(pdf.get_x() + 4)
    pdf.ln(14)


# ---------------------------------------------------------------------------
# Shared column layout (landscape A4 usable ~273mm)
# ---------------------------------------------------------------------------
_COL_RANK  = 22
_COL_SCORE = 14
_COL_CAT   = 28
_COL_FROM  = 50
_COL_SUBJ  = 70
_COL_REST  = 273 - _COL_RANK - _COL_SCORE - _COL_CAT - _COL_FROM - _COL_SUBJ
_ROW_H     = 7


def _draw_table_header(pdf: ShahReport):
    """Render the dark header bar for the email table."""
    pdf.set_fill_color(52, 73, 94)
    pdf.set_text_color(*WHITE)
    pdf.set_font("Helvetica", "B", 8)
    pdf.cell(_COL_RANK,  _ROW_H, "RANK",              fill=True, align="C")
    pdf.cell(_COL_SCORE, _ROW_H, "SCORE",             fill=True, align="C")
    pdf.cell(_COL_CAT,   _ROW_H, "CATEGORY",          fill=True, align="C")
    pdf.cell(_COL_FROM,  _ROW_H, "FROM",              fill=True)
    pdf.cell(_COL_SUBJ,  _ROW_H, "SUBJECT",           fill=True)
    pdf.cell(_COL_REST,  _ROW_H, "SUMMARY / ACTIONS", fill=True,
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _emails_table(pdf: ShahReport, title: str,
                  classifications: list[ClassificationRecord],
                  email_index: dict[str, EmailRecord],
                  include_actions: bool = True):
    """Render a full email table section onto the PDF.

    Each row is rendered atomically: we check remaining page space
    before drawing so no row is ever split across a page boundary.
    """
    if not classifications:
        return

    pdf.add_page()
    pdf.section_title(title)
    _draw_table_header(pdf)

    pdf.set_font("Helvetica", "", 7)

    for i, c in enumerate(classifications):
        # ---- page-break guard: ensure the full row fits ----
        if pdf.get_y() + _ROW_H > pdf.page_bottom():
            pdf.add_page()
            _draw_table_header(pdf)
            pdf.set_font("Helvetica", "", 7)

        email = email_index.get(c.email_id)
        row_y = pdf.get_y()

        # Measure & fit text to column widths at the current font
        pdf.set_font("Helvetica", "", 7)
        sender  = _fit(pdf, email.sender  if email else c.email_id, _COL_FROM - 2)
        subject = _fit(pdf, email.subject if email else "-",         _COL_SUBJ - 2)

        if c.summary:
            detail = _fit(pdf, c.summary, _COL_REST - 2)
        elif include_actions and c.actions:
            first_action = c.actions.split("\n")[0]
            detail = _fit(pdf, first_action, _COL_REST - 2)
        else:
            detail = ""

        fill_colour = LIGHT_GREY if i % 2 == 0 else WHITE
        pdf.set_fill_color(*fill_colour)
        pdf.set_text_color(*BLACK)

        # --- Rank badge cell ---
        pdf.set_fill_color(*fill_colour)
        pdf.cell(_COL_RANK, _ROW_H, "", fill=True)
        pdf.set_xy(pdf.l_margin + 2, row_y + 1)
        pdf.badge(c.rank, _rank_badge_colour(c.rank), width=_COL_RANK - 4)
        pdf.set_xy(pdf.l_margin + _COL_RANK, row_y)

        # --- Score ---
        pdf.set_fill_color(*fill_colour)
        pdf.set_font("Helvetica", "B", 8)
        pdf.cell(_COL_SCORE, _ROW_H, str(c.score), fill=True, align="C")

        # --- Category badge ---
        pdf.set_fill_color(*fill_colour)
        pdf.cell(_COL_CAT, _ROW_H, "", fill=True)
        cat_badge_x = pdf.l_margin + _COL_RANK + _COL_SCORE + 2
        pdf.set_xy(cat_badge_x, row_y + 1)
        cat_label = c.category.replace("_", " ")
        pdf.badge(cat_label, _category_badge_colour(c.category), width=_COL_CAT - 4)
        pdf.set_xy(pdf.l_margin + _COL_RANK + _COL_SCORE + _COL_CAT, row_y)

        # --- From / Subject / Detail (all single-line, pre-fitted) ---
        pdf.set_font("Helvetica", "", 7)
        pdf.set_fill_color(*fill_colour)
        pdf.cell(_COL_FROM, _ROW_H, sender,  fill=True)
        pdf.cell(_COL_SUBJ, _ROW_H, subject, fill=True)
        pdf.cell(_COL_REST, _ROW_H, detail,  fill=True,
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(4)


def _actionable_detail_section(pdf: ShahReport,
                                classifications: list[ClassificationRecord],
                                email_index: dict[str, EmailRecord]):
    """Dedicated section with full action items for actionable emails.

    Before rendering each email block, we check whether the remaining
    page space is sufficient. If not, a new page is started so the
    block header and at least its summary are never orphaned.
    """
    actionable = [c for c in classifications if c.category == "actionable"]
    if not actionable:
        return

    pdf.add_page()
    pdf.section_title("Actionable Emails - Full Detail")

    for c in actionable:
        email   = email_index.get(c.email_id)
        subject = _safe(email.subject if email else c.email_id)
        sender  = _safe(email.sender  if email else "")

        actions = [a for a in c.actions.split("\n") if a.strip()] if c.actions else []

        # Estimate block height: header(8) + summary(5) + actions + spacing(3)
        block_h = 8 + (5 if c.summary else 0) + len(actions) * 5 + 3
        # Keep estimates reasonable — cap at one page worth
        block_h = min(block_h, 60)

        # Start a new page if the block won't fit
        min_space = 24   # at minimum we want header + summary on same page
        if pdf.get_y() + min(block_h, min_space) > pdf.page_bottom():
            pdf.add_page()
            pdf.section_title("Actionable Emails - Full Detail (continued)")

        # --- Email header strip ---
        pdf.set_fill_color(240, 248, 255)
        pdf.set_draw_color(*MID_GREY)
        strip_y = pdf.get_y()
        pdf.rect(pdf.l_margin, strip_y, 273, 8, "FD")
        pdf.set_xy(pdf.l_margin + 2, strip_y)

        pdf.badge(c.rank, _rank_badge_colour(c.rank), width=20)

        pdf.set_font("Helvetica", "B", 8)
        pdf.set_text_color(*BLACK)
        subj_fitted = _fit(pdf, subject, 110)
        pdf.cell(114, 8, subj_fitted)

        pdf.set_font("Helvetica", "", 8)
        pdf.set_text_color(*DARK_GREY)
        from_fitted = _fit(pdf, f"From: {sender}  |  Score: {c.score}", 130)
        pdf.cell(0, 8, from_fitted, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        # --- Summary (single line, fitted to usable width) ---
        if c.summary:
            pdf.set_font("Helvetica", "I", 7)
            pdf.set_text_color(*DARK_GREY)
            pdf.set_x(pdf.l_margin + 4)
            summary_fitted = _fit(pdf, c.summary, 265)
            pdf.cell(0, 5, summary_fitted, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        # --- Action items ---
        if actions:
            pdf.set_font("Helvetica", "", 7)
            pdf.set_text_color(*BLACK)
            for item in actions:
                # Page-break guard inside the action list
                if pdf.get_y() + 5 > pdf.page_bottom():
                    pdf.add_page()
                    pdf.section_title("Actionable Emails - Full Detail (continued)")
                pdf.set_x(pdf.l_margin + 6)
                pdf.cell(4, 5, chr(149))
                item_fitted = _fit(pdf, item, 257)
                pdf.cell(0, 5, item_fitted, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        pdf.ln(3)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_pdf(output_dir: str = ".") -> str:
    """Generate a comprehensive PDF report of all classified emails.

    Filename: shah-cli-report-YYYY-MM-DD-HHMMSS-<8-char-uuid>.pdf
    Returns the full path to the generated file.
    """
    generated_at = datetime.now()
    report_id    = uuid.uuid4().hex[:8].upper()
    timestamp    = generated_at.strftime("%Y-%m-%d-%H%M%S")
    filename     = f"shah-cli-report-{timestamp}-{report_id}.pdf"
    output_path  = Path(output_dir) / filename

    classifications = get_all_classifications(limit=500)
    email_index     = {e.id: e for e in get_all_emails(limit=500)}

    by_cat:  dict[str, int] = {}
    by_rank: dict[str, int] = {}
    for c in classifications:
        by_cat[c.category] = by_cat.get(c.category, 0) + 1
        by_rank[c.rank]    = by_rank.get(c.rank, 0) + 1

    pdf = ShahReport(generated_at=generated_at, report_id=report_id)
    pdf.set_title(f"shah-cli Email Report {timestamp}")
    pdf.set_author("shah-cli")

    _cover_page(pdf, len(classifications), generated_at, report_id,
                by_cat, by_rank)

    _emails_table(pdf, "All Emails - Ranked by Priority",
                  classifications, email_index)

    _emails_table(pdf, "Actionable Emails",
                  [c for c in classifications if c.category == "actionable"],
                  email_index, include_actions=True)

    _emails_table(pdf, "Important Emails",
                  [c for c in classifications if c.category == "important"],
                  email_index, include_actions=False)

    _actionable_detail_section(pdf, classifications, email_index)

    pdf.output(str(output_path))
    return str(output_path)
