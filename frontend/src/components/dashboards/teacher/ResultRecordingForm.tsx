import React, { useState, useEffect, useRef } from 'react';
import tenantService from '@/services/TenantService';
import { useAuth } from '@/hooks/useAuth';
import TeacherDashboardService from '@/services/TeacherDashboardService';
import ResultService from '@/services/ResultService';
import type { AssessmentComponentInfo, BulkComponentScoreEntry } from '@/services/ResultService';
import ResultSettingsService from '@/services/ResultSettingsService';
import GradingService from '@/services/GradingService'
import { toast } from 'react-toastify';
import { ExamSessionInfo } from '@/types/types';
import {
  X,
  Save,
  User,
  FileText,
  GraduationCap,
  Users,
  TrendingUp,
  BarChart3,
  Info,
  Lock,
} from 'lucide-react';

interface Student {
  id: number;
  full_name: string;
  registration_number: string;
  profile_picture?: string;
  classroom: {
    id: number;
    name: string;
    grade_level: string;
    section: string;
  };
}

interface Subject {
  id: number;
  name: string;
  code: string;
}

interface TeacherAssignment {
  id: number;
  classroom_name: string;
  section_name: string;
  grade_level_name: string;
  education_level: string;
  subject_name: string;
  subject_code: string;
  subject_id: number;
  grade_level_id: number;
  section_id: number;
  student_count: number;
  periods_per_week: number;
}

interface ClassOption {
  id: number;
  name: string;
  section_name: string;
  grade_level_name: string;
  education_level: string;
  student_count: number;
}

interface AssessmentScores {
  test1?: number | string;
  test2?: number | string;
  test3?: number | string;
  exam?: number | string;
  ca_score?: number | string;
  take_home_marks?: number | string;
  take_home_test?: number | string;
  appearance_marks?: number | string;
  practical_marks?: number | string;
  project_marks?: number | string;
  note_copying_marks?: number | string;
  ca_total?: number | string;
  exam_score?: number | string;
  max_marks?: number | string;
  max_marks_obtainable?: number | string;
  mark_obtained?: number | string;
  total?: number | string;
  position?: number | string;
  grade?: string;
  remarks?: string;
  teacher_remark?: string;
  academic_comment?: string;
}

interface ClassStatistics {
  class_average?: number;
  highest_in_class?: number;
  lowest_in_class?: number;
  class_position?: number;
  total_students?: number;
}

const CONDUCT_CHOICES = ['Excellent', 'Very Good', 'Good', 'Fair', 'Poor'] as const;
type ConductRating = typeof CONDUCT_CHOICES[number] | '';

interface PhysicalDevelopment {
  // Height & Weight (all levels that show physical development)
  height_beginning?: number;
  height_end?: number;
  weight_beginning?: number;
  weight_end?: number;
  nurse_comment?: string;
  // Development & Conduct (Nursery only — saved to NurseryTermReport)
  physical_development?: ConductRating;
  health?: ConductRating;
  cleanliness?: ConductRating;
  general_conduct?: ConductRating;
  physical_development_comment?: string;
}

interface ResultRecordingFormProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess?: () => Promise<void>;
  onResultCreated: () => void;
  editResult?: any;
  mode?: 'create' | 'edit';
}

const getAssessmentStructure = (educationLevel: string, scoringConfig?: any) => {
  const level = (educationLevel || '')
    .toString()
    .replace(/_/g, ' ')
    .toLowerCase()
    .trim();

  if (scoringConfig) {
    const upperLevel = (educationLevel || '')
      .toString()
      .replace(/\s+/g, '_')
      .toUpperCase();

    if (upperLevel === 'SENIOR_SECONDARY') {
      return {
        type: 'senior',
        fields: ['test1', 'test2', 'test3', 'exam'],
        labels: [
          `1st Test (${Number(scoringConfig.first_test_max_score) || 10})`,
          `2nd Test (${Number(scoringConfig.second_test_max_score) || 10})`,
          `3rd Test (${Number(scoringConfig.third_test_max_score) || 10})`,
          `Exam (${Number(scoringConfig.exam_max_score) || 70})`
        ],
        maxValues: [
          Number(scoringConfig.first_test_max_score) || 10,
          Number(scoringConfig.second_test_max_score) || 10,
          Number(scoringConfig.third_test_max_score) || 10,
          Number(scoringConfig.exam_max_score) || 70
        ],
        showPhysicalDevelopment: false,
        showClassStatistics: true
      };
    }

    if (upperLevel === 'PRIMARY' || upperLevel === 'JUNIOR_SECONDARY') {
      return {
        type: upperLevel === 'PRIMARY' ? 'primary' : 'junior',
        fields: [
          'ca_score',
          'take_home_marks',
          'appearance_marks',
          'practical_marks',
          'project_marks',
          'note_copying_marks',
          'ca_total',
          'exam_score'
        ],
        labels: [
          `C.A (${Number(scoringConfig.continuous_assessment_max_score) || 15})`,
          `Take Home Test (${Number(scoringConfig.take_home_test_max_score) || 5})`,
          `Appearance (${Number(scoringConfig.appearance_max_score) || 5})`,
          `Practical (${Number(scoringConfig.practical_max_score) || 5})`,
          `Project (${Number(scoringConfig.project_max_score) || 5})`,
          `Note Copying (${Number(scoringConfig.note_copying_max_score) || 5})`,
          `C.A Total (${Number(scoringConfig.total_ca_max_score) || 40})`,
          `Exam (${Number(scoringConfig.exam_max_score) || 60})`
        ],
        maxValues: [
          Number(scoringConfig.continuous_assessment_max_score) || 15,
          Number(scoringConfig.take_home_test_max_score) || 5,
          Number(scoringConfig.appearance_max_score) || 5,
          Number(scoringConfig.practical_max_score) || 5,
          Number(scoringConfig.note_copying_max_score) || 5,
          Number(scoringConfig.note_copying_max_score) || 5,
          Number(scoringConfig.total_ca_max_score) || 40,
          Number(scoringConfig.exam_max_score) || 60
        ],
        showPhysicalDevelopment: true,
        showClassStatistics: true
      };
    }

    if (upperLevel === 'NURSERY') {
      const totalMax = Number(scoringConfig.total_max_score) || 100;
      return {
        type: 'nursery',
        fields: ['max_marks_obtainable', 'mark_obtained'],
        labels: [`Max Marks Obtainable (${totalMax})`, 'Mark Obtained'],
        maxValues: [totalMax, totalMax],
        showPhysicalDevelopment: true,
        showClassStatistics: false
      };
    }
  }

  switch (level) {
    case 'nursery':
      return {
        type: 'nursery',
        fields: ['max_marks_obtainable', 'mark_obtained'],
        labels: ['Max Marks Obtainable (100)', 'Mark Obtained'],
        maxValues: [100, 100],
        showPhysicalDevelopment: true,
        showClassStatistics: false
      };
    case 'primary':
      return {
        type: 'primary',
        fields: ['ca_score', 'take_home_marks', 'appearance_marks', 'practical_marks', 'project_marks', 'note_copying_marks', 'ca_total', 'exam_score'],
        labels: ['C.A (15)', 'Take Home Test (5)', 'Appearance (5)', 'Practical (5)', 'Project (5)', 'Note Copying (5)', 'C.A Total (40)', 'Exam (60)'],
        maxValues: [15, 5, 5, 5, 5, 5, 40, 60],
        showPhysicalDevelopment: true,
        showClassStatistics: true
      };
    case 'junior secondary':
      return {
        type: 'junior',
        fields: ['ca_score', 'take_home_marks', 'appearance_marks', 'practical_marks', 'project_marks', 'note_copying_marks', 'ca_total', 'exam_score'],
        labels: ['C.A (15)', 'Take Home Test (5)', 'Appearance (5)', 'Practical (5)', 'Project (5)', 'Note Copying (5)', 'C.A Total (40)', 'Exam (60)'],
        maxValues: [15, 5, 5, 5, 5, 5, 40, 60],
        showPhysicalDevelopment: true,
        showClassStatistics: true
      };
    case 'senior secondary':
      return {
        type: 'senior',
        fields: ['test1', 'test2', 'test3', 'exam'],
        labels: ['1st Test (10)', '2nd Test (10)', '3rd Test (10)', 'Exam (70)'],
        maxValues: [10, 10, 10, 70],
        showPhysicalDevelopment: false,
        showClassStatistics: true
      };
    default:
      return {
        type: 'default',
        fields: ['ca_score', 'exam_score'],
        labels: ['CA Score (30)', 'Exam Score (70)'],
        maxValues: [30, 70],
        showPhysicalDevelopment: false,
        showClassStatistics: false
      };
  }
};

const calculateTotalScore = (scores: AssessmentScores, educationLevel: string) => {
  const structure = getAssessmentStructure(educationLevel);
  
  switch (structure.type) {
    case 'nursery':
      return parseFloat(scores.mark_obtained?.toString() || '0');
    case 'primary':
    case 'junior':
      const caTotal = parseFloat(scores.ca_total?.toString() || '0');
      const exam = parseFloat(scores.exam_score?.toString() || '0');
      return caTotal + exam;
    case 'senior':
      const test1 = parseFloat(scores.test1?.toString() || '0');
      const test2 = parseFloat(scores.test2?.toString() || '0');
      const test3 = parseFloat(scores.test3?.toString() || '0');
      const seniorExam = parseFloat(scores.exam?.toString() || '0');
      return test1 + test2 + test3 + seniorExam;
    default:
      const ca = parseFloat(scores.ca_score?.toString() || '0');
      const defaultExam = parseFloat(scores.exam_score?.toString() || '0');
      return ca + defaultExam;
  }
};

// ─── Helper: extract exam score from a result's component_scores array ────────
// Returns the score as a string, or '' if not found.
const extractExamScoreFromComponents = (result: any): string => {
  if (!result?.component_scores?.length) return '';
  const examComp = [...result.component_scores]
    .sort((a: any, b: any) => (a.display_order ?? 0) - (b.display_order ?? 0))
    .find((cs: any) => cs.component_type === 'EXAM');
  if (!examComp) return '';
  const val = parseFloat(examComp.score ?? '0');
  return val > 0 ? String(val) : '';
};

// ─── Helper: extract exam score from a result (components first, then flat fields) ─
const extractExamScoreFromResult = (result: any): string => {
  const fromComponents = extractExamScoreFromComponents(result);
  if (fromComponents) return fromComponents;
  // Fallback to flat fields
  const flat = result?.exam_score ?? result?.exam ?? null;
  if (flat === null || flat === undefined) return '';
  const val = parseFloat(String(flat));
  return val > 0 ? String(val) : '';
};


const ResultRecordingForm = ({
  isOpen,
  onClose,
  onResultCreated,
  editResult
}: ResultRecordingFormProps) => {
  const { user } = useAuth();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [activeTab, setActiveTab] = useState<'single' | 'bulk'>('single');
  const [selectedEducationLevel, setSelectedEducationLevel] = useState<string>('');
  const [gradingSystems, setGradingSystems] = useState<any[]>([]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [examSessions, setExamSessions] = useState<ExamSessionInfo[]>([]);
  const [teacherAssignments, setTeacherAssignments] = useState<TeacherAssignment[]>([]);
  const [filteredStudents, setFilteredStudents] = useState<Student[]>([]);
  const [availableClasses, setAvailableClasses] = useState<ClassOption[]>([]);
  const [selectedClass, setSelectedClass] = useState<string>('');
  const [gradingSystemId, setGradingSystemId] = useState<number | null>(null);
  const [scoringConfigs, setScoringConfigs] = useState<any[]>([]);
  const [activeScoringConfig, setActiveScoringConfig] = useState<any | null>(null);
  const [existingResultsByStudentId, setExistingResultsByStudentId] = useState<Record<string, any>>({});
  const [assessmentComponents, setAssessmentComponents] = useState<AssessmentComponentInfo[]>([]);

  const normalizeEducationLevelForApi = (level: string) =>
    (level || '')
      .toString()
      .trim()
      .replace(/\s+/g, '_')
      .toUpperCase();

  /**
   * Last-resort level detection from any text string (classroom name, grade name, section name).
   * Used when the education_level FK chain is null in the DB.
   */
  const inferLevelFromName = (name: string): string => {
    const s = (name || '').toLowerCase();
    if (s.includes('nursery') || s.includes('creche') || s.includes('pre-school') || s.includes('preschool') || s.includes('kg') || s.includes('kindergarten')) return 'NURSERY';
    if (s.includes('primary') || s.includes('basic') || /\bp\s*[1-6]\b/.test(s)) return 'PRIMARY';
    if (s.includes('jss') || s.includes('junior') || s.includes('j\.s\.s') || s.includes('jhs')) return 'JUNIOR_SECONDARY';
    if (s.includes('sss') || s.includes('senior') || s.includes('s\.s\.s') || s.includes('shs') || s.includes('ss')) return 'SENIOR_SECONDARY';
    return '';
  };
  
  const [formData, setFormData] = useState({
    student: '',
    subject: '',
    exam_session: '',
    status: 'DRAFT'
  });

  const [assessmentScores, setAssessmentScores] = useState<AssessmentScores>({});
  // Component-based scores for single mode (componentId → score string)
  const [singleComponentScores, setSingleComponentScores] = useState<Record<number, string>>({});
  const [classStatistics, setClassStatistics] = useState<ClassStatistics>({});
  const [physicalDevelopment, setPhysicalDevelopment] = useState<PhysicalDevelopment>({});

  // Scoring mode: 'component' uses configured assessment components;
  // 'single' uses a simple mark_obtained / max_marks entry regardless of components.
  // Schools with components configured can still freely switch to single mode per session.
  const [scoringMode, setScoringMode] = useState<'component' | 'single'>('single');

  // Single-score mode state (used when scoringMode === 'single')
  const [bulkSingleScores, setBulkSingleScores] = useState<
    Record<string, { markObtained: string; maxMarks: string; remark: string; resultId?: string }>
  >({});

  const [bulkResults, setBulkResults] = useState<Array<{
    student_id: number;
    student_name: string;
    componentScores: Record<number, string>; // componentId → score string
    remarks?: string;
  }>>([]);

  const [currentTeacherId, setCurrentTeacherId] = useState<number | null>(null);
  const [grades, setGrades] = useState<any[]>([]); // grade ranges from active grading system
  // The school's Subject Remarks setting: levels whose report cards print the
  // grading scale's remark instead of the teacher's.
  const [remarkFromGradeLevels, setRemarkFromGradeLevels] = useState<Record<string, boolean>>({});
  const remarkSeedRef = useRef<string>('');

  // Texts the grading scale writes by itself. A saved remark that is one of
  // these was filled in automatically, so the form shows it as "Auto" (an
  // empty box) and lets the server work it out again from the final grade.
  const scaleTexts = new Set(
    grades.flatMap((g: any) => [g.remark, g.description])
      .filter((t: any) => typeof t === 'string' && t.trim())
      .map((t: string) => t.trim())
  );
  const customRemark = (text?: string | null): string => {
    const t = (text || '').trim();
    return t && !scaleTexts.has(t) ? t : '';
  };

  const rowTotal = (componentScores: Record<number, string>): number => {
    if (assessmentComponents.length === 0) return 0;
    return assessmentComponents.reduce((sum, c) => {
      return sum + (parseFloat(componentScores[c.id] || '0') || 0);
    }, 0);
  };

  const recomputeClassStats = () => {
    try {
      const totals: number[] = [];
      bulkResults.forEach((r) => {
        const t = rowTotal(r.componentScores);
        if (!isNaN(t) && t > 0) totals.push(t);
      });
      
      const singleSelected = formData.student && formData.student !== '';
      const singleTotal = calculateTotalScore(assessmentScores, selectedEducationLevel);
      if (singleSelected && singleTotal >= 0) totals.push(singleTotal);
      
      if (totals.length === 0) {
        setClassStatistics({});
        return;
      }
      
      const sum = totals.reduce((a, b) => a + b, 0);
      const avg = parseFloat((sum / totals.length).toFixed(2));
      const high = Math.max(...totals);
      const low = Math.min(...totals);
      
      let position: number | undefined = undefined;
      if (singleSelected) {
        const sorted = [...totals].sort((a, b) => b - a);
        position = sorted.indexOf(singleTotal) + 1;
      }
      
      setClassStatistics((prev) => ({
        ...prev,
        class_average: avg,
        highest_in_class: high,
        lowest_in_class: low,
        class_position: position,
        total_students: totals.length,
      }));
    } catch (e) {
      console.error('Error computing class stats:', e);
    }
  };

  useEffect(() => {
    if (editResult) {
      console.log('🔍 EDIT MODE ACTIVATED');
      console.log('   editResult:', editResult);
    }
  }, [editResult]);

  const handleClassChange = async (classId: string, isEditMode = false) => {
    if (!classId || !currentTeacherId) return;

    if (!isEditMode) {
      setFilteredStudents([]);
      setBulkResults([]);
    }

    try {
      const studentsData = await TeacherDashboardService.getStudentsForClass(parseInt(classId));
      setFilteredStudents(studentsData);

      if (!isEditMode) {
        setTimeout(recomputeClassStats, 0);
        setAssessmentScores({});
        setClassStatistics({});
        setPhysicalDevelopment({});
      }
    } catch (error) {
      console.error('Error loading students:', error);
      toast.error('Failed to load students');
    }
  };

  const handleSubjectChange = async (subjectId: string, isEditMode = false) => {
    if (!subjectId || !currentTeacherId) return;

    try {
      const subjectAssignments = teacherAssignments.filter(a => a.subject_id === parseInt(subjectId));
      
      if (subjectAssignments.length === 0) return;

      const rawLevel = (subjectAssignments[0].education_level || '').toString().trim();
      const normalizedLevel = rawLevel.replace(/_/g, ' ').toLowerCase().trim();

      if (normalizedLevel) {
        setSelectedEducationLevel(normalizedLevel);
      } else {
        // education_level is null (grade_level chain not populated in DB).
        // Infer from classroom name / grade-level name as a fallback.
        const a = subjectAssignments[0];
        const inferred = inferLevelFromName(a.classroom_name || '')
          || inferLevelFromName(a.grade_level_name || '')
          || inferLevelFromName(a.section_name || '');
        if (inferred) {
          // Store in a human-readable form that normalizeEducationLevelForApi can round-trip
          setSelectedEducationLevel(inferred.replace(/_/g, ' ').toLowerCase());
        }
        // If still empty, leave selectedEducationLevel unchanged (might have been
        // set by a previous valid selection).
      }

      const upperLevel = (subjectAssignments[0].education_level || '')
        .toString()
        .replace(/\s+/g, '_')
        .toUpperCase();
      const configForLevel = scoringConfigs.find((c: any) => c.education_level === upperLevel && (c.is_default || c.is_active));
      setActiveScoringConfig(configForLevel || null);

      const classOptions: ClassOption[] = subjectAssignments.map(assignment => ({
        id: assignment.section_id,
        name: assignment.classroom_name,
        section_name: assignment.section_name,
        grade_level_name: assignment.grade_level_name,
        education_level: normalizedLevel,
        student_count: assignment.student_count
      }));

      setAvailableClasses(classOptions);
      
      if (!isEditMode) {
        setSelectedClass('');
        setFilteredStudents([]);
        setBulkResults([]);
        setAssessmentScores({});
        setClassStatistics({});
        setPhysicalDevelopment({});
        setExistingResultsByStudentId({});
      }
    } catch (error) {
      console.error('Error loading subject data:', error);
      toast.error('Failed to load subject data');
    }
  };

  useEffect(() => {
    if (isOpen) {
      loadTeacherData();
    }
  }, [isOpen]);

  const VALID_LEVELS = new Set(['NURSERY', 'PRIMARY', 'JUNIOR_SECONDARY', 'SENIOR_SECONDARY']);

  const fetchExistingResults = async () => {
    if (editResult || !formData.subject || !formData.exam_session) return;

    // Resolve level: state first, then infer from assignment names if state is empty
    let level = normalizeEducationLevelForApi(selectedEducationLevel);
    if (!VALID_LEVELS.has(level)) {
      const a = teacherAssignments.find(x => String(x.subject_id) === String(formData.subject));
      const inferred = inferLevelFromName(a?.classroom_name || '')
        || inferLevelFromName(a?.grade_level_name || '')
        || inferLevelFromName(a?.section_name || '');
      level = inferred || '';
    }
    if (!VALID_LEVELS.has(level)) return;
    try {
      const results = await ResultService.getSubjectResults(level as any, {
        exam_session: formData.exam_session,
        subject:      formData.subject,
        page_size:    200,
      } as any);
      const map: Record<string, any> = {};
      (results as any[]).forEach((r: any) => {
        const sid = String(r.student?.id ?? r.student_id ?? '');
        if (sid) map[sid] = r;
      });
      setExistingResultsByStudentId(map);
    } catch (err) {
      console.error('fetchExistingResults failed:', err);
    }
  };

  useEffect(() => {
    fetchExistingResults();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formData.exam_session, formData.subject, selectedEducationLevel]);

  // Fetch assessment components for the selected education level.
  useEffect(() => {
    if (!selectedEducationLevel) { setAssessmentComponents([]); return; }
    const level = normalizeEducationLevelForApi(selectedEducationLevel);
    // Never call the API with an invalid level — it will 404 or return empty
    if (!VALID_LEVELS.has(level)) { setAssessmentComponents([]); return; }

    const sortFn = (comps: AssessmentComponentInfo[]) =>
      comps.filter(c => c.is_active).sort((a, b) => a.display_order - b.display_order);

    // Human-readable name variant e.g. 'SENIOR_SECONDARY' → 'Senior Secondary'
    const humanName = level.replace(/_/g, ' ')
      .split(' ')
      .map(w => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase())
      .join(' ');

    ResultService.getAssessmentComponents({ is_active: true, page_size: 100 })
      .then(all => {
        // Strategy 1: education_level_detail.level_type exact match (uppercase)
        const byType = sortFn(
          all.filter(c => c.education_level_detail?.level_type?.toUpperCase() === level)
        );
        if (byType.length > 0) { setAssessmentComponents(byType); return; }

        // Strategy 2: education_level_detail.name match (e.g. 'Senior Secondary')
        const byName = sortFn(
          all.filter(c =>
            c.education_level_detail?.name?.toLowerCase() === humanName.toLowerCase()
          )
        );
        if (byName.length > 0) { setAssessmentComponents(byName); return; }

        // Strategy 3: backend by_education_level endpoint as last resort
        return ResultService.getAssessmentComponentsByEducationLevel(level)
          .then(comps => setAssessmentComponents(sortFn(comps)));
      })
      .catch(() => setAssessmentComponents([]));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedEducationLevel]);

  // Auto-select scoring mode when components load: default to component when available.
  // The teacher can still manually toggle via the UI.
  useEffect(() => {
    setScoringMode(assessmentComponents.length > 0 ? 'component' : 'single');
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assessmentComponents.length, selectedEducationLevel]);

  // Single result, create mode: when a pupil who already has a result for
  // this subject is picked, show the remark a teacher wrote for them (an
  // automatic remark shows as an empty box). Picking another pupil resets it.
  useEffect(() => {
    if (editResult || !formData.student) return;
    const existing = existingResultsByStudentId[String(formData.student)];
    const key = `${formData.student}:${existing?.id ?? ''}`;
    if (remarkSeedRef.current === key) return;
    remarkSeedRef.current = key;
    const isNurseryLevel = normalizeEducationLevelForApi(selectedEducationLevel) === 'NURSERY';
    const saved = isNurseryLevel
      ? (existing?.academic_comment || existing?.teacher_remark)
      : existing?.teacher_remark;
    setAssessmentScores(prev => ({ ...prev, remarks: existing ? customRemark(saved) : undefined }));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formData.student, existingResultsByStudentId]);

  // Grade column and "Auto" remark follow the grading system picked in the form.
  useEffect(() => {
    if (gradingSystemId == null) return;
    const gs = gradingSystems.find((g: any) => g.id === gradingSystemId);
    if (Array.isArray(gs?.grades) && gs.grades.length > 0) { setGrades(gs.grades); return; }
    ResultSettingsService.getGrades({ grading_system: String(gradingSystemId) })
      .then(g => { if (Array.isArray(g) && g.length > 0) setGrades(g); })
      .catch(() => { /* keep the grades already loaded */ });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gradingSystemId]);

  // ── FIX 1: When the selected student changes in create mode, seed the exam
  //    score field from their existing component_scores (if any). ──────────────
  useEffect(() => {
    if (editResult || !formData.student) return;

    const existing = existingResultsByStudentId[formData.student];
    if (!existing?.component_scores?.length) return;

    const compScores: any[] = [...existing.component_scores]
      .sort((a: any, b: any) => (a.display_order ?? 0) - (b.display_order ?? 0));

    const hasCA   = compScores.some((cs: any) => cs.component_type !== 'EXAM');
    const examComp = compScores.find((cs: any) => cs.component_type === 'EXAM');

    if (!hasCA) return; // no component CA recorded — normal form handles everything

    const structure    = getAssessmentStructure(selectedEducationLevel, activeScoringConfig);
    const examField    = (structure.fields.find(f => f === 'exam' || f === 'exam_score') ?? 'exam_score') as keyof AssessmentScores;
    const examScore    = examComp ? String(parseFloat(examComp.score ?? '0') || '') : extractExamScoreFromResult(existing);

    setAssessmentScores(prev => ({
      ...prev,
      // Only seed if not already filled in by the teacher this session
      [examField]: prev[examField] !== undefined && prev[examField] !== '' ? prev[examField] : examScore,
    }));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formData.student, existingResultsByStudentId]);

  // Seed singleComponentScores when student or existing results change (single mode).
  useEffect(() => {
    if (!formData.student || assessmentComponents.length === 0) return;
    // Edit mode never fetches existingResultsByStudentId; use the result being edited.
    const existing = editResult ?? existingResultsByStudentId[String(formData.student)];
    const seeded: Record<number, string> = {};
    if (existing?.component_scores?.length) {
      (existing.component_scores as any[]).forEach((cs: any) => {
        const val = parseFloat(cs.score || '0');
        if (val > 0 && cs.component != null) seeded[Number(cs.component)] = String(val);
      });
    }
    setSingleComponentScores(prev => {
      const merged: Record<number, string> = { ...prev };
      Object.entries(seeded).forEach(([id, val]) => {
        if (!merged[Number(id)]) merged[Number(id)] = val;
      });
      return merged;
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formData.student, existingResultsByStudentId, assessmentComponents, editResult]);

  // Rebuild / repopulate bulk rows whenever students or existing results change.
  useEffect(() => {
    if (editResult || filteredStudents.length === 0) return;

    setBulkResults(prev => {
      const byStudentId = new Map(prev.map(r => [String(r.student_id), r]));

      return filteredStudents.map((student: Student) => {
        const existing = existingResultsByStudentId[String(student.id)];

        // Build componentScores from existing result's component_scores
        const seeded: Record<number, string> = {};
        if (existing?.component_scores?.length) {
          (existing.component_scores as any[]).forEach((cs: any) => {
            const val = parseFloat(cs.score || '0');
            if (val > 0) seeded[cs.component] = String(val);
          });
        }

        // A remark the teacher wrote shows in the box; an automatic one shows
        // as an empty box. undefined = nothing loaded yet, so the save leaves
        // the stored remark alone.
        const seededRemark = existing ? customRemark(existing.teacher_remark) : undefined;

        const current = byStudentId.get(String(student.id));
        if (!current) {
          return { student_id: student.id, student_name: student.full_name, componentScores: seeded, remarks: seededRemark };
        }

        // Merge — don't overwrite values the teacher has already typed
        const merged: Record<number, string> = { ...current.componentScores };
        Object.entries(seeded).forEach(([id, val]) => {
          if (!merged[Number(id)] && val) merged[Number(id)] = val;
        });
        return {
          ...current,
          componentScores: merged,
          remarks: current.remarks !== undefined ? current.remarks : seededRemark,
        };
      });
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filteredStudents, existingResultsByStudentId]);

  // Seed single-score rows when single-score mode is active
  useEffect(() => {
    if (scoringMode !== 'single') return;
    if (!filteredStudents.length) return;
    setBulkSingleScores(prev => {
      const next = { ...prev };
      (filteredStudents as Student[]).forEach(s => {
        const key = String(s.id);
        const ex = existingResultsByStudentId[key];
        if (!next[key] || (!next[key].markObtained && !next[key].maxMarks)) {
          next[key] = {
            markObtained: ex ? String(parseFloat(ex.mark_obtained || '0') || '') : '',
            maxMarks: ex ? String(parseFloat(ex.max_marks_obtainable || '100') || '100') : '100',
            remark: customRemark(ex?.academic_comment || ex?.teacher_remark),
            resultId: ex?.id,
          };
        }
      });
      return next;
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filteredStudents, existingResultsByStudentId, scoringMode]);

  useEffect(() => {
    if (editResult) {
      setupEditResult();
    }
  }, [editResult, teacherAssignments, currentTeacherId]);

  const setupEditResult = async () => {
    try {
      console.log('📝 Edit Result Data:', editResult);
      
      const studentId = (editResult.student?.id ?? editResult.student_id ?? editResult.student)?.toString();
      const subjectId = (editResult.subject?.id ?? editResult.subject_id ?? editResult.subject)?.toString();
      const examSessionId = (editResult.exam_session?.id ?? editResult.exam_session_id ?? editResult.exam_session)?.toString();
      

      setFormData({
        student: studentId,
        subject: subjectId,
        exam_session: examSessionId,
        status: editResult.status || 'DRAFT'
      });
      
      // Prefer student.education_level (most reliable); fall back to top-level field.
      // Explicitly exclude 'UNKNOWN' — that's a ResultActionsManager sentinel, not a real level.
      const rawLevel = String(
        editResult.student?.education_level ||
        (editResult.education_level !== 'UNKNOWN' ? editResult.education_level : '') ||
        ''
      );
      let normalizedLevel = rawLevel.replace(/_/g, ' ').toLowerCase().trim();
      if (normalizedLevel && normalizedLevel !== 'unknown') setSelectedEducationLevel(normalizedLevel);

      if (subjectId) {
        const subjectAssignments = teacherAssignments.filter(
          a => String(a.subject_id) === String(subjectId)
        );
        
        if (subjectAssignments.length > 0) {
          normalizedLevel = (subjectAssignments[0].education_level || '')
            .toString()
            .replace(/_/g, ' ')
            .toLowerCase()
            .trim();
          setSelectedEducationLevel(normalizedLevel);
          
          const upperLevel = (subjectAssignments[0].education_level || '')
            .toString()
            .replace(/\s+/g, '_')
            .toUpperCase();
          const configForLevel = scoringConfigs.find((c: any) => c.education_level === upperLevel && (c.is_default || c.is_active));
          setActiveScoringConfig(configForLevel || null);
          
          const classOptions = subjectAssignments.map(assignment => ({
            id: assignment.section_id,
            name: assignment.classroom_name,
            section_name: assignment.section_name,
            grade_level_name: assignment.grade_level_name,
            education_level: normalizedLevel,
            student_count: assignment.student_count
          }));
          
          setAvailableClasses(classOptions);
          
          if (studentId) {
            try {
              const studentClassPromises = classOptions.map(async (classOption) => {
                try {
                  const classStudents = await TeacherDashboardService.getStudentsForClass(classOption.id);
                  const studentExists = classStudents.find((s: Student) => s.id.toString() === studentId);
                  return studentExists ? classOption : null;
                } catch {
                  return null;
                }
              });
              
              const results = await Promise.all(studentClassPromises);
              const studentClass = results.find(result => result !== null);
              
              if (studentClass) {
                const classId = studentClass.id.toString();
                setSelectedClass(classId);
                
                const studentsData = await TeacherDashboardService.getStudentsForClass(studentClass.id);
                setFilteredStudents(studentsData);
              }
            } catch (error) {
              console.error('Error finding student class:', error);
            }
          }
        }
      }
      
      const educationLevel = normalizedLevel.replace(/\s+/g, '_').toUpperCase();

      // Nursery keeps its subject remark in academic_comment. An automatic
      // (grading-scale) remark shows as an empty box, so saving new scores
      // lets it follow the new grade instead of sticking.
      const extractedRemarks = customRemark(
        (educationLevel === 'NURSERY' ? editResult.academic_comment : '') ||
        editResult.teacher_remark ||
        editResult.remarks ||
        editResult.comment ||
        editResult.teacher_comment ||
        editResult.remark ||
        ''
      );
      
      console.log('📝 Education level:', educationLevel);
      
      const compScores: any[] = [...((editResult as any).component_scores ?? [])]
        .sort((a: any, b: any) => (a.display_order ?? 0) - (b.display_order ?? 0));
      const nonExamComps = compScores.filter((cs: any) => cs.component_type !== 'EXAM');
      const examComp     = compScores.find((cs: any)  => cs.component_type === 'EXAM');
      const scoreOf = (cs: any): string => String(parseFloat(cs?.score ?? '0') || 0);
      const leg     = (v: any):   string => String(v ?? 0);

      if (educationLevel === 'SENIOR_SECONDARY') {
        setAssessmentScores({
          test1: nonExamComps[0] ? scoreOf(nonExamComps[0]) : leg(editResult.first_test_score  ?? editResult.test1),
          test2: nonExamComps[1] ? scoreOf(nonExamComps[1]) : leg(editResult.second_test_score ?? editResult.test2),
          test3: nonExamComps[2] ? scoreOf(nonExamComps[2]) : leg(editResult.third_test_score  ?? editResult.test3),
          exam:  examComp        ? scoreOf(examComp)        : leg(editResult.exam_score         ?? editResult.exam),
          remarks: extractedRemarks,
        });
      } else if (educationLevel === 'NURSERY') {
        setAssessmentScores({
          max_marks_obtainable: leg(editResult.max_marks_obtainable ?? editResult.max_marks ?? 100),
          mark_obtained:        leg(editResult.mark_obtained ?? editResult.total_score ?? editResult.ca_score),
          remarks:       extractedRemarks,
          teacher_remark: editResult.teacher_remark ?? extractedRemarks,
        });
      } else if (educationLevel === 'PRIMARY' || educationLevel === 'JUNIOR_SECONDARY') {
        const caFields = [
          'ca_score', 'take_home_marks', 'appearance_marks',
          'practical_marks', 'project_marks', 'note_copying_marks',
        ] as const;
        const legacyCA = [
          editResult.continuous_assessment_score ?? editResult.ca_score,
          editResult.take_home_test_score        ?? editResult.take_home_marks,
          editResult.appearance_score            ?? editResult.appearance_marks,
          editResult.practical_score             ?? editResult.practical_marks,
          editResult.project_score               ?? editResult.project_marks,
          editResult.note_copying_score          ?? editResult.note_copying_marks,
        ];
        const caEntries: Record<string, string> = {};
        caFields.forEach((field, i) => {
          caEntries[field] = nonExamComps[i] ? scoreOf(nonExamComps[i]) : leg(legacyCA[i]);
        });
        setAssessmentScores({
          ...caEntries,
          ca_total:   leg(editResult.total_ca_score ?? editResult.ca_total),
          exam_score: examComp ? scoreOf(examComp) : leg(editResult.exam_score ?? editResult.exam),
          remarks:       extractedRemarks,
          teacher_remark: editResult.teacher_remark ?? extractedRemarks,
        });

        if (
          editResult.physical_development ||
          editResult.height_beginning ||
          editResult.health ||
          editResult.cleanliness ||
          editResult.general_conduct
        ) {
          setPhysicalDevelopment({
            height_beginning:             editResult.height_beginning ?? 0,
            height_end:                   editResult.height_end       ?? 0,
            weight_beginning:             editResult.weight_beginning ?? 0,
            weight_end:                   editResult.weight_end       ?? 0,
            nurse_comment:                editResult.nurse_comment    ?? '',
            physical_development:         editResult.physical_development         ?? '',
            health:                       editResult.health                       ?? '',
            cleanliness:                  editResult.cleanliness                  ?? '',
            general_conduct:              editResult.general_conduct              ?? '',
            physical_development_comment: editResult.physical_development_comment ?? '',
          });
        }
      } else {
        setAssessmentScores({
          ca_score:   nonExamComps[0] ? scoreOf(nonExamComps[0]) : leg(editResult.ca_score ?? editResult.continuous_assessment_score),
          exam_score: examComp        ? scoreOf(examComp)        : leg(editResult.exam_score ?? editResult.exam),
          remarks:       extractedRemarks,
          teacher_remark: editResult.teacher_remark ?? extractedRemarks,
        });
      }
      
      if (editResult.class_statistics || editResult.class_average) {
        setClassStatistics({
          class_average: editResult.class_statistics?.class_average ?? editResult.class_average ?? 0,
          highest_in_class: editResult.class_statistics?.highest_in_class ?? editResult.highest_in_class ?? 0,
          lowest_in_class: editResult.class_statistics?.lowest_in_class ?? editResult.lowest_in_class ?? 0,
          class_position: editResult.class_statistics?.class_position ?? editResult.class_position ?? editResult.position ?? 0,
          total_students: editResult.class_statistics?.total_students ?? editResult.total_students ?? 0
        });
      }
    } catch (error) {
      console.error('Error setting up edit result:', error);
      toast.error('Failed to load edit data');
    }
  };

  useEffect(() => {
    if (formData.subject && availableClasses.length === 1 && !selectedClass && !editResult) {
      const onlyClass = availableClasses[0];
      setSelectedClass(String(onlyClass.id));
      setTimeout(() => handleClassChange(String(onlyClass.id)), 0);
    }
  }, [availableClasses, formData.subject, selectedClass, editResult]);

  const loadTeacherData = async () => {
    try {
      setLoading(true);
      
      const teacherId = await TeacherDashboardService.getTeacherIdFromUser(user);
      if (!teacherId) {
        throw new Error('Teacher ID not found');
      }
      setCurrentTeacherId(teacherId);

      const subjects = await TeacherDashboardService.getTeacherSubjects(teacherId);
      
      const assignments: any[] = [];
      const uniqueSubjects: Subject[] = [];
      
      subjects.forEach(subject => {
        const existingSubject = uniqueSubjects.find(s => s.id === subject.id);
        if (!existingSubject) {
          uniqueSubjects.push({
            id: subject.id,
            name: subject.name,
            code: subject.code
          });
        }
        
        if (subject.assignments && Array.isArray(subject.assignments)) {
          subject.assignments.forEach((assignment: any) => {
            assignments.push({
              id: assignment.id,
              classroom_name: assignment.classroom_name || 'Unknown',
              section_name: assignment.section || 'Unknown',
              grade_level_name: assignment.grade_level || 'Unknown',
              education_level: assignment.education_level || 'Unknown',
              subject_name: subject.name,
              subject_code: subject.code,
              subject_id: subject.id,
              grade_level_id: assignment.grade_level_id,
              section_id: assignment.classroom_id,
              student_count: assignment.student_count || 0,
              periods_per_week: assignment.periods_per_week || 0
            });
          });
        }
      });
      
      setTeacherAssignments(assignments);
      setSubjects(uniqueSubjects);

      try {
        const s: any = await tenantService.getTenantSettings();
        setRemarkFromGradeLevels({
          NURSERY: !!s?.nursery_subject_remark_from_grade,
          PRIMARY: !!s?.primary_subject_remark_from_grade,
          JUNIOR_SECONDARY: !!s?.junior_secondary_subject_remark_from_grade,
          SENIOR_SECONDARY: !!s?.senior_secondary_subject_remark_from_grade,
        });
      } catch {
        setRemarkFromGradeLevels({}); // only a hint for teachers; saving is unaffected
      }

      const sessionsResponse = await ResultService.getExamSessions();
      const sessions = Array.isArray(sessionsResponse) ? sessionsResponse : [];
      setExamSessions(sessions as any);
      
      try {
        const configsResponse = await ResultSettingsService.getScoringConfigurations();
        const configsArray = Array.isArray(configsResponse)
          ? configsResponse
          : ((configsResponse as any)?.results || (configsResponse as any)?.data || []);
        setScoringConfigs(configsArray || []);
      } catch (e) {
        console.warn('Could not load scoring configurations.', e);
        setScoringConfigs([]);
      }
      
      try {
        const gradingSystemsResponse = await GradingService.getAll();
        const gradingSystemsArray = Array.isArray(gradingSystemsResponse) ? gradingSystemsResponse : [];
        setGradingSystems(gradingSystemsArray);

        if (gradingSystemsArray.length > 0) {
          const activeSystem = gradingSystemsArray.find((gs: any) => gs.is_active) || gradingSystemsArray[0];
          if (activeSystem?.id) {
            setGradingSystemId(activeSystem.id);
            // Load grade ranges for this system (nested or separate)
            const nestedGrades = activeSystem.grades;
            if (Array.isArray(nestedGrades) && nestedGrades.length > 0) {
              setGrades(nestedGrades);
            } else {
              try {
                const gradesData = await ResultSettingsService.getGrades({ grading_system: String(activeSystem.id) });
                setGrades(Array.isArray(gradesData) ? gradesData : []);
              } catch { setGrades([]); }
            }
          }
        } else {
          toast.warning('No grading systems configured. Please contact administrator.');
        }
      } catch (e: any) {
        console.error('Failed to load grading systems', e);
        toast.error('Could not load grading systems. Results may not save correctly.');
        setGradingSystems([]);
        setGrades([]);
      }
    } finally {
      setLoading(false);
    }
  };


  const handleSingleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateSingleForm()) return;

    try {
      setSaving(true);

      // ── Resolve education level (same multi-source logic as bulk single-score) ──
      const levelFromState = normalizeEducationLevelForApi(selectedEducationLevel);
      const subjectAssignment = teacherAssignments.find(a => String(a.subject_id) === String(formData.subject));
      const levelFromAssignment = normalizeEducationLevelForApi(subjectAssignment?.education_level || '');
      const levelFromName = inferLevelFromName(subjectAssignment?.classroom_name || '')
        || inferLevelFromName(subjectAssignment?.grade_level_name || '')
        || inferLevelFromName(subjectAssignment?.section_name || '')
        || inferLevelFromName(availableClasses[0]?.name || '');
      const level = (
        VALID_LEVELS.has(levelFromState)      ? levelFromState
        : VALID_LEVELS.has(levelFromAssignment) ? levelFromAssignment
        : VALID_LEVELS.has(levelFromName)       ? levelFromName
        : ''
      ) as any;

      if (!level) {
        toast.error('Could not determine education level. Please ensure the classroom has an education level configured.');
        setSaving(false);
        return;
      }

      // ── Resolve grading system ────────────────────────────────────────────────
      let gsId = gradingSystemId;
      if (gsId == null) {
        try {
          const gs = await GradingService.getAll();
          const active = gs.find((g: any) => g.is_active) || gs[0];
          if (active?.id) { gsId = active.id; setGradingSystemId(active.id); }
        } catch { /* backend will use default */ }
      }

      // An approved mark is locked, but the development details stay
      // open until the report card is published, so a refused mark must not
      // stop them being saved.
      let markLocked: any = null;
      const saveMark = async (save: () => Promise<unknown>, done: string) => {
        try {
          await save();
          toast.success(done);
        } catch (err: any) {
          if (err?.response?.status !== 403) throw err;
          markLocked = err;
        }
      };

      const saveDevelopmentDetails = async () => {
        // ── Save Development & Conduct + Height & Weight to the term report ──
        // These fields live on the term report (not the subject result), so they
        // need a separate API call. We upsert by student+exam_session.
        const termReportData: Record<string, unknown> = {};
        if (physicalDevelopment.physical_development !== undefined && physicalDevelopment.physical_development !== '')
          termReportData.physical_development = physicalDevelopment.physical_development;
        if (physicalDevelopment.health !== undefined && physicalDevelopment.health !== '')
          termReportData.health = physicalDevelopment.health;
        if (physicalDevelopment.cleanliness !== undefined && physicalDevelopment.cleanliness !== '')
          termReportData.cleanliness = physicalDevelopment.cleanliness;
        if (physicalDevelopment.general_conduct !== undefined && physicalDevelopment.general_conduct !== '')
          termReportData.general_conduct = physicalDevelopment.general_conduct;
        if (physicalDevelopment.physical_development_comment !== undefined)
          termReportData.physical_development_comment = physicalDevelopment.physical_development_comment;
        if (physicalDevelopment.height_beginning)
          termReportData.height_beginning = physicalDevelopment.height_beginning;
        if (physicalDevelopment.height_end)
          termReportData.height_end = physicalDevelopment.height_end;
        if (physicalDevelopment.weight_beginning)
          termReportData.weight_beginning = physicalDevelopment.weight_beginning;
        if (physicalDevelopment.weight_end)
          termReportData.weight_end = physicalDevelopment.weight_end;

        const hasDetails = Object.keys(termReportData).length > 0
          && !!formData.student && !!formData.exam_session;
        if (markLocked && !hasDetails) throw markLocked;

        if (hasDetails) {
          try {
            const report = await ResultService.getOrCreateTermReport(
              level, formData.student, formData.exam_session);
            await ResultService.upsertTermReportPhysicalDevelopment(level, report.id, termReportData);
            if (markLocked) {
              toast.info(`Development details saved. The mark was not changed: ${markLocked.message}`,
                { autoClose: 10000 });
            }
          } catch (trErr) {
            if (markLocked) throw trErr; // nothing was saved
            // Non-fatal: academic result is already saved; show a warning rather than failing.
            console.error('Failed to save term report fields:', trErr);
            toast.error('Academic result saved, but development/height data could not be saved. Please try again.');
          }
        }
      };

      // ── PATH A: Component-based scoring (teacher chose component mode) ─────────
      if (scoringMode === 'component' && assessmentComponents.length > 0) {
        // When the CA is already saved, the form shows a separate Exam Score
        // box. Its mark belongs to the exam component; without this it was
        // dropped on save.
        const componentValues: Record<number, string> = { ...singleComponentScores };
        if (hasCAViaComponents && !hasExamViaComponents) {
          const examComponent = assessmentComponents.find(c => c.component_type === 'EXAM');
          const structure = getAssessmentStructure(selectedEducationLevel, activeScoringConfig);
          const examField = (structure.fields.find(f => f === 'exam' || f === 'exam_score') ?? 'exam') as keyof AssessmentScores;
          const typed = assessmentScores[examField];
          if (examComponent && typed !== undefined && typed !== '') {
            const examMark = parseFloat(String(typed));
            const examMax = parseFloat(examComponent.max_score) || 0;
            if (isNaN(examMark) || examMark < 0 || (examMax > 0 && examMark > examMax)) {
              toast.error(`${examComponent.name} must be between 0 and ${examMax}`);
              setSaving(false);
              return;
            }
            componentValues[examComponent.id] = String(examMark);
          }
        }
        const scores = assessmentComponents
          .map(c => ({ component_id: c.id, score: parseFloat(componentValues[c.id] || '0') || 0 }))
          .filter(s => s.score > 0);

        if (scores.length === 0) {
          toast.error('Please enter at least one score before saving.');
          setSaving(false);
          return;
        }

        const entry: BulkComponentScoreEntry = {
          student: String(formData.student),
          subject: Number(formData.subject),
          exam_session: formData.exam_session,
          ...(gsId != null ? { grading_system: gsId } : {}),
          // The teacher's own remark, or blank for the server to take the
          // grading scale's remark for the FINAL grade. Not sent at all when
          // the pupil's saved result hasn't loaded, so nothing is overwritten.
          ...(assessmentScores.remarks !== undefined
            ? { teacher_remark: String(assessmentScores.remarks).trim() }
            : {}),
          scores,
        };

        await saveMark(
          () => ResultService.bulkRecordComponentScores(level, [entry]),
          editResult ? 'Result updated successfully!' : 'Result recorded successfully!');
        await saveDevelopmentDetails();
        onResultCreated();
        onClose();
        return;
      }

      // ── PATH B: No-component mode (Nursery — direct mark_obtained) ───────────
      const maxMarks = parseFloat(assessmentScores.max_marks_obtainable?.toString() || '100') || 100;
      const markObtained = parseFloat(assessmentScores.mark_obtained?.toString() || '0') || 0;
      // The grading scale works on percentages, so a mark out of 20 needs
      // converting before its remark is looked up.
      const pct = maxMarks > 0 ? (markObtained / maxMarks) * 100 : 0;
      const remark = customRemark(assessmentScores.remarks) || getAutomatedRemark(pct);

      const nurseryPayload: Record<string, unknown> = {
        max_marks_obtainable: maxMarks,
        mark_obtained: markObtained,
        academic_comment: remark,  // primary field for Nursery
        teacher_remark: remark,    // also populate so generic display components pick it up
        status: formData.status,
        ...(gsId != null ? { grading_system: gsId } : {}),
      };

      if (editResult) {
        const candidates = [editResult?.id, editResult?.pk, editResult?.result_id, editResult?.result?.id];
        // Result ids are UUIDs; reading them as numbers refused every edit here.
        const finalId = candidates.find(v => v != null && v !== '');
        if (!finalId) {
          toast.error('Cannot update: missing result ID. Please refresh and try again.');
          setSaving(false);
          return;
        }
        await saveMark(
          () => ResultService.updateSubjectResult(level, String(finalId), nurseryPayload),
          'Result updated successfully!');
      } else {
        const existing = existingResultsByStudentId[formData.student];
        if (existing?.id) {
          await saveMark(
            () => ResultService.updateSubjectResult(level, String(existing.id), nurseryPayload),
            'Result updated successfully!');
        } else {
          await saveMark(
            () => ResultService.createSubjectResult(level, {
              ...nurseryPayload,
              student: formData.student,
              subject: formData.subject,
              exam_session: formData.exam_session,
            }),
            'Result recorded successfully!');
        }
      }

      await saveDevelopmentDetails();

      onResultCreated();
      onClose();
    } catch (error: any) {
      console.error('Error saving result:', error);
      toast.error(error?.response?.data?.non_field_errors?.[0] || error?.message || 'Failed to save result');
    } finally {
      setSaving(false);
    }
  };

  const handleBulkSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateBulkForm()) return;

    try {
      setSaving(true);

      // ── Single-score mode (teacher chose single mode or no components exist) ──
      if (scoringMode === 'single') {
        // Resolve education level from multiple fallback sources in priority order.
        // selectedEducationLevel can be empty when the Nursery classroom's
        // grade_level.education_level is null in the DB (assignment returns null).
        const levelFromState = normalizeEducationLevelForApi(selectedEducationLevel);

        const subjectAssignment = teacherAssignments.find(a => String(a.subject_id) === String(formData.subject));
        const levelFromAssignment = normalizeEducationLevelForApi(subjectAssignment?.education_level || '');

        // Name-based inference as final fallback
        const levelFromName = inferLevelFromName(subjectAssignment?.classroom_name || '')
          || inferLevelFromName(subjectAssignment?.grade_level_name || '')
          || inferLevelFromName(subjectAssignment?.section_name || '')
          || inferLevelFromName(availableClasses[0]?.name || '')
          || inferLevelFromName(availableClasses[0]?.grade_level_name || '');

        const level = (
          VALID_LEVELS.has(levelFromState)    ? levelFromState
          : VALID_LEVELS.has(levelFromAssignment) ? levelFromAssignment
          : VALID_LEVELS.has(levelFromName)   ? levelFromName
          : ''
        ) as any;

        if (!level) {
          toast.error('Could not determine education level. Please ensure the classroom has an education level configured.');
          setSaving(false);
          return;
        }
        const toSave = (filteredStudents as Student[]).filter(
          s => parseFloat(bulkSingleScores[String(s.id)]?.markObtained || '0') > 0
        );
        if (toSave.length === 0) {
          toast.error('Please enter marks for at least one student');
          return;
        }

        let gsId = gradingSystemId;
        if (gsId == null) {
          try {
            const gs = await GradingService.getAll();
            const active = gs.find((g: any) => g.is_active) || gs[0];
            if (active?.id) { gsId = active.id; setGradingSystemId(active.id); }
          } catch { /* backend will use default */ }
        }

        await Promise.all(toSave.map(async (s: Student) => {
          const entry = bulkSingleScores[String(s.id)];
          const pct = parseFloat(entry.maxMarks) > 0
            ? (parseFloat(entry.markObtained) / parseFloat(entry.maxMarks)) * 100 : 0;
          const autoRemark = getAutomatedRemark(pct);
          const payload: Record<string, unknown> = {
            student: s.id,
            subject: Number(formData.subject),
            exam_session: formData.exam_session,
            mark_obtained: parseFloat(entry.markObtained) || 0,
            max_marks_obtainable: parseFloat(entry.maxMarks) || 100,
            academic_comment: customRemark(entry.remark) || autoRemark,
            ...(gsId != null ? { grading_system: gsId } : {}),
          };
          if (entry.resultId) {
            await ResultService.updateSubjectResult(level, entry.resultId, payload);
          } else {
            await ResultService.createSubjectResult(level, payload);
          }
        }));

        toast.success(`${toSave.length} result(s) recorded successfully!`);
        onResultCreated();
        onClose();
        return;
      }
      // ─────────────────────────────────────────────────────────────────────────

      const validResults = bulkResults.filter(r =>
        assessmentComponents.some(c => (parseFloat(r.componentScores[c.id] || '0') || 0) > 0)
      );

      if (validResults.length === 0) {
        toast.error('Please enter scores for at least one student');
        return;
      }

      let gsId = gradingSystemId;
      if (gsId == null) {
        try {
          const gs = await GradingService.getAll();
          const active = gs.find(g => g.is_active) || gs[0];
          if (active?.id) { gsId = active.id; setGradingSystemId(active.id); }
        } catch { /* no grading system — backend will use default */ }
      }

      const level = normalizeEducationLevelForApi(selectedEducationLevel);

      const entries: BulkComponentScoreEntry[] = validResults.map(r => ({
        student: String(r.student_id),
        subject: Number(formData.subject),
        exam_session: formData.exam_session,
        grading_system: gsId ?? undefined,
        // The teacher's own remark, or blank for the server to take the
        // grading scale's remark for the FINAL grade. Left out when the
        // pupil's saved result hasn't loaded, so nothing is overwritten.
        ...(r.remarks !== undefined ? { teacher_remark: r.remarks.trim() } : {}),
        scores: assessmentComponents
          .map(c => ({ component_id: c.id, score: parseFloat(r.componentScores[c.id] || '0') || 0 }))
          .filter(s => s.score > 0),
      }));

      const { skipped_locked: skipped = [] } =
        await ResultService.bulkRecordComponentScores(level as any, entries);

      toast.success(`${validResults.length - skipped.length} result(s) recorded successfully!`);
      if (skipped.length) {
        toast.error(`Not changed, already approved or published: ${skipped.join(', ')}`, { autoClose: 10000 });
      }
      onResultCreated();
      onClose();
    } catch (error: any) {
      console.error('Error saving bulk results:', error);
      toast.error(error.response?.data?.error || error.message || 'Failed to save results');
    } finally {
      setSaving(false);
    }
  };

  const validateSingleForm = () => {
    if (!formData.student)      { toast.error('Please select a student');       return false; }
    if (!formData.subject)      { toast.error('Please select a subject');        return false; }
    if (!selectedClass)         { toast.error('Please select a class');          return false; }
    if (!formData.exam_session) { toast.error('Please select an exam session');  return false; }

    // Only Nursery stores a single total mark. Primary, JSS and SSS keep their
    // scores per assessment component, so a single mark sent for them was
    // silently dropped and the pupil got a result with no score.
    if (scoringMode === 'single' && effectiveLevel && effectiveLevel !== 'NURSERY') {
      toast.error('Single-score entry is only for Nursery. Ask your admin to set up assessment components for this level, then record by component.');
      return false;
    }

    // ── Case 1: component-based mode (teacher chose component mode) ──────────
    if (scoringMode === 'component' && assessmentComponents.length > 0 && !hasCAViaComponents) {
      const hasAny = assessmentComponents.some(
        c => parseFloat(singleComponentScores[c.id] || '0') > 0
      );
      if (!hasAny) {
        toast.error('Please enter at least one score before saving.');
        return false;
      }
      for (const comp of assessmentComponents) {
        const val = parseFloat(singleComponentScores[comp.id] || '0') || 0;
        const max = parseFloat(comp.max_score) || 0;
        if (val < 0 || (max > 0 && val > max)) {
          toast.error(`${comp.name} must be between 0 and ${max}`);
          return false;
        }
      }
      return true;
    }

    // ── Case 2: CA already recorded via components (panel is read-only) ──────
    if (hasCAViaComponents) return true;

    // ── Case 3: single-score mode (teacher chose single, or no components) ───
    if (scoringMode === 'single') {
      const mark = parseFloat(assessmentScores.mark_obtained?.toString() || '0') || 0;
      const max  = parseFloat(assessmentScores.max_marks_obtainable?.toString() || '100') || 100;
      if (mark <= 0) {
        toast.error('Please enter the mark obtained before saving.');
        return false;
      }
      if (mark > max) {
        toast.error(`Mark obtained (${mark}) cannot exceed max marks (${max}).`);
        return false;
      }
      return true;
    }

    return true;
  };

  const validateBulkForm = () => {
    if (!formData.subject) { toast.error('Please select a subject'); return false; }
    if (!selectedClass)    { toast.error('Please select a class');   return false; }
    if (!formData.exam_session) { toast.error('Please select an exam session'); return false; }

    // Only Nursery stores a single total mark. Primary, JSS and SSS keep their
    // scores per assessment component, so a single mark sent for them was
    // silently dropped and the pupil got a result with no score.
    if (scoringMode === 'single' && effectiveLevel && effectiveLevel !== 'NURSERY') {
      toast.error('Single-score entry is only for Nursery. Ask your admin to set up assessment components for this level, then record by component.');
      return false;
    }

    // Single-score mode (no components configured)
    if (scoringMode === 'single') {
      const hasAny = (filteredStudents as Student[]).some(
        s => parseFloat(bulkSingleScores[String(s.id)]?.markObtained || '0') > 0
      );
      if (!hasAny) { toast.error('Please enter marks for at least one student'); return false; }
      return true;
    }

    const valid = bulkResults.filter(r =>
      assessmentComponents.some(c => (parseFloat(r.componentScores[c.id] || '0') || 0) > 0)
    );
    if (valid.length === 0) {
      toast.error('Please enter scores for at least one student');
      return false;
    }

    for (const result of valid) {
      for (const comp of assessmentComponents) {
        const raw = result.componentScores[comp.id];
        if (!raw || raw === '') continue;
        const val = parseFloat(raw);
        const max = parseFloat(comp.max_score);
        if (isNaN(val) || val < 0 || val > max) {
          toast.error(`Invalid ${comp.name} for ${result.student_name}. Must be 0–${max}`);
          return false;
        }
      }
    }
    return true;
  };

  const updateComponentScore = (index: number, componentId: number, value: string) => {
    setBulkResults(prev => {
      const updated = prev.map((row, i) => {
        if (i !== index) return row;
        return { ...row, componentScores: { ...row.componentScores, [componentId]: value } };
      });
      setTimeout(recomputeClassStats, 0);
      return updated;
    });
  };

  const updateBulkRemark = (index: number, value: string) => {
    setBulkResults(prev => prev.map((row, i) => (i === index ? { ...row, remarks: value } : row)));
  };

  const updateAssessmentScore = (field: keyof AssessmentScores, value: string) => {
    setAssessmentScores(prev => {
      const updated = { ...prev, [field]: value };
      
      const structure = getAssessmentStructure(selectedEducationLevel, activeScoringConfig);
      if (structure.type === 'primary' || structure.type === 'junior') {
        const caScore    = parseFloat(updated.ca_score?.toString() || '0');
        const takeHome   = parseFloat(updated.take_home_marks?.toString() || '0');
        const appearance = parseFloat(updated.appearance_marks?.toString() || '0');
        const practical  = parseFloat(updated.practical_marks?.toString() || '0');
        const project    = parseFloat(updated.project_marks?.toString() || '0');
        const noteCopying = parseFloat(updated.note_copying_marks?.toString() || '0');
        updated.ca_total = (caScore + takeHome + appearance + practical + project + noteCopying).toString();
      }
      
      return updated;
    });
    setTimeout(recomputeClassStats, 0);
  };

  const updatePhysicalDevelopment = (field: keyof PhysicalDevelopment, value: string | number) => {
    setPhysicalDevelopment(prev => ({ ...prev, [field]: value }));
  };

  // Derive grade letter from the school's configured grading system.
  // Falls back to empty string if grading system is not loaded yet.
  const getGrade = (total: number): string => {
    if (grades.length > 0) {
      const range = grades.find((g: any) =>
        total >= parseFloat(String(g.min_score)) && total <= parseFloat(String(g.max_score))
      );
      return range?.grade || '';
    }
    return '';
  };

  // Grade color using the is_passing flag from the loaded grading system.
  const getGradeColor = (grade: string): string => {
    if (grades.length > 0) {
      const range = grades.find((g: any) => g.grade === grade);
      if (range) {
        return range.is_passing
          ? 'text-primary-600 bg-primary-100'
          : 'text-red-600 bg-red-100';
      }
    }
    return 'text-gray-600 bg-gray-100';
  };

  // Default teacher remark: the grade's remark in the grading system (A+ -> Distinction),
  // then its description, the same order as the backend's _auto_remark. Description came
  // first here, so God's Treasure's JSS/SSS results saved "This is fourt best in school
  // or subject" instead of "Merit". Empty string lets the backend fill it in.
  const getAutomatedRemark = (total: number): string => {
    if (grades.length > 0) {
      const range = grades.find((g: any) =>
        total >= parseFloat(String(g.min_score)) && total <= parseFloat(String(g.max_score))
      );
      return range?.remark || range?.description || '';
    }
    return '';
  };

  const resetForm = () => {
    setFormData({
      student: '',
      subject: '',
      exam_session: '',
      status: 'DRAFT'
    });
    setAssessmentScores({});
    setSingleComponentScores({});
    setClassStatistics({});
    setPhysicalDevelopment({});
    setBulkResults([]);
    remarkSeedRef.current = '';
    setFilteredStudents([]);
    setSelectedEducationLevel('');
    setAvailableClasses([]);
    setSelectedClass('');
  };

  const handleClose = () => {
    resetForm();
    onClose();
  };

  // ── Effective education level for render (mirrors submit-time resolution) ───
  const effectiveLevel = (() => {
    const fromState = normalizeEducationLevelForApi(selectedEducationLevel);
    if (VALID_LEVELS.has(fromState)) return fromState;
    const a = teacherAssignments.find(x => String(x.subject_id) === String(formData.subject));
    return inferLevelFromName(a?.classroom_name || '')
      || inferLevelFromName(a?.grade_level_name || '')
      || inferLevelFromName(a?.section_name || '')
      || inferLevelFromName(availableClasses[0]?.name || '');
  })();

  const _createModeResult = !editResult && formData.student
    ? (existingResultsByStudentId[formData.student] ?? null)
    : null;

  const _sourceResult = editResult ?? _createModeResult;
  const _existingCompScores: any[] = (_sourceResult as any)?.component_scores ?? [];
  const hasCAViaComponents   = !!_sourceResult && _existingCompScores.some((cs: any) => cs.component_type !== 'EXAM');
  const hasExamViaComponents = !!_sourceResult && _existingCompScores.some((cs: any) => cs.component_type === 'EXAM');
  const allScoresViaComponents = hasCAViaComponents && hasExamViaComponents;

  // Single-mode component total (for live preview)
  const singleCompTotal = assessmentComponents.reduce(
    (sum, c) => sum + (parseFloat(singleComponentScores[c.id] || '0') || 0), 0
  );

  // renderAssessmentFields removed — replaced by the three-case inline render
  // (CASE 1: singleComponentScores inputs, CASE 2: read-only CA panel, CASE 3: single-score)

  const renderComponentScorePanel = () => {
    const compScores: any[] = [...((_sourceResult as any)?.component_scores ?? [])]
      .sort((a: any, b: any) => (a.display_order ?? 0) - (b.display_order ?? 0));

    const caComps    = compScores.filter((cs: any) => cs.component_type !== 'EXAM');
    const examComp   = compScores.find((cs: any)  => cs.component_type === 'EXAM');
    const caTotal    = parseFloat(String((_sourceResult as any)?.ca_total    ?? 0)) || 0;
    const totalScore = parseFloat(String((_sourceResult as any)?.total_score ?? 0)) || 0;

    const structure     = getAssessmentStructure(selectedEducationLevel, activeScoringConfig);
    const examFieldName = (structure.fields.find(f => f === 'exam' || f === 'exam_score') ?? 'exam') as keyof AssessmentScores;
    const examIdx       = structure.fields.indexOf(examFieldName as string);
    const examLabel     = examIdx >= 0 ? structure.labels[examIdx]    : 'Exam Score';
    const examMax       = examIdx >= 0 ? structure.maxValues[examIdx] : 100;

    // ── FIX 4: Seed exam input from existing exam component score on first render ──
    // This is a render-time seed: if the field is empty but examComp has a score, show it.
    const examInputValue = assessmentScores[examFieldName] !== undefined && assessmentScores[examFieldName] !== ''
      ? assessmentScores[examFieldName]
      : examComp
        ? (parseFloat(examComp.score ?? '0') > 0 ? String(parseFloat(examComp.score)) : '')
        : extractExamScoreFromResult(_sourceResult);

    return (
      <div className="space-y-5">

        {/* ── Info banner ── */}
        <div className="flex items-start gap-3 bg-primary-50 dark:bg-primary-950/30 border border-primary-200 dark:border-primary-800 rounded-xl px-4 py-3">
          <Info className="w-4 h-4 text-primary-500 mt-0.5 flex-shrink-0" />
          <div>
            <p className="text-sm font-semibold text-primary-700 dark:text-primary-300">
              CA scores recorded via Assessment Components
            </p>
            <p className="text-xs text-primary-500 dark:text-primary-400 mt-0.5">
              Use <span className="font-medium">"Record by Component"</span> to modify individual CA scores.
            </p>
          </div>
        </div>

        {/* ── CA component scores — read-only ── */}
        <div>
          <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-3 flex items-center gap-2">
            <Lock className="w-4 h-4 text-gray-400" />
            CA Assessment Scores (read-only)
          </h4>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            {caComps.map((cs: any) => (
              <div key={cs.id} className="bg-gray-50 dark:bg-gray-800 rounded-lg p-3 border border-gray-200 dark:border-gray-700">
                <p className="text-xs font-medium text-gray-500 dark:text-gray-400 truncate">{cs.component_name}</p>
                <p className="text-lg font-bold text-gray-800 dark:text-gray-200 mt-0.5">
                  {parseFloat(cs.score || '0')}
                  <span className="text-xs font-normal text-gray-400 ml-1">/ {cs.max_score}</span>
                </p>
              </div>
            ))}

            {/* CA Total badge */}
            <div className="bg-primary-50 dark:bg-primary-950/30 rounded-lg p-3 border border-primary-200 dark:border-primary-800">
              <p className="text-xs font-medium text-primary-500 dark:text-primary-400">CA Total</p>
              <p className="text-lg font-bold text-primary-700 dark:text-primary-300 mt-0.5">{caTotal}</p>
            </div>
          </div>
        </div>

        {/* ── Exam score ── */}
        {!examComp ? (
          <div>
            <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-3 flex items-center gap-2">
              <BarChart3 className="w-4 h-4" />
              Exam Score
            </h4>
            <div className="max-w-xs">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                {examLabel}
              </label>
              <input
                type="number"
                min="0"
                max={examMax}
                step="0.1"
                value={examInputValue || ''}
                onChange={e => updateAssessmentScore(examFieldName, e.target.value)}
                className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                placeholder={`0–${examMax}`}
              />
            </div>
          </div>
        ) : (
          /* Exam also recorded via component — read-only */
          <div>
            <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-3 flex items-center gap-2">
              <Lock className="w-4 h-4 text-gray-400" />
              Exam Score (read-only)
            </h4>
            <div className="inline-block bg-gray-50 dark:bg-gray-800 rounded-lg p-3 border border-gray-200 dark:border-gray-700">
              <p className="text-xs font-medium text-gray-500 dark:text-gray-400">{examComp.component_name}</p>
              <p className="text-lg font-bold text-gray-800 dark:text-gray-200 mt-0.5">
                {parseFloat(examComp.score || '0')}
                <span className="text-xs font-normal text-gray-400 ml-1">/ {examComp.max_score}</span>
              </p>
            </div>
          </div>
        )}

        {/* ── Total / Grade summary ── */}
        {totalScore > 0 && (
          <div className="bg-primary-50 dark:bg-primary-900/20 rounded-lg p-4">
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium text-primary-800 dark:text-primary-200">Total Score</span>
              <span className="text-2xl font-bold text-primary-600 dark:text-primary-400">{totalScore}</span>
            </div>
            <div className="mt-2">
              <span className={`inline-flex items-center px-3 py-1 rounded-full text-sm font-medium ${getGradeColor(getGrade(totalScore))}`}>
                Grade: {getGrade(totalScore)}
              </span>
            </div>
          </div>
        )}
      </div>
    );
  };

  const renderClassStatistics = (stats: ClassStatistics) => {
    const structure = getAssessmentStructure(selectedEducationLevel, activeScoringConfig);
    if (!structure.showClassStatistics) return null;

    return (
      <div className="space-y-4">
        <h4 className="text-lg font-medium text-gray-900 dark:text-white flex items-center">
          <TrendingUp className="w-5 h-5 mr-2" />
          Class Statistics
        </h4>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {[
            { label: 'Class Average (auto)',    value: stats.class_average },
            { label: 'Highest in Class (auto)', value: stats.highest_in_class },
            { label: 'Lowest in Class (auto)',  value: stats.lowest_in_class },
            { label: 'Class Position (auto)',   value: stats.class_position },
          ].map(({ label, value }) => (
            <div key={label}>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">{label}</label>
              <input
                type="number"
                value={value || ''}
                readOnly
                className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg bg-gray-50 dark:bg-gray-800 text-gray-700 dark:text-gray-300"
              />
            </div>
          ))}
        </div>
      </div>
    );
  };

  const renderPhysicalDevelopment = (
    physical: PhysicalDevelopment,
    onUpdate: (field: keyof PhysicalDevelopment, value: string | number) => void
  ) => {
    const structure = getAssessmentStructure(selectedEducationLevel, activeScoringConfig);
    if (!structure.showPhysicalDevelopment) return null;

    const isNursery = effectiveLevel === 'NURSERY';

    const conductRows: { label: string; field: keyof PhysicalDevelopment }[] = [
      { label: 'Physical Development', field: 'physical_development' },
      { label: 'Health',               field: 'health' },
      { label: 'Cleanliness',          field: 'cleanliness' },
      { label: 'General Conduct',      field: 'general_conduct' },
    ];

    return (
      <div className="space-y-6">

        {/* ── Development & Conduct (Nursery only) ─────────────────────── */}
        {isNursery && (
          <div className="space-y-4">
            <h4 className="text-lg font-medium text-gray-900 dark:text-white flex items-center gap-2">
              <Users className="w-5 h-5" />
              Development &amp; Conduct
            </h4>
            <p className="text-xs text-gray-500 dark:text-gray-400 -mt-2">
              Rate each area. These are saved per term to the student's report card.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {conductRows.map(({ label, field }) => (
                <div key={field}>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                    {label}
                  </label>
                  <select
                    value={(physical[field] as string) || ''}
                    onChange={(e) => onUpdate(field, e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white bg-white dark:bg-gray-700"
                  >
                    <option value="">— Select rating —</option>
                    {CONDUCT_CHOICES.map((c) => (
                      <option key={c} value={c}>{c}</option>
                    ))}
                  </select>
                </div>
              ))}
              <div className="md:col-span-2">
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                  Development Comment
                </label>
                <textarea
                  value={physical.physical_development_comment || ''}
                  onChange={(e) => onUpdate('physical_development_comment', e.target.value)}
                  rows={2}
                  placeholder="Optional comment on the student's development and conduct..."
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                />
              </div>
            </div>
          </div>
        )}

        {/* ── Height & Weight ───────────────────────────────────────────── */}
        <div className="space-y-4">
          <h4 className="text-lg font-medium text-gray-900 dark:text-white flex items-center gap-2">
            <Users className="w-5 h-5" />
            Height &amp; Weight
          </h4>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {([
              { label: 'Height — Beginning (cm)', field: 'height_beginning' as const, step: '1' },
              { label: 'Height — End (cm)',        field: 'height_end'       as const, step: '1' },
              { label: 'Weight — Beginning (kg)',  field: 'weight_beginning' as const, step: '0.1' },
              { label: 'Weight — End (kg)',         field: 'weight_end'       as const, step: '0.1' },
            ] as { label: string; field: 'height_beginning' | 'height_end' | 'weight_beginning' | 'weight_end'; step: string }[]).map(
              ({ label, field, step }) => (
                <div key={field}>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                    {label}
                  </label>
                  <input
                    type="number"
                    min="0"
                    step={step}
                    value={physical[field] || ''}
                    onChange={(e) => onUpdate(field, parseFloat(e.target.value) || 0)}
                    className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                  />
                </div>
              )
            )}
            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                Nurse's Comment
              </label>
              <textarea
                value={physical.nurse_comment || ''}
                onChange={(e) => onUpdate('nurse_comment', e.target.value)}
                rows={2}
                className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
              />
            </div>
          </div>
        </div>

      </div>
    );
  };

  // Tells the teacher whether what they type will print on the report card.
  const remarksFromScale = !!remarkFromGradeLevels[effectiveLevel];
  const renderRemarkNote = () => (
    remarksFromScale ? (
      <div className="flex items-start gap-2 text-xs rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/20 text-amber-800 dark:text-amber-300 px-3 py-2">
        <Info className="w-4 h-4 flex-shrink-0 mt-0.5" />
        <span>
          Report cards for this level print the grading scale's remark (for example "Distinction"), so remarks typed here
          won't appear on them. They're still saved, in case the school switches to teacher's remarks.
        </span>
      </div>
    ) : (
      <p className="text-xs text-gray-500 dark:text-gray-400">
        Remarks are optional. Leave a box empty to use the grading scale's remark for the final grade.
      </p>
    )
  );

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
      <div className="bg-white dark:bg-gray-800 rounded-lg max-w-4xl w-full max-h-[90vh] overflow-y-auto">
        <div className="p-6">
          <div className="flex items-center justify-between mb-6">
            <h3 className="text-xl font-semibold text-gray-900 dark:text-white">
              {editResult ? 'Edit Result' : 'Record Student Result'}
            </h3>
            <button
              onClick={handleClose}
              className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
            >
              <X className="w-6 h-6" />
            </button>
          </div>

          <div className="border-b border-gray-200 dark:border-gray-700 mb-6">
            <nav className="-mb-px flex space-x-8">
              <button
                onClick={() => setActiveTab('single')}
                disabled={!!editResult}
                className={`py-2 px-1 border-b-2 font-medium text-sm ${
                  activeTab === 'single'
                    ? 'border-primary-500 text-primary-600 dark:text-primary-400'
                    : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400'
                } ${editResult ? 'opacity-50 cursor-not-allowed' : ''}`}
              >
                <User className="w-4 h-4 inline mr-2" />
                Single Result
              </button>
              <button
                onClick={() => setActiveTab('bulk')}
                disabled={!!editResult}
                className={`py-2 px-1 border-b-2 font-medium text-sm ${
                  activeTab === 'bulk'
                    ? 'border-primary-500 text-primary-600 dark:text-primary-400'
                    : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400'
                } ${editResult ? 'opacity-50 cursor-not-allowed' : ''}`}
              >
                <FileText className="w-4 h-4 inline mr-2" />
                Bulk Results
              </button>
            </nav>
          </div>

          {/* ── Scoring Mode Toggle ─────────────────────────────────────────────────
               Shown when assessment components ARE configured for the level so
               the school can freely choose between component-based and single-score
               recording. Hidden when no components exist (single is the only option). ── */}
          {!loading && assessmentComponents.length > 0 && effectiveLevel && (
            <div className="flex items-center gap-3 mb-5 p-3 bg-gray-50 dark:bg-gray-700/40 rounded-xl border border-gray-200 dark:border-gray-600">
              <span className="text-sm font-medium text-gray-600 dark:text-gray-300 shrink-0">Score entry mode:</span>
              <div className="flex rounded-lg border border-gray-300 dark:border-gray-500 overflow-hidden text-sm font-medium">
                <button
                  type="button"
                  onClick={() => setScoringMode('component')}
                  className={`px-4 py-1.5 transition-colors ${
                    scoringMode === 'component'
                      ? 'bg-primary-600 text-white'
                      : 'bg-white dark:bg-gray-800 text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700'
                  }`}
                >
                  By Component ({assessmentComponents.length})
                </button>
                {effectiveLevel === 'NURSERY' && (
                <button
                  type="button"
                  onClick={() => setScoringMode('single')}
                  className={`px-4 py-1.5 transition-colors border-l border-gray-300 dark:border-gray-500 ${
                    scoringMode === 'single'
                      ? 'bg-primary-600 text-white'
                      : 'bg-white dark:bg-gray-800 text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700'
                  }`}
                >
                  Single Score
                </button>
                )}
              </div>
              <p className="text-xs text-gray-400 dark:text-gray-500 hidden sm:block">
                {scoringMode === 'component'
                  ? 'Enter a score for each assessment component'
                  : 'Enter one total mark and the maximum obtainable'}
              </p>
            </div>
          )}

          {!loading && formData.subject && effectiveLevel && effectiveLevel !== 'NURSERY' && assessmentComponents.length === 0 && (
            <div className="flex items-start gap-2 mb-5 text-sm rounded-xl border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-900/20 text-red-700 dark:text-red-300 px-4 py-3">
              <Info className="w-4 h-4 flex-shrink-0 mt-0.5" />
              <span>
                No assessment components (CA, Exam and so on) are set up for this level, so scores can't be saved yet.
                Ask your school admin to set them up under Exams &amp; Results settings.
              </span>
            </div>
          )}

          {loading ? (
            <div className="flex items-center justify-center h-32">
              <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary-600"></div>
            </div>
          ) : (
            <>
              {activeTab === 'single' && (
                <form onSubmit={handleSingleSubmit} className="space-y-6">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Subject *
                      </label>
                      <select
                        value={formData.subject}
                        onChange={(e) => {
                          setFormData(prev => ({ ...prev, subject: e.target.value, student: '' }));
                          setSingleComponentScores({});
                          handleSubjectChange(e.target.value, !!editResult);
                        }}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white disabled:opacity-50 disabled:cursor-not-allowed"
                        required
                        disabled={!!editResult}
                      >
                        <option value="">Select Subject</option>
                        {subjects.map(subject => (
                          <option key={subject.id} value={subject.id}>
                            {subject.name} ({subject.code})
                          </option>
                        ))}
                      </select>
                      {editResult && (
                        <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                          Cannot change subject for existing result
                        </p>
                      )}
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Class *
                      </label>
                      <select
                        value={selectedClass}
                        onChange={(e) => {
                          setSelectedClass(e.target.value);
                          setFormData(prev => ({ ...prev, student: '' }));
                          setSingleComponentScores({});
                          handleClassChange(e.target.value);
                        }}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white disabled:opacity-50 disabled:cursor-not-allowed"
                        required
                        disabled={!!editResult || !formData.subject || availableClasses.length === 0}
                      >
                        <option value="">Select Class</option>
                        {availableClasses.map(classOption => (
                          <option key={classOption.id} value={classOption.id}>
                            {classOption.grade_level_name} {classOption.section_name} ({classOption.student_count} students)
                          </option>
                        ))}
                      </select>
                      {editResult && (
                        <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                          Cannot change class for existing result
                        </p>
                      )}
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Exam Session *
                      </label>
                      <select
                        value={formData.exam_session}
                        onChange={(e) => setFormData(prev => ({ ...prev, exam_session: e.target.value }))}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white disabled:opacity-50 disabled:cursor-not-allowed"
                        required
                        disabled={!!editResult}
                      >
                        <option value="">Select Exam Session</option>
                        {examSessions.map(session => (
                          <option key={session.id} value={session.id}>
                            {session.academic_session?.name} - {(session as any).term_name || session.name}{(session as any).exam_type_name ? ` (${(session as any).exam_type_name})` : ''}
                          </option>
                        ))}
                      </select>
                      {editResult && (
                        <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                          Cannot change exam session for existing result
                        </p>
                      )}
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Student *
                      </label>
                      <select
                        value={formData.student}
                        onChange={(e) => setFormData(prev => ({ ...prev, student: e.target.value }))}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white disabled:opacity-50 disabled:cursor-not-allowed"
                        required
                        disabled={!!editResult || !selectedClass || filteredStudents.length === 0}
                      >
                        <option value="">Select Student</option>
                        {filteredStudents.map(student => (
                          <option key={student.id} value={student.id}>
                            {student.full_name}
                          </option>
                        ))}
                      </select>
                      {editResult && (
                        <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                          Cannot change student for existing result
                        </p>
                      )}
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Status
                      </label>
                      <select
                        value={formData.status}
                        onChange={(e) => setFormData(prev => ({ ...prev, status: e.target.value }))}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                      >
                        <option value="DRAFT">Draft</option>
                        <option value="PUBLISHED">Published</option>
                        <option value="APPROVED">Approved</option>
                      </select>
                    </div>
                
                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Grading System *
                      </label>
                      <select
                        value={gradingSystemId || ''}
                        onChange={(e) => setGradingSystemId(Number(e.target.value))}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                        required
                      >
                        <option value="">Select Grading System</option>
                        {gradingSystems.map(gs => (
                          <option key={gs.id} value={gs.id}>
                            {gs.name} {gs.is_active && '(Active)'}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* Show score section as soon as subject + class selected (effectiveLevel resolved) */}
                  {effectiveLevel && formData.subject && selectedClass && (
                    <>
                      {/* ── CASE 1: Component mode (teacher chose component and components exist) ── */}
                      {scoringMode === 'component' && assessmentComponents.length > 0 && !hasCAViaComponents && (
                        <div className="bg-gray-50 dark:bg-gray-700 rounded-lg p-4 space-y-4">
                          <h4 className="text-base font-semibold text-gray-900 dark:text-white flex items-center gap-2">
                            <BarChart3 className="w-4 h-4" />
                            Assessment Scores
                            <span className="text-xs font-normal text-gray-400 ml-1">
                              ({assessmentComponents.length} component{assessmentComponents.length !== 1 ? 's' : ''})
                            </span>
                          </h4>
                          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                            {assessmentComponents.map(comp => (
                              <div key={comp.id}>
                                <label className="block text-xs font-medium text-gray-600 dark:text-gray-300 mb-1 truncate">
                                  {comp.name}
                                  <span className="text-gray-400 ml-1">/ {parseFloat(comp.max_score)}</span>
                                </label>
                                <input
                                  type="number"
                                  min="0"
                                  max={parseFloat(comp.max_score)}
                                  step="0.5"
                                  value={singleComponentScores[comp.id] || ''}
                                  onChange={e => setSingleComponentScores(prev => ({
                                    ...prev, [comp.id]: e.target.value
                                  }))}
                                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white text-sm"
                                  placeholder={`0–${parseFloat(comp.max_score)}`}
                                />
                              </div>
                            ))}
                          </div>
                          {/* Live total + grade preview */}
                          {singleCompTotal > 0 && (
                            <div className="flex items-center justify-between bg-primary-50 dark:bg-primary-900/20 rounded-lg px-4 py-2.5">
                              <span className="text-sm font-medium text-primary-700 dark:text-primary-300">Total Score</span>
                              <div className="flex items-center gap-3">
                                <span className="text-xl font-bold text-primary-600 dark:text-primary-400">
                                  {singleCompTotal.toFixed(1).replace(/\.0$/, '')}
                                </span>
                                <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${getGradeColor(getGrade(singleCompTotal))}`}>
                                  {getGrade(singleCompTotal)}
                                </span>
                              </div>
                            </div>
                          )}
                        </div>
                      )}

                      {/* ── CASE 2: Existing result already has CA via components → show read-only panel ── */}
                      {hasCAViaComponents && renderComponentScorePanel()}

                      {/* ── CASE 3: Single-score mode (teacher chose single, or no components) ── */}
                      {scoringMode === 'single' && !hasCAViaComponents && (
                        <div className="bg-gray-50 dark:bg-gray-700 rounded-lg p-4 space-y-4">
                          <div className="flex items-center justify-between">
                            <h4 className="text-base font-semibold text-gray-900 dark:text-white flex items-center gap-2">
                              <BarChart3 className="w-4 h-4" />
                              Score Entry
                            </h4>
                            <span className="text-xs font-medium text-primary-600 dark:text-primary-400 bg-primary-50 dark:bg-primary-900/20 border border-primary-200 dark:border-primary-700 px-2 py-0.5 rounded-full">
                              Single Score Mode
                            </span>
                          </div>
                          <div className="grid grid-cols-2 gap-4">
                            <div>
                              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                                Max Marks Obtainable
                              </label>
                              <input
                                type="number" min="1" step="1"
                                value={assessmentScores.max_marks_obtainable || '100'}
                                onChange={e => updateAssessmentScore('max_marks_obtainable', e.target.value)}
                                className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                              />
                            </div>
                            <div>
                              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                                Mark Obtained
                              </label>
                              <input
                                type="number" min="0"
                                max={parseFloat(assessmentScores.max_marks_obtainable?.toString() || '100')}
                                step="0.5"
                                value={assessmentScores.mark_obtained || ''}
                                onChange={e => updateAssessmentScore('mark_obtained', e.target.value)}
                                className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                                placeholder="0"
                              />
                            </div>
                          </div>
                          {(() => {
                            const mark = parseFloat(assessmentScores.mark_obtained?.toString() || '0') || 0;
                            const max = parseFloat(assessmentScores.max_marks_obtainable?.toString() || '100') || 100;
                            const pct = max > 0 ? Math.round((mark / max) * 100) : 0;
                            return mark > 0 ? (
                              <div className="flex items-center justify-between bg-primary-50 dark:bg-primary-900/20 rounded-lg px-4 py-2.5">
                                <span className="text-sm font-medium text-primary-700 dark:text-primary-300">{pct}%</span>
                                <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${getGradeColor(getGrade(pct))}`}>
                                  {getGrade(pct)}
                                </span>
                              </div>
                            ) : null;
                          })()}
                        </div>
                      )}

                      <div>
                        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                          Teacher's Remarks
                        </label>
                        <textarea
                          value={assessmentScores.remarks || ''}
                          onChange={(e) => updateAssessmentScore('remarks', e.target.value)}
                          rows={3}
                          maxLength={200}
                          className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                          placeholder="Optional. Leave empty to use the grading scale's remark."
                        />
                        <div className="mt-2">{renderRemarkNote()}</div>
                      </div>

                      {renderClassStatistics(classStatistics)}
                      {renderPhysicalDevelopment(physicalDevelopment, updatePhysicalDevelopment)}

                      <div className="flex justify-end space-x-3">
                        <button
                          type="button"
                          onClick={handleClose}
                          className="px-4 py-2 text-gray-600 dark:text-gray-400 hover:text-gray-900"
                        >
                          {allScoresViaComponents ? 'Close' : 'Cancel'}
                        </button>
                        {(
                          <button
                            type="submit"
                            disabled={saving}
                            className="flex items-center px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50"
                          >
                            {saving ? (
                              <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2" />
                            ) : (
                              <Save className="w-4 h-4 mr-2" />
                            )}
                            {allScoresViaComponents ? 'Save Remark' : editResult ? 'Update Result' : 'Record Result'}
                          </button>
                        )}
                      </div>
                    </>
                  )}
                </form>
              )}

              {activeTab === 'bulk' && (
                <form onSubmit={handleBulkSubmit} className="space-y-6">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Subject *
                      </label>
                      <select
                        value={formData.subject}
                        onChange={(e) => {
                          setFormData(prev => ({ ...prev, subject: e.target.value }));
                          handleSubjectChange(e.target.value);
                        }}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                        required
                      >
                        <option value="">Select Subject</option>
                        {subjects.map(subject => (
                          <option key={subject.id} value={subject.id}>
                            {subject.name} ({subject.code})
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Class *
                      </label>
                      <select
                        value={selectedClass}
                        onChange={(e) => {
                          setSelectedClass(e.target.value);
                          handleClassChange(e.target.value);
                        }}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                        required
                        disabled={!formData.subject || availableClasses.length === 0}
                      >
                        <option value="">Select Class</option>
                        {availableClasses.map(classOption => (
                          <option key={classOption.id} value={classOption.id}>
                            {classOption.grade_level_name} {classOption.section_name} ({classOption.student_count} students)
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Exam Session *
                      </label>
                      <select
                        value={formData.exam_session}
                        onChange={(e) => setFormData(prev => ({ ...prev, exam_session: e.target.value }))}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                        required
                      >
                        <option value="">Select Exam Session</option>
                        {examSessions.map(session => (
                          <option key={session.id} value={session.id}>
                            {session.academic_session?.name} - {(session as any).term_name || session.name}{(session as any).exam_type_name ? ` (${(session as any).exam_type_name})` : ''}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                        Grading System *
                      </label>
                      <select
                        value={gradingSystemId || ''}
                        onChange={(e) => setGradingSystemId(Number(e.target.value))}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white"
                        required
                      >
                        <option value="">Select Grading System</option>
                        {gradingSystems.map(gs => (
                          <option key={gs.id} value={gs.id}>
                            {gs.name} {gs.is_active && '(Active)'}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {bulkResults.length > 0 && scoringMode === 'component' && assessmentComponents.length > 0 && (
                    <div className="bg-gray-50 dark:bg-gray-700 rounded-lg p-4">
                      <h4 className="text-lg font-medium text-gray-900 dark:text-white mb-4 flex items-center">
                        <GraduationCap className="w-5 h-5 mr-2" />
                        Enter Scores ({assessmentComponents.length} component{assessmentComponents.length !== 1 ? 's' : ''})
                      </h4>
                      <div className="mb-3">{renderRemarkNote()}</div>
                      <div className="overflow-x-auto">
                        <table className="min-w-full">
                          <thead>
                            <tr className="border-b border-gray-200 dark:border-gray-600">
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300 min-w-[140px]">
                                Student
                              </th>
                              {assessmentComponents.map(comp => (
                                <th key={comp.id} className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300 whitespace-nowrap">
                                  {comp.name}
                                  <span className="block text-xs font-normal text-gray-400">/{parseFloat(comp.max_score)}</span>
                                </th>
                              ))}
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300">Total</th>
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300">Grade</th>
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300 min-w-[180px]">Remark</th>
                            </tr>
                          </thead>
                          <tbody>
                            {bulkResults.map((result, index) => {
                              const total = rowTotal(result.componentScores);
                              const grade = getGrade(total);
                              return (
                                <tr key={result.student_id} className="border-b border-gray-200 dark:border-gray-600">
                                  <td className="py-2 px-3 text-sm font-medium text-gray-900 dark:text-white">
                                    {result.student_name}
                                  </td>
                                  {assessmentComponents.map(comp => (
                                    <td key={comp.id} className="py-2 px-3">
                                      <input
                                        type="number"
                                        min="0"
                                        max={parseFloat(comp.max_score)}
                                        step="0.1"
                                        value={result.componentScores[comp.id] || ''}
                                        onChange={e => updateComponentScore(index, comp.id, e.target.value)}
                                        className="w-20 px-2 py-1 border border-gray-300 dark:border-gray-600 rounded focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white text-sm"
                                        placeholder="0"
                                      />
                                    </td>
                                  ))}
                                  <td className="py-2 px-3 text-sm font-medium text-gray-900 dark:text-white">
                                    {total > 0 ? total.toFixed(1).replace(/\.0$/, '') : '—'}
                                  </td>
                                  <td className="py-2 px-3">
                                    {total > 0 && (
                                      <span className={`inline-flex items-center px-2 py-1 rounded-full text-xs font-medium ${getGradeColor(grade)}`}>
                                        {grade}
                                      </span>
                                    )}
                                  </td>
                                  <td className="py-2 px-3">
                                    <input
                                      type="text"
                                      maxLength={200}
                                      value={result.remarks || ''}
                                      onChange={e => updateBulkRemark(index, e.target.value)}
                                      aria-label={`Remark for ${result.student_name}`}
                                      className="w-44 px-2 py-1 border border-gray-300 dark:border-gray-600 rounded focus:ring-2 focus:ring-primary-500 dark:bg-gray-700 dark:text-white text-sm"
                                      placeholder={total > 0 && getAutomatedRemark(total) ? `Auto: ${getAutomatedRemark(total)}` : 'Optional remark'}
                                    />
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {/* ── Single-score mode: no components configured ─────────────────── */}
                  {filteredStudents.length > 0 && scoringMode === 'single' && (
                    <div className="bg-gray-50 dark:bg-gray-700 rounded-lg p-4">
                      <div className="flex items-center justify-between mb-3">
                        <h4 className="text-base font-semibold text-gray-900 dark:text-white flex items-center gap-2">
                          <GraduationCap className="w-5 h-5" />
                          Enter Scores
                        </h4>
                        <span className="text-xs text-primary-600 dark:text-primary-400 bg-primary-50 dark:bg-primary-900/20 border border-primary-200 dark:border-primary-700 px-2 py-1 rounded-full font-medium">
                          Single Score Mode
                        </span>
                      </div>
                      <p className="text-xs text-gray-500 dark:text-gray-400 mb-3">
                        Enter a total mark and the maximum obtainable for each student.
                      </p>
                      <div className="mb-3">{renderRemarkNote()}</div>
                      <div className="overflow-x-auto">
                        <table className="min-w-full">
                          <thead>
                            <tr className="border-b border-gray-200 dark:border-gray-600">
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300 min-w-[160px]">Student</th>
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300 w-28">Max Marks</th>
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300 w-32">Mark Obtained</th>
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300 w-16">%</th>
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300 w-16">Grade</th>
                              <th className="text-left py-2 px-3 text-sm font-medium text-gray-700 dark:text-gray-300">Remark</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(filteredStudents as Student[]).map(s => {
                              const entry = bulkSingleScores[String(s.id)] || { markObtained: '', maxMarks: '100', remark: '' };
                              const mark = parseFloat(entry.markObtained) || 0;
                              const max  = parseFloat(entry.maxMarks)  || 100;
                              const pct  = max > 0 ? Math.round((mark / max) * 100) : 0;
                              const grade = mark > 0 ? getGrade(pct) : '';
                              return (
                                <tr key={s.id} className="border-b border-gray-100 dark:border-gray-600 hover:bg-white dark:hover:bg-gray-600/30">
                                  <td className="py-2 px-3 text-sm font-medium text-gray-900 dark:text-white">{s.full_name}</td>
                                  <td className="py-2 px-3">
                                    <input
                                      type="number"
                                      min="1"
                                      step="1"
                                      value={entry.maxMarks}
                                      onChange={e => setBulkSingleScores(prev => ({
                                        ...prev,
                                        [String(s.id)]: { ...prev[String(s.id)] || { markObtained: '', remark: '' }, maxMarks: e.target.value },
                                      }))}
                                      className="w-20 px-2 py-1 border border-gray-300 dark:border-gray-500 rounded focus:ring-2 focus:ring-primary-500 dark:bg-gray-600 dark:text-white text-sm"
                                    />
                                  </td>
                                  <td className="py-2 px-3">
                                    <input
                                      type="number"
                                      min="0"
                                      max={max}
                                      step="0.5"
                                      value={entry.markObtained}
                                      onChange={e => setBulkSingleScores(prev => ({
                                        ...prev,
                                        [String(s.id)]: { ...prev[String(s.id)] || { maxMarks: '100', remark: '' }, markObtained: e.target.value },
                                      }))}
                                      className="w-24 px-2 py-1 border border-gray-300 dark:border-gray-500 rounded focus:ring-2 focus:ring-primary-500 dark:bg-gray-600 dark:text-white text-sm"
                                      placeholder="0"
                                    />
                                  </td>
                                  <td className="py-2 px-3 text-sm text-gray-600 dark:text-gray-300">
                                    {mark > 0 ? `${pct}%` : '—'}
                                  </td>
                                  <td className="py-2 px-3">
                                    {grade && (
                                      <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold ${getGradeColor(grade)}`}>
                                        {grade}
                                      </span>
                                    )}
                                  </td>
                                  <td className="py-2 px-3">
                                    <input
                                      type="text"
                                      value={entry.remark || ''}
                                      onChange={e => setBulkSingleScores(prev => ({
                                        ...prev,
                                        [String(s.id)]: { ...prev[String(s.id)] || { markObtained: '', maxMarks: '100' }, remark: e.target.value },
                                      }))}
                                      maxLength={200}
                                      aria-label={`Remark for ${s.full_name}`}
                                      className="w-44 px-2 py-1 border border-gray-300 dark:border-gray-500 rounded focus:ring-2 focus:ring-primary-500 dark:bg-gray-600 dark:text-white text-sm"
                                      placeholder={grade && getAutomatedRemark(pct) ? `Auto: ${getAutomatedRemark(pct)}` : 'Optional remark'}
                                    />
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  <div className="flex justify-end space-x-3">
                    <button
                      type="button"
                      onClick={handleClose}
                      className="px-4 py-2 text-gray-600 dark:text-gray-400 hover:text-gray-900"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={
                        saving ||
                        (scoringMode === 'component'
                          ? bulkResults.length === 0
                          : !(filteredStudents as Student[]).some(
                              s => parseFloat(bulkSingleScores[String(s.id)]?.markObtained || '0') > 0
                            ))
                      }
                      className="flex items-center px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50"
                    >
                      {saving ? (
                        <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></div>
                      ) : (
                        <Save className="w-4 h-4 mr-2" />
                      )}
                      Record{' '}
                      {scoringMode === 'component'
                        ? bulkResults.filter(r => rowTotal(r.componentScores) > 0).length
                        : (filteredStudents as Student[]).filter(
                            s => parseFloat(bulkSingleScores[String(s.id)]?.markObtained || '0') > 0
                          ).length}{' '}
                      Results
                    </button>
                  </div>
                </form>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};

export default ResultRecordingForm;