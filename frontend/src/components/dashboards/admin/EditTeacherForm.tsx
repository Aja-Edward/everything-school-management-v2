import React, { useState, useEffect, useMemo, useRef } from 'react';
import type {
  Teacher,
  AssignmentRow,
  UpdateTeacherData,
  LevelType,
  EditTeacherFormData,
  SubjectOption,
} from '@/types/teacher';
import api from '@/services/api';
import { classroomLabel } from '@/services/TeacherService';
import academicSettingsService, { type TeachingModelSettings } from '@/services/AcademicSettingsService';

interface EditTeacherFormProps {
  teacher: Teacher | null;
  onSave: (data: UpdateTeacherData) => void;
  onCancel: () => void;
  themeClasses: any;
  isDark: boolean;
}

/** A row from /academics/education-levels/ — the school's own configured levels. */
interface EducationLevelOption {
  id: number;
  name: string;
  code: string;
  level_type: string;
}

// Maps a normalised (lowercase, spaces) level key to its API education_level token.
// Keys must be unique — variants are handled by normaliseLevel() below.
const LEVEL_TO_EDUCATION_LEVEL: Record<string, string> = {
  nursery:           'NURSERY',
  primary:           'PRIMARY',
  junior_secondary:  'JUNIOR_SECONDARY',
  senior_secondary:  'SENIOR_SECONDARY',
  secondary:         'JUNIOR_SECONDARY',
  'junior secondary':'JUNIOR_SECONDARY',
  'senior secondary':'SENIOR_SECONDARY',
  jss:               'JUNIOR_SECONDARY',
  sss:               'SENIOR_SECONDARY',
  js:                'JUNIOR_SECONDARY',
  ss:                'SENIOR_SECONDARY',
};

/** Normalise a free-form level string to an EDUCATION_LEVEL API token.
 *  Returns null if unrecognised. */
function normaliseLevel(raw: string): string | null {
  const key = raw.trim().toLowerCase().replace(/_/g, ' ');
  return LEVEL_TO_EDUCATION_LEVEL[key] ?? LEVEL_TO_EDUCATION_LEVEL[key.replace(/ /g, '_')] ?? null;
}

/** Given a teacher record, derive the set of education-level tokens to use. */
function deriveTeacherLevels(teacher: any): string[] {
  // Prefer M2M field (new)
  const m2m: any[] = teacher?.education_levels_detail ?? teacher?.education_levels_detail ?? [];
  if (Array.isArray(m2m) && m2m.length > 0) {
    return m2m
      .map((el: any) => normaliseLevel(el.level_type || el.name || el.code || ''))
      .filter(Boolean) as string[];
  }
  // Fall back to free-form level string
  const raw: string = teacher?.level ?? '';
  if (!raw) return [];
  const tokens = raw.toLowerCase() === 'all'
    ? ['NURSERY', 'PRIMARY', 'JUNIOR_SECONDARY', 'SENIOR_SECONDARY']
    : raw.split(/,|;/).map(s => normaliseLevel(s)).filter(Boolean) as string[];
  return [...new Set(tokens)];
}

const PAGE_SIZE = 20;

// ─────────────────────────────────────────────────────────────────────────────

const EditTeacherForm: React.FC<EditTeacherFormProps> = ({
  teacher,
  onSave,
  onCancel,
  themeClasses,
}) => {
  const [formData, setFormData] = useState<EditTeacherFormData>(() => ({
    first_name:     teacher?.user?.first_name    || teacher?.first_name    || '',
    last_name:      teacher?.user?.last_name     || teacher?.last_name     || '',
    email:          teacher?.user?.email         || teacher?.email         || '',
    employee_id:    teacher?.employee_id         || '',
    phone_number:   teacher?.phone_number        || '',
    address:        teacher?.address             || '',
    qualification:  teacher?.qualification       || '',
    specialization: teacher?.specialization      || '',
    staff_type:     (teacher?.staff_type as 'teaching' | 'non-teaching') || 'teaching',
    level:          (teacher?.level || undefined) as LevelType,
    is_active:      teacher?.is_active           ?? true,
    photo:          teacher?.photo               || undefined,
  }));

  const [photoPreview, setPhotoPreview] = useState<string | null>(teacher?.photo || null);
  const [uploading, setUploading]       = useState(false);

  // ── Subjects ──────────────────────────────────────────────────────────────
  const [subjectOptions, setSubjectOptions]       = useState<SubjectOption[]>([]);
  const [selectedSubjects, setSelectedSubjects]   = useState<string[]>([]);
  const [subjectsLoading, setSubjectsLoading]     = useState(false);
  const [subjectPage, setSubjectPage]             = useState(1);
  const [subjectTotalCount, setSubjectTotalCount] = useState(0);
  const [subjectHasNext, setSubjectHasNext]       = useState(false);
  const [subjectHasPrev, setSubjectHasPrev]       = useState(false);
  const seededRef = useRef(false);

  // ── Multi-level subject filter ────────────────────────────────────────────
  // Derived from the teacher's education_levels M2M (or level free-form string).
  // Admin can toggle individual levels on/off to filter the subject list.
  // Education levels the school has configured, for the picker below.
  const [levelOptions, setLevelOptions] = useState<EducationLevelOption[]>([]);
  const [selectedLevelIds, setSelectedLevelIds] = useState<number[]>(
    () => ((teacher as any)?.education_levels_detail ?? [])
      .map((el: any) => el?.id)
      .filter((id: any): id is number => typeof id === 'number'),
  );

  // Derived from the current selection so the subject tabs react immediately,
  // falling back to whatever the teacher record already carries.
  const teacherLevels = useMemo<string[]>(() => {
    const chosen = levelOptions.filter(l => selectedLevelIds.includes(l.id));
    if (chosen.length > 0) {
      return [...new Set(
        chosen
          .map(l => normaliseLevel(l.level_type || l.name || l.code || ''))
          .filter(Boolean) as string[],
      )];
    }
    return deriveTeacherLevels(teacher);
  }, [levelOptions, selectedLevelIds, teacher]);

  // Stable dependency for effects — the array identity changes every render.
  const teacherLevelsKey = teacherLevels.join(',');

  const [activeLevelFilter, setActiveLevelFilter] = useState<string>('ALL');

  // Load the school's configured education levels for the picker.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data: any = await api.get('/academics/education-levels/');
        const rows: EducationLevelOption[] = Array.isArray(data) ? data : (data?.results ?? []);
        if (!cancelled) setLevelOptions(rows);
      } catch {
        // Leave the list empty — the picker simply doesn't render.
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // If a level is unticked while its tab is active, fall back to ALL.
  useEffect(() => {
    if (activeLevelFilter !== 'ALL' && !teacherLevels.includes(activeLevelFilter)) {
      setActiveLevelFilter('ALL');
      setSubjectPage(1);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [teacherLevelsKey]);

  // ── Classrooms ────────────────────────────────────────────────────────────
  const [classroomOptions, setClassroomOptions]   = useState<{ id: number; name: string }[]>([]);
  const [classroomsLoading, setClassroomsLoading] = useState(false);

  // ── Classroom Assignments ─────────────────────────────────────────────────
  const [currentAssignments, setCurrentAssignments] = useState<AssignmentRow[]>([]);

  // All classrooms across ALL subject-teacher levels — used in assignment rows
  // so that switching the level-filter tab never empties the classroom dropdown.
  const [allClassroomOptions, setAllClassroomOptions] = useState<{
    id: number; name: string; education_level: string;
  }[]>([]);
  const [allClassroomsLoading, setAllClassroomsLoading] = useState(false);

  // Accumulated subject list (grows as pages/tabs are browsed) — used in
  // assignment rows so subjects from other levels remain visible.
  const [allTeacherSubjects, setAllTeacherSubjects] = useState<SubjectOption[]>(() =>
    (teacher?.assigned_subjects ?? []).map((s: any) => ({
      id: s.id, name: s.name, code: s.code ?? '',
    }))
  );

  // ── Teaching model config ─────────────────────────────────────────────────
  const [teachingModel, setTeachingModel] = useState<TeachingModelSettings>({
    nursery_use_subject_teachers: false,
    primary_use_subject_teachers: false,
    junior_secondary_use_subject_teachers: true,
    senior_secondary_use_subject_teachers: true,
  });

  useEffect(() => {
    academicSettingsService.getAcademicSettings().then(s => {
      setTeachingModel({
        nursery_use_subject_teachers:           s.nursery_use_subject_teachers,
        primary_use_subject_teachers:           s.primary_use_subject_teachers,
        junior_secondary_use_subject_teachers:  s.junior_secondary_use_subject_teachers,
        senior_secondary_use_subject_teachers:  s.senior_secondary_use_subject_teachers,
      });
    }).catch(() => { /* keep defaults */ });
  }, []);

  // ─────────────────────────────────────────────────────────────────────────
  // Effect — Fetch subjects (multi-level aware)
  // ─────────────────────────────────────────────────────────────────────────
  useEffect(() => {
    if (formData.staff_type !== 'teaching') {
      setSubjectOptions([]);
      setSubjectTotalCount(0);
      return;
    }

    // Determine which education level tokens to query.
    // Priority: activeLevelFilter tab → teacher's M2M levels → formData.level
    let levelsToQuery: string[] = [];
    if (activeLevelFilter !== 'ALL') {
      levelsToQuery = [activeLevelFilter];
    } else if (teacherLevels.length > 0) {
      levelsToQuery = teacherLevels;
    } else if (formData.level) {
      const token = normaliseLevel(formData.level);
      if (token) levelsToQuery = [token];
    }

    // If no level context at all, fetch all subjects (no filter)
    let cancelled = false;

    const fetchSubjects = async () => {
      setSubjectsLoading(true);
      try {
        const params = new URLSearchParams({
          available_only: 'true',
          page_size:      String(PAGE_SIZE),
          page:           String(subjectPage),
        });
        // Comma-separate multi-level: backend now supports OR queries
        if (levelsToQuery.length > 0) {
          params.set('education_levels', levelsToQuery.join(','));
        }

        const data = await api.get(`/subjects/?${params.toString()}`);

        if (cancelled) return;

        const results: any[] = data.results ?? [];
        const count: number  = data.count   ?? results.length;

        console.log(
          `[subjects] page=${subjectPage} of ${data.total_pages}`,
          `count=${count} returned=${results.length}`,
          results.map((s: any) => s.name),
        );

        setSubjectOptions(results.map((s: any) => ({ id: s.id, name: s.name, code: s.code })));
        setSubjectTotalCount(count);
        setSubjectHasNext(!!data.next);
        setSubjectHasPrev(!!data.previous);

        // Seed teacher's already-assigned subjects once on first load
        if (subjectPage === 1 && !seededRef.current && teacher?.assigned_subjects?.length) {
          setSelectedSubjects(teacher.assigned_subjects.map((s: any) => String(s.id)));
          seededRef.current = true;
        }
      } catch (err) {
        if (cancelled) return;
        console.error('Failed to fetch subjects:', err);
        setSubjectOptions([]);
        setSubjectTotalCount(0);
        setSubjectHasNext(false);
        setSubjectHasPrev(false);
      } finally {
        if (!cancelled) setSubjectsLoading(false);
      }
    };

    fetchSubjects();
    return () => { cancelled = true; };

  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formData.staff_type, subjectPage, activeLevelFilter, formData.level, teacherLevelsKey]);

  // ─────────────────────────────────────────────────────────────────────────
  // Effect — Accumulate subject names across tabs/pages into allTeacherSubjects
  // so assignment-row dropdowns always show subjects from every level.
  // ─────────────────────────────────────────────────────────────────────────
  useEffect(() => {
    if (subjectOptions.length === 0) return;
    setAllTeacherSubjects((prev) => {
      const map = new Map(prev.map((s) => [s.id, s]));
      subjectOptions.forEach((s) => map.set(s.id, s));
      return Array.from(map.values());
    });
  }, [subjectOptions]);

  // ─────────────────────────────────────────────────────────────────────────
  // Effect 3 — Fetch classrooms for the active level filter
  // ─────────────────────────────────────────────────────────────────────────
  useEffect(() => {
    if (formData.staff_type !== 'teaching') {
      setClassroomOptions([]);
      return;
    }
    // Use the active level filter tab if set; otherwise use formData.level or teacher levels
    let educationLevel = '';
    if (activeLevelFilter !== 'ALL') {
      educationLevel = activeLevelFilter;
    } else if (formData.level) {
      educationLevel = normaliseLevel(formData.level) ?? '';
    } else if (teacherLevels.length === 1) {
      educationLevel = teacherLevels[0];
    }
    if (!educationLevel) return;

    let cancelled = false;

    const fetchClassrooms = async () => {
      setClassroomsLoading(true);
      try {
        const params = new URLSearchParams({
          section__grade_level__education_level: educationLevel,
          limit:  '200',
          offset: '0',
        });

        const data = await api.get(`/classrooms/classrooms/?${params.toString()}`);

        if (cancelled) return;

        const results: any[] = Array.isArray(data) ? data : (data.results ?? []);

        const seen   = new Set<number>();
        const unique = results.filter((c) => {
          if (seen.has(c.id)) return false;
          seen.add(c.id);
          return true;
        });

        setClassroomOptions(
          unique.map((c) => ({
            id:   c.id,
            name: classroomLabel(c),
          }))
        );
      } catch (err) {
        if (cancelled) return;
        console.error('Failed to fetch classrooms:', err);
        setClassroomOptions([]);
      } finally {
        if (!cancelled) setClassroomsLoading(false);
      }
    };

    fetchClassrooms();
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formData.level, formData.staff_type, activeLevelFilter]);

  // ─────────────────────────────────────────────────────────────────────────
  // Effect — Load classrooms for ALL subject-teacher levels at once.
  // These are used in assignment rows so the classroom dropdown never empties
  // when the user switches the level-filter tab.
  // Respects the per-level teaching-model setting: class-teacher-only levels
  // are excluded because those levels don't use per-subject assignments.
  // ─────────────────────────────────────────────────────────────────────────
  useEffect(() => {
    if (formData.staff_type !== 'teaching') {
      setAllClassroomOptions([]);
      return;
    }

    const levelSubjectMap: Record<string, boolean> = {
      NURSERY:          teachingModel.nursery_use_subject_teachers,
      PRIMARY:          teachingModel.primary_use_subject_teachers,
      JUNIOR_SECONDARY: teachingModel.junior_secondary_use_subject_teachers,
      SENIOR_SECONDARY: teachingModel.senior_secondary_use_subject_teachers,
    };

    // Only include levels where the tenant uses subject teachers.
    // Default to true for unrecognised tokens (safe for new tenants).
    let levelsToLoad = teacherLevels.filter((lv) => levelSubjectMap[lv] ?? true);
    if (levelsToLoad.length === 0 && formData.level) {
      const tok = normaliseLevel(formData.level);
      if (tok && (levelSubjectMap[tok] ?? true)) levelsToLoad = [tok];
    }
    if (levelsToLoad.length === 0) return;

    let cancelled = false;
    setAllClassroomsLoading(true);

    (async () => {
      try {
        const perLevel = await Promise.all(
          levelsToLoad.map(async (lv) => {
            const params = new URLSearchParams({
              section__grade_level__education_level: lv,
              limit: '200',
              offset: '0',
            });
            const data = await api.get(`/classrooms/classrooms/?${params}`);
            const arr: any[] = Array.isArray(data) ? data : (data.results ?? []);
            return arr.map((c) => ({
              id: c.id as number,
              name: classroomLabel(c),
              education_level: lv,
            }));
          })
        );
        if (cancelled) return;
        const seen = new Set<number>();
        setAllClassroomOptions(
          perLevel.flat().filter((c) => {
            if (seen.has(c.id)) return false;
            seen.add(c.id);
            return true;
          })
        );
      } catch (err) {
        if (!cancelled) console.error('Failed to load all-level classrooms:', err);
      } finally {
        if (!cancelled) setAllClassroomsLoading(false);
      }
    })();

    return () => { cancelled = true; };
  // teacherLevels and teachingModel are stable after mount; listing them
  // directly avoids spurious re-runs from object identity changes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formData.staff_type, formData.level, teacherLevels, teachingModel]);

  // ─────────────────────────────────────────────────────────────────────────
  // Effect 4 — Seed classroom assignments from teacher prop
  // ─────────────────────────────────────────────────────────────────────────
  useEffect(() => {
    if (!teacher?.classroom_assignments?.length) {
      setCurrentAssignments([]);
      return;
    }
    setCurrentAssignments(
      teacher.classroom_assignments.map((a: any, i: number) => ({
        id:                 `existing-${a.id ?? i}`,
        grade_level_id:     a.grade_level_id     || '',
        section_id:         a.section_id         || '',
        sectionOptions:     a.sectionOptions     || [],
        classroom_id:       a.classroom_id       || '',
        subject_id:         a.subject_id         || '',
        is_primary_teacher: a.is_primary_teacher || false,
        periods_per_week:   a.periods_per_week   || 1,
        education_level:    a.education_level    || '',
      }))
    );
  }, [teacher]);

  // ─────────────────────────────────────────────────────────────────────────
  // Handlers
  // ─────────────────────────────────────────────────────────────────────────
  const getInitials = (first: string, last: string) =>
    `${first?.charAt(0) || ''}${last?.charAt(0) || ''}`.toUpperCase();

  const handleInputChange = (
    e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>
  ) => {
    const { name, value, type } = e.target;
    const newValue =
      type === 'checkbox' ? (e.target as HTMLInputElement).checked : value;

    setFormData((prev: EditTeacherFormData) => ({ ...prev, [name]: newValue }));
  };

  const handlePhotoUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('upload_preset', 'profile_upload');
      const res  = await fetch('https://api.cloudinary.com/v1_1/djbz7wunu/image/upload', {
        method: 'POST',
        body: fd,
      });
      const data = await res.json();
      setFormData((prev) => ({ ...prev, photo: data.secure_url }));
      setPhotoPreview(data.secure_url);
    } catch (err) {
      console.error('Photo upload failed:', err);
      alert('Failed to upload image');
    } finally {
      setUploading(false);
    }
  };

  const removePhoto = () => {
    setFormData((prev) => ({ ...prev, photo: undefined }));
    setPhotoPreview(null);
  };

  const handleSubjectToggle = (subjectId: string | number, checked: boolean) => {
    const id = String(subjectId);
    setSelectedSubjects((prev) =>
      checked ? [...prev, id] : prev.filter((s) => s !== id)
    );
  };

  const currentPageIds    = subjectOptions.map((s) => String(s.id));
  const allOnPageSelected =
    currentPageIds.length > 0 &&
    currentPageIds.every((id) => selectedSubjects.includes(id));

  const handleSelectAllOnPage = () => {
    if (allOnPageSelected) {
      setSelectedSubjects((prev) => prev.filter((id) => !currentPageIds.includes(id)));
    } else {
      setSelectedSubjects((prev) => Array.from(new Set([...prev, ...currentPageIds])));
    }
  };

  const addAssignment = () =>
    setCurrentAssignments((prev) => [
      ...prev,
      {
        id:                 `new-${Date.now()}`,
        grade_level_id:     '',
        section_id:         '',
        sectionOptions:     [],
        classroom_id:       '',
        subject_id:         '',
        is_primary_teacher: false,
        periods_per_week:   1,
      },
    ]);

  const removeAssignment = (id: string) =>
    setCurrentAssignments((prev) => prev.filter((a) => a.id !== id));

  const updateAssignment = (id: string, field: string, value: string | boolean | number) =>
    setCurrentAssignments((prev) =>
      prev.map((a) => (a.id === id ? { ...a, [field]: value } : a))
    );

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const updateData: UpdateTeacherData = {
      employee_id:    formData.employee_id,
      phone_number:   formData.phone_number,
      address:        formData.address,
      qualification:  formData.qualification,
      specialization: formData.specialization,
      staff_type:     formData.staff_type,
      level:          formData.level,
      education_levels: selectedLevelIds,
      is_active:      formData.is_active,
      photo:          formData.photo,
      subjects:       selectedSubjects.map(Number),
      user: {
        first_name: formData.first_name,
        last_name:  formData.last_name,
        email:      formData.email,
      },
      assignments: currentAssignments
        .filter((a) => a.classroom_id && a.subject_id)
        .map((a) => ({
          classroom_id:       Number(a.classroom_id),
          subject_id:         Number(a.subject_id),
          is_primary_teacher: a.is_primary_teacher,
          periods_per_week:   a.periods_per_week,
        })),
    };
    onSave(updateData);
  };

  if (!teacher) {
    return (
      <div className="text-center p-4">
        <p className="text-gray-500">Loading teacher data…</p>
      </div>
    );
  }

  const inputClass = `w-full px-3 py-2 border rounded-lg focus:ring-2 focus:ring-primary-500
    focus:border-transparent outline-none transition-all duration-300
    ${themeClasses.inputBg} ${themeClasses.inputFocus} ${themeClasses.textPrimary}`;

  const isTeaching = formData.staff_type === 'teaching';

  // Per-level subject-teacher flags from the tenant's settings.
  const levelSubjectTeacherMap: Record<string, boolean> = {
    NURSERY:          teachingModel.nursery_use_subject_teachers,
    PRIMARY:          teachingModel.primary_use_subject_teachers,
    JUNIOR_SECONDARY: teachingModel.junior_secondary_use_subject_teachers,
    SENIOR_SECONDARY: teachingModel.senior_secondary_use_subject_teachers,
  };
  // Levels this teacher spans that use subject teachers → show assignment rows.
  const subjectTeacherLevels = teacherLevels.filter((lv) => levelSubjectTeacherMap[lv] ?? true);
  // Levels that use class teachers → show informational note only.
  const classTeacherOnlyLevels = teacherLevels.filter((lv) => !(levelSubjectTeacherMap[lv] ?? true));

  // Show the classroom-assignment section when:
  //   • staff is teaching AND
  //   • at least one of the teacher's levels uses subject teachers, OR
  //   • the teacher has no known levels (fall back to showing it — tenant may
  //     have all levels set to subject teachers, which is the common case).
  const isSubjectTeacherModel = isTeaching && (
    subjectTeacherLevels.length > 0 || teacherLevels.length === 0
  );
  const totalPages = Math.ceil(subjectTotalCount / PAGE_SIZE);
  const rangeStart = (subjectPage - 1) * PAGE_SIZE + 1;
  const rangeEnd   = Math.min(subjectPage * PAGE_SIZE, subjectTotalCount);
  const LEVEL_LABELS: Record<string, string> = {
    NURSERY: 'Nursery', PRIMARY: 'Primary',
    JUNIOR_SECONDARY: 'Junior Secondary', SENIOR_SECONDARY: 'Senior Secondary',
  };
  // Tabs shown above the subject list: ALL + each of the teacher's levels
  const levelFilterTabs = ['ALL', ...teacherLevels];

  return (
    <form onSubmit={handleSubmit} className="space-y-6">

      {/* ── Profile Picture ────────────────────────────────────────────────── */}
      <div>
        <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>
          Profile Picture
        </label>
        <div className="flex flex-col items-center gap-3">
          <div className="w-24 h-24 border-2 border-dashed border-gray-300 rounded-lg flex items-center justify-center bg-gray-50">
            {photoPreview ? (
              <div className="relative">
                <img src={photoPreview} alt="Teacher" className="w-20 h-20 object-cover rounded" />
                <button
                  type="button"
                  onClick={removePhoto}
                  className="absolute -top-2 -right-2 bg-red-500 text-white rounded-full w-5 h-5 flex items-center justify-center text-xs hover:bg-red-600"
                >
                  ×
                </button>
              </div>
            ) : (
              <div className="w-20 h-20 rounded-full bg-gradient-to-br from-primary-500 to-primary-700 flex items-center justify-center">
                <span className="text-lg font-bold text-white">
                  {getInitials(formData.first_name, formData.last_name)}
                </span>
              </div>
            )}
          </div>
          <input
            type="file"
            accept="image/*"
            onChange={handlePhotoUpload}
            className="hidden"
            id="edit-teacher-photo"
            disabled={uploading}
          />
          <label
            htmlFor="edit-teacher-photo"
            className={`px-4 py-2 rounded text-sm cursor-pointer transition-colors ${
              uploading
                ? 'bg-gray-400 text-white cursor-not-allowed'
                : 'bg-primary-600 text-white hover:bg-primary-700'
            }`}
          >
            {uploading ? 'Uploading…' : 'Choose New Photo'}
          </label>
        </div>
      </div>

      {/* ── Basic Fields ──────────────────────────────────────────────────── */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>First Name *</label>
          <input type="text" name="first_name" value={formData.first_name} onChange={handleInputChange} required className={inputClass} />
        </div>
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>Last Name *</label>
          <input type="text" name="last_name" value={formData.last_name} onChange={handleInputChange} required className={inputClass} />
        </div>
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>Email *</label>
          <input type="email" name="email" value={formData.email} onChange={handleInputChange} required className={inputClass} />
        </div>
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>Employee ID</label>
          <input type="text" name="employee_id" value={formData.employee_id} onChange={handleInputChange} placeholder="e.g., EMP001" className={inputClass} />
        </div>
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>Phone Number</label>
          <input type="tel" name="phone_number" value={formData.phone_number} onChange={handleInputChange} className={inputClass} />
        </div>
        <div className="md:col-span-2">
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>Address</label>
          <input type="text" name="address" value={formData.address} onChange={handleInputChange} className={inputClass} />
        </div>
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>Staff Type</label>
          <select name="staff_type" value={formData.staff_type} onChange={handleInputChange} className={inputClass}>
            <option value="teaching">Teaching</option>
            <option value="non-teaching">Non-Teaching</option>
          </select>
        </div>
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>
            Level
            {teacherLevels.length > 0 && (
              <span className="ml-2 text-xs text-primary-500 font-normal">
                (assigned: {teacherLevels.map(l => LEVEL_LABELS[l] ?? l).join(', ')})
              </span>
            )}
          </label>
          <select name="level" value={formData.level || ''} onChange={handleInputChange} className={inputClass}>
            <option value="">All Levels / Select for classroom filter</option>
            <option value="nursery">Nursery</option>
            <option value="primary">Primary</option>
            <option value="junior_secondary">Junior Secondary</option>
            <option value="senior_secondary">Senior Secondary</option>
          </select>
          <p className="text-xs text-gray-400 mt-1">
            This controls which classrooms appear below. Subjects are loaded from all the teacher's assigned levels.
          </p>
        </div>

        {/* ── Assigned education levels (multi-select) ───────────────────── */}
        {levelOptions.length > 0 && (
          <div className="md:col-span-2">
            <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>
              Assigned Education Levels
            </label>
            <div className="flex flex-wrap gap-2">
              {levelOptions.map(lv => {
                const checked = selectedLevelIds.includes(lv.id);
                return (
                  <label
                    key={lv.id}
                    className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border cursor-pointer text-sm transition-colors ${
                      checked
                        ? 'bg-primary-600 text-white border-primary-600'
                        : 'border-gray-300 text-gray-600 hover:bg-gray-50'
                    }`}
                  >
                    <input
                      type="checkbox"
                      className="rounded"
                      checked={checked}
                      onChange={() => {
                        setSelectedLevelIds(prev =>
                          prev.includes(lv.id)
                            ? prev.filter(id => id !== lv.id)
                            : [...prev, lv.id],
                        );
                        setSubjectPage(1);
                      }}
                    />
                    {lv.name}
                  </label>
                );
              })}
            </div>
            <p className="text-xs text-gray-400 mt-1">
              Tick every level this teacher works across — a secondary teacher taking
              both junior and senior subjects needs both. This decides which subjects
              you can assign below. Leave all unticked to allow every level.
            </p>
          </div>
        )}
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>Qualification</label>
          <input type="text" name="qualification" value={formData.qualification} onChange={handleInputChange} className={inputClass} />
        </div>
        <div>
          <label className={`block text-sm font-medium ${themeClasses.textSecondary} mb-2`}>Specialization</label>
          <input type="text" name="specialization" value={formData.specialization} onChange={handleInputChange} className={inputClass} />
        </div>
        <div className="md:col-span-2">
          <label className="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" name="is_active" checked={formData.is_active} onChange={handleInputChange} className="rounded" />
            <span className={`text-sm font-medium ${themeClasses.textSecondary}`}>Active Status</span>
          </label>
        </div>
      </div>

      {/* ── Subjects (multi-level, paginated) ────────────────────────────── */}
      {isTeaching && (
        <div>
          {/* Level filter tabs — shown when teacher has known education levels */}
          {levelFilterTabs.length > 1 && (
            <div className="flex gap-1 flex-wrap mb-3">
              {levelFilterTabs.map(lv => (
                <button
                  key={lv}
                  type="button"
                  onClick={() => { setActiveLevelFilter(lv); setSubjectPage(1); }}
                  className={`px-3 py-1 rounded-full text-xs font-medium border transition-colors ${
                    activeLevelFilter === lv
                      ? 'bg-primary-600 text-white border-primary-600'
                      : 'bg-white text-gray-600 border-gray-300 hover:border-primary-400'
                  }`}
                >
                  {lv === 'ALL' ? 'All Levels' : (LEVEL_LABELS[lv] ?? lv)}
                </button>
              ))}
            </div>
          )}

          <div className="flex items-center justify-between mb-2">
            <label className={`block text-sm font-medium ${themeClasses.textSecondary}`}>
              Assigned Subjects
              {subjectTotalCount > 0 && (
                <span className="ml-1 text-xs text-gray-400 font-normal">
                  ({subjectTotalCount} found
                  {activeLevelFilter !== 'ALL' ? ` for ${LEVEL_LABELS[activeLevelFilter] ?? activeLevelFilter}` : ' across all levels'})
                </span>
              )}
            </label>

            {!subjectsLoading && subjectOptions.length > 0 && (
              <button
                type="button"
                onClick={handleSelectAllOnPage}
                className={`px-3 py-1 text-xs font-medium rounded-lg border transition-colors ${
                  allOnPageSelected
                    ? 'bg-primary-600 text-white border-primary-600 hover:bg-primary-700'
                    : 'bg-white text-primary-600 border-primary-300 hover:bg-primary-50'
                }`}
              >
                {allOnPageSelected
                  ? `Deselect page (${currentPageIds.length})`
                  : `Select page (${currentPageIds.length})`}
              </button>
            )}
          </div>

          {selectedSubjects.length > 0 && (
             
            <div className="mb-3 p-3 bg-primary-50 rounded-lg border border-primary-100">
              
              <p className="text-xs font-medium text-primary-700 mb-2">
                {selectedSubjects.length} selected
                
                {totalPages > 1 && (
                  <span className="ml-1 font-normal text-primary-500">
                    — kept as you page through
                  </span>
                )}
              </p>
              <div className="flex flex-wrap gap-2 max-h-28 overflow-y-auto">
                {selectedSubjects.map((id) => {
                  const subject = subjectOptions.find((s) => String(s.id) === id);
                 
                  return (
                    <span
                      key={id}
                      className="inline-flex items-center gap-1 bg-primary-100 text-primary-800 text-sm px-2 py-1 rounded-full"
                    >
                      {subject ? subject.name : `Subject #${id}`}
                      <button
                        type="button"
                        onClick={() => handleSubjectToggle(id, false)}
                        className="text-primary-500 hover:text-primary-800 leading-none"
                      >
                        ×
                      </button>
                    </span>
                  );
                })}
              </div>
            </div>
          )}

          {subjectsLoading ? (
            <div className="flex items-center gap-2 p-4 text-gray-500 text-sm">
              <div className="w-4 h-4 border-2 border-gray-300 border-t-primary-500 rounded-full animate-spin" />
              Loading subjects…
            </div>
          ) : subjectOptions.length === 0 ? (
            <div className="bg-gray-50 p-4 rounded-lg border text-sm text-gray-500 text-center">
              No subjects found{activeLevelFilter !== 'ALL' ? ` for ${LEVEL_LABELS[activeLevelFilter] ?? activeLevelFilter}` : ''}.
            </div>
          ) : (
            <div className="bg-gray-50 rounded-lg border">
              <div className="p-3 grid grid-cols-1 md:grid-cols-2 gap-1 max-h-56 overflow-y-auto">
                {subjectOptions.map((subj) => (
                  <label
                    key={subj.id}
                    className="flex items-center gap-2 cursor-pointer hover:bg-white p-2 rounded transition-colors"
                  >
                    <input
                      type="checkbox"
                      checked={selectedSubjects.includes(String(subj.id))}
                      onChange={(e) => handleSubjectToggle(subj.id, e.target.checked)}
                      className="rounded"
                    />
                    <span className="text-sm text-gray-700">{subj.name}({subj.code})</span>
                  </label>
                ))}
              </div>

              {totalPages > 1 && (
                <div className="flex items-center justify-between px-3 py-2 border-t border-gray-200 bg-white rounded-b-lg">
                  <button
                    type="button"
                    onClick={() => setSubjectPage((p) => Math.max(1, p - 1))}
                    disabled={!subjectHasPrev || subjectsLoading}
                    className="px-3 py-1 text-xs font-medium rounded border border-gray-300 bg-white text-gray-600
                      hover:bg-gray-50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                  >
                    ← Prev
                  </button>

                  <span className="text-xs text-gray-500">
                    Page {subjectPage} of {totalPages}
                    <span className="ml-1 text-gray-400">
                      ({rangeStart}–{rangeEnd} of {subjectTotalCount})
                    </span>
                  </span>

                  <button
                    type="button"
                    onClick={() => setSubjectPage((p) => p + 1)}
                    disabled={!subjectHasNext || subjectsLoading}
                    className="px-3 py-1 text-xs font-medium rounded border border-gray-300 bg-white text-gray-600
                      hover:bg-gray-50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                  >
                    Next →
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ── Classroom Assignments (subject-teacher model only) ─────────────── */}
      {isSubjectTeacherModel && (
        <div>
          {/* Info note for levels that use class-teacher model */}
          {classTeacherOnlyLevels.length > 0 && (
            <div className="mb-3 p-3 bg-amber-50 border border-amber-200 rounded-lg text-xs text-amber-700">
              <span className="font-medium">Note:</span>{' '}
              {classTeacherOnlyLevels.map((lv) => LEVEL_LABELS[lv] ?? lv).join(', ')} use{classTeacherOnlyLevels.length === 1 ? 's' : ''} the
              class-teacher model — no per-subject classroom assignments are needed for those level{classTeacherOnlyLevels.length === 1 ? '' : 's'}.
            </div>
          )}

          <div className="flex items-center justify-between mb-3">
            <label className={`block text-sm font-medium ${themeClasses.textSecondary}`}>
              Classroom Assignments
              {allClassroomOptions.length > 0 && (
                <span className="ml-1 text-xs text-gray-400 font-normal">
                  ({allClassroomOptions.length} classroom{allClassroomOptions.length !== 1 ? 's' : ''} across all levels)
                </span>
              )}
            </label>
            <button
              type="button"
              onClick={addAssignment}
              className="px-3 py-1 text-sm rounded-lg font-medium bg-primary-600 text-white hover:bg-primary-700 transition-colors"
            >
              + Add Assignment
            </button>
          </div>

          {currentAssignments.length === 0 ? (
            <div className="bg-gray-50 p-4 rounded-lg border border-gray-200 text-center text-gray-500 text-sm">
              No classroom assignments yet. Click "+ Add Assignment" to add one.
            </div>
          ) : (
            <div className="space-y-3">
              {currentAssignments.map((assignment, index) => {
                // Derive the education level for this row (seeded from API or
                // inferred from the selected classroom) for the badge display.
                const rowLevel =
                  assignment.education_level ||
                  allClassroomOptions.find(
                    (c) => String(c.id) === String(assignment.classroom_id)
                  )?.education_level ||
                  null;

                return (
                  <div key={assignment.id} className="bg-gray-50 p-4 rounded-lg border border-gray-200">
                    <div className="flex items-center justify-between mb-3">
                      <div className="flex items-center gap-2">
                        <h4 className="text-sm font-medium text-gray-700">
                          Assignment {index + 1}
                        </h4>
                        {rowLevel && (
                          <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-primary-100 text-primary-700">
                            {LEVEL_LABELS[rowLevel] ?? rowLevel}
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => removeAssignment(assignment.id)}
                        className="text-sm text-red-500 hover:text-red-700 transition-colors"
                      >
                        Remove
                      </button>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
                      <div>
                        <label className="block text-xs font-medium text-gray-600 mb-1">
                          Classroom
                          {allClassroomsLoading && (
                            <span className="ml-1 text-gray-400">(loading…)</span>
                          )}
                        </label>
                        <select
                          value={assignment.classroom_id}
                          onChange={(e) => {
                            const cid = e.target.value;
                            updateAssignment(assignment.id, 'classroom_id', cid);
                            const cls = allClassroomOptions.find(
                              (c) => String(c.id) === cid
                            );
                            if (cls?.education_level) {
                              updateAssignment(
                                assignment.id,
                                'education_level',
                                cls.education_level
                              );
                            }
                          }}
                          className="w-full p-2 border border-gray-300 rounded text-sm"
                          disabled={allClassroomsLoading}
                        >
                          <option value="">
                            {allClassroomsLoading
                              ? 'Loading…'
                              : `Select classroom (${allClassroomOptions.length})`}
                          </option>
                          {/* Group classrooms by level for easy navigation */}
                          {Object.entries(
                            allClassroomOptions.reduce<
                              Record<string, typeof allClassroomOptions>
                            >((groups, c) => {
                              (groups[c.education_level] =
                                groups[c.education_level] || []).push(c);
                              return groups;
                            }, {})
                          ).map(([lv, classrooms]) => (
                            <optgroup key={lv} label={LEVEL_LABELS[lv] ?? lv}>
                              {classrooms.map((c) => (
                                <option key={c.id} value={c.id}>
                                  {c.name}
                                </option>
                              ))}
                            </optgroup>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-gray-600 mb-1">
                          Subject
                        </label>
                        <select
                          value={assignment.subject_id}
                          onChange={(e) =>
                            updateAssignment(assignment.id, 'subject_id', e.target.value)
                          }
                          className="w-full p-2 border border-gray-300 rounded text-sm"
                        >
                          <option value="">Select subject</option>
                          {allTeacherSubjects.map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.name}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-gray-600 mb-1">
                          Periods/Week
                        </label>
                        <input
                          type="number"
                          min="1"
                          max="10"
                          value={assignment.periods_per_week}
                          onChange={(e) =>
                            updateAssignment(
                              assignment.id,
                              'periods_per_week',
                              parseInt(e.target.value) || 1
                            )
                          }
                          className="w-full p-2 border border-gray-300 rounded text-sm"
                        />
                      </div>

                      <div className="flex items-center pt-5">
                        <input
                          type="checkbox"
                          id={`primary-${assignment.id}`}
                          checked={assignment.is_primary_teacher}
                          onChange={(e) =>
                            updateAssignment(
                              assignment.id,
                              'is_primary_teacher',
                              e.target.checked
                            )
                          }
                          className="rounded mr-2"
                        />
                        <label
                          htmlFor={`primary-${assignment.id}`}
                          className="text-xs font-medium text-gray-600"
                        >
                          Primary Teacher
                        </label>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ── Actions ───────────────────────────────────────────────────────── */}
      <div className="flex gap-3 pt-4 border-t border-gray-100">
        <button
          type="button"
          onClick={onCancel}
          className="flex-1 px-4 py-2 border rounded-lg font-medium bg-gray-100 hover:bg-gray-200 text-gray-700 transition-colors"
        >
          Cancel
        </button>
        <button
          type="submit"
          className="flex-1 px-4 py-2 rounded-lg font-medium bg-primary-600 hover:bg-primary-700 text-white transition-colors"
        >
          Save Changes
        </button>
      </div>
    </form>
  );
};

export default EditTeacherForm;