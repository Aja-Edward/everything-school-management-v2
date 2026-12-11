from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    # Base Configuration ViewSets
    GradingSystemViewSet,
    GradeViewSet,
    AssessmentTypeViewSet,
    ExamSessionViewSet,
    ScoringConfigurationViewSet,
    # Legacy/Base Result ViewSets
    StudentResultViewSet,
    StudentTermResultViewSet,
    # Senior Secondary ViewSets
    SeniorSecondaryResultViewSet,
    SeniorSecondarySessionReportViewSet,
    SeniorSecondaryTermReportViewSet,
    # Junior Secondary ViewSets
    JuniorSecondaryResultViewSet,
    JuniorSecondaryTermReportViewSet,
    JuniorSecondarySessionReportViewSet,
    # Primary ViewSets
    PrimaryResultViewSet,
    PrimaryTermReportViewSet,
    PrimarySessionReportViewSet,
    # Nursery ViewSets
    NurseryResultViewSet,
    NurseryTermReportViewSet,
    NurserySessionReportViewSet,
    # Supporting ViewSets
    ResultSheetViewSet,
    AssessmentScoreViewSet,
    ResultCommentViewSet,
    ResultTemplateViewSet,
    # Bulk Operations & Analytics ViewSets
    BulkResultOperationsViewSet,
    ResultAnalyticsViewSet,
    ResultImportExportViewSet,
    ReportGenerationViewSet,
    # ===== NEW: Professional Assignment ViewSets =====
    ProfessionalAssignmentViewSet,
    HeadTeacherAssignmentViewSet,
    ExamTypeViewSet,
    AssessmentComponentViewSet,
    UnifiedSubjectResultViewSet,
    UnifiedTermReportViewSet,
    TraitFieldViewSet,
    TraitRatingsRecordView,
    TeacherTermReportGetOrCreateView,
)

# Create the router
router = DefaultRouter()

# ===== BASE CONFIGURATION ROUTES =====
router.register(r"grading-systems", GradingSystemViewSet,
                basename="grading-system")
router.register(r"grades", GradeViewSet, basename="grade")
router.register(r"assessment-types", AssessmentTypeViewSet,
                basename="assessment-type")
router.register(r"exam-sessions", ExamSessionViewSet, basename="exam-session")
router.register(
    r"scoring-configurations",
    ScoringConfigurationViewSet,
    basename="scoring-configuration",
)
router.register(r"exam-types", ExamTypeViewSet, basename="exam-type")
router.register(
    r"assessment-components",
    AssessmentComponentViewSet,
    basename="assessment-component",
)
router.register(r"trait-fields", TraitFieldViewSet, basename="trait-field")

# ===== LEGACY/BASE RESULT ROUTES =====
router.register(r"student-results", StudentResultViewSet,
                basename="student-result")
router.register(
    r"student-term-results", StudentTermResultViewSet, basename="student-term-result"
)

# ===== SENIOR SECONDARY ROUTES =====
router.register(
    r"senior-secondary/results",
    SeniorSecondaryResultViewSet,
    basename="senior-secondary-result",
)
router.register(
    r"senior-secondary/session-results",
    SeniorSecondarySessionReportViewSet,
    basename="senior-secondary-session-result",
)
router.register(
    r"senior-secondary/term-reports",
    SeniorSecondaryTermReportViewSet,
    basename="senior-secondary-term-report",
)
router.register(
    r"senior-secondary/session-reports",
    SeniorSecondarySessionReportViewSet,
    basename="senior-secondary-session-report",
)

# ===== JUNIOR SECONDARY ROUTES =====
router.register(
    r"junior-secondary/results",
    JuniorSecondaryResultViewSet,
    basename="junior-secondary-result",
)
router.register(
    r"junior-secondary/term-reports",
    JuniorSecondaryTermReportViewSet,
    basename="junior-secondary-term-report",
)
router.register(
    r"junior-secondary/session-reports",
    JuniorSecondarySessionReportViewSet,
    basename="junior-secondary-session-report",
)

# ===== PRIMARY ROUTES =====
router.register(r"primary/results", PrimaryResultViewSet,
                basename="primary-result")
router.register(
    r"primary/term-reports", PrimaryTermReportViewSet, basename="primary-term-report"
)
router.register(
    r"primary/session-reports",
    PrimarySessionReportViewSet,
    basename="primary-session-report",
)

# ===== NURSERY ROUTES =====
router.register(r"nursery/results", NurseryResultViewSet,
                basename="nursery-result")
router.register(
    r"nursery/term-reports", NurseryTermReportViewSet, basename="nursery-term-report"
)
router.register(
    r"nursery/session-reports",
    NurserySessionReportViewSet,
    basename="nursery-session-report",
)

# ===== UNIFIED CROSS-LEVEL SUBJECT RESULTS =====
router.register(
    r"subject-results",
    UnifiedSubjectResultViewSet,
    basename="unified-subject-results",
)
# Term reports across all levels, paged as one list (admin Remarks page).
router.register(
    r"term-reports",
    UnifiedTermReportViewSet,
    basename="unified-term-reports",
)

# ===== SUPPORTING ROUTES =====
router.register(r"result-sheets", ResultSheetViewSet, basename="result-sheet")
router.register(
    r"assessment-scores", AssessmentScoreViewSet, basename="assessment-score"
)
router.register(r"result-comments", ResultCommentViewSet,
                basename="result-comment")
router.register(r"result-templates", ResultTemplateViewSet,
                basename="result-template")

# ===== BULK OPERATIONS & ANALYTICS ROUTES =====
router.register(
    r"bulk-operations",
    BulkResultOperationsViewSet,
    basename="bulk-result-operations",
)
router.register(r"analytics", ResultAnalyticsViewSet,
                basename="result-analytics")
router.register(
    r"import-export", ResultImportExportViewSet, basename="result-import-export"
)
router.register(
    r"report-generation", ReportGenerationViewSet, basename="report-generation"
)

# ===== PROFESSIONAL ASSIGNMENT ROUTES (NEW) =====
router.register(
    r"professional-assignment",
    ProfessionalAssignmentViewSet,
    basename="professional-assignment",
)
router.register(
    r"head-teacher-assignment",
    HeadTeacherAssignmentViewSet,
    basename="head-teacher-assignment",
)

# URL patterns
urlpatterns = [
    path(
        "<str:level>/term-reports/<uuid:report_id>/trait-ratings/",
        TraitRatingsRecordView.as_view(),
        name="trait-ratings-record",
    ),
    path(
        "<str:level>/term-reports/get-or-create/",
        TeacherTermReportGetOrCreateView.as_view(),
        name="term-report-get-or-create",
    ),
    path("", include(router.urls)),
]

# App namespace
app_name = "result"
