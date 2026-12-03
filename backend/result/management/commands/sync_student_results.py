"""
Bring StudentResult -- the copy of each approved or published result that the
dashboards and the parent page read -- in line with the level results.

    python manage.py sync_student_results                    # report only, every school
    python manage.py sync_student_results --tenant <slug>    # report only, one school
    python manage.py sync_student_results --apply            # fix them

Bulk approve and bulk publish used to change results with a single UPDATE
that never touched these copies, so a result approved in bulk had no copy,
and one published in bulk still had an APPROVED copy -- the parent page
shows only PUBLISHED copies, so families never saw it. Returning results to
draft left their copies behind. ResultQuerySet.update() now keeps them in
step; this repairs what happened before.

Without --apply it only reads. --apply works through each level's results
in chunks, one transaction each, so it can be run again if interrupted.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q

from result.models import (
    JuniorSecondaryResult,
    NurseryResult,
    PrimaryResult,
    SeniorSecondaryResult,
    StudentResult,
    sync_student_results,
)
from tenants.models import Tenant

LEVELS = (
    ("Nursery", NurseryResult),
    ("Primary", PrimaryResult),
    ("Junior Secondary", JuniorSecondaryResult),
    ("Senior Secondary", SeniorSecondaryResult),
)
APPROVED_OR_PUBLISHED = ("APPROVED", "PUBLISHED")
CHUNK = 1000


class Command(BaseCommand):
    help = "Repair StudentResult copies (dashboards, parent page) of approved and published results."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", help="School slug. Default: every school.")
        parser.add_argument("--apply", action="store_true",
                            help="Make the changes. Without it nothing is written.")

    def handle(self, *args, **opts):
        tenant = None
        if opts["tenant"]:
            try:
                tenant = Tenant.objects.get(slug=opts["tenant"])
            except Tenant.DoesNotExist:
                raise CommandError(f"No school with slug {opts['tenant']!r}")

        self.stdout.write("APPLYING CHANGES" if opts["apply"] else "Dry run: nothing will be saved")
        self.stdout.write(
            "\nPer school and level: results with no copy | published results parents "
            "can't see | drafts whose copy is still shown")
        for name, Model in LEVELS:
            results = Model.objects.all()
            if tenant:
                results = results.filter(tenant=tenant)
            self._report(name, results)
            if opts["apply"]:
                refreshed = removed = 0
                ids = list(results.order_by("pk").values_list("pk", flat=True))
                for i in range(0, len(ids), CHUNK):
                    with transaction.atomic():
                        r, d = sync_student_results(Model, ids[i:i + CHUNK])
                    refreshed += r
                    removed += d
                self.stdout.write(f"  -> refreshed {refreshed} copies, removed {removed}")

        if opts["apply"]:
            self.stdout.write(self.style.SUCCESS("\nDone."))
        else:
            self.stdout.write(self.style.WARNING(
                "\nDry run: nothing was saved. Re-run with --apply to fix these."))

    def _report(self, name, results):
        copy = StudentResult.objects.filter(
            tenant_id=OuterRef("tenant_id"), student_id=OuterRef("student_id"),
            subject_id=OuterRef("subject_id"), exam_session_id=OuterRef("exam_session_id"),
        )
        approved = Q(status__in=APPROVED_OR_PUBLISHED)
        rows = (
            results.annotate(
                has_copy=Exists(copy),
                copy_published=Exists(copy.filter(status="PUBLISHED")),
            )
            .values("tenant__name")
            .annotate(
                missing=Count("pk", filter=approved & Q(grading_system__isnull=False, has_copy=False)),
                hidden=Count("pk", filter=Q(status="PUBLISHED", copy_published=False)),
                leftover=Count("pk", filter=~approved & Q(has_copy=True)),
            )
            .filter(Q(missing__gt=0) | Q(hidden__gt=0) | Q(leftover__gt=0))
            .order_by("tenant__name")
        )
        self.stdout.write(f"\n== {name} ==")
        rows = list(rows)
        if not rows:
            self.stdout.write("  all in step")
        for row in rows:
            self.stdout.write(
                f"  {row['tenant__name'] or '?':<40} {row['missing']:>6} | "
                f"{row['hidden']:>6} | {row['leftover']:>6}")
