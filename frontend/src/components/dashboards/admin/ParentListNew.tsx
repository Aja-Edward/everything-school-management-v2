import React, { useState, useEffect, useRef } from 'react';
import {
  Search, Plus, Edit, Trash2, Eye, Phone, MapPin, Users, GraduationCap, Power, PowerOff,
  LayoutGrid, List, Copy, Link2,
} from 'lucide-react';
import { toast } from 'react-toastify';
import ParentService, { Parent, CreateParentData, UpdateParentData } from '@/services/ParentService';
import api from '@/services/api';
import ParentViewModal from '@/components/dashboards/admin/ParentViewModal';
import ParentBulkUploadMenu from '@/components/dashboards/admin/ParentBulkUploadMenu';
import { usePermissions } from '@/hooks/usePermissions';
import {
  ui, Page, PageHeader, StatTile, StatusPill, Avatar, SegmentedControl,
  LoadingState, ErrorState, EmptyState, Pagination, Modal,
} from '@/components/ui/page';

const PAGE_SIZE = 20;

const parentName = (p: Parent) => `${p.user_first_name ?? ''} ${p.user_last_name ?? ''}`.trim() || 'Unnamed parent';
const parentEmail = (p: Parent) => (typeof p.user === 'string' ? p.user : '');
const childCount = (p: Parent) => `${p.students.length} ${p.students.length === 1 ? 'child' : 'children'}`;

// ---------------------------------------------------------------------------
// Main list component
// ---------------------------------------------------------------------------

const ParentListNew: React.FC = () => {
  const { isSectionAdmin } = usePermissions();
  const [parents, setParents] = useState<Parent[]>([]);
  const [selectedParent, setSelectedParent] = useState<Parent | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [showViewModal, setShowViewModal] = useState(false);
  const [modalMode, setModalMode] = useState<'edit' | 'create'>('create');
  const [searchTerm, setSearchTerm] = useState('');
  const [parentToDelete, setParentToDelete] = useState<Parent | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toggleLoading, setToggleLoading] = useState<number | null>(null);
  const [viewMode, setViewMode] = useState<'cards' | 'list'>('list');
  const [currentPage, setCurrentPage] = useState(1);
  const [totalCount, setTotalCount] = useState(0);
  const [counts, setCounts] = useState<{ total: number; active: number; children: number } | null>(null);

  // Shown once, right after a parent account is created.
  const [credentials, setCredentials] = useState<{ username: string; password: string } | null>(null);

  const [streamFilter, setStreamFilter] = useState('all');
  const [educationLevelFilter, setEducationLevelFilter] = useState('all');

  // Search and filters run on the server, over every parent: filtering in the
  // browser only ever looked at the 20 parents on the open page.
  const [debouncedSearch, setDebouncedSearch] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(searchTerm.trim()), 350);
    return () => clearTimeout(t);
  }, [searchTerm]);
  const reqSeq = useRef(0);
  const loadedOnce = useRef(false);

  const fetchParents = async (page = 1) => {
    const seq = ++reqSeq.current;
    try {
      setLoading(true);
      setError(null);
      const response: any = await api.get('/api/parents/', {
        page,
        page_size: PAGE_SIZE,
        ...(debouncedSearch && { search: debouncedSearch }),
        ...(educationLevelFilter !== 'all' && { education_level: educationLevelFilter }),
        ...(streamFilter !== 'all' && { stream: streamFilter }),
      });
      // A slower, older request (an earlier keystroke) must not overwrite this one.
      if (seq !== reqSeq.current) return;
      loadedOnce.current = true;

      const parentsArray = Array.isArray(response) ? response : Array.isArray(response.results) ? response.results : [];
      setTotalCount(response?.count ?? parentsArray.length);
      setParents(
        parentsArray.map((parent: any) => {
          const userData = parent.user && typeof parent.user === 'object' ? parent.user : {};
          return {
            ...parent,
            user: userData.email || parent.user || '',
            user_first_name: userData.first_name || parent.user_first_name || '',
            user_last_name: userData.last_name || parent.user_last_name || '',
            parent_contact: parent.parent_contact || '',
            parent_address: parent.parent_address || '',
            students: Array.isArray(parent.students) ? parent.students : [],
            is_active: Boolean(parent.is_active),
          };
        })
      );
      setCurrentPage(page);
    } catch (err) {
      if (seq !== reqSeq.current) return;
      console.error('Error fetching parents:', err);
      setError('Failed to load parents. Please try again.');
      setParents([]);
    } finally {
      if (seq === reqSeq.current) setLoading(false);
    }
  };

  // School-wide numbers for the tiles, whatever the filters say.
  const fetchCounts = async () => {
    try {
      const r: any = await api.get('/api/parents/statistics/');
      setCounts({
        total: r?.total_parents ?? 0,
        active: r?.active_parents ?? 0,
        children: r?.total_students_linked ?? 0,
      });
    } catch {
      setCounts(null);
    }
  };

  // First load, and page 1 again whenever the search or a filter changes.
  useEffect(() => { fetchParents(1); }, [debouncedSearch, educationLevelFilter, streamFilter]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { fetchCounts(); }, []);

  // ── Actions ────────────────────────────────────────────────────────────────

  const handleToggleStatus = async (parent: Parent) => {
    try {
      setToggleLoading(parent.id);
      if (parent.is_active) await ParentService.deactivateParent(parent.id);
      else await ParentService.activateParent(parent.id);
      setParents(prev => prev.map(p => (p.id === parent.id ? { ...p, is_active: !p.is_active } : p)));
      toast.success(`Parent ${parent.is_active ? 'deactivated' : 'activated'} successfully!`);
      fetchCounts();
    } catch (err: any) {
      toast.error(err.response?.data?.message || 'Failed to update parent status');
    } finally {
      setToggleLoading(null);
    }
  };

  const handleView = (parent: Parent) => {
    setSelectedParent(parent);
    setShowViewModal(true);
  };

  const handleEdit = (parent: Parent) => {
    setSelectedParent(parent);
    setModalMode('edit');
    setShowModal(true);
  };

  const handleCreate = () => {
    setSelectedParent(null);
    setModalMode('create');
    setShowModal(true);
  };

  const confirmDelete = async () => {
    if (!parentToDelete) return;
    try {
      setDeleting(true);
      await ParentService.deleteParent(parentToDelete.id);
      toast.success('Parent deleted successfully!');
      const newPage = parents.length - 1 === 0 && currentPage > 1 ? currentPage - 1 : currentPage;
      await fetchParents(newPage);
      fetchCounts();
    } catch (err: any) {
      toast.error(err.response?.data?.message || 'Failed to delete parent');
    } finally {
      setDeleting(false);
      setParentToDelete(null);
    }
  };

  const handleSave = async (formData: CreateParentData | UpdateParentData) => {
    try {
      if (modalMode === 'create') {
        const newParent = await ParentService.createParent(formData as CreateParentData);
        toast.success('Parent created successfully!');
        if (newParent.parent_username && newParent.parent_password) {
          setCredentials({ username: newParent.parent_username, password: newParent.parent_password });
        }
        await fetchParents(1);
      } else if (modalMode === 'edit' && selectedParent) {
        await ParentService.updateParent(selectedParent.id, formData as UpdateParentData);
        toast.success('Parent updated successfully!');
        await fetchParents(currentPage);
      }
      fetchCounts();
      setShowModal(false);
      setSelectedParent(null);
    } catch (err: any) {
      toast.error(err.response?.data?.message || 'Failed to save parent');
    }
  };

  const filtersActive = Boolean(searchTerm.trim()) || educationLevelFilter !== 'all' || streamFilter !== 'all';
  const clearFilters = () => {
    setSearchTerm('');
    setEducationLevelFilter('all');
    setStreamFilter('all');
  };

  // Only before the first list arrives; afterwards the search box must stay
  // on screen (and keep focus) while a new search loads.
  if (loading && !loadedOnce.current) return <LoadingState label="Loading parents…" />;
  if (error && parents.length === 0) {
    return <ErrorState title="Couldn't load parents" message={error} onRetry={() => fetchParents(currentPage)} />;
  }

  const toggleButton = (parent: Parent) => (
    <button
      onClick={() => handleToggleStatus(parent)}
      disabled={toggleLoading === parent.id}
      className={`${ui.iconBtn} disabled:opacity-50`}
      title={parent.is_active ? 'Deactivate' : 'Activate'}
      aria-label={parent.is_active ? 'Deactivate parent' : 'Activate parent'}
    >
      {toggleLoading === parent.id ? (
        <div className="w-4 h-4 border-2 border-gray-200 border-t-primary-600 rounded-full animate-spin" />
      ) : parent.is_active ? (
        <PowerOff size={16} />
      ) : (
        <Power size={16} />
      )}
    </button>
  );

  const rowActions = (parent: Parent) => (
    <div className="flex items-center gap-0.5">
      <button onClick={() => handleView(parent)} className={ui.iconBtn} title="View parent" aria-label="View parent">
        <Eye size={16} />
      </button>
      <button onClick={() => handleEdit(parent)} className={ui.iconBtn} title="Edit parent" aria-label="Edit parent">
        <Edit size={16} />
      </button>
      {toggleButton(parent)}
      <button onClick={() => setParentToDelete(parent)} className={ui.iconBtnDanger} title="Delete parent" aria-label="Delete parent">
        <Trash2 size={16} />
      </button>
    </div>
  );

  return (
    <Page>
      <PageHeader
        eyebrow="People"
        title="Parents"
        description="Manage parent accounts and link them to their children."
        actions={
          <>
            {/* Parent imports are whole-school only; the server refuses a section admin. */}
            {!isSectionAdmin() && <ParentBulkUploadMenu />}
            <button onClick={handleCreate} className={ui.btnPrimary}>
              <Plus size={18} /> Add parent
            </button>
          </>
        }
      />

      <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
        <StatTile label="Parents" value={counts?.total ?? '—'} note="on record" icon={Users} />
        <StatTile
          label="Active"
          value={counts?.active ?? '—'}
          note={counts ? `${Math.max(0, counts.total - counts.active)} inactive` : undefined}
          icon={Power}
        />
        <StatTile label="Children linked" value={counts?.children ?? '—'} note="to at least one parent" icon={GraduationCap} />
      </div>

      {/* Toolbar */}
      <div className={`${ui.card} p-3 flex flex-col lg:flex-row lg:items-center gap-3`}>
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" size={16} />
          <input
            type="text"
            placeholder="Search by parent name, email, phone or a child's name…"
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
            className={`${ui.input} pl-9`}
          />
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <select value={educationLevelFilter} onChange={e => setEducationLevelFilter(e.target.value)} className={ui.inputBase} aria-label="Filter by level">
            <option value="all">All levels</option>
            <option value="NURSERY">Nursery</option>
            <option value="PRIMARY">Primary</option>
            <option value="JUNIOR_SECONDARY">Junior Secondary</option>
            <option value="SENIOR_SECONDARY">Senior Secondary</option>
          </select>
          <select value={streamFilter} onChange={e => setStreamFilter(e.target.value)} className={ui.inputBase} aria-label="Filter by stream">
            <option value="all">All streams</option>
            <option value="Science">Science</option>
            <option value="Arts">Arts</option>
            <option value="Commercial">Commercial</option>
            <option value="Technical">Technical</option>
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
          <span className="font-semibold text-gray-800 dark:text-gray-200">{totalCount}</span>{' '}
          parent{totalCount !== 1 ? 's' : ''}{filtersActive ? ' match' : ''}
        </span>
        {filtersActive && <button onClick={clearFilters} className={ui.link}>Clear filters</button>}
      </div>

      {parents.length === 0 ? (
        filtersActive ? (
          <EmptyState
            icon={Users}
            title="No parents match"
            message="Try a different search or clear the filters."
            action={<button onClick={clearFilters} className={ui.btnSecondary}>Clear filters</button>}
          />
        ) : (
          <EmptyState
            icon={Users}
            title="No parents yet"
            message="Add your first parent and link them to their children."
            action={
              <button onClick={handleCreate} className={ui.btnPrimary}>
                <Plus size={16} /> Add parent
              </button>
            }
          />
        )
      ) : viewMode === 'cards' ? (
        <div className={`grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 ${loading ? 'opacity-60' : ''} transition-opacity`}>
          {parents.map(parent => (
            <div key={parent.id} className={`${ui.card} flex flex-col min-w-0 hover:shadow-md transition-shadow`}>
              <button
                onClick={() => handleView(parent)}
                className="text-left p-5 pb-4 flex-1 rounded-t-2xl hover:bg-gray-50/60 dark:hover:bg-gray-700/30 transition-colors"
              >
                <div className="flex items-start justify-between gap-3 mb-4">
                  <div className="flex items-center gap-3 min-w-0">
                    <Avatar name={parentName(parent)} size="md" />
                    <div className="min-w-0">
                      <h3 className="font-bold text-gray-900 dark:text-gray-100 truncate">{parentName(parent)}</h3>
                      <p className="text-xs text-gray-400 truncate">{parentEmail(parent) || 'No email'}</p>
                    </div>
                  </div>
                  <StatusPill active={parent.is_active} />
                </div>
                <div className="space-y-2 text-sm text-gray-600 dark:text-gray-300">
                  {parent.parent_contact && (
                    <p className="flex items-center gap-2"><Phone size={15} className="text-gray-400 flex-shrink-0" /><span className="truncate">{parent.parent_contact}</span></p>
                  )}
                  {parent.parent_address && (
                    <p className="flex items-center gap-2"><MapPin size={15} className="text-gray-400 flex-shrink-0" /><span className="truncate">{parent.parent_address}</span></p>
                  )}
                </div>
                <div className="mt-4">
                  <p className={ui.label}>{childCount(parent)}</p>
                  {parent.students.length > 0 ? (
                    <div className="space-y-1">
                      {parent.students.map(child => (
                        <div key={child.id} className="flex items-center gap-2 text-sm">
                          <GraduationCap size={13} className="text-primary-500 flex-shrink-0" />
                          <span className="text-gray-700 dark:text-gray-200 truncate flex-1">{child.full_name}</span>
                          <span className="text-xs text-gray-400 flex-shrink-0">
                            {child.education_level_display || child.education_level}
                            {child.stream_name && ` · ${child.stream_name}`}
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-sm text-amber-600">No children linked yet</p>
                  )}
                </div>
              </button>
              <div className="flex items-center justify-between px-3 py-2 border-t border-gray-100 dark:border-gray-700">
                <button
                  onClick={() => handleEdit(parent)}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-sm font-semibold text-primary-600 hover:bg-primary-50 dark:hover:bg-primary-500/10"
                >
                  <Edit size={15} /> Edit
                </button>
                <div className="flex items-center gap-0.5">
                  {toggleButton(parent)}
                  <button onClick={() => setParentToDelete(parent)} className={ui.iconBtnDanger} title="Delete parent" aria-label="Delete parent">
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className={`${ui.card} overflow-hidden ${loading ? 'opacity-60' : ''} transition-opacity`}>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-100 dark:border-gray-700">
                  {['Parent', 'Contact', 'Children', 'Level / stream', 'Status', ''].map(h => (
                    <th key={h} className={ui.th}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {parents.map(parent => {
                  const streams = [...new Set(parent.students.map(c => c.stream_name).filter(Boolean))].join(', ');
                  const levels = [...new Set(parent.students.map(c => c.education_level_display).filter(Boolean))].join(', ');
                  return (
                    <tr key={parent.id} className={ui.row}>
                      <td className={ui.td}>
                        <button onClick={() => handleView(parent)} className="flex items-center gap-3 text-left group">
                          <Avatar name={parentName(parent)} />
                          <div className="min-w-0">
                            <p className="font-semibold text-gray-900 dark:text-gray-100 group-hover:text-primary-600">{parentName(parent)}</p>
                            <p className="text-xs text-gray-400 mt-0.5">{parentEmail(parent) || 'No email'}</p>
                          </div>
                        </button>
                      </td>
                      <td className={ui.td}>
                        <p className="text-gray-700 dark:text-gray-200">{parent.parent_contact || '—'}</p>
                        <p className="text-xs text-gray-400 mt-0.5 truncate max-w-[200px]">{parent.parent_address || 'No address'}</p>
                      </td>
                      <td className={ui.td}>
                        {parent.students.length > 0 ? (
                          <>
                            <p className="text-gray-700 dark:text-gray-200">{childCount(parent)}</p>
                            <p className="text-xs text-gray-400 mt-0.5 truncate max-w-[200px]">{parent.students.map(c => c.full_name).join(', ')}</p>
                          </>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-700">
                            None linked
                          </span>
                        )}
                      </td>
                      <td className={ui.td}>
                        <p className="text-gray-700 dark:text-gray-200">{levels || '—'}</p>
                        {streams && <p className="text-xs text-gray-400 mt-0.5">{streams}</p>}
                      </td>
                      <td className={ui.td}><StatusPill active={parent.is_active} /></td>
                      <td className="px-3 py-3.5"><div className="flex justify-end">{rowActions(parent)}</div></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <Pagination page={currentPage} pageSize={PAGE_SIZE} total={totalCount} onPage={p => fetchParents(p)} noun="parents" />

      {parentToDelete && (
        <Modal
          title={`Delete ${parentName(parentToDelete)}?`}
          subtitle="This cannot be undone."
          onClose={() => !deleting && setParentToDelete(null)}
          width="max-w-md"
          footer={
            <>
              <button onClick={() => setParentToDelete(null)} disabled={deleting} className={ui.btnSecondary}>Cancel</button>
              <button onClick={confirmDelete} disabled={deleting} className={ui.btnDanger}>
                {deleting ? 'Deleting…' : 'Delete permanently'}
              </button>
            </>
          }
        >
          <p className="text-sm text-gray-600 dark:text-gray-300">
            The parent's profile is removed and their children are unlinked from it. The children's own records
            are not affected. To keep the parent but stop them signing in, deactivate them instead.
          </p>
        </Modal>
      )}

      {showModal && (
        <ParentModal
          parent={selectedParent}
          mode={modalMode}
          onSave={handleSave}
          onClose={() => {
            setShowModal(false);
            setSelectedParent(null);
          }}
        />
      )}

      {showViewModal && selectedParent && (
        <ParentViewModal
          parent={selectedParent}
          onClose={() => {
            setShowViewModal(false);
            setSelectedParent(null);
          }}
          onEdit={() => {
            setShowViewModal(false);
            setModalMode('edit');
            setShowModal(true);
          }}
        />
      )}

      {credentials && (
        <Modal
          title="Parent account created"
          subtitle="Share these sign-in details with the parent."
          onClose={() => setCredentials(null)}
          width="max-w-md"
          footer={<button onClick={() => setCredentials(null)} className={ui.btnPrimary}>Done</button>}
        >
          <div className="space-y-3">
            {[
              { label: 'Username', value: credentials.username },
              { label: 'Password', value: credentials.password },
            ].map(c => (
              <div key={c.label}>
                <p className={ui.label}>{c.label}</p>
                <div className="flex items-center gap-2">
                  <span className="flex-1 font-mono text-sm bg-gray-50 dark:bg-gray-900 border border-gray-200 dark:border-gray-600 rounded-xl px-3 py-2">
                    {c.value}
                  </span>
                  <button
                    onClick={() => {
                      navigator.clipboard.writeText(c.value);
                      toast.success(`${c.label} copied`);
                    }}
                    className={ui.btnSecondary}
                  >
                    <Copy size={14} /> Copy
                  </button>
                </div>
              </div>
            ))}
            <p className="text-sm text-gray-500 dark:text-gray-400 pt-1">
              The password is shown only once. The parent should change it the first time they sign in.
            </p>
          </div>
        </Modal>
      )}
    </Page>
  );
};

// ---------------------------------------------------------------------------
// ParentModal — add and edit (viewing is ParentViewModal)
// ---------------------------------------------------------------------------

interface ParentModalProps {
  parent: Parent | null;
  mode: 'edit' | 'create';
  onSave: (data: CreateParentData | UpdateParentData) => void;
  onClose: () => void;
}

interface StudentOption {
  id: number;
  full_name: string;
  education_level_display?: string;
  student_class_display?: string;
  stream_name?: string;
}

const ParentModal: React.FC<ParentModalProps> = ({ parent, mode, onSave, onClose }) => {
  const [formData, setFormData] = useState({
    user_email: typeof parent?.user === 'string' ? parent.user : '',
    user_first_name: parent?.user_first_name || '',
    user_last_name: parent?.user_last_name || '',
    phone: parent?.parent_contact || '',
    address: parent?.parent_address || '',
    student_ids: parent?.students?.map(s => s.id) || [],
  });
  const [saving, setSaving] = useState(false);

  // Children already linked, so they stay visible (and can be unticked) even
  // when a search would not return them.
  const [linked, setLinked] = useState<StudentOption[]>(
    (parent?.students ?? []).map((s: any) => ({
      id: s.id,
      full_name: s.full_name,
      education_level_display: s.education_level_display,
      student_class_display: s.student_class_display,
      stream_name: s.stream_name,
    }))
  );
  const [results, setResults] = useState<StudentOption[]>([]);
  const [loadingStudents, setLoadingStudents] = useState(false);
  const [searchStudentTerm, setSearchStudentTerm] = useState('');

  // Search every student on the server. This used to load one page of
  // students and filter it here, so a child past the first 20 could not be
  // found to link.
  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(async () => {
      try {
        setLoadingStudents(true);
        const q = searchStudentTerm.trim();
        const response: any = await api.get('/api/students/students/', { page_size: 50, ...(q && { search: q }) });
        if (!cancelled) setResults(Array.isArray(response) ? response : response?.results ?? []);
      } catch (err: any) {
        if (!cancelled && err.response?.status !== 404) toast.error(`Failed to load students: ${err.message}`);
      } finally {
        if (!cancelled) setLoadingStudents(false);
      }
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [searchStudentTerm]);

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, value } = e.target;
    setFormData(prev => ({ ...prev, [name]: value }));
  };

  const handleStudentToggle = (student: StudentOption) => {
    setFormData(prev => ({
      ...prev,
      student_ids: prev.student_ids.includes(student.id)
        ? prev.student_ids.filter(s => s !== student.id)
        : [...prev.student_ids, student.id],
    }));
    setLinked(prev => (prev.some(s => s.id === student.id) ? prev : [...prev, student]));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await onSave(formData);
    } finally {
      setSaving(false);
    }
  };

  const selected = linked.filter(s => formData.student_ids.includes(s.id));
  const others = results.filter(s => !formData.student_ids.includes(s.id));

  const studentRow = (student: StudentOption) => {
    const on = formData.student_ids.includes(student.id);
    return (
      <label
        key={student.id}
        className={`flex items-center gap-3 px-3 py-2.5 cursor-pointer transition-colors hover:bg-gray-50 dark:hover:bg-gray-700/40 ${on ? 'bg-primary-50 dark:bg-primary-500/10' : ''}`}
      >
        <input
          type="checkbox"
          checked={on}
          onChange={() => handleStudentToggle(student)}
          className="h-4 w-4 rounded border-gray-300 text-primary-600 focus:ring-primary-500"
        />
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium text-gray-900 dark:text-gray-100 truncate">{student.full_name}</p>
          <p className="text-xs text-gray-400 truncate">
            {student.education_level_display ?? 'Unknown level'}
            {student.student_class_display && ` · ${student.student_class_display}`}
            {student.stream_name && ` · ${student.stream_name}`}
          </p>
        </div>
      </label>
    );
  };

  return (
    <Modal
      title={mode === 'create' ? 'Add parent' : `Edit ${`${parent?.user_first_name ?? ''} ${parent?.user_last_name ?? ''}`.trim() || 'parent'}`}
      subtitle="Fields marked * are required."
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} className="space-y-6">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className={ui.label}>First name *</label>
            <input type="text" name="user_first_name" value={formData.user_first_name} onChange={handleInputChange} required className={ui.input} />
          </div>
          <div>
            <label className={ui.label}>Last name *</label>
            <input type="text" name="user_last_name" value={formData.user_last_name} onChange={handleInputChange} required className={ui.input} />
          </div>
          <div>
            <label className={ui.label}>Email address *</label>
            <input
              type="email"
              name="user_email"
              value={typeof formData.user_email === 'string' ? formData.user_email : ''}
              onChange={handleInputChange}
              required
              className={ui.input}
            />
          </div>
          <div>
            <label className={ui.label}>Phone number</label>
            <input type="tel" name="phone" value={formData.phone} onChange={handleInputChange} className={ui.input} />
          </div>
          <div className="sm:col-span-2">
            <label className={ui.label}>Address</label>
            <input type="text" name="address" value={formData.address} onChange={handleInputChange} className={ui.input} />
          </div>
        </div>

        <section>
          <div className="flex items-center justify-between mb-1">
            <p className="text-sm font-bold text-gray-800 dark:text-gray-100 flex items-center gap-2">
              <Link2 size={15} className="text-primary-500" /> Link children
            </p>
            {formData.student_ids.length > 0 && (
              <span className="text-xs font-semibold text-primary-600">{formData.student_ids.length} linked</span>
            )}
          </div>
          <p className="text-xs text-gray-400 mb-3">Optional. You can link children now or later.</p>

          <div className="relative mb-2">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" size={15} />
            <input
              type="text"
              placeholder="Search students by name or registration number…"
              value={searchStudentTerm}
              onChange={e => setSearchStudentTerm(e.target.value)}
              className={`${ui.input} pl-9`}
            />
          </div>

          <div className="rounded-xl border border-gray-200 dark:border-gray-600 max-h-64 overflow-y-auto divide-y divide-gray-100 dark:divide-gray-700">
            {selected.map(studentRow)}
            {loadingStudents ? (
              <div className="flex justify-center py-6">
                <div className="w-6 h-6 border-2 border-gray-200 border-t-primary-600 rounded-full animate-spin" />
              </div>
            ) : others.length === 0 && selected.length === 0 ? (
              <p className="p-4 text-center text-sm text-gray-400">
                {searchStudentTerm ? 'No students match your search.' : 'No students available.'}
              </p>
            ) : (
              others.map(studentRow)
            )}
          </div>
        </section>

        <div className="flex justify-end gap-3 border-t border-gray-100 dark:border-gray-700 -mx-6 px-6 pt-4">
          <button type="button" onClick={onClose} className={ui.btnSecondary}>Cancel</button>
          <button type="submit" disabled={saving} className={ui.btnPrimary}>
            {saving ? 'Saving…' : mode === 'create' ? 'Create parent' : 'Save changes'}
          </button>
        </div>
      </form>
    </Modal>
  );
};

export default ParentListNew;
