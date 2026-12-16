"""
teacher/appraisal_serializers.py
Serializers for the Performance Appraisal system and Staff Notes.
"""
from django.utils import timezone
from rest_framework import serializers
from .models import (
    AppraisalCriteria, PerformanceAppraisal, AppraisalScore, StaffNote, Teacher
)


# ── Appraisal Criteria ────────────────────────────────────────────────────────

class AppraisalCriteriaSerializer(serializers.ModelSerializer):
    applicable_to_display = serializers.CharField(
        source="get_applicable_to_display", read_only=True
    )

    class Meta:
        model = AppraisalCriteria
        fields = "__all__"
        read_only_fields = ["id", "is_system_default", "created_at"]


class AppraisalCriteriaWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = AppraisalCriteria
        fields = [
            "name", "code", "description", "applicable_to",
            "max_score", "display_order", "is_active",
        ]


# ── Appraisal Score ───────────────────────────────────────────────────────────

class AppraisalScoreSerializer(serializers.ModelSerializer):
    criteria_name = serializers.CharField(source="criteria.name", read_only=True)
    criteria_code = serializers.CharField(source="criteria.code", read_only=True)
    max_score = serializers.IntegerField(source="criteria.max_score", read_only=True)
    score_percentage = serializers.SerializerMethodField()

    class Meta:
        model = AppraisalScore
        fields = [
            "id", "criteria", "criteria_name", "criteria_code",
            "max_score", "score", "score_percentage", "comment",
        ]

    def get_score_percentage(self, obj):
        if obj.criteria.max_score:
            return round((obj.score / obj.criteria.max_score) * 100, 1)
        return 0


def _limit_to_school(serializer, fields, field_name, model):
    """
    Only this school's rows may be picked for `field_name`. The field's
    default queryset was every school's, so an admin could appraise, or
    send a note to, a teacher of another school by posting their id.
    """
    request = serializer.context.get("request")
    tenant = getattr(request, "tenant", None)
    if field_name in fields:
        fields[field_name].queryset = (
            model.objects.filter(tenant=tenant) if tenant is not None else model.objects.none()
        )
    return fields


class AppraisalScoreWriteSerializer(serializers.ModelSerializer):
    def get_fields(self):
        return _limit_to_school(self, super().get_fields(), "criteria", AppraisalCriteria)

    class Meta:
        model = AppraisalScore
        fields = ["criteria", "score", "comment"]

    def validate_score(self, value):
        if value < 1:
            raise serializers.ValidationError("Score must be at least 1.")
        return value


# ── Performance Appraisal ─────────────────────────────────────────────────────

class PerformanceAppraisalSerializer(serializers.ModelSerializer):
    scores = AppraisalScoreSerializer(many=True, read_only=True)
    teacher_name = serializers.SerializerMethodField()
    teacher_employee_id = serializers.CharField(
        source="teacher.employee_id", read_only=True
    )
    teacher_staff_type = serializers.CharField(
        source="teacher.staff_type", read_only=True
    )
    teacher_class_name = serializers.SerializerMethodField()
    appraiser_name = serializers.SerializerMethodField()
    period_display = serializers.CharField(source="get_period_display", read_only=True)
    appraiser_role_display = serializers.CharField(
        source="get_appraiser_role_display", read_only=True
    )
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    overall_score = serializers.FloatField(read_only=True)
    overall_grade = serializers.CharField(read_only=True)

    class Meta:
        model = PerformanceAppraisal
        fields = "__all__"
        read_only_fields = [
            "id", "status", "submitted_at", "acknowledged_at",
            "teacher_response", "created_at", "updated_at",
        ]

    def get_teacher_name(self, obj):
        return obj.teacher.user.get_full_name()

    def get_teacher_class_name(self, obj):
        try:
            return obj.teacher.level or ""
        except Exception:
            return ""

    def get_appraiser_name(self, obj):
        from common.admin_identity import public_name

        return public_name(obj.appraiser, default="—")


class PerformanceAppraisalCreateSerializer(serializers.ModelSerializer):
    scores = AppraisalScoreWriteSerializer(many=True, required=False)

    def get_fields(self):
        return _limit_to_school(self, super().get_fields(), "teacher", Teacher)

    class Meta:
        model = PerformanceAppraisal
        fields = [
            "teacher", "appraiser_role", "period", "academic_year",
            "overall_comment", "recommendation", "scores",
        ]

    def validate(self, attrs):
        # One appraisal per teacher, term, year and appraiser role. A retried
        # "Save & Send" used to leave a new draft behind on every press.
        def pick(field):
            return attrs.get(field, getattr(self.instance, field, None))

        teacher = pick("teacher")
        if teacher is not None:
            same = PerformanceAppraisal.objects.filter(
                teacher=teacher, period=pick("period"),
                academic_year=pick("academic_year") or "",
                appraiser_role=pick("appraiser_role"),
            )
            if self.instance is not None:
                same = same.exclude(pk=self.instance.pk)
            existing = same.first()
            if existing is not None:
                raise serializers.ValidationError(
                    f"{teacher.user.get_full_name() or 'This teacher'} already has a "
                    f"{existing.get_period_display()} {existing.academic_year} appraisal from the "
                    f"{existing.get_appraiser_role_display().lower()} ({existing.get_status_display().lower()}). "
                    "Open that one instead."
                )
        return attrs

    def create(self, validated_data):
        scores_data = validated_data.pop("scores", [])
        appraisal = PerformanceAppraisal.objects.create(**validated_data)
        for score_data in scores_data:
            AppraisalScore.objects.create(appraisal=appraisal, **score_data)
        return appraisal

    def update(self, instance, validated_data):
        scores_data = validated_data.pop("scores", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if scores_data is not None:
            # Replace all scores
            instance.scores.all().delete()
            for score_data in scores_data:
                AppraisalScore.objects.create(appraisal=instance, **score_data)
        return instance

    def to_representation(self, instance):
        # Answer a save with the whole appraisal, id included, as the list
        # shows it. "Save & Send to Teacher" sends the id it gets back; with
        # only the fields above it sent /appraisals/undefined/submit/.
        instance = PerformanceAppraisal.objects.select_related(
            "teacher__user", "appraiser"
        ).prefetch_related("scores__criteria").get(pk=instance.pk)
        return PerformanceAppraisalSerializer(instance, context=self.context).data


class AppraisalSubmitSerializer(serializers.Serializer):
    """Used when appraiser submits a draft appraisal."""
    pass


class AppraisalAcknowledgeSerializer(serializers.Serializer):
    """Used when the teacher acknowledges an appraisal."""
    teacher_response = serializers.CharField(required=False, allow_blank=True)


# ── Staff Note ────────────────────────────────────────────────────────────────

class StaffNoteSerializer(serializers.ModelSerializer):
    teacher_name = serializers.SerializerMethodField()
    teacher_employee_id = serializers.CharField(
        source="teacher.employee_id", read_only=True
    )
    issued_by_name = serializers.SerializerMethodField()
    note_type_display = serializers.CharField(
        source="get_note_type_display", read_only=True
    )
    category_display = serializers.CharField(
        source="get_category_display", read_only=True
    )
    is_positive = serializers.BooleanField(read_only=True)

    class Meta:
        model = StaffNote
        fields = "__all__"
        read_only_fields = [
            "id", "issued_by", "is_acknowledged",
            "acknowledged_at", "teacher_comment", "created_at", "updated_at",
        ]

    def get_teacher_name(self, obj):
        return obj.teacher.user.get_full_name()

    def get_issued_by_name(self, obj):
        from common.admin_identity import public_name

        return public_name(obj.issued_by, default="—")


class StaffNoteCreateSerializer(serializers.ModelSerializer):
    def get_fields(self):
        return _limit_to_school(self, super().get_fields(), "teacher", Teacher)

    class Meta:
        model = StaffNote
        fields = [
            "teacher", "note_type", "category", "title", "content",
        ]

    def to_representation(self, instance):
        # Answer with the whole note, id included, as the list shows it.
        return StaffNoteSerializer(instance, context=self.context).data


class StaffNoteAcknowledgeSerializer(serializers.Serializer):
    teacher_comment = serializers.CharField(required=False, allow_blank=True)
