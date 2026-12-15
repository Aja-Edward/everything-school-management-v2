import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  School, Plus, Search, Edit3, Trash2, Eye, LayoutGrid, List, UserPlus,
  Users, UserX, CheckCircle2, X, DoorOpen, RefreshCw, Loader2, AlertCircle,
} from 'lucide-react';
import {
  Classroom,
  EducationLevelType,
  Subject,
  ClassroomTeacherAssignment,
  UpdateClassroomData,
  CreateClassroomData,
} from '@/types/classroomtypes';
import { useClassroom } from '@/contexts/ClassroomContext';
import { toast } from 'react-toastify';

// ─── Shared styles ────────────────────────────────────────────────────────────

const card = 'bg-white dark:bg-gray-800 rounded-2xl border border-gray-100 dark:border-gray-700 shadow-sm';
const fieldLabel = 'block text-[10px] font-bold tracking-[0.14em] uppercase text-gray-400 dark:text-gray-500 mb-1.5';
const inputBase =
  'px-3 py-2.5 rounded-xl border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-900 ' +
  'text-sm font-medium text-gray-800 dark:text-gray-100 placeholder:text-gray-400 ' +
  'focus:outline-none focus:ring-2 focus:ring-primary-500/40 focus:border-primary-500 ' +
  'disabled:bg-gray-50 disabled:text-gray-400 dark:disabled:bg-gray-800 transition';
const input = `w-full ${inputBase}`;
const iconBtn =
  'p-2 rounded-lg text-gray-400 hover:text-gray-900 hover:bg-gray-100 dark:hover:bg-gray-700 dark:hover:text-gray-100 transition-colors';

const LEVEL_OPTIONS: { value: EducationLevelType | 'all'; label: string }[] = [
  { value: 'all', label: 'All levels' },
  { value: 'NURSERY' as EducationLevelType, label: 'Nursery' },
  { value: 'PRIMARY' as EducationLevelType, label: 'Primary' },
  { value: 'JUNIOR_SECONDARY' as EducationLevelType, label: 'Junior Secondary' },
  { value: 'SENIOR_SECONDARY' as EducationLevelType, label: 'Senior Secondary' },
];

const uniqueTeacherCount = (assignments?: ClassroomTeacherAssignment[]) =>
  assignments && assignments.length > 0 ? new Set(assignments.map(a => a.teacher)).size : 0;

// ─── Small pieces ─────────────────────────────────────────────────────────────

const StatusPill: React.FC<{ active: boolean }> = ({ active }) => (
  <span
    className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-semibold ${
      active
        ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-400'
        : 'bg-gray-100 text-gray-500 dark:bg-gray-700 dark:text-gray-400'
    }`}
  >
    <span className={`w-1.5 h-1.5 rounded-full ${active ? 'bg-emerald-500' : 'bg-gray-400'}`} />
    {active ? 'Active' : 'Inactive'}
  </span>
);

const TeachersPill: React.FC<{ count: number }> = ({ count }) =>
  count > 0 ? (
    <span className="inline-flex items-center gap-1.5 text-sm font-medium text-gray-700 dark:text-gray-200">
      <Users size={14} className="text-gray-400" />
      {count} teacher{count !== 1 ? 's' : ''}
    </span>
  ) : (
    <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-400">
      <UserX size={12} />
      No teachers
    </span>
  );

const CapacityBar: React.FC<{ enrolled: number; capacity: number }> = ({ enrolled, capacity }) => {
  const pct = capacity > 0 ? Math.min(100, Math.round((enrolled / capacity) * 100)) : 0;
  const color = pct >= 100 ? 'bg-red-500' : pct >= 85 ? 'bg-amber-500' : 'bg-primary-500';
  return (
    <div className="min-w-[110px]">
      <div className="flex items-baseline justify-between text-xs mb-1">
        <span className="font-semibold text-gray-800 dark:text-gray-100">
          {enrolled}
          <span className="font-normal text-gray-400"> / {capacity}</span>
        </span>
        <span className="text-gray-400">{pct}%</span>
      </div>
      <div className="h-1.5 rounded-full bg-gray-100 dark:bg-gray-700 overflow-hidden">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
};

const Modal: React.FC<{
  title: string;
  subtitle?: string;
  onClose: () => void;
  width?: string;
  children: React.ReactNode;
}> = ({ title, subtitle, onClose, width = 'max-w-2xl', children }) => (
  <div className="fixed inset-0 bg-gray-900/50 backdrop-blur-sm flex items-center justify-center z-50 p-4" onClick={onClose}>
    <div
      className={`${card} ${width} w-full max-h-[90vh] flex flex-col shadow-xl`}
      onClick={e => e.stopPropagation()}
      role="dialog"
      aria-modal="true"
    >
      <div className="flex items-start justify-between gap-4 px-6 pt-5 pb-4 border-b border-gray-100 dark:border-gray-700">
        <div>
          <h2 className="text-lg font-bold text-gray-900 dark:text-gray-100">{title}</h2>
          {subtitle && <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">{subtitle}</p>}
        </div>
        <button type="button" onClick={onClose} className={iconBtn} aria-label="Close">
          <X size={18} />
        </button>
      </div>
      <div className="overflow-y-auto px-6 py-5">{children}</div>
    </div>
  </div>
);

// ─── Page ─────────────────────────────────────────────────────────────────────

const ClassroomManagement: React.FC = () => {
  const navigate = useNavigate();

  // Modal state
  const [showAddModal, setShowAddModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [showAssignTeacherModal, setShowAssignTeacherModal] = useState(false);
  const [selectedClassroom, setSelectedClassroom] = useState<Classroom | null>(null);
  const [saving, setSaving] = useState(false);

  // Classroom form
  const [formData, setFormData] = useState({
    name: '',
    grade_level: '', // string for the <select>
    section: 0,
    academic_session: 0,
    term: 0,
    class_teacher: undefined as number | undefined,
    room_number: '',
    max_capacity: 30,
  });

  // Teacher assignment form
  const [assignmentData, setAssignmentData] = useState({
    teacher_id: '',
    subject_id: '',
    is_primary_teacher: false,
    periods_per_week: 1,
  });
  const [availableSubjects, setAvailableSubjects] = useState<Subject[]>([]);
  const [selectedSubjects, setSelectedSubjects] = useState<number[]>([]);

  const [viewMode, setViewMode] = useState<'list' | 'card'>('list');

  const {
    classrooms,
    filteredClassrooms,
    sections,
    terms,
    teachers,
    gradeLevels,
    academicSessions,
    loading,
    error,
    searchTerm,
    levelFilter,
    statusFilter,
    setSearchTerm,
    setLevelFilter,
    setStatusFilter,
    createClassroom,
    updateClassroom,
    deleteClassroom,
    createTeacherAssignment,
    loadSections,
    loadClassrooms,
    loadTeachers,
    loadTerms,
  } = useClassroom();

  // Summary across every classroom, not just the filtered ones
  const stats = useMemo(() => {
    const all = classrooms;
    const enrolled = all.reduce((sum, c) => sum + (c.current_enrollment ?? 0), 0);
    const capacity = all.reduce((sum, c) => sum + (c.max_capacity ?? 0), 0);
    return {
      total: all.length,
      active: all.filter(c => c.is_active).length,
      enrolled,
      capacity,
      unstaffed: all.filter(c => uniqueTeacherCount(c.teacher_assignments) === 0).length,
    };
  }, [classrooms]);

  const filtersActive = searchTerm !== '' || levelFilter !== 'all' || statusFilter !== 'all';

  // ─── Actions ──────────────────────────────────────────────────────────────

  const resetForm = () => {
    setFormData({
      name: '',
      grade_level: '',
      section: 0,
      academic_session: 0,
      term: 0,
      class_teacher: undefined,
      room_number: '',
      max_capacity: 30,
    });
  };

  const resetAssignmentForm = () => {
    setAssignmentData({ teacher_id: '', subject_id: '', is_primary_teacher: false, periods_per_week: 1 });
    setAvailableSubjects([]);
    setSelectedSubjects([]);
  };

  const closeClassroomModal = () => {
    setShowAddModal(false);
    setShowEditModal(false);
    resetForm();
  };

  const closeAssignModal = () => {
    setShowAssignTeacherModal(false);
    resetAssignmentForm();
  };

  const openAdd = () => {
    setSelectedClassroom(null);
    resetForm();
    setShowAddModal(true);
  };

  const openView = (classroom: Classroom) =>
    navigate(`/admin/classroom-management/classrooms/${classroom.id}`, { state: { classroom } });

  const openAssign = (classroom: Classroom) => {
    setSelectedClassroom(classroom);
    resetAssignmentForm();
    loadTeachers();
    setShowAssignTeacherModal(true);
  };

  const openEdit = async (classroom: Classroom) => {
    setSelectedClassroom(classroom);
    const initialFormData = {
      name: classroom.name,
      grade_level: '', // set once we know the section's grade level
      section: classroom.section,
      academic_session: classroom.academic_session,
      term: classroom.term,
      class_teacher: classroom.class_teacher || undefined,
      room_number: classroom.room_number ?? '',
      max_capacity: classroom.max_capacity,
    };
    setFormData(initialFormData);

    if (classroom.academic_session) {
      await loadTerms(classroom.academic_session);
    }
    const section = sections.find(s => s.id === classroom.section);
    if (section?.grade_level) {
      initialFormData.grade_level = section.grade_level.toString();
      await loadSections(section.grade_level);
      setFormData(initialFormData);
    }
    setShowEditModal(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!formData.name.trim()) {
      toast.error('Classroom name is required');
      return;
    }
    if (!formData.section || !formData.academic_session || !formData.term) {
      toast.error('Please select all required fields');
      return;
    }

    const payload = {
      name: formData.name.trim(),
      section: formData.section,
      academic_session: formData.academic_session,
      term: formData.term,
      class_teacher: formData.class_teacher,
      room_number: formData.room_number.trim(),
      max_capacity: formData.max_capacity,
    };

    setSaving(true);
    try {
      if (showEditModal && selectedClassroom) {
        await updateClassroom(selectedClassroom.id, payload as UpdateClassroomData);
      } else {
        await createClassroom(payload as CreateClassroomData);
      }
      closeClassroomModal();
    } catch {
      // createClassroom/updateClassroom already showed the reason.
    } finally {
      setSaving(false);
    }
  };

  const handleAssignTeacher = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedClassroom) return;

    if (!assignmentData.teacher_id) {
      toast.error('Please select a teacher');
      return;
    }
    if (selectedSubjects.length === 0) {
      toast.error('Please select at least one subject');
      return;
    }

    setSaving(true);
    try {
      await Promise.all(
        selectedSubjects.map(subjectId =>
          createTeacherAssignment({
            classroom_id: selectedClassroom.id,
            teacher_id: parseInt(assignmentData.teacher_id),
            subject_id: subjectId,
            is_primary_teacher: assignmentData.is_primary_teacher,
            periods_per_week: assignmentData.periods_per_week,
          })
        )
      );
      toast.success(`Teacher assigned to ${selectedSubjects.length} subject(s) successfully`);
      closeAssignModal();
    } catch (err: any) {
      toast.error(err.message || 'Assignment failed');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteClassroom = async (classroom: Classroom) => {
    if (!window.confirm(`Are you sure you want to delete the classroom "${classroom.name}"? This action cannot be undone.`)) {
      return;
    }
    try {
      await deleteClassroom(classroom.id);
    } catch (err: any) {
      toast.error(err.message || 'Failed to delete classroom');
    }
  };

  const getAvailableSubjectsForTeacher = (teacherId: string) => {
    setSelectedSubjects([]);
    if (!teacherId) {
      setAvailableSubjects([]);
      return;
    }
    const teacher = teachers.find(t => t.id.toString() === teacherId);
    // assigned_subjects already carry id/name/code from the backend.
    setAvailableSubjects((teacher?.assigned_subjects as Subject[] | undefined) ?? []);
  };

  const handleSelectAll = () => {
    setSelectedSubjects(
      selectedSubjects.length === availableSubjects.length ? [] : availableSubjects.map(s => s.id)
    );
  };

  const handleSubjectToggle = (subjectId: number) => {
    setSelectedSubjects(prev =>
      prev.includes(subjectId) ? prev.filter(id => id !== subjectId) : [...prev, subjectId]
    );
  };

  const clearFilters = () => {
    setSearchTerm('');
    setLevelFilter('all');
    setStatusFilter('all');
  };

  // ─── Row actions (shared by both views) ───────────────────────────────────

  const renderRowActions = (classroom: Classroom) => (
    <div className="flex items-center gap-0.5">
      <button onClick={() => openView(classroom)} className={iconBtn} title="Open classroom" aria-label="Open classroom">
        <Eye size={16} />
      </button>
      <button onClick={() => openAssign(classroom)} className={iconBtn} title="Assign teacher" aria-label="Assign teacher">
        <UserPlus size={16} />
      </button>
      <button onClick={() => openEdit(classroom)} className={iconBtn} title="Edit classroom" aria-label="Edit classroom">
        <Edit3 size={16} />
      </button>
      <button
        onClick={() => handleDeleteClassroom(classroom)}
        className="p-2 rounded-lg text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-500/10 transition-colors"
        title="Delete classroom"
        aria-label="Delete classroom"
      >
        <Trash2 size={16} />
      </button>
    </div>
  );

  // ─── Loading / error ──────────────────────────────────────────────────────

  if (loading.classrooms) {
    return (
      <div className="min-h-screen bg-gray-50 dark:bg-gray-900 flex items-center justify-center">
        <div className="text-center text-gray-400">
          <Loader2 size={28} className="animate-spin mx-auto mb-3" />
          <p className="text-sm">Loading classrooms…</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-gray-50 dark:bg-gray-900 p-6 flex items-center justify-center">
        <div className={`${card} p-8 text-center max-w-md`}>
          <AlertCircle size={28} className="text-red-400 mx-auto mb-3" />
          <p className="text-sm font-bold text-gray-800 dark:text-gray-100 mb-1">Couldn't load classrooms</p>
          <p className="text-sm text-gray-400 mb-5">{error}</p>
          <button
            onClick={loadClassrooms}
            className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-gray-900 dark:bg-white dark:text-gray-900 text-white text-sm font-bold hover:bg-gray-700"
          >
            <RefreshCw size={14} /> Try again
          </button>
        </div>
      </div>
    );
  }

  // ─── Page ─────────────────────────────────────────────────────────────────

  const statTiles = [
    { label: 'Classrooms', value: stats.total, note: `${stats.active} active`, icon: School },
    {
      label: 'Pupils enrolled',
      value: stats.enrolled,
      note: stats.capacity ? `of ${stats.capacity} places` : 'No capacity set',
      icon: Users,
    },
    {
      label: 'Places left',
      value: Math.max(0, stats.capacity - stats.enrolled),
      note: 'across all classrooms',
      icon: DoorOpen,
    },
    {
      label: 'Without teachers',
      value: stats.unstaffed,
      note: stats.unstaffed ? 'need a teacher assigned' : 'every class is staffed',
      icon: stats.unstaffed ? UserX : CheckCircle2,
      warn: stats.unstaffed > 0,
    },
  ];

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-900 p-4 sm:p-6">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex items-end justify-between flex-wrap gap-4">
          <div>
            <p className="text-[10px] font-bold tracking-[0.16em] uppercase text-gray-400 mb-1">Academics</p>
            <h1 className="text-2xl sm:text-3xl font-bold text-gray-900 dark:text-gray-100">Classrooms</h1>
            <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
              Set up classrooms and assign teachers to the subjects they take in each one.
            </p>
          </div>
          <button
            onClick={openAdd}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-primary-600 hover:bg-primary-700 text-white text-sm font-bold shadow-sm transition-colors"
          >
            <Plus size={18} />
            Add classroom
          </button>
        </div>

        {/* Stats */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {statTiles.map(tile => (
            <div key={tile.label} className={`${card} px-4 py-4 flex items-start justify-between gap-3`}>
              <div>
                <p className="text-[10px] font-bold tracking-[0.16em] uppercase text-gray-400 mb-1.5">{tile.label}</p>
                <p className={`text-2xl font-bold leading-none ${tile.warn ? 'text-amber-600' : 'text-gray-900 dark:text-gray-100'}`}>
                  {tile.value}
                </p>
                <p className="text-xs text-gray-400 mt-1.5">{tile.note}</p>
              </div>
              <div
                className={`p-2 rounded-xl ${
                  tile.warn
                    ? 'bg-amber-50 text-amber-600 dark:bg-amber-500/10'
                    : 'bg-primary-50 text-primary-600 dark:bg-primary-500/10 dark:text-primary-400'
                }`}
              >
                <tile.icon size={18} />
              </div>
            </div>
          ))}
        </div>

        {/* Toolbar */}
        <div className={`${card} p-3 flex flex-col lg:flex-row lg:items-center gap-3`}>
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" size={16} />
            <input
              type="text"
              placeholder="Search by name, level or section…"
              value={searchTerm}
              onChange={e => setSearchTerm(e.target.value)}
              className={`${input} pl-9`}
            />
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <select
              value={levelFilter}
              onChange={e => setLevelFilter(e.target.value as EducationLevelType | 'all')}
              className={inputBase}
              aria-label="Filter by level"
            >
              {LEVEL_OPTIONS.map(o => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
            <select
              value={statusFilter}
              onChange={e => setStatusFilter(e.target.value as 'all' | 'active' | 'inactive')}
              className={inputBase}
              aria-label="Filter by status"
            >
              <option value="all">Any status</option>
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </select>
            <div className="flex rounded-xl bg-gray-100 dark:bg-gray-700 p-1" role="group" aria-label="View">
              {([
                { mode: 'list', icon: List, label: 'List' },
                { mode: 'card', icon: LayoutGrid, label: 'Cards' },
              ] as const).map(v => (
                <button
                  key={v.mode}
                  onClick={() => setViewMode(v.mode)}
                  aria-pressed={viewMode === v.mode}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-semibold transition-colors ${
                    viewMode === v.mode
                      ? 'bg-white dark:bg-gray-900 text-primary-700 dark:text-primary-300 shadow-sm'
                      : 'text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-200'
                  }`}
                >
                  <v.icon size={15} />
                  {v.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Result count */}
        <div className="flex items-center justify-between -mt-2 px-1 text-sm text-gray-500 dark:text-gray-400">
          <span>
            Showing <span className="font-semibold text-gray-800 dark:text-gray-200">{filteredClassrooms.length}</span>{' '}
            classroom{filteredClassrooms.length !== 1 ? 's' : ''}
          </span>
          {filtersActive && (
            <button onClick={clearFilters} className="font-semibold text-primary-600 hover:text-primary-700">
              Clear filters
            </button>
          )}
        </div>

        {/* Empty state */}
        {filteredClassrooms.length === 0 ? (
          <div className={`${card} py-16 px-6 text-center`}>
            <div className="w-12 h-12 rounded-2xl bg-gray-50 dark:bg-gray-700 flex items-center justify-center mx-auto mb-4">
              <School size={22} className="text-gray-400" />
            </div>
            {filtersActive ? (
              <>
                <p className="font-bold text-gray-800 dark:text-gray-100">No classrooms match</p>
                <p className="text-sm text-gray-400 mt-1 mb-5">Try a different search or clear the filters.</p>
                <button
                  onClick={clearFilters}
                  className="px-4 py-2 rounded-xl border border-gray-200 dark:border-gray-600 text-sm font-bold text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700"
                >
                  Clear filters
                </button>
              </>
            ) : (
              <>
                <p className="font-bold text-gray-800 dark:text-gray-100">No classrooms yet</p>
                <p className="text-sm text-gray-400 mt-1 mb-5">Add your first classroom, then assign its teachers.</p>
                <button
                  onClick={openAdd}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-primary-600 hover:bg-primary-700 text-white text-sm font-bold"
                >
                  <Plus size={16} /> Add classroom
                </button>
              </>
            )}
          </div>
        ) : viewMode === 'card' ? (
          /* Card view */
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {filteredClassrooms.map(classroom => {
              const teacherCount = uniqueTeacherCount(classroom.teacher_assignments);
              return (
                <div key={classroom.id} className={`${card} flex flex-col hover:shadow-md transition-shadow`}>
                  <button
                    onClick={() => openView(classroom)}
                    className="text-left p-5 pb-4 flex-1 rounded-t-2xl hover:bg-gray-50/60 dark:hover:bg-gray-700/30 transition-colors"
                  >
                    <div className="flex items-start justify-between gap-3 mb-1">
                      <h3 className="text-lg font-bold text-gray-900 dark:text-gray-100 leading-tight">{classroom.name}</h3>
                      <StatusPill active={classroom.is_active} />
                    </div>
                    <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
                      {[classroom.grade_level_name, classroom.section_name, classroom.stream_name].filter(Boolean).join(' · ')}
                    </p>
                    <CapacityBar enrolled={classroom.current_enrollment ?? 0} capacity={classroom.max_capacity} />
                    <div className="flex items-center justify-between mt-4">
                      <TeachersPill count={teacherCount} />
                      <span className="inline-flex items-center gap-1.5 text-xs text-gray-400">
                        <DoorOpen size={13} />
                        {classroom.room_number || 'No room'}
                      </span>
                    </div>
                  </button>
                  <div className="flex items-center justify-between px-3 py-2 border-t border-gray-100 dark:border-gray-700">
                    <button
                      onClick={() => openAssign(classroom)}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-sm font-semibold text-primary-600 hover:bg-primary-50 dark:hover:bg-primary-500/10"
                    >
                      <UserPlus size={15} /> Assign teacher
                    </button>
                    <div className="flex items-center gap-0.5">
                      <button onClick={() => openEdit(classroom)} className={iconBtn} title="Edit classroom" aria-label="Edit classroom">
                        <Edit3 size={16} />
                      </button>
                      <button
                        onClick={() => handleDeleteClassroom(classroom)}
                        className="p-2 rounded-lg text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-500/10 transition-colors"
                        title="Delete classroom"
                        aria-label="Delete classroom"
                      >
                        <Trash2 size={16} />
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          /* List view */
          <div className={`${card} overflow-hidden`}>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-100 dark:border-gray-700 text-left">
                    {['Classroom', 'Level', 'Enrolment', 'Teachers', 'Status', ''].map(h => (
                      <th
                        key={h}
                        className="px-5 py-3 text-[10px] font-bold tracking-[0.14em] uppercase text-gray-400 whitespace-nowrap"
                      >
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {filteredClassrooms.map(classroom => (
                    <tr key={classroom.id} className="hover:bg-gray-50/70 dark:hover:bg-gray-700/30 transition-colors">
                      <td className="px-5 py-3.5">
                        <button onClick={() => openView(classroom)} className="text-left group">
                          <div className="font-semibold text-gray-900 dark:text-gray-100 group-hover:text-primary-600">
                            {classroom.name}
                          </div>
                          <div className="text-xs text-gray-400 mt-0.5">
                            {classroom.room_number ? `Room ${classroom.room_number}` : 'No room assigned'}
                          </div>
                        </button>
                      </td>
                      <td className="px-5 py-3.5">
                        <div className="text-gray-700 dark:text-gray-200">{classroom.grade_level_name}</div>
                        <div className="text-xs text-gray-400 mt-0.5">
                          {[classroom.section_name, classroom.stream_name].filter(Boolean).join(' · ') || '—'}
                        </div>
                      </td>
                      <td className="px-5 py-3.5">
                        <CapacityBar enrolled={classroom.current_enrollment ?? 0} capacity={classroom.max_capacity} />
                      </td>
                      <td className="px-5 py-3.5 whitespace-nowrap">
                        <TeachersPill count={uniqueTeacherCount(classroom.teacher_assignments)} />
                      </td>
                      <td className="px-5 py-3.5">
                        <StatusPill active={classroom.is_active} />
                      </td>
                      <td className="px-3 py-3.5">
                        <div className="flex justify-end">
                          {renderRowActions(classroom)}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      {/* Add / edit classroom */}
      {(showAddModal || showEditModal) && (
        <Modal
          title={showAddModal ? 'Add classroom' : `Edit ${selectedClassroom?.name ?? 'classroom'}`}
          subtitle="Fields marked * are required."
          onClose={closeClassroomModal}
        >
          <form onSubmit={handleSubmit} className="space-y-6">
            <section>
              <p className="text-sm font-bold text-gray-800 dark:text-gray-100 mb-3">Class details</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="sm:col-span-2">
                  <label className={fieldLabel}>Name *</label>
                  <input
                    type="text"
                    value={formData.name}
                    onChange={e => setFormData({ ...formData, name: e.target.value })}
                    className={input}
                    placeholder="e.g. Primary 1A, SS1A"
                    required
                  />
                </div>
                <div>
                  <label className={fieldLabel}>Grade level *</label>
                  <select
                    value={formData.grade_level || ''}
                    onChange={e => {
                      const gradeLevelId = e.target.value;
                      setFormData({ ...formData, grade_level: gradeLevelId, section: 0 });
                      if (gradeLevelId) loadSections(parseInt(gradeLevelId));
                    }}
                    className={input}
                    required
                  >
                    <option value="">Select grade level</option>
                    {gradeLevels.map(level => (
                      <option key={level.id} value={level.id}>
                        {level.name} ({level.education_level})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className={fieldLabel}>Section *</label>
                  <select
                    value={formData.section}
                    onChange={e => setFormData({ ...formData, section: parseInt(e.target.value) || 0 })}
                    className={input}
                    required
                    disabled={!formData.grade_level || sections.length === 0}
                  >
                    <option value="">{formData.grade_level ? 'Select section' : 'Pick a grade level first'}</option>
                    {sections.map(section => (
                      <option key={section.id} value={section.id}>{section.name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className={fieldLabel}>Room number</label>
                  <input
                    type="text"
                    value={formData.room_number}
                    onChange={e => setFormData({ ...formData, room_number: e.target.value })}
                    className={input}
                    placeholder="e.g. 101, Lab 1"
                  />
                </div>
                <div>
                  <label className={fieldLabel}>Max capacity *</label>
                  <input
                    type="number"
                    value={formData.max_capacity}
                    onChange={e => setFormData({ ...formData, max_capacity: parseInt(e.target.value) || 30 })}
                    className={input}
                    min="1"
                    max="100"
                    required
                  />
                </div>
              </div>
            </section>

            <section>
              <p className="text-sm font-bold text-gray-800 dark:text-gray-100 mb-3">Session</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className={fieldLabel}>Academic year *</label>
                  <select
                    value={formData.academic_session}
                    onChange={e => {
                      const academicYearId = parseInt(e.target.value) || 0;
                      setFormData({ ...formData, academic_session: academicYearId, term: 0 });
                      if (academicYearId) loadTerms(academicYearId);
                    }}
                    className={input}
                    required
                  >
                    <option value="">Select academic year</option>
                    {academicSessions.map(year => (
                      <option key={year.id} value={year.id}>{year.name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className={fieldLabel}>Term *</label>
                  <select
                    value={formData.term}
                    onChange={e => setFormData({ ...formData, term: parseInt(e.target.value) || 0 })}
                    className={input}
                    required
                    disabled={!formData.academic_session || terms.length === 0}
                  >
                    <option value="">{formData.academic_session ? 'Select term' : 'Pick a year first'}</option>
                    {terms.map(term => (
                      <option key={term.id} value={term.id}>{term.name}</option>
                    ))}
                  </select>
                </div>
              </div>
            </section>

            <section>
              <p className="text-sm font-bold text-gray-800 dark:text-gray-100 mb-3">Class teacher</p>
              <select
                value={formData.class_teacher || ''}
                onChange={e =>
                  setFormData({ ...formData, class_teacher: e.target.value ? parseInt(e.target.value) : undefined })
                }
                className={input}
              >
                <option value="">No class teacher yet</option>
                {teachers.map(teacher => (
                  <option key={teacher.id} value={teacher.id}>
                    {teacher.full_name || `${teacher.first_name} ${teacher.last_name}`} — {teacher.employee_id}
                  </option>
                ))}
              </select>
            </section>

            <div className="flex justify-end gap-3 border-t border-gray-100 dark:border-gray-700 -mx-6 px-6 pt-4">
              <button
                type="button"
                onClick={closeClassroomModal}
                className="px-4 py-2.5 rounded-xl border border-gray-200 dark:border-gray-600 text-sm font-bold text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary-600 hover:bg-primary-700 disabled:opacity-60 text-white text-sm font-bold"
              >
                {saving && <Loader2 size={15} className="animate-spin" />}
                {showAddModal ? 'Create classroom' : 'Save changes'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Assign teacher */}
      {showAssignTeacherModal && selectedClassroom && (
        <Modal
          title="Assign teacher"
          subtitle={`to ${selectedClassroom.name}`}
          onClose={closeAssignModal}
          width="max-w-lg"
        >
          <form onSubmit={handleAssignTeacher} className="space-y-5">
            <div>
              <label className={fieldLabel}>Teacher *</label>
              <select
                value={assignmentData.teacher_id}
                onChange={e => {
                  const teacherId = e.target.value;
                  setAssignmentData({ ...assignmentData, teacher_id: teacherId, subject_id: '' });
                  getAvailableSubjectsForTeacher(teacherId);
                }}
                className={input}
                required
              >
                <option value="">Select teacher</option>
                {teachers.map(teacher => (
                  <option key={teacher.id} value={teacher.id}>
                    {teacher.full_name || `${teacher.first_name} ${teacher.last_name}`} ({teacher.employee_id})
                    {teacher.assigned_subjects && teacher.assigned_subjects.length > 0 &&
                      ` — ${teacher.assigned_subjects.length} subjects`}
                  </option>
                ))}
              </select>
              <p className="text-xs text-gray-400 mt-1.5">
                Only subjects given to this teacher on the Teachers page can be picked.
              </p>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className={`${fieldLabel} mb-0`}>Subjects *</label>
                {availableSubjects.length > 0 && (
                  <button type="button" onClick={handleSelectAll} className="text-xs font-semibold text-primary-600 hover:text-primary-700">
                    {selectedSubjects.length === availableSubjects.length ? 'Clear all' : 'Select all'}
                  </button>
                )}
              </div>

              {!assignmentData.teacher_id ? (
                <div className="rounded-xl border border-dashed border-gray-200 dark:border-gray-600 px-4 py-6 text-center text-sm text-gray-400">
                  Pick a teacher to see their subjects.
                </div>
              ) : availableSubjects.length === 0 ? (
                <div className="rounded-xl bg-amber-50 dark:bg-amber-500/10 border border-amber-200 dark:border-amber-500/30 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
                  This teacher has no subjects yet. Give them subjects on the Teachers page first.
                </div>
              ) : (
                <div className="flex flex-wrap gap-2 max-h-48 overflow-y-auto">
                  {availableSubjects.map(subject => {
                    const on = selectedSubjects.includes(subject.id);
                    return (
                      <button
                        type="button"
                        key={subject.id}
                        onClick={() => handleSubjectToggle(subject.id)}
                        aria-pressed={on}
                        className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-sm font-medium transition-colors ${
                          on
                            ? 'bg-primary-600 border-primary-600 text-white'
                            : 'bg-white dark:bg-gray-900 border-gray-200 dark:border-gray-600 text-gray-700 dark:text-gray-200 hover:border-gray-300'
                        }`}
                      >
                        {on && <CheckCircle2 size={14} />}
                        {subject.name}
                        {subject.code && <span className={on ? 'text-primary-100' : 'text-gray-400'}>{subject.code}</span>}
                      </button>
                    );
                  })}
                </div>
              )}
              {availableSubjects.length > 0 && (
                <p className="text-xs text-gray-400 mt-2">{selectedSubjects.length} of {availableSubjects.length} selected</p>
              )}
            </div>

            <div className="grid grid-cols-2 gap-4 items-end">
              <div>
                <label className={fieldLabel}>Periods per week *</label>
                <input
                  type="number"
                  min="1"
                  max="10"
                  value={assignmentData.periods_per_week}
                  onChange={e =>
                    setAssignmentData({ ...assignmentData, periods_per_week: parseInt(e.target.value) || 1 })
                  }
                  className={input}
                  required
                />
              </div>
              <label className="flex items-center gap-2.5 px-3 py-2.5 rounded-xl border border-gray-200 dark:border-gray-600 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700">
                <input
                  type="checkbox"
                  checked={assignmentData.is_primary_teacher}
                  onChange={e => setAssignmentData({ ...assignmentData, is_primary_teacher: e.target.checked })}
                  className="rounded border-gray-300 text-primary-600 focus:ring-primary-500"
                />
                <span className="text-sm font-medium text-gray-700 dark:text-gray-200">Primary teacher</span>
              </label>
            </div>

            <div className="flex justify-end gap-3 border-t border-gray-100 dark:border-gray-700 -mx-6 px-6 pt-4">
              <button
                type="button"
                onClick={closeAssignModal}
                className="px-4 py-2.5 rounded-xl border border-gray-200 dark:border-gray-600 text-sm font-bold text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving || !assignmentData.teacher_id || selectedSubjects.length === 0}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary-600 hover:bg-primary-700 disabled:opacity-50 text-white text-sm font-bold"
              >
                {saving && <Loader2 size={15} className="animate-spin" />}
                Assign{selectedSubjects.length > 0 ? ` ${selectedSubjects.length} subject${selectedSubjects.length !== 1 ? 's' : ''}` : ''}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
};

export default ClassroomManagement;
