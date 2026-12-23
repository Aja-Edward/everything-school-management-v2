import { useCallback, useEffect, useRef, useState } from 'react';
import { Ban, Banknote, CheckCircle, Loader2, Printer, Search } from 'lucide-react';
import { toast } from 'react-toastify';
import { EmptyState, Modal, Page, PageHeader, Pagination, ui } from '@/components/ui/page';
import { formatCurrency } from '@/services/BillingService';
import {
  ManualPaymentMethod,
  ManualPaymentReceipt,
  OwedFee,
  PaymentService,
  RecordedPayment,
  StudentFeeService,
} from '@/services/FeeManagementService';

const PAGE_SIZE = 20;

const formatDate = (value: string) =>
  new Date(value).toLocaleDateString('en-NG', { year: 'numeric', month: 'short', day: 'numeric' });

// Today where the user is, as a date input wants it.
const today = () => {
  const now = new Date();
  const two = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
};

// crypto.randomUUID only exists on https and localhost, not on a school
// station reached by its network address.
const newRequestId = () => {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
};

// The server says why in `error`, in `detail`, or per field.
const reason = (err: any, fallback: string): string => {
  const data = err?.response?.data;
  if (data?.error || data?.detail) return data.error || data.detail;
  if (data && typeof data === 'object') {
    const first = Object.values(data)[0];
    if (first) return String(Array.isArray(first) ? first[0] : first);
  }
  return fallback;
};

const escapeHtml = (value: string) =>
  value.replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);

const printReceipt = (receipt: ManualPaymentReceipt) => {
  const page = window.open('', '_blank', 'width=640,height=800');
  if (!page) {
    toast.error('Allow pop-ups for this site to print the receipt.');
    return;
  }
  const row = (label: string, value: string) =>
    `<tr><td>${label}</td><td style="text-align:right">${escapeHtml(value)}</td></tr>`;
  page.document.write(`<!doctype html><title>Receipt ${escapeHtml(receipt.receipt_number)}</title>
    <style>body{font-family:system-ui,sans-serif;margin:40px;color:#111}table{width:100%;border-collapse:collapse}
    td{padding:8px 0;border-bottom:1px solid #ddd}h1{font-size:20px;margin:0}p{margin:4px 0 24px;color:#444}</style>
    <h1>${escapeHtml(receipt.school)}</h1><p>Payment receipt ${escapeHtml(receipt.receipt_number)}</p>
    ${receipt.cancelled_at ? `<div style="border:2px solid #b91c1c;color:#b91c1c;padding:12px;margin-bottom:16px">
      <b style="font-size:20px">CANCELLED</b><br>Cancelled on ${formatDate(receipt.cancelled_at)}. This is not proof of payment.</div>` : ''}
    <table>
    ${row('Student', receipt.student)}
    ${row('Term', `${receipt.term}, ${receipt.academic_session}`)}
    ${row('For', receipt.lines.map(l => l.name).join(', '))}
    ${row('Paid on', formatDate(receipt.paid_at))}
    ${row('Paid by', receipt.method)}
    ${receipt.recorded_by ? row('Received by', receipt.recorded_by) : ''}
    ${row(receipt.cancelled_at ? 'Amount (cancelled)' : 'Amount paid', formatCurrency(receipt.total))}
    ${row('Still owed on this fee', formatCurrency(receipt.balance))}
    </table>`);
  page.document.close();
  page.focus();
  page.print();
};

const RecordForm = ({ fee, onClose, onRecorded }: {
  fee: OwedFee;
  onClose: () => void;
  onRecorded: (receipt: ManualPaymentReceipt) => void;
}) => {
  const [amount, setAmount] = useState(fee.balance);
  const [method, setMethod] = useState<ManualPaymentMethod>('CASH');
  const [paidOn, setPaidOn] = useState(today());
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One id for this form: if the connection drops and it is sent again, the
  // server returns the first receipt instead of taking the money twice.
  const requestId = useRef(newRequestId());

  const value = Number(amount);
  const tooMuch = value > Number(fee.balance);
  const left = Number(fee.balance) - value;

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      onRecorded(await PaymentService.record({
        student_fee_id: fee.id,
        amount,
        payment_method: method,
        paid_on: paidOn,
        note: note.trim(),
        request_id: requestId.current,
      }));
    } catch (err) {
      setError(reason(err, 'Could not record the payment. Check the connection and try again.'));
      setSaving(false);
    }
  };

  return (
    <Modal
      title="Record a payment"
      subtitle={`${fee.student_name} · ${fee.fee_name}, ${fee.term_display} ${fee.academic_session_name}`}
      onClose={() => { if (!saving) onClose(); }}
      width="max-w-lg"
      footer={
        <>
          <button type="button" onClick={onClose} disabled={saving} className={ui.btnSecondary}>Cancel</button>
          <button type="submit" form="record-payment" disabled={saving || tooMuch || !(value > 0)} className={ui.btnPrimary}>
            {saving && <Loader2 size={14} className="animate-spin" />}
            Record {value > 0 ? formatCurrency(value) : 'payment'}
          </button>
        </>
      }
    >
      <form id="record-payment" onSubmit={save} className="space-y-4">
        <label className="block">
          <span className={ui.label}>Amount received (₦)</span>
          <input
            type="number" min="0.01" step="0.01" required autoFocus
            value={amount} onChange={e => setAmount(e.target.value)} className={ui.input}
          />
          <span className={`block mt-1.5 text-sm ${tooMuch ? 'text-red-600' : 'text-gray-500 dark:text-gray-400'}`}>
            {tooMuch
              ? `Only ${formatCurrency(fee.balance)} is owed on this fee.`
              : value > 0 && left > 0
                ? `Part payment. ${formatCurrency(left)} will still be owed.`
                : `${formatCurrency(fee.balance)} is owed on this fee.`}
          </span>
        </label>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <label className="block">
            <span className={ui.label}>How it was paid</span>
            <select value={method} onChange={e => setMethod(e.target.value as ManualPaymentMethod)} className={ui.input}>
              <option value="CASH">Cash</option>
              <option value="BANK_TRANSFER">Bank transfer</option>
            </select>
          </label>
          <label className="block">
            <span className={ui.label}>Date received</span>
            <input type="date" required max={today()} value={paidOn} onChange={e => setPaidOn(e.target.value)} className={ui.input} />
          </label>
        </div>
        <label className="block">
          <span className={ui.label}>Note (optional)</span>
          <input
            maxLength={500} value={note} onChange={e => setNote(e.target.value)} className={ui.input}
            placeholder={method === 'CASH' ? 'Who brought it' : 'Bank, sender or teller number'}
          />
          <span className="block mt-1.5 text-sm text-gray-500 dark:text-gray-400">Parents don't see this note.</span>
        </label>
        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      </form>
    </Modal>
  );
};

const CancelForm = ({ payment, onClose, onCancelled }: {
  payment: RecordedPayment;
  onClose: () => void;
  onCancelled: (receipt: ManualPaymentReceipt) => void;
}) => {
  const [why, setWhy] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      onCancelled(await PaymentService.cancel(payment.id, why.trim()));
    } catch (err) {
      setError(reason(err, 'Could not cancel the payment. Check the connection and try again.'));
      setSaving(false);
    }
  };

  return (
    <Modal
      title="Cancel this payment?"
      subtitle={`Receipt ${payment.receipt_number}`}
      onClose={() => { if (!saving) onClose(); }}
      width="max-w-lg"
      footer={
        <>
          <button type="button" onClick={onClose} disabled={saving} className={ui.btnSecondary}>Keep payment</button>
          <button type="submit" form="cancel-payment" disabled={saving || !why.trim()} className={ui.btnDanger}>
            {saving && <Loader2 size={14} className="animate-spin" />}
            Cancel {formatCurrency(payment.amount)} payment
          </button>
        </>
      }
    >
      <form id="cancel-payment" onSubmit={save} className="space-y-4">
        <p className="text-sm text-gray-700 dark:text-gray-200">
          {payment.student_name} will owe {formatCurrency(payment.amount)} more for {payment.fee_name}, and
          the parent will see this receipt marked as cancelled. This can't be undone.
        </p>
        <label className="block">
          <span className={ui.label}>Reason</span>
          <input
            required autoFocus maxLength={500} value={why} onChange={e => setWhy(e.target.value)}
            className={ui.input} placeholder="Such as wrong student or wrong amount"
          />
          <span className="block mt-1.5 text-sm text-gray-500 dark:text-gray-400">
            Kept with your name. Parents don't see the reason.
          </span>
        </label>
        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      </form>
    </Modal>
  );
};

const FeePayments = () => {
  const [typed, setTyped] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [fees, setFees] = useState<OwedFee[] | null>(null);
  const [total, setTotal] = useState(0);
  const [recorded, setRecorded] = useState<RecordedPayment[]>([]);
  const [recordedPage, setRecordedPage] = useState(1);
  const [recordedTotal, setRecordedTotal] = useState(0);
  const [problem, setProblem] = useState<string | null>(null);
  const [recording, setRecording] = useState<OwedFee | null>(null);
  const [cancelling, setCancelling] = useState<RecordedPayment | null>(null);
  const [receipt, setReceipt] = useState<ManualPaymentReceipt | null>(null);
  const [justRecorded, setJustRecorded] = useState(false);
  const latest = useRef(0);

  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(typed.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [typed]);

  const loadFees = useCallback(async () => {
    // A slow answer to an earlier search must not replace a later one.
    const request = ++latest.current;
    try {
      const data = await StudentFeeService.list({
        owing: true, search: search || undefined, page, page_size: PAGE_SIZE, ordering: 'due_date',
      });
      if (request !== latest.current) return;
      setFees(data.results);
      setTotal(data.count);
    } catch (err) {
      if (request !== latest.current) return;
      setFees([]);
      setTotal(0);
      toast.error(reason(err, 'Could not load the unpaid fees.'));
    }
  }, [search, page]);

  const loadRecorded = useCallback(async () => {
    try {
      const data = await PaymentService.recorded({ page: recordedPage, page_size: PAGE_SIZE });
      setRecorded(data.results);
      setRecordedTotal(data.count);
    } catch (err: any) {
      if (err?.response?.status === 403) {
        setProblem("Recording payments needs finance access. The school's owner can give it to you under Settings → Roles & Permissions.");
      } else {
        toast.error(reason(err, 'Could not load the recorded payments.'));
      }
    }
  }, [recordedPage]);

  useEffect(() => { loadFees(); }, [loadFees]);
  useEffect(() => { loadRecorded(); }, [loadRecorded]);

  const done = (paid: ManualPaymentReceipt) => {
    setRecording(null);
    setJustRecorded(true);
    setReceipt(paid);
    // Paying off the only fee on the last page would leave that page empty.
    if (fees?.length === 1 && page > 1) setPage(page - 1);
    else loadFees();
    if (recordedPage === 1) loadRecorded();
    else setRecordedPage(1);
  };

  const cancelled = (receiptNow: ManualPaymentReceipt) => {
    setCancelling(null);
    toast.success(`Receipt ${receiptNow.receipt_number} cancelled.`);
    loadFees();
    loadRecorded();
  };

  const openReceipt = async (payment: RecordedPayment) => {
    try {
      const found = await PaymentService.recordedReceipt(payment.id);
      setJustRecorded(false);
      setReceipt(found);
    } catch (err) {
      toast.error(reason(err, 'Could not load the receipt.'));
    }
  };

  const header = (
    <PageHeader
      eyebrow="Finance"
      title="Fee payments"
      description="Record school fees paid in cash or by bank transfer. Payments made online are added by themselves."
    />
  );

  if (problem) {
    return <Page>{header}<EmptyState icon={Banknote} title="You can't record payments" message={problem} /></Page>;
  }

  return (
    <>
    {/* The dialogs sit outside Page: its spacing would push their backdrop down. */}
    <Page>
      {header}

      <div className={`${ui.card} p-4`}>
        <div className="relative">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
          <input
            type="search" value={typed} onChange={e => setTyped(e.target.value)}
            aria-label="Find a student" placeholder="Find a student by name or registration number"
            className={`${ui.input} pl-9`}
          />
        </div>
      </div>

      {fees === null ? (
        <div className={`${ui.card} py-12 flex justify-center`}><Loader2 className="w-5 h-5 text-primary-600 animate-spin" /></div>
      ) : fees.length === 0 ? (
        <EmptyState
          icon={Banknote}
          title={search ? 'No unpaid fees match that search' : 'No unpaid fees'}
          message={search
            ? 'The student may have paid already, or has not been given a fee yet.'
            : 'Fees appear here once they are issued to students under Settings → Finance.'}
        />
      ) : (
        <ul className={`${ui.card} divide-y divide-gray-100 dark:divide-gray-700 overflow-hidden`}>
          {fees.map(fee => (
            <li key={fee.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 px-5 py-4">
              <div className="flex-1 min-w-[12rem]">
                <p className="text-sm font-bold text-gray-900 dark:text-gray-100">{fee.student_name}</p>
                <p className="mt-0.5 text-sm text-gray-500 dark:text-gray-400">
                  {[fee.registration_number, fee.student_class].filter(Boolean).join(' · ')}
                </p>
                <p className="text-sm text-gray-500 dark:text-gray-400">
                  {fee.fee_name}, {fee.term_display} {fee.academic_session_name}
                </p>
              </div>
              <div className="text-right">
                <p className="text-sm font-bold tabular-nums text-gray-900 dark:text-gray-100">{formatCurrency(fee.balance)} owed</p>
                <p className={`mt-0.5 text-xs ${fee.due_date < today() ? 'text-red-600' : 'text-gray-500 dark:text-gray-400'}`}>
                  Due {formatDate(fee.due_date)}
                </p>
                {Number(fee.amount_paid) > 0 && (
                  <p className="text-xs text-gray-500 dark:text-gray-400">{formatCurrency(fee.amount_paid)} paid so far</p>
                )}
              </div>
              <button onClick={() => setRecording(fee)} className={ui.btnPrimary}>Record payment</button>
            </li>
          ))}
        </ul>
      )}
      <Pagination page={page} pageSize={PAGE_SIZE} total={total} onPage={setPage} noun="unpaid fees" />

      {recorded.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-lg font-bold text-gray-900 dark:text-gray-100">Recorded by the school</h2>
          <div className={`${ui.card} overflow-x-auto`}>
            <table className="w-full text-sm text-gray-700 dark:text-gray-200">
              <thead className="border-b border-gray-100 dark:border-gray-700">
                <tr>
                  {['Receipt', 'Student', 'Amount', 'Received', 'Details'].map(h => <th key={h} className={ui.th}>{h}</th>)}
                  <th className={ui.th}><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {recorded.map(p => (
                  <tr key={p.id} className={ui.row}>
                    <td className={`${ui.td} whitespace-nowrap font-medium`}>
                      {p.receipt_number}
                      {p.cancelled_at && <span className="block text-xs font-bold text-red-600">Cancelled</span>}
                    </td>
                    <td className={ui.td}>
                      {p.student_name}
                      <span className="block text-xs text-gray-500 dark:text-gray-400">{p.fee_name}</span>
                    </td>
                    <td className={`${ui.td} whitespace-nowrap tabular-nums ${p.cancelled_at ? 'line-through text-gray-400' : ''}`}>{formatCurrency(p.amount)}</td>
                    <td className={`${ui.td} whitespace-nowrap`}>
                      {formatDate(p.paid_on ?? p.created_at)}
                      <span className="block text-xs text-gray-500 dark:text-gray-400">{p.payment_method_display}</span>
                    </td>
                    <td className={`${ui.td} min-w-[11rem]`}>
                      Entered by {p.recorded_by}
                      {p.note && <span className="block text-gray-500 dark:text-gray-400">{p.note}</span>}
                      {p.cancelled_at && (
                        <span className="block text-red-600">
                          Cancelled {formatDate(p.cancelled_at)} by {p.cancelled_by}: {p.cancel_reason}
                        </span>
                      )}
                    </td>
                    <td className={`${ui.td} text-right`}>
                      <button onClick={() => openReceipt(p)} className={ui.link}>Receipt</button>
                      {!p.cancelled_at && (
                        <button onClick={() => setCancelling(p)} className="block ml-auto mt-1.5 font-semibold text-red-600 hover:text-red-700">Cancel</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination page={recordedPage} pageSize={PAGE_SIZE} total={recordedTotal} onPage={setRecordedPage} noun="payments" />
        </section>
      )}
    </Page>

      {recording && <RecordForm fee={recording} onClose={() => setRecording(null)} onRecorded={done} />}

      {cancelling && <CancelForm payment={cancelling} onClose={() => setCancelling(null)} onCancelled={cancelled} />}

      {receipt && (
        <Modal
          title={receipt.cancelled_at
            ? <span className="flex items-center gap-2 text-red-600"><Ban size={18} /> Payment cancelled</span>
            : <span className="flex items-center gap-2"><CheckCircle size={18} className="text-emerald-600" /> {justRecorded ? 'Payment recorded' : 'Payment receipt'}</span>}
          subtitle={`Receipt ${receipt.receipt_number}`}
          onClose={() => setReceipt(null)}
          width="max-w-md"
          footer={
            <>
              <button onClick={() => printReceipt(receipt)} className={ui.btnSecondary}><Printer size={14} /> Print receipt</button>
              <button onClick={() => setReceipt(null)} className={ui.btnPrimary}>Done</button>
            </>
          }
        >
          <dl className="space-y-2.5 text-sm">
            {[
              ['Student', receipt.student],
              ['For', `${receipt.lines.map(l => l.name).join(', ')}, ${receipt.term} ${receipt.academic_session}`],
              ['Received', `${formatDate(receipt.paid_at)}, ${receipt.method}`],
              [receipt.cancelled_at ? 'Amount (cancelled)' : 'Amount paid', formatCurrency(receipt.total)],
              ...(receipt.cancelled_at ? [
                ['Cancelled', `${formatDate(receipt.cancelled_at)} by ${receipt.cancelled_by}`],
                ['Reason', receipt.cancel_reason ?? ''],
              ] : []),
              ['Still owed on this fee', formatCurrency(receipt.balance)],
            ].map(([label, text]) => (
              <div key={label} className="flex justify-between gap-4">
                <dt className="text-gray-500 dark:text-gray-400">{label}</dt>
                <dd className="text-right font-medium text-gray-900 dark:text-gray-100">{text}</dd>
              </div>
            ))}
          </dl>
        </Modal>
      )}
    </>
  );
};

export default FeePayments;
