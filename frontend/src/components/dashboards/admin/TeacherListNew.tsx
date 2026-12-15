import { useState, useEffect, useCallback } from 'react';
import {
  Users, Search, Edit3, Trash2, Eye, Phone, Calendar, BookOpen, LayoutGrid, List,
  Award, Plus, UserCheck, Baby, School, GraduationCap, Mail,
} from 'lucide-react';
import TeacherService from '@/services/TeacherService';
import type { Teacher, UpdateTeacherData } from '@/types/teacher';
import { toast } from 'react-toastify';
import EditTeacherForm from './EditTeacherForm';
import TeacherBulkUploadMenu from './TeacherBulkUploadMenu';
import { useNavigate } from 'react-router-dom';
import {
  ui, Page, PageHeader, StatTile, StatusPill, Tag, Avatar, SegmentedControl,
  LoadingState, ErrorState, EmptyState, Pagination, Modal,
} from '@/components/ui/page';

const PAGE_SIZE = 20;

const LEVEL_LABELS: Record<string, string> = {
  nursery: 'Nursery',
  primary: 'Primary',
  junior_secondary: 'Junior Secondary',
  senior_secondary: 'Senior Secondary',
  secondary: 'Secondary',
};
const levelLabel = (level: string | null | undefined) => (level ? LEVEL_LABELS[level] || level : 'Not assigned');

const fullName = (t: Teacher) => `${t.first_name ?? ''} ${t.last_name ?? ''}`.trim();
const staffLabel = (t: Teacher) => (t.staff_type === 'teaching' ? 'Teaching staff' : 'Non-teaching staff');
const hiredOn = (t: Teacher) => (t.hire_date ? new Date(t.hire_date).toLocaleDateString() : 'Not recorded');

type Counts = { total: number; active: number; nursery: number; primary: number; junior: number; senior: number };

const TeacherList = () => {
  const navigate = useNavigate();
  const [teachers, setTeachers] = useState<Teacher[]>([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [levelFilter, setLevelFilter] = useState('all');
  const [viewMode, setViewMode] = useState<'list' | 'cards'>('list');
  const [currentPage, setCurrentPage] = useState(1);
  const [totalCount, setTotalCount] = useState(0);
  const [counts, setCounts] = useState<Counts | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [teacherToDelete, setTeacherToDelete] = useState<Teacher | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [selectedTeacher, setSelectedTeacher] = useState<Teacher | null>(null);
  const [teacherToEdit, setTeacherToEdit] = useState<Teacher | null>(null);
  const [showGuide, setShowGuide] = useState(false);

  // Searching and filtering happen in the API, over the whole school: doing
  // it here only ever saw the 20 teachers on the page, so searching for a
  // teacher on page 2 found nothing and read as "she is not in the list".
  const loadTeachers = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await TeacherService.getTeachers({
        page: currentPage,
        page_size: PAGE_SIZE,
        ...(debouncedSearch ? { search: debouncedSearch } : {}),
        ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
        ...(levelFilter !== 'all' ? { level: levelFilter } : {}),
      });
      const data = Array.isArray(response.results) ? response.results : Array.isArray(response) ? response : [];
      setTeachers(data);
      setTotalCount(response.count ?? data.length);
    } catch (err: any) {
      console.error('Error loading teachers:', err);
      setError(err.response?.data?.message || 'Failed to load teachers');
      setTeachers([]);
    } finally {
      setLoading(false);
    }
  }, [currentPage, debouncedSearch, statusFilter, levelFilter]);

  // School-wide numbers for the tiles. These used to be counted from the 20
  // teachers on the current page, so a school with 45 teachers saw "Total 20".
  const loadCounts = useCallback(async () => {
    const count = (params: { status?: string; level?: string }) =>
      TeacherService.getTeachers({ page: 1, page_size: 1, ...params }).then(r => r.count ?? 0).catch(() => 0);
    const [total, active, nursery, primary, junior, senior] = await Promise.all([
      count({}),
      count({ status: 'active' }),
      count({ status: 'active', level: 'nursery' }),
      count({ status: 'active', level: 'primary' }),
      count({ status: 'active', level: 'junior_secondary' }),
      count({ status: 'active', level: 'senior_secondary' }),
    ]);
    setCounts({ total, active, nursery, primary, junior, senior });
  }, []);

  useEffect(() => {
    loadTeachers();
  }, [loadTeachers]);

  useEffect(() => {
    loadCounts();
  }, [loadCounts]);

  // Let them finish typing before asking the server.
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(searchTerm.trim()), 400);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  // A narrower list starts at its own first page, not on whichever page they
  // happened to be looking at.
  useEffect(() => {
    setCurrentPage(1);
  }, [debouncedSearch, statusFilter, levelFilter]);

  const filtersActive = searchTerm !== '' || statusFilter !== 'all' || levelFilter !== 'all';
  const clearFilters = () => {
    setSearchTerm('');
    setStatusFilter('all');
    setLevelFilter('all');
  };

  const confirmDelete = async () => {
    if (!teacherToDelete) return;
    try {
      setDeleting(true);
      await TeacherService.deleteTeacher(teacherToDelete.id);
      setTeachers(current => current.filter(t => t.id !== teacherToDelete.id));
      setTotalCount(c => Math.max(0, c - 1));
      setTeacherToDelete(null);
      toast.success('Teacher deleted successfully');
      loadCounts();
    } catch (err: any) {
      toast.error(err.response?.data?.error || err.response?.data?.message || 'Failed to delete teacher');
    } finally {
      setDeleting(false);
    }
  };

  // The safe half of the delete dialog: the record and its assignments stay,
  // and the teacher stops appearing among active staff.
  const deactivateInstead = async () => {
    if (!teacherToDelete) return;
    try {
      setDeleting(true);
      await TeacherService.deactivateTeacher(teacherToDelete.id);
      setTeachers(current => current.map(t => (t.id === teacherToDelete.id ? { ...t, is_active: false } : t)));
      setTeacherToDelete(null);
      toast.success('Teacher deactivated. Their record and classes are kept.');
      loadCounts();
    } catch (err: any) {
      toast.error(err.response?.data?.error || err.response?.data?.message || 'Failed to deactivate teacher');
    } finally {
      setDeleting(false);
    }
  };

  const handleUpdateTeacher = async (updatedData: UpdateTeacherData) => {
    if (!teacherToEdit) return;
    try {
      await TeacherService.updateTeacher(teacherToEdit.id, {
        ...updatedData,
        level: updatedData.level === null ? undefined : updatedData.level,
      });
      await loadTeachers();
      loadCounts();
      setTeacherToEdit(null);
      toast.success('Teacher updated successfully');
    } catch (err: any) {
      toast.error(err.response?.data?.message || 'Failed to update teacher');
    }
  };

  const rowActions = (teacher: Teacher) => (
    <div className="flex items-center gap-0.5">
      <button onClick={() => setSelectedTeacher(teacher)} className={ui.iconBtn} title="View profile" aria-label="View profile">
        <Eye size={16} />
      </button>
      <button onClick={() => setTeacherToEdit(teacher)} className={ui.iconBtn} title="Edit teacher" aria-label="Edit teacher">
        <Edit3 size={16} />
      </button>
      <button onClick={() => setTeacherToDelete(teacher)} className={ui.iconBtnDanger} title="Delete teacher" aria-label="Delete teacher">
        <Trash2 size={16} />
      </button>
    </div>
  );

  if (error && teachers.length === 0) {
    return <ErrorState title="Couldn't load teachers" message={error} onRetry={loadTeachers} />;
  }

  return (
    <Page>
      <PageHeader
        eyebrow="Staff"
        title="Teachers"
        description="Add teachers, keep their details up to date and see who teaches at each level."
        actions={
          <>
            {!showGuide && <TeacherBulkUploadMenu onOpenGuide={() => setShowGuide(true)} />}
            <button onClick={() => navigate('/admin/teachers/add')} className={ui.btnPrimary}>
              <Plus size={18} /> Add teacher
            </button>
          </>
        }
      />

      {/* School-wide numbers */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <StatTile label="Teachers" value={counts?.total ?? '—'} note="on record" icon={Users} />
        <StatTile
          label="Active"
          value={counts?.active ?? '—'}
          note={counts ? `${counts.total - counts.active} inactive` : undefined}
          icon={UserCheck}
        />
        <StatTile label="Nursery" value={counts?.nursery ?? '—'} note="active" icon={Baby} />
        <StatTile label="Primary" value={counts?.primary ?? '—'} note="active" icon={BookOpen} />
        <StatTile label="Junior Sec" value={counts?.junior ?? '—'} note="active" icon={School} />
        <StatTile label="Senior Sec" value={counts?.senior ?? '—'} note="active" icon={GraduationCap} />
      </div>

      {/* Toolbar */}
      <div className={`${ui.card} p-3 flex flex-col lg:flex-row lg:items-center gap-3`}>
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" size={16} />
          <input
            type="text"
            placeholder="Search by name, email or qualification…"
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
            className={`${ui.input} pl-9`}
          />
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <select value={levelFilter} onChange={e => setLevelFilter(e.target.value)} className={ui.inputBase} aria-label="Filter by level">
            <option value="all">All levels</option>
            <option value="nursery">Nursery</option>
            <option value="primary">Primary</option>
            <option value="junior_secondary">Junior Secondary</option>
            <option value="senior_secondary">Senior Secondary</option>
          </select>
          <select value={statusFilter} onChange={e => setStatusFilter(e.target.value)} className={ui.inputBase} aria-label="Filter by status">
            <option value="all">Any status</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </select>
          <SegmentedControl
            label="View"
            value={viewMode}
            onChange={setViewMode}
            options={[
              { value: 'list', label: 'List', icon: List },
              { value: 'cards', label: 'Cards', icon: LayoutGrid },
            ]}
          />
        </div>
      </div>

      <div className="flex items-center justify-between -mt-2 px-1 text-sm text-gray-500 dark:text-gray-400">
        <span>
          {loading ? 'Loading…' : (
            <>
              <span className="font-semibold text-gray-800 dark:text-gray-200">{totalCount}</span>{' '}
              teacher{totalCount !== 1 ? 's' : ''}{filtersActive ? ' match' : ''}
            </>
          )}
        </span>
        {filtersActive && (
          <button onClick={clearFilters} className={ui.link}>Clear filters</button>
        )}
      </div>

      {loading && teachers.length === 0 ? (
        <LoadingState label="Loading teachers…" />
      ) : teachers.length === 0 ? (
        filtersActive ? (
          <EmptyState
            icon={Users}
            title="No teachers match"
            message="Try a different search or clear the filters."
            action={<button onClick={clearFilters} className={ui.btnSecondary}>Clear filters</button>}
          />
        ) : (
          <EmptyState
            icon={Users}
            title="No teachers yet"
            message="Add your first teacher, or upload a list of them."
            action={
              <button onClick={() => navigate('/admin/teachers/add')} className={ui.btnPrimary}>
                <Plus size={16} /> Add teacher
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
                  {['Teacher', 'Contact', 'Level', 'Qualification', 'Status', ''].map(h => (
                    <th key={h} className={ui.th}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {teachers.map(teacher => (
                  <tr key={teacher.id} className={ui.row}>
                    <td className={ui.td}>
                      <button onClick={() => setSelectedTeacher(teacher)} className="flex items-center gap-3 text-left group">
                        <Avatar name={fullName(teacher)} photo={teacher.photo} />
                        <div>
                          <p className="font-semibold text-gray-900 dark:text-gray-100 group-hover:text-primary-600">{fullName(teacher)}</p>
                          <p className="text-xs text-gray-400 mt-0.5">{staffLabel(teacher)}</p>
                        </div>
                      </button>
                    </td>
                    <td className={ui.td}>
                      <p className="text-gray-700 dark:text-gray-200">{teacher.phone_number || '—'}</p>
                      <p className="text-xs text-gray-400 mt-0.5">{teacher.user?.email || 'No email'}</p>
                    </td>
                    <td className={ui.td}>
                      {teacher.level ? <Tag>{levelLabel(teacher.level)}</Tag> : <span className="text-gray-400">Not assigned</span>}
                    </td>
                    <td className={`${ui.td} text-gray-700 dark:text-gray-200`}>{teacher.qualification || <span className="text-gray-400">—</span>}</td>
                    <td className={ui.td}><StatusPill active={teacher.is_active} /></td>
                    <td className="px-3 py-3.5"><div className="flex justify-end">{rowActions(teacher)}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className={`grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 ${loading ? 'opacity-60' : ''} transition-opacity`}>
          {teachers.map(teacher => (
            <div key={teacher.id} className={`${ui.card} flex flex-col hover:shadow-md transition-shadow`}>
              <button
                onClick={() => setSelectedTeacher(teacher)}
                className="text-left p-5 pb-4 flex-1 rounded-t-2xl hover:bg-gray-50/60 dark:hover:bg-gray-700/30 transition-colors"
              >
                <div className="flex items-start justify-between gap-3 mb-4">
                  <div className="flex items-center gap-3 min-w-0">
                    <Avatar name={fullName(teacher)} photo={teacher.photo} size="md" />
                    <div className="min-w-0">
                      <h3 className="font-bold text-gray-900 dark:text-gray-100 truncate">{fullName(teacher)}</h3>
                      <p className="text-xs text-gray-400">{staffLabel(teacher)}</p>
                    </div>
                  </div>
                  <StatusPill active={teacher.is_active} />
                </div>
                <div className="space-y-2 text-sm text-gray-600 dark:text-gray-300">
                  <p className="flex items-center gap-2"><BookOpen size={15} className="text-gray-400" />{levelLabel(teacher.level)}</p>
                  <p className="flex items-center gap-2"><Phone size={15} className="text-gray-400" />{teacher.phone_number || 'No phone'}</p>
                  <p className="flex items-center gap-2"><Award size={15} className="text-gray-400" />{teacher.qualification || 'No qualification recorded'}</p>
                  <p className="flex items-center gap-2"><Calendar size={15} className="text-gray-400" />Hired {hiredOn(teacher)}</p>
                </div>
              </button>
              <div className="flex items-center justify-between px-3 py-2 border-t border-gray-100 dark:border-gray-700">
                <button
                  onClick={() => setTeacherToEdit(teacher)}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-sm font-semibold text-primary-600 hover:bg-primary-50 dark:hover:bg-primary-500/10"
                >
                  <Edit3 size={15} /> Edit
                </button>
                <button onClick={() => setTeacherToDelete(teacher)} className={ui.iconBtnDanger} title="Delete teacher" aria-label="Delete teacher">
                  <Trash2 size={16} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <Pagination page={currentPage} pageSize={PAGE_SIZE} total={totalCount} onPage={setCurrentPage} noun="teachers" />

      {/* Delete */}
      {teacherToDelete && (
        <Modal
          title={`Delete ${fullName(teacherToDelete)}?`}
          subtitle="This cannot be undone."
          onClose={() => !deleting && setTeacherToDelete(null)}
          width="max-w-md"
          footer={
            <>
              <button onClick={() => setTeacherToDelete(null)} disabled={deleting} className={ui.btnSecondary}>Cancel</button>
              <button onClick={deactivateInstead} disabled={deleting} className={ui.btnSecondary}>Deactivate instead</button>
              <button onClick={confirmDelete} disabled={deleting} className={ui.btnDanger}>
                {deleting ? 'Working…' : 'Delete permanently'}
              </button>
            </>
          }
        >
          {/* What is actually destroyed. A school deleted a teacher believing
              it removed a duplicate row from the list, and lost her record. */}
          <div className="text-sm text-gray-600 dark:text-gray-300 space-y-3">
            <p>Deleting also removes, permanently:</p>
            <ul className="list-disc pl-5 space-y-0.5">
              <li>their class and section assignments</li>
              <li>their lessons</li>
              <li>their timetable entries</li>
            </ul>
            <p>
              Their sign-in account is kept, so you can add them back later with the same email address, but the
              items above would have to be set up again.
            </p>
            <div className="rounded-xl bg-primary-50 dark:bg-primary-500/10 px-4 py-3 text-primary-800 dark:text-primary-200">
              To stop them appearing among active staff while keeping all of it, deactivate them instead.
            </div>
          </div>
        </Modal>
      )}

      {/* Profile */}
      {selectedTeacher && (
        <Modal
          title="Teacher profile"
          onClose={() => setSelectedTeacher(null)}
          footer={
            <>
              <button onClick={() => setSelectedTeacher(null)} className={ui.btnSecondary}>Close</button>
              <button
                onClick={() => {
                  setTeacherToEdit(selectedTeacher);
                  setSelectedTeacher(null);
                }}
                className={ui.btnPrimary}
              >
                <Edit3 size={15} /> Edit profile
              </button>
            </>
          }
        >
          <div className="flex items-center gap-4 mb-6">
            <Avatar name={fullName(selectedTeacher)} photo={selectedTeacher.photo} size="lg" />
            <div className="min-w-0">
              <h3 className="text-xl font-bold text-gray-900 dark:text-gray-100">{fullName(selectedTeacher)}</h3>
              <p className="text-sm text-gray-500 dark:text-gray-400">{staffLabel(selectedTeacher)}</p>
              <div className="flex gap-2 mt-2 flex-wrap">
                {selectedTeacher.level && <Tag>{levelLabel(selectedTeacher.level)}</Tag>}
                <StatusPill active={selectedTeacher.is_active} />
              </div>
            </div>
          </div>

          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-4">
            {[
              { label: 'Email', value: selectedTeacher.user?.email, icon: Mail },
              { label: 'Phone', value: selectedTeacher.phone_number, icon: Phone },
              { label: 'Qualification', value: selectedTeacher.qualification, icon: Award },
              { label: 'Specialisation', value: selectedTeacher.specialization, icon: BookOpen },
              { label: 'Hired', value: selectedTeacher.hire_date ? hiredOn(selectedTeacher) : null, icon: Calendar },
              { label: 'Username', value: selectedTeacher.user?.username, icon: Users },
            ].map(f => (
              <div key={f.label}>
                <dt className={ui.label}>{f.label}</dt>
                <dd className="text-sm text-gray-800 dark:text-gray-100 break-words">{f.value || <span className="text-gray-400">Not provided</span>}</dd>
              </div>
            ))}
            <div className="sm:col-span-2">
              <dt className={ui.label}>Address</dt>
              <dd className="text-sm text-gray-800 dark:text-gray-100">{selectedTeacher.address || <span className="text-gray-400">Not provided</span>}</dd>
            </div>
          </dl>

          {selectedTeacher.assigned_subjects && selectedTeacher.assigned_subjects.length > 0 && (
            <div className="mt-6">
              <p className={ui.label}>Subjects</p>
              <div className="flex flex-wrap gap-2">
                {selectedTeacher.assigned_subjects.map((subject: any, idx: number) => (
                  <Tag key={subject.id ?? idx}>{subject.name}</Tag>
                ))}
              </div>
            </div>
          )}
        </Modal>
      )}

      {/* Edit */}
      {teacherToEdit && (
        <Modal title={`Edit ${fullName(teacherToEdit)}`} onClose={() => setTeacherToEdit(null)}>
          <EditTeacherForm
            teacher={teacherToEdit}
            onSave={handleUpdateTeacher}
            onCancel={() => setTeacherToEdit(null)}
            themeClasses={{
              textPrimary: 'text-gray-900',
              textSecondary: 'text-gray-600',
              inputBg: 'bg-white border-gray-200',
              inputFocus: 'focus:ring-primary-500/40 focus:border-primary-500',
              btnPrimary: 'bg-primary-600 hover:bg-primary-700 text-white',
              btnSecondary: 'bg-gray-100 hover:bg-gray-200 text-gray-700',
            }}
            isDark={false}
          />
        </Modal>
      )}
    </Page>
  );
};

export default TeacherList;
