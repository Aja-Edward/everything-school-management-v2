"""
Fit a term report to one A4 page.

The compact term reports (Nursery standard, Primary, JSS, SSS) were laid out
for a long subject list: Kebi's 12 subjects fill the page, God's Treasure's 9
left the bottom third blank. Here the report is drawn once and measured; if
there is room left, it is drawn again with taller rows, larger table text and
wider gaps between blocks until it reaches the bottom of the page. If it runs
onto a second page, it is drawn tighter instead.

The spacing is one number, `airiness`: 0 is about the templates' own
spacing, 1 is generous, negative is tighter than the templates. The
developmental Nursery report keeps its own design and is fitted the same
way through its own blocks. Session reports are drawn as they are.
"""
import logging

from weasyprint import HTML

logger = logging.getLogger(__name__)

# Only the compact term reports have these blocks.
COMPACT_MARKER = 'class="traits-row'
# The developmental Nursery report (nursery_term_report.html).
DEVELOPMENTAL_MARKER = 'class="dev-box'

# Leave this much (CSS px) clear above the page's bottom margin.
BOTTOM_SLACK = 6
# Not worth a second drawing for less than this.
MIN_SPARE = 18
MAX_AIRINESS = 1.6


def _scale(airiness, base, up, down=None):
    """base at 0, base + up at 1, base - down at -1."""
    if airiness >= 0:
        return base + up * airiness
    return max(base + (down if down is not None else up) * airiness, 0)


def spacing_css(airiness):
    a = airiness

    def px(base, up, down=None):
        return f"{_scale(a, base, up, down):.2f}px"

    def pt(base, up, down=None):
        return f"{_scale(a, base, up, down):.2f}pt"

    return f"""
<style id="fit-to-page">
.table-wrapper table {{ font-size: {pt(7.2, 1.6, 0.8)}; }}
.table-wrapper th, .table-wrapper td {{
    padding-top: {px(2, 5, 2)}; padding-bottom: {px(2, 5, 2)}; line-height: 1.15;
}}
.section-title {{ margin-top: {px(6, 8, 4)}; margin-bottom: {px(4, 4, 3)}; }}
.table-wrapper {{ margin-bottom: {px(4, 6, 3)}; }}
.student-info {{ margin-top: {px(6, 6, 4)}; margin-bottom: {px(6, 6, 4)}; }}
.header {{ margin-bottom: {px(5, 4, 3)}; }}
.traits-row, .summary-attendance-row, .remarks-row {{
    margin-top: {px(6, 8, 4)}; margin-bottom: {px(6, 8, 4)};
}}
.trait-table th, .trait-table td {{ padding-top: {px(1.5, 2.5, 1.2)}; padding-bottom: {px(1.5, 2.5, 1.2)}; }}
.summary-box {{ padding-top: {px(5, 4, 3)}; padding-bottom: {px(5, 4, 3)}; }}
.summary-item {{ padding-top: {px(1, 2, 1)}; padding-bottom: {px(1, 2, 1)}; }}
.remark-text {{ min-height: {px(17, 18, 9)}; }}
</style>
"""


def developmental_spacing_css(airiness):
    """
    The same idea for the developmental Nursery report; 0 is its own spacing.
    Gaps stop shrinking at -1; from -1 to -2 the text gets a little smaller
    instead, for a long report with long teacher comments.
    """
    a = max(airiness, -1)
    small = min(max(-airiness - 1, 0), 1)

    def px(base, up, down=None):
        return f"{_scale(a, base, up, down):.2f}px"

    def font(base, smallest):
        return f"{base - (base - smallest) * small:.2f}px"

    return f"""
<style id="fit-to-page">
table {{ font-size: {font(8, 7)}; }}
th {{ font-size: {font(7.5, 6.6)}; }}
.dev-box table, .hw-box table {{ font-size: {font(7.5, 6.6)}; }}
.trait-grid th, .trait-grid td {{ font-size: {font(8, 6.8)}; }}
.summary-row {{ font-size: {font(8, 7)}; }}
.remark-text {{ font-size: {font(7.5, 6.8)}; line-height: {1.5 - 0.15 * small:.2f}; }}
table {{ margin-bottom: {px(10, 6, 7)}; }}
th {{ padding-top: {px(5, 3, 3.5)}; padding-bottom: {px(5, 3, 3.5)}; }}
td {{ padding-top: {px(5, 4, 3.5)}; padding-bottom: {px(5, 4, 3.5)}; }}
.dev-box td {{ padding-top: {px(4, 3, 3)}; padding-bottom: {px(4, 3, 3)}; }}
.trait-grid th, .trait-grid td {{ padding-top: {px(3, 3, 2.2)}; padding-bottom: {px(3, 3, 2.2)}; }}
.hw-box th {{ padding-top: {px(3, 2, 2)}; padding-bottom: {px(3, 2, 2)}; }}
.hw-box td {{ padding-top: {px(4, 3, 3)}; padding-bottom: {px(4, 3, 3)}; }}
.header {{ margin-bottom: {px(12, 4, 8)}; padding-bottom: {px(10, 2, 6)}; }}
.report-banner {{ margin-top: {px(8, 4, 5)}; margin-bottom: {px(12, 4, 3)}; }}
.session-info {{ margin-bottom: {px(10, 4, 6)}; }}
.student-grid {{ margin-bottom: {px(10, 4, 6)}; row-gap: {px(6, 2, 3)}; }}
.section-header {{ margin-top: {px(10, 6, 6)}; margin-bottom: {px(6, 4, 4)}; }}
.two-col {{ margin-bottom: {px(10, 6, 6)}; }}
.summary-row {{ padding-top: {px(3, 2, 2)}; padding-bottom: {px(3, 2, 2)}; }}
.attendance-box {{ margin-bottom: {px(10, 6, 6)}; padding-top: {px(6, 3, 3)}; padding-bottom: {px(6, 3, 3)}; }}
.hw-box {{ margin-bottom: {px(10, 6, 6)}; }}
.remarks-section {{ margin-top: {px(12, 6, 8)}; }}
.remark-text {{ min-height: {px(45, 20, 25)}; }}
.footer {{ margin-top: {px(10, 6, 6)}; }}
</style>
"""


# How far each kind of report may be tightened when it runs onto a second page.
TIGHTEN_STEPS = {
    spacing_css: (-0.5, -1.0),
    developmental_spacing_css: (-0.5, -1.0, -1.5, -2.0),
}


def _spacing_for(html):
    """The spacing rules for this kind of report, or None if it isn't fitted."""
    if COMPACT_MARKER in html:
        return spacing_css
    if DEVELOPMENTAL_MARKER in html:
        return developmental_spacing_css
    return None


def _with_spacing(html, airiness, spacing=spacing_css):
    css = spacing(airiness)
    if "</head>" in html:
        return html.replace("</head>", css + "</head>", 1)
    return css + html


def _footer_bottom(page):
    """Bottom (CSS px) of the report's footer on this page, or None."""
    bottom = None
    for child in page._page_box.descendants():
        element = getattr(child, "element", None)
        if element is None or "footer" not in (element.get("class") or "").split():
            continue
        if hasattr(child, "margin_height"):
            bottom = max(bottom or 0, child.position_y + child.margin_height())
    return bottom


def _measure(document):
    """
    (pages, spare): CSS px between the report's footer and the bottom margin
    of the first page; negative by about as much as runs onto later pages.
    The footer is the last block of every compact report; the watermark,
    fixed to the whole page, is not counted.
    """
    pages = document.pages
    first = pages[0]
    box = first._page_box
    top, bottom_limit = box.margin_top, first.height - box.margin_bottom
    for number, page in enumerate(pages):
        footer = _footer_bottom(page)
        if footer is not None:
            overflow = number * (bottom_limit - top)
            return len(pages), bottom_limit - footer - overflow
    return len(pages), 0


def fit(html, base_url=None):
    """The report laid out (a WeasyPrint Document), filling one page where it can."""
    natural = HTML(string=html, base_url=base_url).render()
    spacing = _spacing_for(html)
    if spacing is None:
        return natural

    try:
        def draw(airiness):
            doc = HTML(string=_with_spacing(html, airiness, spacing), base_url=base_url).render()
            return (doc,) + _measure(doc)

        pages, spare = _measure(natural)

        if pages > 1:
            # Too long: tighten until it fits, else leave it as it was.
            for airiness in TIGHTEN_STEPS[spacing]:
                doc, pages, tight_spare = draw(airiness)
                if pages == 1:
                    break
            else:
                return natural
            # Tighten only as much as it needs: the step that fits usually
            # leaves a gap at the bottom, so ease back toward the template's
            # own spacing by what that gap is worth.
            per_step = (tight_spare - spare) / -airiness
            if tight_spare > MIN_SPARE and per_step > 0:
                eased = min(airiness + (tight_spare - BOTTOM_SLACK) / per_step, 0)
                eased_doc, eased_pages, eased_spare = draw(eased)
                if eased_pages == 1 and eased_spare >= 0:
                    return eased_doc
            return doc

        if spare < MIN_SPARE:
            return natural

        # Two drawings show how much each step of spacing adds; the third
        # lands on the bottom of the page.
        base_doc, base_pages, base_spare = draw(0)
        if base_pages > 1 or base_spare < BOTTOM_SLACK:
            return natural
        _, _, wide_spare = draw(1)
        per_step = base_spare - wide_spare
        if per_step <= 0:
            return natural
        airiness = min((base_spare - BOTTOM_SLACK) / per_step, MAX_AIRINESS)

        for _ in range(2):
            doc, pages, spare = draw(airiness)
            if pages == 1 and spare >= 0:
                return doc
            # Overshot: step back by what the overshoot says, and a little.
            airiness = max(airiness - (BOTTOM_SLACK - spare) / per_step - 0.05, 0)
        return base_doc
    except Exception:
        logger.exception("Could not fit the report to the page; drawing it as it is")
        return natural


def render_fitted(html, base_url=None):
    """The report as PDF bytes, filling one page where it can."""
    return fit(html, base_url=base_url).write_pdf()
