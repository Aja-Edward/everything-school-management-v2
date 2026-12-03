"""
Fit a term report to one A4 page.

The compact term reports (Nursery standard, Primary, JSS, SSS) were laid out
for a long subject list: Kebi's 12 subjects fill the page, God's Treasure's 9
left the bottom third blank. Here the report is drawn once and measured; if
there is room left, it is drawn again with taller rows, larger table text and
wider gaps between blocks until it reaches the bottom of the page. If it runs
onto a second page, it is drawn tighter instead.

The spacing is one number, `airiness`: 0 is about the templates' own
spacing, 1 is generous, negative is tighter than the templates. Other
reports (the developmental Nursery report, session reports) are drawn as
they are.
"""
import logging

from weasyprint import HTML

logger = logging.getLogger(__name__)

# Only the compact term reports have these blocks.
COMPACT_MARKER = 'class="traits-row'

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


def _with_spacing(html, airiness):
    css = spacing_css(airiness)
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
    if COMPACT_MARKER not in html:
        return natural

    try:
        def draw(airiness):
            doc = HTML(string=_with_spacing(html, airiness), base_url=base_url).render()
            return (doc,) + _measure(doc)

        pages, spare = _measure(natural)

        if pages > 1:
            # Too long: tighten until it fits, else leave it as it was.
            for airiness in (-0.5, -1.0):
                doc, pages, _ = draw(airiness)
                if pages == 1:
                    return doc
            return natural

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
