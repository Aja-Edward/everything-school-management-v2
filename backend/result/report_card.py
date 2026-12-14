"""
A school's own wording and choices for its printed report cards.

TenantSettings.report_card holds only what the school changed:

    {"labels": {"section": "Arm", ...}, "hide": ["age", "col_ca", ...]}

Each template keeps its own wording as the fallback
(``{{ rc.label.section|default:"SECTION" }}``), so a school that changes
nothing prints exactly what it always did, and one school's wording never
reaches another's reports.
"""
import re

# key -> (group, default wording, may the school hide it?)
# The defaults are what the Primary/JSS/SSS reports print; a template whose
# own wording differs (Nursery's "ADMISSION NO") keeps its own as fallback.
FIELDS = {
    # Pupil details at the top of the report.
    "name": ("header", "NAME", False),
    "adm_no": ("header", "ADM NO", True),
    "age": ("header", "AGE", True),
    "class": ("header", "CLASS", False),
    "section": ("header", "SECTION", True),
    "stream": ("header", "STREAM", True),
    "no_in_class": ("header", "NO. IN CLASS", True),
    # Shown or hidden by "Show position on result".
    "position": ("header", "POSITION", False),
    "next_term": ("header", "NEXT TERM", True),
    # The pupil's photo beside the school name, when the pupil has one.
    "student_photo": ("photo", "Student photo", True),
    # Results table headings.
    "col_subject": ("column", "SUBJECT", False),
    "col_ca_group": ("column", "CONTINUOUS ASSESSMENT", False),
    "col_ca": ("column", "CA", True),
    "col_total": ("column", "TOTAL", True),
    # Shown or hidden by "Show subject highest/lowest".
    "col_max": ("column", "MAX", False),
    "col_min": ("column", "MIN", False),
    "col_position": ("column", "POS", True),
    "col_grade": ("column", "GRD", True),
    "col_remark": ("column", "REMARK", True),
    # Block headings.
    "academic_performance": ("title", "Academic Performance", False),
    "affective_domain": ("title", "Affective Domain", False),
    "psychomotor_skills": ("title", "Psychomotor Skills", False),
    "grading_scale": ("title", "Grading Scale", False),
    "performance_summary": ("title", "Performance Summary", False),
    "attendance_record": ("title", "Attendance Record", False),
    "class_teacher_remark": ("title", "Class Teacher's Remark", False),
    "head_teacher_remark": ("title", "Head Teacher's Remark", False),
    # The report's own title, per level.
    "report_title_nursery": ("report_title", "Nursery Termly Report", False),
    "report_title_primary": ("report_title", "Primary School Termly Report", False),
    "report_title_junior_secondary": (
        "report_title", "Junior Secondary School Termly Report", False),
    "report_title_senior_secondary": (
        "report_title", "Senior Secondary School Termly Report", False),
}

MAX_LENGTH = {"photo": 30, "header": 30, "column": 30, "title": 60, "report_title": 80}


def clean_report_card(value):
    """
    Validate and tidy what the settings screen sends. Returns the stored
    form; raises ValueError with a message the school can act on.
    """
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ValueError("Report card settings must be an object.")
    unknown = set(value) - {"labels", "hide", "colors"}
    if unknown:
        raise ValueError(f"Unknown report card settings: {', '.join(sorted(unknown))}.")

    labels = value.get("labels") or {}
    if not isinstance(labels, dict):
        raise ValueError("Report card labels must be an object.")
    cleaned_labels = {}
    for key, text in labels.items():
        if key not in FIELDS or FIELDS[key][0] == "photo":
            raise ValueError(f"'{key}' is not a report card label.")
        if text is None:
            continue
        if not isinstance(text, str):
            raise ValueError(f"The label for '{key}' must be text.")
        text = " ".join(text.split())
        if not text:
            continue  # blank: back to the report's own wording
        group = FIELDS[key][0]
        if len(text) > MAX_LENGTH[group]:
            raise ValueError(
                f"'{FIELDS[key][1]}' can be at most {MAX_LENGTH[group]} characters.")
        # Kept even when it matches the default above: the Developmental
        # Nursery report's own wording differs ("ADMISSION NO").
        cleaned_labels[key] = text

    hide = value.get("hide") or []
    if not isinstance(hide, (list, tuple)):
        raise ValueError("Report card 'hide' must be a list.")
    cleaned_hide = []
    for key in hide:
        if key not in FIELDS or not FIELDS[key][2]:
            raise ValueError(f"'{key}' cannot be hidden on the report card.")
        if key not in cleaned_hide:
            cleaned_hide.append(key)

    out = {}
    colors = clean_colors(value.get("colors"))
    if colors:
        out["colors"] = colors
    if cleaned_labels:
        out["labels"] = cleaned_labels
    if cleaned_hide:
        out["hide"] = sorted(cleaned_hide)
    return out


def report_card_context(tenant_settings, education_level=None):
    """
    The ``rc`` the report templates read: ``rc.label.<key>`` holds only the
    school's own wording (templates fall back to theirs) and
    ``rc.hide.<key>`` is True for what the school hid.
    ``rc.label.report_title`` is this level's title, if the school set one.
    """
    stored = getattr(tenant_settings, "report_card", None) or {}
    if not isinstance(stored, dict):
        stored = {}
    labels = {k: v for k, v in (stored.get("labels") or {}).items()
              if k in FIELDS and isinstance(v, str) and v.strip()}
    hide = {k: True for k in (stored.get("hide") or [])
            if k in FIELDS and FIELDS[k][2]}
    level = (education_level or "").lower()
    if level and labels.get(f"report_title_{level}"):
        labels["report_title"] = labels[f"report_title_{level}"]
    return {"label": labels, "hide": hide, "colors": report_colors(tenant_settings)}


# ── Colours ────────────────────────────────────────────────────────────────
# "default": the report's own blue. "brand": the school's brand colours
# (TenantSettings.primary_color / secondary_color). "custom": colours chosen
# for the report. The report prints white writing on the primary colour, so
# a colour must be dark enough for that.
COLOR_MODES = ("default", "brand", "custom")
MIN_CONTRAST = 3.0  # against white; WCAG's floor for bold/large text
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _rgb(hex_colour):
    h = hex_colour.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c))) for c in rgb)


def contrast_with_white(hex_colour):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in _rgb(hex_colour))
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return 1.05 / (luminance + 0.05)


def _darken_until_readable(hex_colour):
    rgb = _rgb(hex_colour)
    for _ in range(40):
        if contrast_with_white(_hex(rgb)) >= MIN_CONTRAST:
            break
        rgb = tuple(c * 0.92 for c in rgb)
    return _hex(rgb)


def _tint(hex_colour, amount):
    """The colour mixed with white; amount 0 is the colour, 1 is white."""
    return _hex(tuple(c + (255 - c) * amount for c in _rgb(hex_colour)))


def clean_colors(value):
    if value in (None, "", {}):
        return None
    if not isinstance(value, dict):
        raise ValueError("Report colours must be an object.")
    mode = value.get("mode", "default")
    if mode not in COLOR_MODES:
        raise ValueError("Report colours must be default, brand or custom.")
    if mode == "default":
        return None
    if mode == "brand":
        return {"mode": "brand"}
    out = {"mode": "custom"}
    for key, name in (("primary", "Primary"), ("secondary", "Secondary")):
        colour = value.get(key)
        if not isinstance(colour, str) or not _HEX.match(colour.strip()):
            raise ValueError(f"{name} colour must look like #1E40AF.")
        colour = colour.strip().lower()
        if contrast_with_white(colour) < MIN_CONTRAST:
            raise ValueError(
                f"{name} colour {colour.upper()} is too light: white writing on it "
                "would be hard to read. Choose a darker shade.")
        out[key] = colour
    return out


def report_colors(tenant_settings):
    """The {"primary", "secondary"} a school's reports print in, or None for the default."""
    stored = (getattr(tenant_settings, "report_card", None) or {})
    colors = stored.get("colors") if isinstance(stored, dict) else None
    if not isinstance(colors, dict):
        return None
    mode = colors.get("mode")
    if mode == "brand":
        primary = getattr(tenant_settings, "primary_color", "") or ""
        secondary = getattr(tenant_settings, "secondary_color", "") or ""
        if not (_HEX.match(primary) and _HEX.match(secondary)):
            return None
        return {"primary": _darken_until_readable(primary.lower()),
                "secondary": _darken_until_readable(secondary.lower())}
    if mode == "custom":
        primary, secondary = colors.get("primary", ""), colors.get("secondary", "")
        if _HEX.match(primary or "") and _HEX.match(secondary or ""):
            return {"primary": primary.lower(), "secondary": secondary.lower()}
    return None


# The palette the report templates are drawn in: each default colour and the
# role it plays. Standard reports are blue (#1e40af with a darker #1e3a8a);
# the Developmental Nursery report is #3498db with #2980b9.
_PALETTE = [
    ("#1e40af", "primary", 0), ("#2563eb", "primary", 0), ("#3498db", "primary", 0),
    ("#1e3a8a", "secondary", 0), ("#2980b9", "secondary", 0),
    ("#bfdbfe", "primary", 0.72), ("#dbeafe", "primary", 0.84),
    ("#e5edff", "primary", 0.89), ("#e0f2fe", "primary", 0.89),
    ("#eff6ff", "primary", 0.94), ("#f0f9ff", "primary", 0.95),
    ("#f1f8ff", "primary", 0.95),
]
_PALETTE_RE = re.compile("|".join(re.escape(c) for c, _r, _t in _PALETTE), re.I)
_RGBA_RE = re.compile(r"rgba\(\s*30\s*,\s*64\s*,\s*175\s*,", re.I)


def recolor(html, colors):
    """The report HTML in the school's colours; unchanged when colors is None."""
    if not colors:
        return html
    swap = {c: _tint(colors[role], t) for c, role, t in _PALETTE}
    html = _PALETTE_RE.sub(lambda m: swap[m.group(0).lower()], html)
    r, g, b = _rgb(colors["primary"])
    return _RGBA_RE.sub(f"rgba({r}, {g}, {b},", html)
