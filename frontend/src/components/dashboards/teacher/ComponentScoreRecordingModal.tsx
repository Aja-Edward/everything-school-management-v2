import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  X, CheckCircle2, AlertCircle, Save, RefreshCw,
  Info, Users, ClipboardList, ChevronDown,
} from 'lucide-react';
import ResultService from '@/services/ResultService';
import type {
  EducationLevelType, AssessmentComponentInfo,
  ExamSession, BulkComponentScoreEntry,
} from '@/services/ResultService';
import ClassroomService from '@/services/ClassroomService';

// ─── Types ────────────────────────────────────────────────────────────────────

interface Assignment {
  subject_id: number;
  subject_name: string;
  subject_code: string;
  classroom_id?: number | null;
  classroom_name: string;
  education_level?: string;
}

interface StudentRow {
  id: string;
  full_name: string;
  admission_number: string;
  existingScores: Record<number, number>;
  resultId?: string;
}

interface Props {
  open: boolean;
  onClose: () => void;
  assignments: Assignment[];
}

// ─── Constants ────────────────────────────────────────────────────────────────

const LEVEL_LABELS: Record<string, string> = {
  NURSERY: 'Nursery',
  PRIMARY: 'Primary',
  JUNIOR_SECONDARY: 'Junior Secondary',
  SENIOR_SECONDARY: 'Senior Secondary',
};

const ALL_LEVELS = ['NURSERY', 'PRIMARY', 'JUNIOR_SECONDARY', 'SENIOR_SECONDARY'];

// ─── Main Component ───────────────────────────────────────────────────────────

const ComponentScoreRecordingModal: React.FC<Props> = ({ open, onClose, assignments }) => {

  // ── Selectors ──────────────────────────────────────────────────────────────
  const [selectedSubjectId,   setSelectedSubjectId]   = useState<number>(0);
  const [selectedClassroomId, setSelectedClassroomId] = useState<number>(0);
  const [selectedSessionId,   setSelectedSessionId]   = useState<string>('');
  const [selectedLevel,       setSelectedLevel]       = useState<string>('');

  // ── Reference data ─────────────────────────────────────────────────────────
  const [examSessions,         setExamSessions]         = useState<ExamSession[]>([]);
  const [assessmentComponents, setAssessmentComponents] = useState<AssessmentComponentInfo[]>([]);
  const [students,             setStudents]             = useState<StudentRow[]>([]);
  const [allClassesForLevel,   setAllClassesForLevel]   = useState<{id:number;name:string}[]>([]);
  const [loadingClasses,       setLoadingClasses]       = useState(false);

  const [scoreInputs,      setScoreInputs]      = useState<Record<string, string>>({});
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});
  const [loadingStudents,  setLoadingStudents]  = useState(false);
  const [saving,           setSaving]           = useState(false);
  const [saveMsg,          setSaveMsg]          = useState<{ ok: boolean; text: string } | null>(null);

  // ── Mode detection ─────────────────────────────────────────────────────────
  const teacherLevels = useMemo(() => {
    const levels = new Set<string>();
    assignments.forEach(a => {
      if (a.education_level) levels.add(a.education_level);
    });
    return Array.from(levels);
  }, [assignments]);

  const availableLevels = teacherLevels.length > 0 ? teacherLevels : ALL_LEVELS;

  const subjects = useMemo(() => {
    if (!selectedLevel) return [];
    const seen = new Set<number>();
    return assignments.filter(a => {
      // An assignment with no resolved education_level must NEVER be treated
      // as matching every level — that's what let subjects leak across
      // levels in the first place (upstream bug in how assignments were
      // built). Until the level is actually known, exclude it rather than
      // show it everywhere; a missing subject is a far safer failure mode
      // here than a teacher recording a score against the wrong level.
      if (!a.education_level) return false;
      if (seen.has(a.subject_id)) return false;
      // Dedup only after confirming this assignment is for the selected
      // level — a same subject_id used across levels (e.g. one Subject row
      // reused for "Agricultural Science" at Nursery/Primary/JSS) must not
      // let an earlier, different-level assignment claim the id and hide
      // the correct one.
      if (a.education_level !== selectedLevel) return false;
      seen.add(a.subject_id);
      return true;
    });
  }, [assignments, selectedLevel]);

  const educationLevel = useMemo((): EducationLevelType | undefined => {
    return selectedLevel as EducationLevelType || undefined;
  }, [selectedLevel]);

  const canLoad = !!selectedClassroomId && !!selectedSessionId && !!selectedSubjectId && !!selectedLevel;

  // ── Effects ────────────────────────────────────────────────────────────────

  useEffect(() => {
    if (!open) return;
    ResultService.getExamSessions().then(setExamSessions).catch(() => {});
  }, [open]);

  useEffect(() => {
    if (!open) return;
    setScoreInputs({});
    setSaveMsg(null);
    setStudents([]);
    setSelectedSubjectId(0);
    setSelectedClassroomId(0);
    setSelectedSessionId('');
    if (availableLevels.length === 1) {
      setSelectedLevel(availableLevels[0]);
    } else {
      setSelectedLevel('');
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    setSelectedSubjectId(0);
    setSelectedClassroomId(0);
    setStudents([]);
    setScoreInputs({});
    setAllClassesForLevel([]);

    if (!selectedLevel) return;

    setLoadingClasses(true);
    import('@/services/api').then(({ default: api }) => {
      const params = new URLSearchParams({
        section__grade_level__education_level: selectedLevel,
        limit: '200',
        offset: '0',
      });
      api.get(`/classrooms/classrooms/?${params}`)
        .then((data: any) => {
          const results: any[] = Array.isArray(data) ? data : (data?.results ?? []);
          setAllClassesForLevel(
            results.map((c: any) => ({
              id: c.id,
              name: c.name || `${c.grade_level_name || ''} ${c.section_name || ''}`.trim(),
            }))
          );
        })
        .catch(() => setAllClassesForLevel([]))
        .finally(() => setLoadingClasses(false));
    });
  }, [selectedLevel]);

  useEffect(() => {
    setSelectedClassroomId(0);
    setStudents([]);
    setScoreInputs({});
  }, [selectedSubjectId]);

  useEffect(() => {
    if (!educationLevel) { setAssessmentComponents([]); return; }

    ResultService.getAssessmentComponents({ is_active: true, page_size: 50 })
      .then(all => {
        const filtered = all.filter(c => {
          const levelType = c.education_level_detail?.level_type;
          if (!levelType) return true;
          return levelType === educationLevel;
        });
        setAssessmentComponents(filtered.sort((a, b) => a.display_order - b.display_order));
      })
      .catch(() => setAssessmentComponents([]));
  }, [educationLevel]);

  const loadStudentsAndScores = useCallback(async () => {
    if (!selectedClassroomId || !selectedSessionId || !selectedSubjectId || !educationLevel) return;

    setLoadingStudents(true);
    try {
      const studentsRaw: any[] = await ClassroomService.getClassroomStudents(selectedClassroomId)
        .then((r: any) => Array.isArray(r) ? r : r?.results ?? []);

      const existingResults = await ResultService.getSubjectResults(educationLevel, {
        exam_session: selectedSessionId,
        subject:      selectedSubjectId,
        page_size:    200,
      } as any);

      const resultByStudent = new Map<string, any>();
      existingResults.forEach((r: any) => {
        const sid = String(r.student?.id ?? r.student_id ?? '');
        if (sid) resultByStudent.set(sid, r);
      });

      const rows: StudentRow[] = studentsRaw.map((s: any) => {
        const sid      = String(s.id ?? s.student_id ?? '');
        const existing = resultByStudent.get(sid);
        const scores: Record<number, number> = {};
        if (existing?.component_scores) {
          existing.component_scores.forEach((cs: any) => {
            scores[cs.component] = parseFloat(cs.score ?? '0');
          });
        }
        return {
          id:               sid,
          full_name:        s.full_name ?? `${s.first_name ?? ''} ${s.last_name ?? ''}`.trim(),
          admission_number: s.admission_number ?? s.username ?? '—',
          existingScores:   scores,
          resultId:         existing?.id,
        };
      });

      setStudents(rows);

      const inputs: Record<string, string> = {};
      rows.forEach(row => {
        Object.entries(row.existingScores).forEach(([cid, score]) => {
          if (score > 0) inputs[`${row.id}:${cid}`] = String(score);
        });
      });
      setScoreInputs(inputs);
    } catch {
      setStudents([]);
    } finally {
      setLoadingStudents(false);
    }
  }, [selectedClassroomId, selectedSessionId, selectedSubjectId, educationLevel]);

  useEffect(() => {
    if (canLoad) loadStudentsAndScores();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canLoad, loadStudentsAndScores]);

  // ── Handlers ───────────────────────────────────────────────────────────────

  const handleScoreChange = (studentId: string, componentId: number, raw: string) => {
    const key = `${studentId}:${componentId}`;
    setScoreInputs(prev => ({ ...prev, [key]: raw }));
    setValidationErrors(prev => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
  };

  const handleSave = async () => {
    if (!selectedSessionId || !educationLevel || assessmentComponents.length === 0) return;

    const errors: Record<string, string> = {};
    students.forEach(s => {
      assessmentComponents.forEach(comp => {
        const key = `${s.id}:${comp.id}`;
        const raw = scoreInputs[key];
        if (raw === '' || raw === undefined) return;
        const n = parseFloat(raw);
        const max = parseFloat(comp.max_score);
        if (isNaN(n) || n < 0) errors[key] = `Must be ≥ 0`;
        else if (n > max) errors[key] = `Max ${max}`;
      });
    });
    if (Object.keys(errors).length > 0) { setValidationErrors(errors); return; }

    setSaving(true); setSaveMsg(null);
    try {
      const entries: BulkComponentScoreEntry[] = students
        .filter(s =>
          assessmentComponents.some(comp => {
            const key = `${s.id}:${comp.id}`;
            return scoreInputs[key] !== '' && scoreInputs[key] !== undefined;
          })
        )
        .map(s => ({
          student:      s.id,
          subject:      selectedSubjectId,
          exam_session: selectedSessionId,
          scores: assessmentComponents
            .filter(comp => {
              const key = `${s.id}:${comp.id}`;
              return scoreInputs[key] !== '' && scoreInputs[key] !== undefined;
            })
            .map(comp => ({
              component_id: comp.id,
              score: parseFloat(scoreInputs[`${s.id}:${comp.id}`] || '0'),
            })),
        }));

      if (entries.length === 0) {
        setSaveMsg({ ok: false, text: 'No scores entered yet.' });
        return;
      }
      const { skipped_locked: skipped = [] } =
        await ResultService.bulkRecordComponentScores(educationLevel, entries);
      const saved = `Scores saved for ${entries.length - skipped.length} student(s).`;
      setSaveMsg(skipped.length
        ? { ok: false, text: `${saved} Not changed, already approved or published: ${skipped.join(', ')}.` }
        : { ok: true, text: saved });
      await loadStudentsAndScores();
    } catch (e: any) {
      setSaveMsg({ ok: false, text: e?.message || 'Save failed. Please try again.' });
    } finally {
      setSaving(false);
    }
  };

  // ─── Render ────────────────────────────────────────────────────────────────

  if (!open) return null;

  const selectedSubject = subjects.find(s => s.subject_id === selectedSubjectId);
  const selectedSession = examSessions.find(s => String(s.id) === selectedSessionId);

  const completedStudents = students.filter(s =>
    assessmentComponents.every(c => (s.existingScores[c.id] ?? 0) > 0)
  ).length;

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-white">

      {/* ── Top Bar ── */}
      <div className="flex-shrink-0 bg-white border-b border-gray-200">

        {/* Title row */}
        <div className="flex items-center justify-between px-3 sm:px-6 py-2.5 sm:py-3 border-b border-gray-100">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <div className="flex-shrink-0 flex items-center justify-center w-7 h-7 sm:w-8 sm:h-8 rounded-lg bg-primary-600">
              <ClipboardList size={13} className="text-white" />
            </div>
            <div className="min-w-0">
              <h2 className="text-xs sm:text-sm font-bold text-gray-900 leading-tight truncate">
                Record Component Scores
              </h2>
              <p className="hidden sm:block text-xs text-gray-400 mt-0.5">
                Select level → subject → class → session, then fill scores
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-3 flex-shrink-0">
            {students.length > 0 && (
              <>
                {/* On mobile: compact single badge; on desktop: two badges */}
                <div className="flex items-center gap-1 sm:hidden">
                  <div className="flex items-center gap-1 bg-primary-50 rounded-lg px-2 py-1">
                    <CheckCircle2 size={10} className="text-emerald-600" />
                    <span className="text-[10px] font-semibold text-primary-700">
                      {completedStudents}/{students.length}
                    </span>
                  </div>
                </div>
                <div className="hidden sm:flex items-center gap-1.5 sm:gap-2">
                  <div className="flex items-center gap-1.5 bg-gray-100 rounded-lg px-3 py-1.5">
                    <Users size={12} className="text-gray-500" />
                    <span className="text-xs font-semibold text-gray-600">{students.length} Students</span>
                  </div>
                  <div className="flex items-center gap-1.5 bg-primary-50 rounded-lg px-3 py-1.5">
                    <CheckCircle2 size={12} className="text-emerald-600" />
                    <span className="text-xs font-semibold text-primary-700">
                      {completedStudents}/{students.length} Complete
                    </span>
                  </div>
                </div>
              </>
            )}
            <button
              onClick={onClose}
              className="flex items-center justify-center w-8 h-8 rounded-lg text-gray-400 hover:text-gray-600 hover:bg-gray-100 transition-all border border-gray-200"
            >
              <X size={15} />
            </button>
          </div>
        </div>

        {/* Controls row — responsive: 2×2 grid on mobile, single row on desktop */}
        <div className="px-3 sm:px-6 py-3">

          {/* Selector grid: stacks 2-col on mobile, single row flex on md+ */}
          <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-end sm:gap-4">

            {/* 1. Education Level */}
            <div className="sm:flex-1 sm:min-w-[160px] sm:max-w-[200px]">
              <label className="block text-[10px] font-bold text-primary-500 uppercase tracking-wider mb-1">
                1. Level
              </label>
              <div className="relative">
                <select
                  value={selectedLevel}
                  onChange={e => setSelectedLevel(e.target.value)}
                  className="w-full h-9 sm:h-8 border border-primary-200 rounded-lg pl-2.5 sm:pl-3 pr-7 text-xs font-medium text-gray-800 bg-primary-50 focus:outline-none focus:ring-2 focus:ring-primary-500/30 focus:border-primary-400 appearance-none cursor-pointer"
                >
                  <option value="">Select level…</option>
                  {availableLevels.map(lv => (
                    <option key={lv} value={lv}>{LEVEL_LABELS[lv] ?? lv}</option>
                  ))}
                </select>
                <ChevronDown size={11} className="absolute right-2 top-1/2 -translate-y-1/2 text-primary-400 pointer-events-none" />
              </div>
            </div>

            {/* 2. Subject */}
            <div className="sm:flex-1 sm:min-w-[160px] sm:max-w-[220px]">
              <label className="block text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-1">
                2. Subject
              </label>
              <div className="relative">
                <select
                  value={selectedSubjectId}
                  onChange={e => setSelectedSubjectId(Number(e.target.value))}
                  disabled={!selectedLevel || subjects.length === 0}
                  className="w-full h-9 sm:h-8 border border-gray-200 rounded-lg pl-2.5 sm:pl-3 pr-7 text-xs font-medium text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-primary-500/30 focus:border-primary-400 appearance-none cursor-pointer disabled:opacity-40"
                >
                  <option value={0}>Select subject…</option>
                  {subjects.map(s => (
                    <option key={s.subject_id} value={s.subject_id}>
                      {s.subject_name} ({s.subject_code})
                    </option>
                  ))}
                </select>
                <ChevronDown size={11} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
              </div>
            </div>

            {/* 3. Class */}
            <div className="sm:flex-1 sm:min-w-[140px] sm:max-w-[220px]">
              <label className="block text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-1">
                3. Class
                {loadingClasses && <span className="ml-1 text-primary-400">Loading…</span>}
              </label>
              <div className="relative">
                <select
                  value={selectedClassroomId}
                  onChange={e => setSelectedClassroomId(Number(e.target.value))}
                  disabled={!selectedLevel || loadingClasses}
                  className="w-full h-9 sm:h-8 border border-gray-200 rounded-lg pl-2.5 sm:pl-3 pr-7 text-xs font-medium text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-primary-500/30 focus:border-primary-400 appearance-none cursor-pointer disabled:opacity-40"
                >
                  <option value={0}>Select class…</option>
                  {allClassesForLevel.map(c => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
                <ChevronDown size={11} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
              </div>
            </div>

            {/* 4. Exam Session */}
            <div className="sm:flex-1 sm:min-w-[160px] sm:max-w-[220px]">
              <label className="block text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-1">
                4. Session
              </label>
              <div className="relative">
                <select
                  value={selectedSessionId}
                  onChange={e => setSelectedSessionId(e.target.value)}
                  className="w-full h-9 sm:h-8 border border-gray-200 rounded-lg pl-2.5 sm:pl-3 pr-7 text-xs font-medium text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-primary-500/30 focus:border-primary-400 appearance-none cursor-pointer"
                >
                  <option value="">Select session…</option>
                  {examSessions.map(s => (
                    <option key={s.id} value={s.id}>{s.name}</option>
                  ))}
                </select>
                <ChevronDown size={11} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
              </div>
            </div>
          </div>

          {/* Context chips + refresh — below grid on mobile */}
          <div className="flex items-center justify-between mt-2.5 sm:mt-2">
            <div className="flex items-center gap-1.5 flex-wrap">
              {selectedSubject && (
                <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-primary-700 bg-primary-50 border border-primary-100 px-2 py-0.5 rounded-full">
                  {selectedSubject.subject_name}
                </span>
              )}
              {selectedSession && (
                <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-primary-700 bg-primary-50 border border-primary-100 px-2 py-0.5 rounded-full">
                  {selectedSession.name}
                </span>
              )}
              {assessmentComponents.length > 0 && (
                <span className="hidden sm:inline-flex items-center gap-1 text-[11px] font-semibold text-gray-500 bg-gray-100 border border-gray-200 px-2 py-0.5 rounded-full">
                  {assessmentComponents.length} component{assessmentComponents.length !== 1 ? 's' : ''}
                </span>
              )}
            </div>
            <button
              onClick={loadStudentsAndScores}
              disabled={!canLoad || loadingStudents}
              className="flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium text-gray-600 border border-gray-200 hover:bg-gray-50 disabled:opacity-40 disabled:cursor-not-allowed transition-all flex-shrink-0"
            >
              <RefreshCw size={11} className={loadingStudents ? 'animate-spin' : ''} />
              <span className="hidden sm:inline">Refresh</span>
            </button>
          </div>
        </div>
      </div>

      {/* ── Table Area ── */}
      {/*
        KEY MOBILE FIX: The outer div clips overflow; the inner div scrolls horizontally.
        The Name and Adm.No columns use `position: sticky` + `z-index` to stay fixed
        while score columns scroll beneath them.
      */}
      <div className="flex-1 min-h-0 overflow-hidden bg-gray-50">
        <div className="h-full overflow-auto">

          {/* Not ready */}
          {!canLoad && !loadingStudents && (
            <div className="flex flex-col items-center justify-center h-full gap-3 text-center px-4">
              <div className="flex items-center justify-center w-14 h-14 rounded-2xl bg-white border border-gray-200">
                <Info size={24} className="text-gray-300" />
              </div>
              <p className="text-sm text-gray-400">
                {!selectedLevel
                  ? 'Select an education level to begin'
                  : !selectedSubjectId
                  ? 'Now select a subject'
                  : !selectedClassroomId
                  ? 'Now select a class'
                  : 'Now select an exam session'}
              </p>
            </div>
          )}

          {/* Loading */}
          {loadingStudents && (
            <div className="flex items-center justify-center h-full gap-3">
              <div className="w-5 h-5 rounded-full border-2 border-primary-200 border-t-primary-600 animate-spin" />
              <span className="text-sm text-gray-400">Loading students…</span>
            </div>
          )}

          {/* No students */}
          {!loadingStudents && canLoad && students.length === 0 && (
            <div className="flex flex-col items-center justify-center h-full gap-3">
              <div className="flex items-center justify-center w-14 h-14 rounded-2xl bg-white border border-gray-200">
                <Users size={24} className="text-gray-300" />
              </div>
              <p className="text-sm text-gray-400">No students found in this class</p>
            </div>
          )}

          {/* No components */}
          {!loadingStudents && students.length > 0 && assessmentComponents.length === 0 && (
            <div className="flex flex-col items-center justify-center h-full gap-3 px-4 text-center">
              <div className="flex items-center justify-center w-14 h-14 rounded-2xl bg-white border border-gray-200">
                <ClipboardList size={24} className="text-gray-300" />
              </div>
              <p className="text-sm text-gray-400">No assessment components configured for this level</p>
              <p className="text-xs text-gray-300">Check that components are active and linked to the correct education level</p>
            </div>
          )}

          {/* ── MAIN TABLE ── */}
          {!loadingStudents && students.length > 0 && assessmentComponents.length > 0 && (
            /*
              Horizontal scroll wrapper — fills the scrolling parent.
              min-w-max forces the table to at least its natural width so
              the sticky columns never collapse on very small screens.
            */
            <div className="min-w-max">
              <table className="border-collapse w-full">
                <colgroup>
                  {/* # col — hidden on mobile to save space */}
                  <col className="hidden sm:table-column" style={{ width: '48px' }} />
                  {/* Name — sticky, wider on desktop */}
                  <col style={{ width: '160px' }} />
                  {/* Adm No — sticky on mobile too */}
                  <col style={{ width: '90px' }} />
                  {assessmentComponents.map(c => (
                    <col key={c.id} style={{ width: '96px' }} />
                  ))}
                </colgroup>

                <thead className="sticky top-0 z-20">
                  <tr className="bg-white border-b-2 border-gray-200">
                    {/* # — hidden on mobile */}
                    <th className="hidden sm:table-cell text-center py-3 px-2">
                      <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">#</span>
                    </th>
                    {/* Name — sticky */}
                    <th
                      className="text-left py-3 px-3 sm:px-4 bg-white"
                      style={{ position: 'sticky', left: 0, zIndex: 10, boxShadow: '2px 0 4px -2px rgba(0,0,0,0.06)' }}
                    >
                      <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">Student</span>
                    </th>
                    {/* Adm No — sticky on mobile */}
                    <th
                      className="text-left py-3 px-2 sm:px-3 bg-white"
                      style={{ position: 'sticky', left: '160px', zIndex: 10, boxShadow: '2px 0 4px -2px rgba(0,0,0,0.06)' }}
                    >
                      <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">Adm.</span>
                    </th>
                    {assessmentComponents.map(comp => (
                      <th key={comp.id} className="text-center py-2.5 sm:py-3 px-1.5 sm:px-2">
                        <div className={`inline-flex flex-col items-center px-1.5 sm:px-2.5 py-1 rounded-lg ${
                          comp.contributes_to_ca
                            ? 'bg-primary-50 border border-primary-100'
                            : 'bg-amber-50 border border-amber-100'
                        }`}>
                          <span className={`text-[10px] font-bold uppercase tracking-wide leading-tight ${
                            comp.contributes_to_ca ? 'text-primary-600' : 'text-amber-600'
                          }`}>
                            {comp.name}
                          </span>
                          <span className={`text-[9px] font-medium ${
                            comp.contributes_to_ca ? 'text-primary-400' : 'text-amber-400'
                          }`}>
                            /{comp.max_score}
                          </span>
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>

                <tbody>
                  {students.map((student, idx) => {
                    const isEven = idx % 2 === 0;
                    const isFullyComplete = assessmentComponents.length > 0 &&
                      assessmentComponents.every(c => (student.existingScores[c.id] ?? 0) > 0);

                    return (
                      <tr
                        key={student.id}
                        className={`transition-colors ${
                          isEven ? 'bg-white' : 'bg-gray-50/60'
                        } hover:bg-primary-50/30 ${
                          isFullyComplete ? 'border-l-2 border-l-emerald-400' : 'border-l-2 border-l-transparent'
                        }`}
                      >
                        {/* # — hidden on mobile */}
                        <td className="hidden sm:table-cell py-2 px-2 text-center">
                          <span className={`text-[11px] font-bold tabular-nums rounded-md px-1.5 py-0.5 ${
                            isFullyComplete
                              ? 'bg-primary-100 text-primary-600'
                              : 'bg-gray-100 text-gray-400'
                          }`}>
                            {String(idx + 1).padStart(2, '0')}
                          </span>
                        </td>

                        {/* Name — sticky */}
                        <td
                          className={`py-2 px-3 sm:px-4 ${isEven ? 'bg-white' : 'bg-gray-50/60'}`}
                          style={{ position: 'sticky', left: 0, zIndex: 5, boxShadow: '2px 0 4px -2px rgba(0,0,0,0.06)' }}
                        >
                          <div className="flex items-center gap-1.5 sm:gap-2.5">
                            <div className={`flex-shrink-0 w-6 h-6 sm:w-7 sm:h-7 rounded-full flex items-center justify-center text-[9px] sm:text-[10px] font-bold ${
                              isFullyComplete
                                ? 'bg-primary-100 text-primary-700'
                                : 'bg-primary-100 text-primary-600'
                            }`}>
                              {student.full_name.charAt(0).toUpperCase()}
                            </div>
                            <span className="text-[11px] sm:text-[13px] font-medium text-gray-800 truncate max-w-[100px] sm:max-w-none">
                              {student.full_name}
                            </span>
                          </div>
                        </td>

                        {/* Adm No — sticky */}
                        <td
                          className={`py-2 px-2 sm:px-3 ${isEven ? 'bg-white' : 'bg-gray-50/60'}`}
                          style={{ position: 'sticky', left: '160px', zIndex: 5, boxShadow: '2px 0 4px -2px rgba(0,0,0,0.06)' }}
                        >
                          <span className="text-[10px] sm:text-[11px] font-mono text-gray-400 bg-gray-100 px-1 sm:px-1.5 py-0.5 rounded truncate block max-w-[72px] sm:max-w-none">
                            {student.admission_number}
                          </span>
                        </td>

                        {assessmentComponents.map(comp => {
                          const key      = `${student.id}:${comp.id}`;
                          const hasError = !!validationErrors[key];
                          const existing = student.existingScores[comp.id];
                          const hasExisting = existing !== undefined && existing > 0;
                          const currentVal = scoreInputs[key];
                          const isFilled = currentVal !== '' && currentVal !== undefined;
                          const max = parseFloat(comp.max_score);

                          return (
                            <td key={comp.id} className="py-1.5 px-1.5 sm:px-2 text-center">
                              <div className="relative inline-flex flex-col items-center gap-0.5">
                                <input
                                  type="number"
                                  inputMode="decimal"
                                  min={0}
                                  max={max}
                                  step="0.5"
                                  value={currentVal ?? ''}
                                  onChange={e => handleScoreChange(student.id, comp.id, e.target.value)}
                                  onFocus={e => e.target.select()}
                                  placeholder={hasExisting ? String(existing) : '—'}
                                  className={`w-14 sm:w-16 h-9 sm:h-8 text-center rounded-lg text-[12px] sm:text-[13px] font-bold tabular-nums transition-all focus:outline-none focus:ring-2 border ${
                                    hasError
                                      ? 'border-red-300 bg-red-50 text-red-600 focus:ring-red-400/30 focus:border-red-400'
                                      : isFilled
                                        ? comp.contributes_to_ca
                                          ? 'border-primary-300 bg-primary-50 text-primary-700 focus:ring-primary-400/30 focus:border-primary-500'
                                          : 'border-amber-300 bg-amber-50 text-amber-700 focus:ring-amber-400/30 focus:border-amber-500'
                                        : hasExisting
                                          ? 'border-primary-200 bg-primary-50/60 text-primary-700 focus:ring-primary-400/30 focus:border-primary-400'
                                          : 'border-gray-200 bg-white text-gray-700 focus:ring-primary-400/30 focus:border-primary-400'
                                  }`}
                                />
                                {hasError && (
                                  <span className="text-[9px] text-red-500 font-semibold leading-none whitespace-nowrap">
                                    {validationErrors[key]}
                                  </span>
                                )}
                                {hasExisting && !isFilled && !hasError && (
                                  <span className="text-[9px] text-primary-500 font-semibold leading-none">
                                    ✓ {existing}
                                  </span>
                                )}
                              </div>
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* ── Footer ── */}
      <div className="flex-shrink-0 border-t border-gray-200 bg-white px-3 sm:px-6 py-2.5 sm:py-3">

        {/* Save message — full width on mobile, centred on desktop */}
        {saveMsg && (
          <div className={`flex items-center justify-center gap-2 text-xs font-semibold px-3 py-2 rounded-lg mb-2 sm:hidden ${
            saveMsg.ok
              ? 'bg-primary-50 text-primary-700 border border-primary-200'
              : 'bg-red-50 text-red-600 border border-red-200'
          }`}>
            {saveMsg.ok ? <CheckCircle2 size={12} /> : <AlertCircle size={12} />}
            {saveMsg.text}
          </div>
        )}

        <div className="flex items-center justify-between gap-2 sm:gap-4">

          {/* Legend — hidden on mobile */}
          <div className="hidden sm:flex items-center gap-4 text-xs text-gray-400">
            <span className="flex items-center gap-1.5">
              <span className="w-3 h-3 rounded bg-primary-100 border border-primary-200 inline-block" />
              CA Component
            </span>
            <span className="flex items-center gap-1.5">
              <span className="w-3 h-3 rounded bg-amber-100 border border-amber-200 inline-block" />
              Exam Component
            </span>
            <span className="flex items-center gap-1.5">
              <span className="w-2 border-l-2 border-primary-400 h-3 inline-block" />
              All scores filled
            </span>
          </div>

          {/* Save message — desktop centred */}
          <div className="hidden sm:flex flex-1 justify-center">
            {saveMsg && (
              <div className={`inline-flex items-center gap-2 text-xs font-semibold px-3 py-2 rounded-lg ${
                saveMsg.ok
                  ? 'bg-primary-50 text-primary-700 border border-primary-200'
                  : 'bg-red-50 text-red-600 border border-red-200'
              }`}>
                {saveMsg.ok ? <CheckCircle2 size={12} /> : <AlertCircle size={12} />}
                {saveMsg.text}
              </div>
            )}
          </div>

          {/* Buttons */}
          <div className="flex items-center gap-2 sm:gap-3 ml-auto">
            <button
              onClick={onClose}
              className="h-9 px-3 sm:px-4 rounded-lg text-xs sm:text-sm font-medium text-gray-600 border border-gray-200 hover:bg-gray-50 transition-all"
            >
              Close
            </button>
            <button
              onClick={handleSave}
              disabled={saving || students.length === 0 || assessmentComponents.length === 0 || !canLoad}
              className="inline-flex items-center gap-1.5 sm:gap-2 h-9 px-3 sm:px-5 bg-primary-600 hover:bg-primary-700 active:bg-primary-800 text-white rounded-lg text-xs sm:text-sm font-semibold transition-all disabled:opacity-40 disabled:cursor-not-allowed focus:outline-none focus:ring-2 focus:ring-primary-500/40 shadow-sm shadow-primary-200"
            >
              {saving ? (
                <>
                  <div className="w-3.5 h-3.5 rounded-full border-2 border-white/30 border-t-white animate-spin" />
                  <span className="hidden sm:inline">Saving…</span>
                  <span className="sm:hidden">Saving</span>
                </>
              ) : (
                <>
                  <Save size={12} />
                  <span className="hidden sm:inline">Save All Scores</span>
                  <span className="sm:hidden">Save</span>
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default ComponentScoreRecordingModal;