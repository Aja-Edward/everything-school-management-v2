"""
A school's own wording and choices for its printed report cards.

TenantSettings.report_card holds only what the school changed:

    {"labels": {"section": "Arm", ...}, "hide": ["age", "col_ca", ...]}

Each template keeps its own wording as the fallback
(``{{ rc.label.section|default:"SECTION" }}``), so a school that changes
nothing prints exactly what it always did, and one school's wording never
reaches another's reports.
"""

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

MAX_LENGTH = {"header": 30, "column": 30, "title": 60, "report_title": 80}


def clean_report_card(value):
    """
    Validate and tidy what the settings screen sends. Returns the stored
    form; raises ValueError with a message the school can act on.
    """
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ValueError("Report card settings must be an object.")
    unknown = set(value) - {"labels", "hide"}
    if unknown:
        raise ValueError(f"Unknown report card settings: {', '.join(sorted(unknown))}.")

    labels = value.get("labels") or {}
    if not isinstance(labels, dict):
        raise ValueError("Report card labels must be an object.")
    cleaned_labels = {}
    for key, text in labels.items():
        if key not in FIELDS:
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
    return {"label": labels, "hide": hide}
