import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useAuth } from '@/hooks/useAuth';
import TeacherDashboardLayout from '@/components/layouts/TeacherDashboardLayout';
import TeacherDashboardService from '@/services/TeacherDashboardService';
import TeacherService from '@/services/TeacherService';
import TenantService, { TenantSettings } from '@/services/TenantService';
import ResultService from '@/services/ResultService';
import AcademicsService from '@/services/AcademicsService';
import type { EducationLevelType } from '@/services/ResultService';
import ResultCreateTab from '@/components/dashboards/teacher/ResultCreateTab';
import TraitsRecordingForm from '@/components/dashboards/teacher/TraitsRecordingForm';

import useResultActionsManager from '@/components/dashboards/teacher/ResultActionsManager';
import ComponentScoreRecordingModal from '@/components/dashboards/teacher/ComponentScoreRecordingModal';
import { toast } from 'react-toastify';
import {
  TeacherAssignment,
  StudentResult,
  AcademicSession,
  EducationLevel,
  ResultStatus,
} from '@/types/types';
import {
  Plus, Edit, Trash2, Eye, CheckCircle, AlertCircle, RefreshCw,
  Search, X, FileText, Filter, TrendingUp, Award, Calendar,
  GraduationCap, Grid, List, Users,
} from 'lucide-react';

// ─── Types ────────────────────────────────────────────────────────────────────

type ViewMode = 'table' | 'card';

/**
 * Internal assignment shape used only within this component.
 * Deliberately does NOT extend TeacherAssignment because the legacy
 * interface has required non-nullable fields (teacher, grade_level, section,
 * academic_year, grade_level_id) that the API never returns for this view.
 */
interface ExtendedAssignment {
  id: number;
  classroom_name: string;
  classroom_id?: number | null;
  section_name: string;
  section_id?: number | null;
  grade_level_name: string;
  education_level?: EducationLevel;
  subject_name: string;
  subject_code: string;
  subject_id: number;
  student_count: number;
  periods_per_week: number;
  is_primary_teacher: boolean;
}

// ─── Helpers ──────────────────────────────────────────────────────────────────


/**
 * Keyword/pattern match against one piece of text. Shared by the
 * grade-level-name pass and the classroom-name pass in deriveLevel below.
 */
const levelFromText = (raw?: string | null): EducationLevel | undefined => {
  if (!raw) return undefined;
  const u = raw.toString().toUpperCase();

  if (u.includes('JSS') || u.includes('JUNIOR'))    return 'JUNIOR_SECONDARY';
  if (u.includes('SSS') || u.includes('SENIOR'))    return 'SENIOR_SECONDARY';
  if (u.includes('PRIMARY') || u.includes('BASIC')) return 'PRIMARY';
  if (
    u.includes('NURSERY') || u.includes('KINDERGARTEN') ||
    u.includes('PRESCHOOL') || u.includes('PRE-SCHOOL') || u.includes('PRE SCHOOL') ||
    u.includes('CRÈCHE') || u.includes('CRECHE') || u.includes('RECEPTION') ||
    u.includes('KG')
  ) return 'NURSERY';

  // Looser digit-adjacent abbreviations ("JS1", "SS1", "P1", "N1") —
  // checked only after the fuller keywords above.
  if (/\bJS\s*\d/.test(u))                         return 'JUNIOR_SECONDARY';
  if (/\bSS\s*\d/.test(u))                         return 'SENIOR_SECONDARY';
  if (/\bPRY?\s*\d/.test(u) || /\bP\s*\d/.test(u)) return 'PRIMARY';
  if (/\bN\s*\d/.test(u))                          return 'NURSERY';

  return undefined;
};

/**
 * Derive education level from classroom metadata — FALLBACK ONLY, used when
 * the backend genuinely doesn't supply education_level on an assignment.
 * Must never be allowed to override an authoritative backend value (see
 * call sites below — always checked as `a.education_level || deriveLevel(...)`,
 * never the reverse).
 *
 * gradeLevelName ("Primary 2", "JSS 3") is checked FIRST — it's normalized,
 * human-authored text and far more reliable than a classroom's free-text
 * display name. Real example that breaks name-only matching: classrooms
 * named "Grade 2" for Primary (no level word at all — grade_level_name
 * says "Primary 2"), or "J S S 1" with a space after every character
 * (grade_level_name says "JSS 1" normally spaced).
 */
const deriveLevel = (className: string, gradeLevelName?: string): EducationLevel | undefined => {
  const fromGradeLevel = levelFromText(gradeLevelName);
  if (fromGradeLevel) return fromGradeLevel;

  const fromClassroom = levelFromText(className);
  if (fromClassroom) return fromClassroom;

  // Last resort: some tenants space out every letter ("J S S 1"). Collapse
  // all whitespace and try again.
  if (className) {
    const collapsed = className.toString().toUpperCase().replace(/\s+/g, '');
    return levelFromText(collapsed);
  }
  return undefined;
};

const safeNum = (v: any): number => {
  if (v === null || v === undefined || v === '') return 0;
  const n = Number(v);
  return isNaN(n) ? 0 : n;
};


/** Derive CA total from component_scores (source of truth), with fallback to stored fields */
const derivedCa = (result: StudentResult): number => {
  const comps: any[] = Array.isArray(result.component_scores) ? result.component_scores : [];
  const caComps = comps.filter((c: any) => c.contributes_to_ca);
  if (caComps.length > 0) {
    return caComps.reduce((s: number, c: any) => s + (parseFloat(c.score) || 0), 0);
  }
  return result.ca_total ?? result.ca_score ?? 0;
};
// ─── Component ────────────────────────────────────────────────────────────────

const TeacherResults: React.FC = () => {
  const { user, isLoading: authLoading } = useAuth();

  const [results, setResults]                       = useState<StudentResult[]>([]);
  const [teacherAssignments, setTeacherAssignments] = useState<TeacherAssignment[]>([]);
  const [loading, setLoading]                       = useState(true);
  const [error, setError]                           = useState<string | null>(null);
  const [searchTerm, setSearchTerm]                 = useState('');
  const [filterSubject, setFilterSubject]           = useState('all');
  const [filterStatus, setFilterStatus]             = useState('all');
  const [filterLevel, setFilterLevel]               = useState<EducationLevel | 'all'>('all');
  const [tenantSettings, setTenantSettings] = useState<TenantSettings | null>(null);

  // Show all results on initial load so teachers can see records from any term
  // without being hidden by the default FIRST-term filter.
  const [filterTerm, setFilterTerm]                 = useState<'FIRST' | 'SECOND' | 'THIRD' | 'SESSION'>('SESSION');
  const [filterSession, setFilterSession]           = useState<string>('');
  const [showFilters, setShowFilters]               = useState(false);
  const [activeTab, setActiveTab]                   = useState<'results' | 'record' | 'development'>('results');
  const [viewMode, setViewMode]                     = useState<ViewMode>('table');
  const [showComponentModal, setShowComponentModal] = useState(false);
  const [isMobile, setIsMobile]                     = useState(false);


  useEffect(() => {
    TenantService.getTenantSettings().then(setTenantSettings).catch(() => {});
  }, []);
  
  useEffect(() => {
    const check = () => setIsMobile(window.innerWidth < 768);
    check();
    window.addEventListener('resize', check);
    return () => window.removeEventListener('resize', check);
  }, []);

  // ── Data loading ────────────────────────────────────────────────────────────
  //
  // The page used to download every result the teacher had ever recorded,
  // 200 at a time one page after another, before showing anything; the term
  // tabs only filtered that list. Now each tab asks the server for its own
  // term of the current session (By Session: the chosen exam session), pages
  // after the first come in parallel, and a tab already opened is kept.

  type TermTab = 'FIRST' | 'SECOND' | 'THIRD' | 'SESSION';
  type Selection = Record<string, number | string> | 'none';

  const subjectIdsRef     = useRef<Set<number>>(new Set());
  const resultsCacheRef   = useRef<Map<string, StudentResult[]>>(new Map());
  const examSessionsRef   = useRef<any[]>([]);
  const currentSessionRef = useRef<number | null>(null);
  const loadSeqRef        = useRef(0);
  const filterTermRef     = useRef<TermTab>('SESSION');
  const filterSessionRef  = useRef<string>('');
  const [examSessions, setExamSessions]     = useState<any[]>([]);
  const [initialised, setInitialised]       = useState(false);
  const [resultsLoading, setResultsLoading] = useState(false);

  const termKeyOf = (termStr: string): 'FIRST' | 'SECOND' | 'THIRD' | 'OTHER' => {
    const t = (termStr || '').toString().toUpperCase().trim();
    if (t.includes('FIRST') || t === '1ST' || t.startsWith('1') || t.includes('TERM 1') || t.includes('TERM ONE')) return 'FIRST';
    if (t.includes('SECOND') || t === '2ND' || t.startsWith('2') || t.includes('TERM 2') || t.includes('TERM TWO')) return 'SECOND';
    if (t.includes('THIRD') || t === '3RD' || t.startsWith('3') || t.includes('TERM 3') || t.includes('TERM THREE')) return 'THIRD';
    return 'OTHER';
  };
  const sessionIdOf = (es: any): number =>
    Number(typeof es?.academic_session === 'object' ? es.academic_session?.id : es?.academic_session);

  /** What the server is asked for: one term of the current session, one exam session, or everything. */
  const selectionFor = (term: TermTab, sessionPick: string): Selection => {
    const sessions = examSessionsRef.current;
    if (term === 'SESSION') {
      if (!sessionPick) return {};
      const es = sessions.find((x) => String(x.id) === sessionPick);
      return es ? { exam_session__academic_session: sessionIdOf(es), exam_session__term: Number(es.term) } : {};
    }
    const current = currentSessionRef.current;
    if (current == null) {
      // No current session known: match the term's name in any session.
      return { term_name: ({ FIRST: 'First', SECOND: 'Second', THIRD: 'Third' } as const)[term] };
    }
    const es = sessions.find((x) => sessionIdOf(x) === current && termKeyOf(x.term_name || '') === term);
    return es ? { exam_session__academic_session: current, exam_session__term: Number(es.term) } : 'none';
  };

  async function fetchAllPages(params: Record<string, number | string>): Promise<any[]> {
    const PAGE_SIZE = 200;
    const first = await ResultService.getAllSubjectResultsPaginated({ page: 1, page_size: PAGE_SIZE, ...params } as any);
    const rows: any[] = Array.isArray(first?.results) ? [...first.results] : [];
    // The endpoint hardcodes next to null, so paging keys off count.
    const total = Number.isFinite(Number(first?.count)) ? Number(first.count) : rows.length;
    const pages = Math.ceil(total / PAGE_SIZE);
    for (let p = 2; p <= pages; p += 4) {
      const batch = await Promise.all(
        Array.from({ length: Math.min(4, pages - p + 1) }, (_, i) =>
          ResultService.getAllSubjectResultsPaginated({ page: p + i, page_size: PAGE_SIZE, ...params } as any))
      );
      batch.forEach((res) => rows.push(...(Array.isArray(res?.results) ? res.results : [])));
    }
    return rows;
  }

  async function loadAssignments() {
      const teacherId = await TeacherDashboardService.getTeacherIdFromUser(user as any);
      if (!teacherId) throw new Error('Teacher ID not found');

      const subjects = await TeacherDashboardService.getTeacherSubjects(teacherId);

      // ── Build assignments from classroom assignments ────────────────────────
      let assignments: ExtendedAssignment[] = subjects.flatMap((subject: any) => {
        if (!Array.isArray(subject.assignments)) return [];
        const subjectId = Number(subject.id ?? subject.subject_id ?? 0);
        return subject.assignments.map((a: any): ExtendedAssignment => {
          // Authoritative backend value FIRST — only fall back to guessing
          // from the classroom name when the backend genuinely didn't supply
          // a level. A guess must never override real data: this was
          // previously reversed (derive-first), which meant any classroom
          // name the guesser didn't recognize (e.g. "SS1" vs "SSS1") could
          // silently discard a correct backend-provided education_level and
          // let that subject leak into every level's dropdown.
          const derivedLevel = deriveLevel(a.classroom_name || '', a.grade_level);
          return {
            id: a.id,
            classroom_name: a.classroom_name || 'Unknown',
            classroom_id: a.classroom_id || null,
            section_name: a.section_name || a.section || 'Unknown',
            section_id: a.section_id || null,
            grade_level_name: a.grade_level || 'Unknown',
            education_level: (a.education_level as EducationLevel) || (derivedLevel as EducationLevel),
            subject_name: subject.name || subject.subject_name || 'Unknown Subject',
            subject_code: subject.code || subject.subject_code || '',
            subject_id: Number.isInteger(subjectId) ? subjectId : 0,
            student_count: a.student_count || 0,
            periods_per_week: a.periods_per_week || 0,
            is_primary_teacher: a.is_primary_teacher || a.is_class_teacher || false,
          };
        });
      });
      // ── Fallback: use teacher's M2M assigned subjects when no classroom
      //    assignments exist (subject-teacher model — no fixed classroom) ────────
      if (assignments.length === 0) {
        try {
          const teacherProfile = await TeacherService.getTeacher(teacherId);
          // assigned_subjects comes from the serializer method field
          const m2mSubjects: any[] = teacherProfile.assigned_subjects ?? [];
          if (m2mSubjects.length > 0) {
            assignments = m2mSubjects.map((s: any): ExtendedAssignment => ({
              id: s.id,
              classroom_name: '',
              classroom_id: null,           // no fixed classroom — picker will appear
              section_name: '',
              section_id: null,
              grade_level_name: '',
              // Derive level from the subject's education_levels JSON array
              education_level: (
                Array.isArray(s.education_levels) && s.education_levels.length > 0
                  ? (s.education_levels[0] as EducationLevel)
                  : undefined
              ),
              subject_name: s.name || 'Unknown Subject',
              subject_code: s.code || '',
              subject_id: Number(s.id),
              student_count: 0,
              periods_per_week: 0,
              is_primary_teacher: false,
            }));
          }
        } catch {
          // silently ignore — assignments stays empty
        }
      }

      setTeacherAssignments(assignments as unknown as TeacherAssignment[]);

      // ── Group subject IDs by education level ───────────────────────────────
      const subjectsByLevel: Record<EducationLevel, number[]> = {
        NURSERY: [], PRIMARY: [], JUNIOR_SECONDARY: [], SENIOR_SECONDARY: [],
      };

      // Track classroom info per subject for filtering later
      const classroomIdsBySubject   = new Map<number, Set<number>>();
      const classroomNamesBySubject = new Map<number, Set<string>>();
      const assignmentsBySubject    = new Map<number, ExtendedAssignment[]>();

      assignments.forEach((a) => {
        const level     = a.education_level || deriveLevel(a.classroom_name, a.grade_level_name);
        const subjectId = Number(a.subject_id);
        if (!level || !subjectId) return;

        if (!subjectsByLevel[level].includes(subjectId))
          subjectsByLevel[level].push(subjectId);

        // classroom IDs
        if (!classroomIdsBySubject.has(subjectId))
          classroomIdsBySubject.set(subjectId, new Set());
        if (a.classroom_id)
          classroomIdsBySubject.get(subjectId)!.add(Number(a.classroom_id));

        // classroom names
        if (!classroomNamesBySubject.has(subjectId))
          classroomNamesBySubject.set(subjectId, new Set());
        if (a.classroom_name)
          classroomNamesBySubject.get(subjectId)!.add(a.classroom_name.trim());

        // assignments
        if (!assignmentsBySubject.has(subjectId))
          assignmentsBySubject.set(subjectId, []);
        assignmentsBySubject.get(subjectId)!.push(a);
      });

      const allSubjectIds = new Set(
        Object.values(subjectsByLevel).flat()
      );
      subjectIdsRef.current = allSubjectIds;

  }

  const normalizeResult = (r: any): StudentResult => {
        const studentId      = r.student?.id ?? r.student_id;
        const subjectId      = r.subject?.id ?? r.subject_id;
        const examSessionId  = r.exam_session?.id ?? r.exam_session_id ?? r.session_id;
        const educationLevel = (r.education_level ?? r.student?.education_level) as EducationLevel;
        

        let ca_score = 0, exam_score = 0, total_score = 0;

        // component_scores is the source of truth — flat score fields no longer exist.
        // contributes_to_ca is the field that actually determines CA vs exam/standalone;
        // component_type is just a display label a tenant may not set consistently.
        const comps: any[] = Array.isArray(r.component_scores) ? r.component_scores : [];
        const examComp = comps.find((c: any) => !c.contributes_to_ca);
        const caComps  = comps.filter((c: any) => c.contributes_to_ca);

        if (educationLevel === 'NURSERY') {
      total_score = safeNum(r.mark_obtained);
      exam_score  = total_score;
        } else {
      ca_score = caComps.length > 0
        ? caComps.reduce((s: number, c: any) => s + (parseFloat(c.score) || 0), 0)
        : safeNum(r.ca_total);
      exam_score  = examComp ? (parseFloat(examComp.score) || 0) : 0;
      total_score = safeNum(r.total_score) || (ca_score + exam_score);
        }

        const examSession     = typeof r.exam_session === 'object' ? r.exam_session : null;
        // Use term_name (human-readable) not term (FK integer)
        const termDisplay     = examSession?.term_name
                         ?? examSession?.term_display
                         ?? (typeof examSession?.term === 'string' ? examSession.term : null)
                         ?? r.term_name ?? r.term_display ?? 'N/A';
        const examSessionName = examSession?.name ?? r.exam_session_name ?? 'N/A';

        // Academic session may be nested inside exam_session or at top level
        const nestedSession  = examSession?.academic_session;
        const rawSession     = nestedSession && typeof nestedSession === 'object'
      ? nestedSession
      : (r.academic_session && typeof r.academic_session === 'object' ? r.academic_session : null);

        let academicSessionName = rawSession?.name ?? 'N/A';
        if (academicSessionName === 'N/A') {
      if (examSession?.academic_session_name)             academicSessionName = String(examSession.academic_session_name);
      else if (typeof nestedSession === 'string')         academicSessionName = nestedSession;
      else if (r.academic_session_name)                   academicSessionName = String(r.academic_session_name);
      else if (typeof r.academic_session === 'string')    academicSessionName = r.academic_session;
        }

        return {
      id: (r.id ?? 0) as number,           // preserve raw (int or UUID-as-string treated as 0)
      student: {
        id: safeNum(studentId),
        full_name: r.student?.full_name ?? r.student_name ?? 'Unknown Student',
        // admission_number is the serializer field (source="registration_number")
        registration_number: r.student?.admission_number ?? r.student?.username ?? r.registration_number ?? '',
        profile_picture: r.student?.profile_picture ?? null,
        education_level: educationLevel,
      },
      subject: {
        id: safeNum(subjectId),
        name: r.subject?.name ?? r.subject_name ?? 'Unknown Subject',
        code: r.subject?.code ?? r.subject_code ?? '',
      },
      exam_session: {
        id: safeNum(examSessionId),
        name: examSessionName,
        term: termDisplay,
        academic_session: academicSessionName,
      },
      academic_session: {
        id: String(rawSession?.id ?? 0),
        name: rawSession?.name || academicSessionName,
        start_date: rawSession?.start_date ?? '',
        end_date: rawSession?.end_date ?? '',
        is_current: rawSession?.is_current ?? false,
        is_active: rawSession?.is_active ?? false,
        created_at: rawSession?.created_at ?? '',
        updated_at: rawSession?.updated_at ?? '',
      } as AcademicSession,
      ca_score,
      ca_total: ca_score,
      exam_score,
      total_score,
      education_level: educationLevel,
      grade: r.grade ?? r.letter_grade,
      status: (typeof r.status === 'string' ? r.status.toUpperCase() : 'DRAFT') as ResultStatus,
      remarks: r.remarks ?? '',
      teacher_remark: r.teacher_remark ?? '',
      created_at: r.created_at ?? '',
      updated_at: r.updated_at ?? '',
      component_scores: r.component_scores ?? [],
        };
  };

  async function loadResults(term: TermTab, sessionPick: string, force = false) {
    const selection = selectionFor(term, sessionPick);
    const key = JSON.stringify(selection);
    const seq = ++loadSeqRef.current;
    try {
      if (selection === 'none' || subjectIdsRef.current.size === 0) {
        setResults([]);
        return;
      }
      const cached = resultsCacheRef.current.get(key);
      if (cached && !force) {
        setResults(cached);
        return;
      }
      setResults([]);
      setResultsLoading(true);
      const raw = await fetchAllPages(selection);
      // Only subjects this teacher teaches
      const rows = raw.map(normalizeResult).filter((r) => subjectIdsRef.current.has(Number(r.subject.id)));
      resultsCacheRef.current.set(key, rows);
      if (seq === loadSeqRef.current) setResults(rows);
    } catch (err) {
      console.error('Failed to load teacher results:', err);
      if (seq === loadSeqRef.current) setError('Failed to load results');
    } finally {
      if (seq === loadSeqRef.current) {
        setResultsLoading(false);
        setLoading(false);
      }
    }
  }

  /** First visit: assignments, exam sessions and the current term together, then open the current term. */
  async function initialise() {
    try {
      setLoading(true);
      setError(null);
      const [, sessions, currentTerm] = await Promise.all([
        loadAssignments(),
        ResultService.getExamSessions().catch(() => []),
        AcademicsService.getCurrentTerm().catch(() => null),
      ]);
      const list = Array.isArray(sessions) ? sessions : [];
      examSessionsRef.current = list;
      setExamSessions(list);

      let tab: TermTab = 'SESSION';
      const cur: any = currentTerm;
      if (cur?.academic_session != null) {
        currentSessionRef.current = Number(typeof cur.academic_session === 'object' ? cur.academic_session.id : cur.academic_session);
        const key = termKeyOf(cur.name || cur.name_display || '');
        if (key !== 'OTHER') tab = key;
      } else if (list.length > 0) {
        // No current term set: open the newest exam session's term.
        const newest = [...list].sort((a, b) => String(b.start_date || '').localeCompare(String(a.start_date || '')))[0];
        currentSessionRef.current = sessionIdOf(newest);
        const key = termKeyOf(newest.term_name || '');
        if (key !== 'OTHER') tab = key;
      }
      filterTermRef.current = tab;
      filterSessionRef.current = '';
      setFilterTerm(tab);
      setFilterSession('');
      setInitialised(true); // the selection effect below fetches the opening term
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load data';
      console.error('Error loading teacher data:', err);
      setError(msg);
      setLoading(false);
    }
  }

  /** Refresh, and after a result is saved: reload what is on screen, fresh from the server. */
  async function loadTeacherData() {
    setError(null);
    resultsCacheRef.current.clear();
    try {
      await loadAssignments();
    } catch (err) {
      console.error('Error loading teacher assignments:', err);
    }
    await loadResults(filterTermRef.current, filterSessionRef.current, true);
  }

  // ── Action manager ──────────────────────────────────────────────────────────

  const {
    handleEditResult,
    handleViewResult,
    handleDeleteResult,
    ResultModalsComponent,
  } = useResultActionsManager(loadTeacherData);

  useEffect(() => {
    if (user && !authLoading) void initialise();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, authLoading]);

  // A tab or exam session picked: fetch that one (or show it from memory).
  useEffect(() => {
    filterTermRef.current = filterTerm;
    filterSessionRef.current = filterSession;
    if (initialised) void loadResults(filterTerm, filterSession);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialised, filterTerm, filterSession]);

  // ── Derived data ────────────────────────────────────────────────────────────

  const availableEducationLevels = useMemo(
    () => Array.from(new Set(results.map((r) => r.education_level))).filter(Boolean) as EducationLevel[],
    [results]
  );

  const availableSubjects = useMemo(
    () =>
      (teacherAssignments as unknown as ExtendedAssignment[]).map((a) => ({
        id: String(a.subject_id),
        name: String(a.subject_name || 'Unknown'),
        code: String(a.subject_code || ''),
      })),
    [teacherAssignments]
  );

  // Normalise any term string to FIRST / SECOND / THIRD / OTHER
  // TeacherResults.tsx — replace getTermKey
const getTermKey = (termStr: string): 'FIRST' | 'SECOND' | 'THIRD' | 'OTHER' => {
  const t = (termStr || '').toString().toUpperCase().trim();
  if (t.includes('FIRST') || t === '1' || t === '1ST' || t.includes('TERM 1') ||
      t.includes('TERM ONE') || t.startsWith('1')) return 'FIRST';
  if (t.includes('SECOND') || t === '2' || t === '2ND' || t.includes('TERM 2') ||
      t.includes('TERM TWO') || t.startsWith('2')) return 'SECOND';
  if (t.includes('THIRD') || t === '3' || t === '3RD' || t.includes('TERM 3') ||
      t.includes('TERM THREE') || t.startsWith('3')) return 'THIRD';
  return 'OTHER';
};

  // Exam sessions for the By Session dropdown, newest first. Built from the
  // school's exam sessions, not the loaded results (only one term is loaded).
  const sessionOptions = useMemo(
    () =>
      [...examSessions]
        .sort((a, b) => String(b.start_date || '').localeCompare(String(a.start_date || '')))
        .map((es: any) => ({
          id: String(es.id),
          label: [
            typeof es.academic_session === 'object' ? es.academic_session?.name : es.academic_session_name,
            es.term_name,
          ].filter(Boolean).join(' · ') + (es.exam_type_name ? ` (${es.exam_type_name})` : ''),
        })),
    [examSessions]
  );

  const filteredResults = useMemo(() => {
  const q = searchTerm.toLowerCase();

  const filtered = results.filter((r) => {
    // Only apply term filtering when the user explicitly selects a term.
    // The default session-mode shows all terms unless the teacher chooses a specific session.
    if (filterTerm !== 'SESSION') {
      if (getTermKey(r.exam_session?.term || '') !== filterTerm) return false;
    }
    if (filterTerm === 'SESSION' && filterSession) {
      if (String(r.exam_session?.id ?? '') !== filterSession) return false;
    }

    const matchSearch =
      (r.student?.full_name || '').toLowerCase().includes(q) ||
      (r.student?.registration_number || '').toLowerCase().includes(q) ||
      (r.subject?.name || '').toLowerCase().includes(q);

    const matchSubject =
      filterSubject === 'all' ||
      String(r.subject?.id ?? '') === filterSubject;

    const matchStatus =
      filterStatus === 'all' ||
      (r.status || '').toLowerCase() === filterStatus.toLowerCase();

    const matchLevel =
      filterLevel === 'all' ||
      r.education_level === filterLevel;

    return matchSearch && matchSubject && matchStatus && matchLevel;
  });

  return filtered;
}, [
  results,
  filterTerm,
  filterSession,
  searchTerm,
  filterSubject,
  filterStatus,
  filterLevel
]);

  // ── Pagination ────────────────────────────────────────────────────────────
  // A subject teacher can cover the whole school, so filteredResults may hold
  // thousands of rows. Rendering them all produced an unusable page and a very
  // large DOM. Only a page is rendered at a time.
  const PAGE_SIZE_OPTIONS = [25, 50, 100, 200];
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  const totalPages = Math.max(1, Math.ceil(filteredResults.length / pageSize));

  // Any filter change can shrink the list below the current page, which would
  // otherwise leave the teacher staring at an empty table.
  useEffect(() => {
    setPage(1);
  }, [searchTerm, filterSubject, filterStatus, filterLevel, filterTerm, filterSession, pageSize]);

  useEffect(() => {
    if (page > totalPages) setPage(totalPages);
  }, [page, totalPages]);

  const pagedResults = useMemo(
    () => filteredResults.slice((page - 1) * pageSize, page * pageSize),
    [filteredResults, page, pageSize]
  );

  const rangeStart = filteredResults.length === 0 ? 0 : (page - 1) * pageSize + 1;
  const rangeEnd = Math.min(page * pageSize, filteredResults.length);

  const PaginationControls = () =>
    filteredResults.length === 0 ? null : (
      <div className="flex flex-col sm:flex-row items-center justify-between gap-3 p-3 border-t border-gray-100 bg-gray-50/50">
        <div className="flex items-center gap-2 text-xs md:text-sm text-gray-600">
          <span>Rows per page</span>
          <select
            value={pageSize}
            onChange={(e) => setPageSize(Number(e.target.value))}
            className="border border-gray-200 rounded-md px-2 py-1 bg-white"
          >
            {PAGE_SIZE_OPTIONS.map((n) => (
              <option key={n} value={n}>{n}</option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-1">
          <button
            onClick={() => setPage(1)}
            disabled={page === 1}
            className="px-2 py-1 text-xs md:text-sm rounded-md border border-gray-200 bg-white disabled:opacity-40 disabled:cursor-not-allowed hover:bg-gray-50"
          >
            First
          </button>
          <button
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            disabled={page === 1}
            className="px-2 py-1 text-xs md:text-sm rounded-md border border-gray-200 bg-white disabled:opacity-40 disabled:cursor-not-allowed hover:bg-gray-50"
          >
            Previous
          </button>
          <span className="px-2 text-xs md:text-sm text-gray-600 whitespace-nowrap">
            Page {page} of {totalPages}
          </span>
          <button
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            disabled={page >= totalPages}
            className="px-2 py-1 text-xs md:text-sm rounded-md border border-gray-200 bg-white disabled:opacity-40 disabled:cursor-not-allowed hover:bg-gray-50"
          >
            Next
          </button>
          <button
            onClick={() => setPage(totalPages)}
            disabled={page >= totalPages}
            className="px-2 py-1 text-xs md:text-sm rounded-md border border-gray-200 bg-white disabled:opacity-40 disabled:cursor-not-allowed hover:bg-gray-50"
          >
            Last
          </button>
        </div>
      </div>
    );
  const stats = useMemo(() => {
    const total     = results.length;
    const published = results.filter((r) => r.status === 'PUBLISHED').length;
    const valid     = results.filter((r) => r.total_score > 0);
    const average   = valid.length > 0
      ? Math.round(valid.reduce((s, r) => s + r.total_score, 0) / valid.length) : 0;
    const aGrades   = results.filter((r) => r.grade === 'A' || r.grade === 'A+').length;
    return [
      { label: 'Total',     value: total,     icon: FileText,    color: 'bg-blue-500'   },
      { label: 'Published', value: published, icon: CheckCircle, color: 'bg-green-500'  },
      { label: 'Average',   value: average,   icon: TrendingUp,  color: 'bg-purple-500' },
      { label: 'A Grades',  value: aGrades,   icon: Award,       color: 'bg-amber-500'  },
    ];
  }, [results]);


    // Nursery classrooms this teacher has assignments for — used to show the
  // Development & Conduct tab and to populate its class selector.
  // Classrooms this teacher has assignments for, grouped by education level.
  // Only levels with at least one classroom appear as keys — drives both
  // the tab's visibility and the level dropdown inside TraitsRecordingForm.
  const classroomsByLevel = useMemo(() => {
    const map: Partial<Record<EducationLevelType, { id: number; name: string }[]>> = {};
    const seen = new Map<string, Set<number>>();

    (teacherAssignments as any[]).forEach(a => {
      if (!a.classroom_id) return;
      const level = (a.education_level || deriveLevel(a.classroom_name || '', a.grade_level_name)) as EducationLevelType | undefined;
      if (!level) return;

      if (!map[level]) map[level] = [];
      if (!seen.has(level)) seen.set(level, new Set());
      const ids = seen.get(level)!;
      if (!ids.has(a.classroom_id)) {
        ids.add(a.classroom_id);
        map[level]!.push({ id: a.classroom_id, name: a.classroom_name });
      }
    });

    return map;
  }, [teacherAssignments]);
  // ── Colours ─────────────────────────────────────────────────────────────────

  // ResultStatus = 'DRAFT' | 'APPROVED' | 'PUBLISHED' (SUBMITTED removed from backend)
  const statusColor = (status: string) => ({
    DRAFT:     'bg-amber-100 text-amber-700 border-amber-200',
    APPROVED:  'bg-blue-100 text-blue-700 border-blue-200',
    PUBLISHED: 'bg-emerald-100 text-emerald-700 border-emerald-200',
  }[status] || 'bg-amber-100 text-amber-700 border-amber-200');

  const gradeColor = (grade?: string) => ({
    A: 'bg-green-500 text-white', B: 'bg-blue-500 text-white',
    C: 'bg-yellow-500 text-white', D: 'bg-orange-500 text-white',
    F: 'bg-red-500 text-white',
  }[grade || ''] || 'bg-gray-400 text-white');

  // ── Guards ──────────────────────────────────────────────────────────────────

  if (loading) return (
    <TeacherDashboardLayout>
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-50 to-blue-50">
        <div className="flex flex-col items-center gap-4">
          <div className="animate-spin rounded-full h-12 w-12 border-b-4 border-blue-600" />
          <p className="text-gray-600 font-medium">Loading Results…</p>
        </div>
      </div>
    </TeacherDashboardLayout>
  );

  if (error) return (
    <TeacherDashboardLayout>
      <div className="min-h-screen bg-gradient-to-br from-slate-50 to-blue-50 p-4">
        <div className="max-w-2xl mx-auto bg-red-50 border-2 border-red-200 rounded-xl p-6">
          <div className="flex items-center gap-3 mb-3">
            <AlertCircle className="w-6 h-6 text-red-600 shrink-0" />
            <h3 className="text-lg font-semibold text-red-900">Error Loading Data</h3>
          </div>
          <p className="text-sm text-red-800 mb-4">{error}</p>
          <button onClick={loadTeacherData}
            className="px-4 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 text-sm">
            Try Again
          </button>
        </div>
      </div>
    </TeacherDashboardLayout>
  );



  const traitEligibleClassroomCount = Object.values(classroomsByLevel)
    .reduce((sum, list) => sum + (list?.length ?? 0), 0);

  const anyTraitSectionEnabled = !!(
    tenantSettings?.show_physical_development ||
    tenantSettings?.show_affective_domain ||
    tenantSettings?.show_psychomotor
  );

  if (activeTab === 'development') return (
    <TeacherDashboardLayout>
      <div className="min-h-screen bg-gradient-to-br from-slate-50 to-blue-50 p-4 md:p-6">
        <div className="max-w-6xl mx-auto bg-white rounded-xl shadow-lg p-4 md:p-6">
          <div className="flex items-center justify-between mb-6">
            <div>
              <h2 className="text-xl font-bold text-gray-900">Traits &amp; Development</h2>
              <p className="text-sm text-gray-500 mt-0.5">
                Record physical development, affective domain, and psychomotor ratings
                where enabled for your classes.
              </p>
            </div>
            <button onClick={() => setActiveTab('results')}
              className="px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-100 rounded-lg flex items-center gap-2">
              <X className="w-4 h-4" /> Close
            </button>
          </div>
          <TraitsRecordingForm
            onClose={() => setActiveTab('results')}
            classroomsByLevel={classroomsByLevel}
          />
        </div>
      </div>
    </TeacherDashboardLayout>
  );

  if (activeTab === 'record') return (
    <TeacherDashboardLayout>
      <div className="min-h-screen bg-gradient-to-br from-slate-50 to-blue-50 p-4 md:p-6">
        <div className="max-w-6xl mx-auto bg-white rounded-xl shadow-lg p-4 md:p-6">
          <div className="flex items-center justify-between mb-6">
            <h2 className="text-xl font-bold text-gray-900">Record Result</h2>
            <button onClick={() => setActiveTab('results')}
              className="px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-100 rounded-lg flex items-center gap-2">
              <X className="w-4 h-4" /> Close
            </button>
          </div>
          <ResultCreateTab
            onResultCreated={loadTeacherData}
            onSuccess={async () => { await loadTeacherData(); setActiveTab('results'); toast.success('Result saved'); }}
            onClose={() => setActiveTab('results')}
          />
        </div>
      </div>
    </TeacherDashboardLayout>
  );

  // ── Main view ───────────────────────────────────────────────────────────────

  const EmptyState = () => resultsLoading ? (
    <div className="p-8 md:p-12 flex flex-col items-center gap-3 text-gray-600">
      <div className="animate-spin rounded-full h-8 w-8 border-b-4 border-blue-600" />
      <p className="text-sm font-medium">Loading results…</p>
    </div>
  ) : (
    <div className="p-8 md:p-12 text-center">
      <div className="w-16 h-16 bg-gray-100 rounded-full flex items-center justify-center mx-auto mb-4">
        <FileText className="w-8 h-8 text-gray-400" />
      </div>
      <h3 className="text-lg font-semibold text-gray-900 mb-2">No results found</h3>
      <p className="text-sm text-gray-500 mb-6">
        {searchTerm || filterSubject !== 'all' || filterStatus !== 'all' || filterLevel !== 'all'
          ? 'Try adjusting your filters'
          : 'Start by recording your first result'}
      </p>
      <button onClick={() => setActiveTab('record')}
        className="px-6 py-3 bg-gradient-to-r from-blue-600 to-purple-600 text-white rounded-lg hover:shadow-lg inline-flex items-center gap-2 font-medium text-sm">
        <Plus className="w-4 h-4" /> Record First Result
      </button>
    </div>
  );

  return (
    <TeacherDashboardLayout>
      <div className="min-h-screen bg-gradient-to-br from-slate-50 to-blue-50">

        {/* ── Sticky header ── */}
        <div className="bg-white border-b border-gray-200 sticky top-0 z-40 shadow-sm">
          <div className="max-w-7xl mx-auto px-3 md:px-6 py-3 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 min-w-0">
              <div className="w-9 h-9 bg-gradient-to-br from-blue-600 to-purple-600 rounded-lg flex items-center justify-center shrink-0">
                <GraduationCap className="w-5 h-5 text-white" />
              </div>
              <div className="min-w-0">
                <h1 className="text-base md:text-lg font-bold text-gray-900 truncate">Results</h1>
                <p className="text-xs text-gray-500 hidden sm:block">Manage student performance</p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <button onClick={loadTeacherData} disabled={loading || resultsLoading}
                className="p-2 text-gray-600 hover:bg-gray-100 rounded-lg disabled:opacity-50" title="Refresh">
                <RefreshCw className={`w-4 h-4 ${loading || resultsLoading ? 'animate-spin' : ''}`} />
              </button>
              <button
                onClick={() => setShowComponentModal(true)}
                className="px-3 md:px-4 py-2 bg-white border border-blue-300 text-blue-700 rounded-lg hover:bg-blue-50 flex items-center gap-1.5 text-sm font-medium transition-colors"
                title="Record one component at a time (CA, Test, Exam…)"
              >
                <GraduationCap className="w-4 h-4" />
                <span className="hidden sm:inline">Record by Component</span>
              </button>
              {anyTraitSectionEnabled && traitEligibleClassroomCount > 0 && (
                <button
                  onClick={() => setActiveTab('development')}
                  className="px-3 md:px-4 py-2 bg-white border border-emerald-300 text-emerald-700 rounded-lg hover:bg-emerald-50 flex items-center gap-1.5 text-sm font-medium transition-colors"
                  title="Record physical development, affective domain, and psychomotor ratings"
                >
                  <Users className="w-4 h-4" />
                  <span className="hidden sm:inline">Traits &amp; Development</span>
                </button>
              )}
              <button onClick={() => setActiveTab('record')}
                className="px-3 md:px-4 py-2 bg-gradient-to-r from-blue-600 to-purple-600 text-white rounded-lg hover:shadow-lg flex items-center gap-1.5 text-sm font-medium">
                <Plus className="w-4 h-4" />
                <span className="hidden sm:inline">Record All</span>
              </button>
            </div>
          </div>
        </div>

        <div className="max-w-7xl mx-auto px-3 md:px-6 py-3 md:py-4 space-y-3 md:space-y-4">

          {/* ── Term Tabs ── */}
          <div className="flex gap-1 bg-white rounded-xl border border-gray-100 shadow-sm p-1 w-fit overflow-x-auto">
            {(['FIRST', 'SECOND', 'THIRD'] as const).map((t, i) => {
              const label = ['1st Term', '2nd Term', '3rd Term'][i];
              const count = filterTerm === t && !resultsLoading ? results.length : 0;
              return (
                <button key={t} onClick={() => { setFilterTerm(t); setFilterSession(''); }}
                  className={`px-3 py-1.5 rounded-lg text-sm font-medium transition-colors flex items-center gap-1.5 whitespace-nowrap ${
                    filterTerm === t ? 'bg-blue-600 text-white shadow-sm' : 'text-gray-500 hover:text-gray-700 hover:bg-gray-50'
                  }`}>
                  {label}
                  {count > 0 && (
                    <span className={`text-xs px-1.5 py-0.5 rounded-full ${filterTerm === t ? 'bg-white/20 text-white' : 'bg-gray-100 text-gray-500'}`}>
                      {count}
                    </span>
                  )}
                </button>
              );
            })}
            <button onClick={() => { setFilterTerm('SESSION'); setFilterSession(sessionOptions[0]?.id ?? ''); }}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium transition-colors whitespace-nowrap ${
                filterTerm === 'SESSION' ? 'bg-blue-600 text-white shadow-sm' : 'text-gray-500 hover:text-gray-700 hover:bg-gray-50'
              }`}>
              By Session
            </button>
          </div>

          {/* Session selector */}
          {filterTerm === 'SESSION' && (
            <div className="bg-white rounded-lg border border-gray-100 shadow-sm p-3">
              <label className="block text-xs font-medium text-gray-600 mb-1.5">Select Exam Session</label>
              <select value={filterSession} onChange={e => setFilterSession(e.target.value)}
                className="w-full max-w-sm px-3 py-2 border border-gray-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500 outline-none">
                <option value="">— All sessions (slower: loads every result) —</option>
                {sessionOptions.map(s => (
                  <option key={s.id} value={s.id}>{s.label}</option>
                ))}
              </select>
            </div>
          )}

          {/* ── Stats ── */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 md:gap-3">
            {stats.map((s, i) => (
              <div key={i} className="bg-white rounded-lg p-3 shadow-sm border border-gray-100">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-xs text-gray-600 truncate">{s.label}</p>
                    <p className="text-xl md:text-2xl font-bold text-gray-900">{s.value}</p>
                  </div>
                  <div className={`w-9 h-9 md:w-10 md:h-10 ${s.color} rounded-lg flex items-center justify-center shrink-0`}>
                    <s.icon className="w-4 h-4 md:w-5 md:h-5 text-white" />
                  </div>
                </div>
              </div>
            ))}
          </div>

          {/* ── Search + Filters ── */}
          <div className="bg-white rounded-lg shadow-sm border border-gray-100 p-3 space-y-2">
            <div className="flex gap-2">
              <div className="flex-1 relative">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-400 w-4 h-4" />
                <input type="text" placeholder="Search student, subject…"
                  value={searchTerm} onChange={(e) => setSearchTerm(e.target.value)}
                  className="w-full pl-9 pr-3 py-2 border border-gray-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none" />
              </div>
              <button onClick={() => setShowFilters(!showFilters)}
                className="px-3 py-2 border border-gray-200 rounded-lg hover:bg-gray-50 text-sm flex items-center gap-1.5">
                <Filter className="w-4 h-4" />
                <span className="hidden sm:inline">Filters</span>
                {(filterSubject !== 'all' || filterStatus !== 'all' || filterLevel !== 'all') && (
                  <span className="w-1.5 h-1.5 bg-blue-500 rounded-full" />
                )}
              </button>
              <div className="hidden md:flex border border-gray-200 rounded-lg overflow-hidden">
                {(['table', 'card'] as ViewMode[]).map((m, i) => (
                  <button key={m} onClick={() => setViewMode(m)}
                    className={`p-2 transition-colors ${viewMode === m ? 'bg-blue-50 text-blue-600' : 'text-gray-600 hover:bg-gray-50'} ${i > 0 ? 'border-l border-gray-200' : ''}`}>
                    {m === 'table' ? <List className="w-4 h-4" /> : <Grid className="w-4 h-4" />}
                  </button>
                ))}
              </div>
            </div>

            {showFilters && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2 pt-2 border-t border-gray-100">
                <select value={filterLevel} onChange={(e) => setFilterLevel(e.target.value as EducationLevel | 'all')}
                  className="px-3 py-2 border border-gray-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500 outline-none">
                  <option value="all">All Levels</option>
                  {availableEducationLevels.map((l) => (
                    <option key={l} value={l}>{l.replace(/_/g, ' ')}</option>
                  ))}
                </select>
                <select value={filterSubject} onChange={(e) => setFilterSubject(e.target.value)}
                  className="px-3 py-2 border border-gray-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500 outline-none">
                  <option value="all">All Subjects</option>
                  {availableSubjects.map((s) => (
                    <option key={s.id} value={s.id}>{s.name}</option>
                  ))}
                </select>
                <select value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)}
                  className="px-3 py-2 border border-gray-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500 outline-none">
                  <option value="all">All Status</option>
                  <option value="draft">Draft</option>
                  <option value="approved">Approved</option>
                  <option value="published">Published</option>
                </select>
              </div>
            )}
          </div>

          {/* ── Results ── */}
          {(viewMode === 'card' || isMobile) ? (
            
            /* Card view */
            <div className="space-y-3">
              <p className="text-xs md:text-sm text-gray-600 px-1">
                Showing {rangeStart}-{rangeEnd} of {filteredResults.length} results
                {filteredResults.length !== results.length && ` (filtered from ${results.length})`}
              </p>
              {filteredResults.length === 0 ? (
                <div className="bg-white rounded-lg"><EmptyState /></div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                  {pagedResults.map((result) => (
                    
                    <div key={result.id} className="bg-white rounded-lg shadow-sm border border-gray-100 overflow-hidden hover:shadow-md transition-shadow">
                      <div className="bg-gradient-to-r from-blue-50 to-purple-50 p-3 border-b border-gray-100">
                        <div className="flex items-start gap-2">
                          {result.student.profile_picture ? (
                            <img src={result.student.profile_picture} alt={result.student.full_name}
                              className="w-10 h-10 rounded-full object-cover border-2 border-white shadow-sm shrink-0" />
                          ) : (
                            <div className="w-10 h-10 rounded-full bg-gradient-to-br from-blue-400 to-purple-500 flex items-center justify-center text-white font-semibold shrink-0 text-sm">
                              {result.student.full_name.charAt(0)}
                            </div>
                          )}
                          <div className="flex-1 min-w-0">
                            <h3 className="font-semibold text-sm text-gray-900 truncate">{result.student.full_name}</h3>
                            <p className="text-xs text-gray-500 truncate">{result.student.registration_number || 'N/A'}</p>
                          </div>
                          <span className={`px-2 py-0.5 rounded-full text-xs font-medium border shrink-0 ${statusColor(result.status ?? 'DRAFT')}`}>
                            {result.status ?? 'DRAFT'}
                          </span>
                        </div>
                      </div>
                      <div className="p-3 space-y-2">
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-gray-600">Subject</span>
                          <span className="font-medium text-gray-900 truncate ml-2">{result.subject?.name || 'N/A'}</span>
                        </div>
                        <div className="flex items-center gap-1.5 text-xs text-gray-600">
                          <Calendar className="w-3.5 h-3.5 shrink-0" />
                          <span className="truncate">{result.exam_session?.term || 'N/A'} · {result.exam_session?.academic_session || 'N/A'}</span>
                        </div>
                        <div className="grid grid-cols-3 gap-2 pt-2 border-t border-gray-100">
                          {[
                            { label: 'CA', value: derivedCa(result), bg: 'bg-blue-50', text: 'text-blue-900' },
                            { label: 'Exam', value: result.exam_score, bg: 'bg-purple-50', text: 'text-purple-900' },
                            { label: 'Total', value: result.total_score, bg: 'bg-green-50', text: 'text-green-900' },
                          ].map(({ label, value, bg, text }) => (
                            <div key={label} className="text-center">
                              <p className="text-xs text-gray-500 mb-1">{label}</p>
                              <div className={`${bg} rounded-lg py-1.5`}>
                                <p className={`text-base font-bold ${text}`}>{value}</p>
                              </div>
                            </div>
                          ))}
                        </div>
                        <div className="flex items-center justify-between pt-2">
                          <div className="flex items-center gap-2">
                            <span className="text-xs text-gray-600">Grade</span>
                            <span className={`w-8 h-8 rounded-lg font-bold text-sm flex items-center justify-center ${gradeColor(result.grade)}`}>
                              {result.grade ?? '—'}
                            </span>
                          </div>
                          <div className="flex gap-1">
                            <button onClick={() => handleViewResult(result)} className="p-1.5 hover:bg-blue-50 rounded-lg" title="View"><Eye className="w-4 h-4 text-gray-600" /></button>
                            <button onClick={() => handleEditResult(result)} className="p-1.5 hover:bg-indigo-50 rounded-lg" title="Edit"><Edit className="w-4 h-4 text-gray-600" /></button>
                            <button onClick={() => handleDeleteResult(result)} className="p-1.5 hover:bg-red-50 rounded-lg" title="Delete"><Trash2 className="w-4 h-4 text-gray-600" /></button>
                          </div>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {filteredResults.length > 0 && (
                <div className="bg-white rounded-lg border border-gray-100 overflow-hidden">
                  <PaginationControls />
                </div>
              )}
            </div>
          ) : (
            /* Table view */
            <div className="bg-white rounded-lg shadow-sm border border-gray-100 overflow-hidden">
              <div className="p-3 md:p-4 border-b border-gray-100 flex items-center justify-between">
                <div>
                  <h2 className="text-base md:text-lg font-semibold text-gray-900">Student Results</h2>
                  <p className="text-xs md:text-sm text-gray-500">
                    Showing {rangeStart}-{rangeEnd} of {filteredResults.length} results
                    {filteredResults.length !== results.length && ` (filtered from ${results.length})`}
                  </p>
                </div>
              </div>

              {filteredResults.length === 0 ? <EmptyState /> : (
                <div className="overflow-x-auto">
                  <table className="w-full" style={{ minWidth: 1100 }}>
                    <thead className="bg-gradient-to-r from-gray-50 to-gray-100">
                      <tr>
                        {[
                          { label: 'Student', w: 200 },
                          { label: 'Subject', w: 160 },
                          { label: 'Session', w: 180 },
                          { label: 'CA', w: 80, cls: 'text-center bg-blue-50 text-blue-800' },
                          { label: 'Exam', w: 80, cls: 'text-center bg-purple-50 text-purple-800' },
                          { label: 'Total', w: 80, cls: 'text-center bg-green-50 text-green-800' },
                          { label: 'Grade', w: 70, cls: 'text-center' },
                          { label: 'Status', w: 110, cls: 'text-center' },
                          { label: 'Actions', w: 130, cls: 'text-center' },
                        ].map(({ label, w, cls }) => (
                          <th key={label} style={{ minWidth: w }}
                            className={`px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-gray-700 ${cls || 'text-left'}`}>
                            {label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="bg-white divide-y divide-gray-100">
                      {pagedResults.map((result, idx) => (
                        <tr key={result.id} className={`hover:bg-blue-50/40 transition-colors ${idx % 2 === 0 ? 'bg-white' : 'bg-gray-50/30'}`}>
                          <td className="px-3 py-2.5" style={{ minWidth: 200 }}>
                            <div className="flex items-center gap-2">
                              {result.student.profile_picture ? (
                                <img src={result.student.profile_picture} alt="" className="w-8 h-8 rounded-full object-cover border-2 border-gray-200 shrink-0" />
                              ) : (
                                <div className="w-8 h-8 rounded-full bg-gradient-to-br from-blue-400 to-purple-500 flex items-center justify-center text-white text-xs font-semibold shrink-0">
                                  {result.student.full_name?.charAt(0) || '?'}
                                </div>
                              )}
                              <div className="min-w-0">
                                <p className="text-xs font-medium text-gray-900 truncate">{result.student.full_name}</p>
                                <p className="text-xs text-gray-500 truncate">{result.student.registration_number || 'N/A'}</p>
                              </div>
                            </div>
                          </td>
                          <td className="px-3 py-2.5" style={{ minWidth: 160 }}>
                            <p className="text-xs font-medium text-gray-900 truncate">{result.subject?.name || 'N/A'}</p>
                            <p className="text-xs text-gray-500">{result.subject?.code || ''}</p>
                          </td>
                          <td className="px-3 py-2.5" style={{ minWidth: 180 }}>
                            <p className="text-xs text-gray-900 truncate">{result.exam_session?.term || 'N/A'}</p>
                            <p className="text-xs text-gray-500 truncate">{result.exam_session?.academic_session || 'N/A'}</p>
                          </td>
                          {[
                            { v: derivedCa(result), bg: 'bg-blue-100',   text: 'text-blue-900'   },
                            { v: result.exam_score,  bg: 'bg-purple-100', text: 'text-purple-900' },
                            { v: result.total_score, bg: 'bg-green-100',  text: 'text-green-900'  },
                          ].map(({ v, bg, text }, i) => (
                            <td key={i} className="px-3 py-2.5 text-center" style={{ minWidth: 80 }}>
                              <span className={`inline-flex items-center justify-center px-2.5 py-1 rounded-lg ${bg} ${text} font-bold text-xs`}>{v}</span>
                            </td>
                          ))}
                          <td className="px-3 py-2.5 text-center" style={{ minWidth: 70 }}>
                            <span className={`inline-flex items-center justify-center w-8 h-8 rounded-lg font-bold text-xs ${gradeColor(result.grade)}`}>
                              {result.grade ?? '—'}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 text-center" style={{ minWidth: 110 }}>
                            <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium border ${statusColor(result.status ?? 'DRAFT')}`}>
                              {result.status ?? 'DRAFT'}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 text-center" style={{ minWidth: 130 }}>
                            <div className="flex items-center justify-center gap-1">
                              <button onClick={() => handleViewResult(result)}   className="p-1.5 hover:bg-blue-50 rounded-lg" title="View"><Eye className="w-4 h-4 text-gray-600" /></button>
                              <button onClick={() => handleEditResult(result)}   className="p-1.5 hover:bg-indigo-50 rounded-lg" title="Edit"><Edit className="w-4 h-4 text-gray-600" /></button>
                              <button onClick={() => handleDeleteResult(result)} className="p-1.5 hover:bg-red-50 rounded-lg" title="Delete"><Trash2 className="w-4 h-4 text-gray-600" /></button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <PaginationControls />
            </div>
          )}
        </div>

        <ResultModalsComponent />
      </div>

      {/* Component-by-component score recording modal */}
      <ComponentScoreRecordingModal
        open={showComponentModal}
        onClose={() => { setShowComponentModal(false); void loadTeacherData(); }}
        assignments={(teacherAssignments as unknown as ExtendedAssignment[]).map(a => ({
          subject_id:      a.subject_id,
          subject_name:    a.subject_name,
          subject_code:    a.subject_code,
          classroom_id:    a.classroom_id ?? null,
          classroom_name:  a.classroom_name,
          education_level: a.education_level as string | undefined,
        }))}
      />
    </TeacherDashboardLayout>
  );
};

export default TeacherResults;