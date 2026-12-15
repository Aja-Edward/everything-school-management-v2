import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  Search, Plus, Edit, LayoutGrid, List, Eye, FileText, GraduationCap, Calendar, Mail,
  BookOpen, Trash2, Users, School,
} from 'lucide-react';
import StudentService, { Student, GenderType, EducationLevelType } from '@/services/StudentService';
import { useNavigate } from 'react-router-dom';
import api from '@/services/api';
import ResultSheetView from './ResultSheetView';
import UploadGuide from '@/components/dashboards/admin/Uploadguide';
import BulkUploadMenu from '@/components/dashboards/admin/BulkUploadMenu';
import {
  ui, Page, PageHeader, StatTile, StatusPill, Tag, Avatar, SegmentedControl,
  LoadingState, ErrorState, EmptyState, Pagination, Modal,
} from '@/components/ui/page';

// ============================================================================
// HELPERS
// ============================================================================

function useDebounce<T>(value: T, delay: number): T {
  const [debouncedValue, setDebouncedValue] = useState(value);
  useEffect(() => {
    const handler = setTimeout(() => setDebouncedValue(value), delay);
    return () => clearTimeout(handler);
  }, [value, delay]);
  return debouncedValue;
}

const EDUCATION_LEVEL_CHOICES: { value: EducationLevelType; label: string }[] = [
  { value: 'NURSERY', label: 'Nursery' },
  { value: 'PRIMARY', label: 'Primary' },
  { value: 'JUNIOR_SECONDARY', label: 'Junior Secondary' },
  { value: 'SENIOR_SECONDARY', label: 'Senior Secondary' },
];

const EDUCATION_LEVEL_LABEL: Record<EducationLevelType, string> = {
  NURSERY: 'Nursery',
  PRIMARY: 'Primary',
  JUNIOR_SECONDARY: 'Junior Secondary',
  SENIOR_SECONDARY: 'Senior Secondary',
};

const GENDER_LABEL: Record<GenderType, string> = { M: 'Male', F: 'Female' };

const resolveClassDisplay = (student: Student): string => {
  if (student.student_class_display) return student.student_class_display;
  if (student.student_class_detail) return student.student_class_detail.name;
  if (student.student_class != null) return String(student.student_class);
  return '—';
};

const resolveEducationLevelDisplay = (student: Student): string => {
  if (student.education_level_display) return student.education_level_display;
  if (student.education_level) return EDUCATION_LEVEL_LABEL[student.education_level];
  return '—';
};

const studentSubline = (student: Student) =>
  student.registration_number ?? student.user?.email ?? student.username ?? `#${student.id}`;

/** Gender keeps its own pair of colours so boys and girls read apart at a glance. */
const GenderPill: React.FC<{ gender: GenderType }> = ({ gender }) => (
  <span
    className={`inline-flex px-2 py-0.5 text-xs font-semibold rounded-full ${
      gender === 'M' ? 'bg-blue-50 text-blue-700' : 'bg-pink-50 text-pink-700'
    }`}
  >
    {GENDER_LABEL[gender] ?? gender}
  </span>
);

// ============================================================================
// COMPONENT
// ============================================================================

const PAGE_SIZE = 20;

const StudentListEnhanced: React.FC = () => {
  const [currentPage, setCurrentPage] = useState(1);
  const [totalCount, setTotalCount] = useState(0);
  const [students, setStudents] = useState<Student[]>([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [viewMode, setViewMode] = useState<'list' | 'grid'>('list');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showUploadGuide, setShowUploadGuide] = useState(false);

  const [educationLevelFilter, setEducationLevelFilter] = useState<EducationLevelType | ''>('');
  const [classFilter, setClassFilter] = useState('');
  const [genderFilter, setGenderFilter] = useState<GenderType | ''>('');

  const [showResultSheet, setShowResultSheet] = useState(false);
  const [studentToDelete, setStudentToDelete] = useState<Student | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [counts, setCounts] = useState<{ total: number; boys: number; girls: number } | null>(null);

  const navigate = useNavigate();
  const debouncedSearch = useDebounce(searchTerm, 400);

  // Search and filters run on the server, over every student. Filtering in
  // the browser only ever looked at the 20 students on the open page, so a
  // pupil on page 5 could not be found by name.
  const reqSeq = useRef(0);
  const loadedOnce = useRef(false);

  const fetchStudents = useCallback(async () => {
    const seq = ++reqSeq.current;
    try {
      setLoading(true);
      setError(null);
      const search = debouncedSearch.trim();
      const response = await StudentService.getStudents({
        page: currentPage,
        page_size: PAGE_SIZE,
        ...(search && { search }),
        ...(educationLevelFilter && { education_level: educationLevelFilter }),
        ...(classFilter && { student_class: classFilter }),
        ...(genderFilter && { gender: genderFilter }),
      });
      // A slower, older request (an earlier keystroke) must not overwrite this one.
      if (seq !== reqSeq.current) return;
      const studentsArray = response.results ?? [];
      loadedOnce.current = true;
      setStudents(studentsArray);
      setTotalCount(response.count ?? studentsArray.length);
    } catch (err) {
      if (seq !== reqSeq.current) return;
      console.error('Error fetching students:', err);
      setError('Failed to load students. Please try again.');
      setStudents([]);
    } finally {
      if (seq === reqSeq.current) setLoading(false);
    }
  }, [currentPage, debouncedSearch, educationLevelFilter, classFilter, genderFilter]);

  // School-wide numbers for the tiles, whatever the filters say.
  const fetchCounts = useCallback(async () => {
    const count = (params: { gender?: GenderType }) =>
      StudentService.getStudents({ page: 1, page_size: 1, ...params })
        .then((r: any) => r.count ?? 0)
        .catch(() => 0);
    const [total, boys, girls] = await Promise.all([count({}), count({ gender: 'M' }), count({ gender: 'F' })]);
    setCounts({ total, boys, girls });
  }, []);

  useEffect(() => {
    fetchStudents();
  }, [fetchStudents]);

  useEffect(() => {
    fetchCounts();
  }, [fetchCounts]);

  // A new search or filter starts again from page 1.
  useEffect(() => {
    setCurrentPage(1);
  }, [debouncedSearch, educationLevelFilter, classFilter, genderFilter]);

  // Every class in the school (not just those on the open page), for the class filter.
  const [allClasses, setAllClasses] = useState<
    { id: number; name: string; education_level_type: EducationLevelType | null; order?: number }[]
  >([]);
  useEffect(() => {
    let cancelled = false;
    api.get('/api/classrooms/classes/', { is_active: true })
      .then((res: any) => {
        if (!cancelled) setAllClasses(Array.isArray(res) ? res : (res?.results ?? []));
      })
      .catch(() => { if (!cancelled) setAllClasses([]); });
    return () => { cancelled = true; };
  }, []);

  const availableClasses = React.useMemo(() => {
    const levelRank = (l: EducationLevelType | null) => EDUCATION_LEVEL_CHOICES.findIndex(c => c.value === l);
    return allClasses
      .filter(c => !educationLevelFilter || c.education_level_type === educationLevelFilter)
      .sort((a, b) =>
        levelRank(a.education_level_type) - levelRank(b.education_level_type) ||
        (a.order ?? 0) - (b.order ?? 0) ||
        a.name.localeCompare(b.name))
      .map(c => ({ value: String(c.id), label: c.name }));
  }, [allClasses, educationLevelFilter]);

  const confirmDeleteStudent = async () => {
    if (!studentToDelete) return;
    try {
      setDeleting(true);
      await StudentService.deleteStudent(studentToDelete.id);
      setStudents(prev => prev.filter(s => s.id !== studentToDelete.id));
      setTotalCount(c => Math.max(0, c - 1));
      setStudentToDelete(null);
      fetchCounts();
    } catch (err) {
      console.error('Error deleting student:', err);
      setError('Failed to delete student. Please try again.');
    } finally {
      setDeleting(false);
    }
  };

  const filtersActive = Boolean(searchTerm.trim() || educationLevelFilter || classFilter || genderFilter);
  const clearFilters = () => {
    setSearchTerm('');
    setEducationLevelFilter('');
    setClassFilter('');
    setGenderFilter('');
  };

  const openResults = (student: Student) => navigate(`/admin/results/student/${student.id}`);

  // Only before the first list arrives; afterwards the search box must stay
  // on screen (and keep focus) while a new search loads.
  if (loading && !loadedOnce.current) return <LoadingState label="Loading students…" />;
  if (error && students.length === 0) {
    return <ErrorState title="Couldn't load students" message={error} onRetry={fetchStudents} />;
  }

  const rowActions = (student: Student) => (
    <div className="flex items-center gap-0.5">
      <button onClick={() => navigate(`/admin/students/${student.id}`)} className={ui.iconBtn} title="View student" aria-label="View student">
        <Eye size={16} />
      </button>
      <button onClick={() => navigate(`/admin/students/${student.id}/edit`)} className={ui.iconBtn} title="Edit student" aria-label="Edit student">
        <Edit size={16} />
      </button>
      <button onClick={() => openResults(student)} className={ui.iconBtn} title="Results" aria-label="Results">
        <FileText size={16} />
      </button>
      <button onClick={() => setStudentToDelete(student)} className={ui.iconBtnDanger} title="Delete student" aria-label="Delete student">
        <Trash2 size={16} />
      </button>
    </div>
  );

  return (
    <Page>
      <PageHeader
        eyebrow="People"
        title="Students"
        description="Find a pupil, update their details, and see their class and results."
        actions={
          <>
            <button onClick={() => setShowResultSheet(true)} className={ui.btnSecondary}>
              <FileText size={16} /> Result sheet
            </button>
            <BulkUploadMenu onOpenGuide={() => setShowUploadGuide(true)} />
            <button onClick={() => navigate('/admin/students/add')} className={ui.btnPrimary}>
              <Plus size={18} /> Add student
            </button>
          </>
        }
      />

      <UploadGuide
        isOpen={showUploadGuide}
        onClose={() => setShowUploadGuide(false)}
        onDownloadTemplate={() => {
          const link = document.createElement('a');
          link.href = '/templates/students_template.csv';
          link.download = 'students_template.csv';
          link.click();
        }}
      />

      {/* School-wide numbers */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <StatTile label="Students" value={counts?.total ?? '—'} note="on record" icon={Users} />
        <StatTile label="Boys" value={counts?.boys ?? '—'} icon={GraduationCap} />
        <StatTile label="Girls" value={counts?.girls ?? '—'} icon={GraduationCap} />
        <StatTile label="Classes" value={allClasses.length || '—'} note="active" icon={School} />
      </div>

      {/* Toolbar */}
      <div className={`${ui.card} p-3 flex flex-col xl:flex-row xl:items-center gap-3`}>
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" size={16} />
          <input
            type="text"
            placeholder="Search by name, registration number or email…"
            className={`${ui.input} pl-9`}
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
          />
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <select
            value={educationLevelFilter}
            onChange={e => {
              setEducationLevelFilter(e.target.value as EducationLevelType | '');
              setClassFilter('');
            }}
            className={ui.inputBase}
            aria-label="Filter by level"
          >
            <option value="">All levels</option>
            {EDUCATION_LEVEL_CHOICES.map(l => (
              <option key={l.value} value={l.value}>{l.label}</option>
            ))}
          </select>
          <select value={classFilter} onChange={e => setClassFilter(e.target.value)} className={ui.inputBase} aria-label="Filter by class">
            <option value="">All classes</option>
            {availableClasses.map(cls => (
              <option key={cls.value} value={cls.value}>{cls.label}</option>
            ))}
          </select>
          <select
            value={genderFilter}
            onChange={e => setGenderFilter(e.target.value as GenderType | '')}
            className={ui.inputBase}
            aria-label="Filter by gender"
          >
            <option value="">Any gender</option>
            <option value="M">Male</option>
            <option value="F">Female</option>
          </select>
          <SegmentedControl
            label="View"
            value={viewMode}
            onChange={setViewMode}
            options={[
              { value: 'list', label: 'List', icon: List },
              { value: 'grid', label: 'Cards', icon: LayoutGrid },
            ]}
          />
        </div>
      </div>

      <div className="flex items-center justify-between -mt-2 px-1 text-sm text-gray-500 dark:text-gray-400">
        <span>
          <span className="font-semibold text-gray-800 dark:text-gray-200">{totalCount}</span>{' '}
          student{totalCount !== 1 ? 's' : ''}{filtersActive ? ' match' : ''}
        </span>
        {filtersActive && <button onClick={clearFilters} className={ui.link}>Clear filters</button>}
      </div>

      {students.length === 0 ? (
        filtersActive ? (
          <EmptyState
            icon={Users}
            title="No students match"
            message="Try a different search or clear the filters."
            action={<button onClick={clearFilters} className={ui.btnSecondary}>Clear filters</button>}
          />
        ) : (
          <EmptyState
            icon={Users}
            title="No students yet"
            message="Add your first student, or upload a list of them."
            action={
              <button onClick={() => navigate('/admin/students/add')} className={ui.btnPrimary}>
                <Plus size={16} /> Add student
              </button>
            }
          />
        )
      ) : viewMode === 'list' ? (
        <div className={`${ui.card} overflow-hidden ${loading ? 'opacity-60' : ''} transition-opacity`}>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-100 dark:border-gray-700">
                  {['Student', 'Class', 'Level', 'Gender', 'Status', ''].map(h => (
                    <th key={h} className={ui.th}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {students.map(student => (
                  <tr key={student.id} className={ui.row}>
                    <td className={ui.td}>
                      <button onClick={() => navigate(`/admin/students/${student.id}`)} className="flex items-center gap-3 text-left group">
                        <Avatar name={student.full_name ?? ''} photo={student.profile_picture} />
                        <div className="min-w-0">
                          <p className="font-semibold text-gray-900 dark:text-gray-100 group-hover:text-primary-600">{student.full_name}</p>
                          <p className="text-xs text-gray-400 mt-0.5">{studentSubline(student)}</p>
                        </div>
                      </button>
                    </td>
                    <td className={`${ui.td} text-gray-700 dark:text-gray-200`}>{resolveClassDisplay(student)}</td>
                    <td className={ui.td}>
                      {student.education_level ? <Tag>{resolveEducationLevelDisplay(student)}</Tag> : <span className="text-gray-400">—</span>}
                    </td>
                    <td className={ui.td}><GenderPill gender={student.gender} /></td>
                    <td className={ui.td}><StatusPill active={student.is_active} /></td>
                    <td className="px-3 py-3.5"><div className="flex justify-end">{rowActions(student)}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className={`grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 ${loading ? 'opacity-60' : ''} transition-opacity`}>
          {students.map(student => (
            <div key={student.id} className={`${ui.card} flex flex-col hover:shadow-md transition-shadow`}>
              <button
                onClick={() => navigate(`/admin/students/${student.id}`)}
                className="text-left p-5 pb-4 flex-1 rounded-t-2xl hover:bg-gray-50/60 dark:hover:bg-gray-700/30 transition-colors"
              >
                <div className="flex items-start justify-between gap-3 mb-4">
                  <div className="flex items-center gap-3 min-w-0">
                    <Avatar name={student.full_name ?? ''} photo={student.profile_picture} size="md" />
                    <div className="min-w-0">
                      <h3 className="font-bold text-gray-900 dark:text-gray-100 truncate">{student.full_name}</h3>
                      <p className="text-xs text-gray-400 truncate">{studentSubline(student)}</p>
                    </div>
                  </div>
                  <StatusPill active={student.is_active} />
                </div>
                <div className="space-y-2 text-sm text-gray-600 dark:text-gray-300">
                  <p className="flex items-center gap-2"><GraduationCap size={15} className="text-gray-400 flex-shrink-0" /><span className="truncate">{resolveClassDisplay(student)}</span></p>
                  <p className="flex items-center gap-2"><BookOpen size={15} className="text-gray-400 flex-shrink-0" />{resolveEducationLevelDisplay(student)}</p>
                  {student.user?.email && (
                    <p className="flex items-center gap-2"><Mail size={15} className="text-gray-400 flex-shrink-0" /><span className="truncate">{student.user.email}</span></p>
                  )}
                  {student.date_of_birth && (
                    <p className="flex items-center gap-2">
                      <Calendar size={15} className="text-gray-400 flex-shrink-0" />
                      {new Date(student.date_of_birth).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}
                    </p>
                  )}
                </div>
              </button>
              <div className="flex items-center justify-between px-3 py-2 border-t border-gray-100 dark:border-gray-700">
                <GenderPill gender={student.gender} />
                {rowActions(student)}
              </div>
            </div>
          ))}
        </div>
      )}

      <Pagination page={currentPage} pageSize={PAGE_SIZE} total={totalCount} onPage={setCurrentPage} noun="students" />

      <ResultSheetView isOpen={showResultSheet} onClose={() => setShowResultSheet(false)} selectedClass={classFilter} />

      {studentToDelete && (
        <Modal
          title={`Delete ${studentToDelete.full_name}?`}
          subtitle="This cannot be undone."
          onClose={() => !deleting && setStudentToDelete(null)}
          width="max-w-md"
          footer={
            <>
              <button onClick={() => setStudentToDelete(null)} disabled={deleting} className={ui.btnSecondary}>Cancel</button>
              <button onClick={confirmDeleteStudent} disabled={deleting} className={ui.btnDanger}>
                {deleting ? 'Deleting…' : 'Delete permanently'}
              </button>
            </>
          }
        >
          <p className="text-sm text-gray-600 dark:text-gray-300">
            This permanently deletes the student and everything recorded against them.
          </p>
        </Modal>
      )}
    </Page>
  );
};

export default StudentListEnhanced;
