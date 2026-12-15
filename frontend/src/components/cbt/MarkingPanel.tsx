import React, { useCallback, useEffect, useState } from 'react';
import { ArrowLeft, CheckCircle2, EyeOff, Eye, Loader2, Send } from 'lucide-react';
import { toast } from 'react-toastify';
import CBTService, {
  CBTMarkingOverview, CBTObjectiveMarking, CBTPaper, CBTPushResults, CBTQuestionToMark, CBTResultTargets,
  CBTStudentScore, cbtProblems,
} from '@/services/CBTService';
import SafeHtml from './student/SafeHtml';
import { toggleKey } from './student/QuestionView';

interface Props {
  paper: CBTPaper;
  onPaperChanged: (paper: CBTPaper) => void;
}

const card = 'rounded-xl border border-slate-200 p-4 dark:border-slate-700';
const button = 'rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800';
const primary = 'flex items-center gap-1.5 rounded-lg bg-primary-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-primary-700 disabled:opacity-50';
const input = 'rounded-lg border border-slate-300 px-2 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-800 dark:text-white';

/** Marking one typed question across every student who answered it. */
const TextMarking: React.FC<{ paperId: number; questionId: number; onBack: () => void; onSaved: (o: CBTMarkingOverview) => void }> = ({
  paperId, questionId, onBack, onSaved,
}) => {
  const [data, setData] = useState<CBTQuestionToMark | null>(null);
  const [draft, setDraft] = useState<Record<number, string>>({});
  const [hideNames, setHideNames] = useState(true);
  const [saving, setSaving] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    CBTService.questionToMark(paperId, questionId)
      .then((result) => {
        setData(result);
        setDraft(Object.fromEntries(result.answers.map((a) => [a.attempt, a.marks_awarded ?? ''])));
      })
      .catch((e) => setError(cbtProblems(e)[0]));
  }, [paperId, questionId]);

  if (!data) {
    return error ? <p className="text-sm text-rose-700">{error}</p> : <Loader2 className="mx-auto h-6 w-6 animate-spin text-slate-400" />;
  }

  const save = async (attempt: number) => {
    setSaving(attempt);
    setError(null);
    const value = draft[attempt];
    try {
      const overview = await CBTService.saveMarks(paperId, [{ attempt, question: questionId, marks: value === '' ? null : Number(value) }]);
      setData((d) => d && {
        ...d,
        answers: d.answers.map((a) => (a.attempt === attempt ? { ...a, marks_awarded: value === '' ? null : value } : a)),
      });
      onSaved(overview);
    } catch (e) {
      setError(cbtProblems(e)[0]);
    } finally {
      setSaving(null);
    }
  };

  const marked = data.answers.filter((a) => a.marks_awarded !== null).length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button type="button" onClick={onBack} className="flex items-center gap-1.5 text-sm text-slate-600 hover:text-slate-900 dark:text-slate-300">
          <ArrowLeft className="h-4 w-4" /> Marking overview
        </button>
        <div className="flex items-center gap-3 text-sm">
          <span className="text-slate-600 dark:text-slate-300">{marked} of {data.answers.length} marked</span>
          <button type="button" onClick={() => setHideNames((h) => !h)} className={`${button} flex items-center gap-1.5`}>
            {hideNames ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />} {hideNames ? 'Show names' : 'Hide names'}
          </button>
        </div>
      </div>

      <div className={card}>
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Question {data.question.number} · out of {Number(data.question.marks)}</p>
        <SafeHtml html={data.question.content} className="cbt-content mt-1 text-slate-900 dark:text-slate-100" />
        {data.question.audio?.url && (
          <div className="mt-2">
            <p className="text-xs text-slate-500">Sound clip{data.question.audio.title ? `: ${data.question.audio.title}` : ''}</p>
            <audio controls preload="none" src={data.question.audio.url} className="mt-1 h-8 w-full max-w-md" />
          </div>
        )}
        {data.question.parts?.map((part, i) => (
          <div key={i} className="mt-1 flex gap-2 text-sm"><span className="font-semibold">({String.fromCharCode(97 + i)})</span><SafeHtml html={part.question} className="cbt-content" /></div>
        ))}
        {data.question.marking_guide && (
          <div className="mt-3 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-900 dark:bg-emerald-900/30 dark:text-emerald-200">
            <p className="font-semibold">Marking guide</p>
            <p className="whitespace-pre-wrap">{data.question.marking_guide}</p>
          </div>
        )}
      </div>

      {error && <p className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700 dark:bg-rose-900/30 dark:text-rose-300">{error}</p>}
      {data.answers.length === 0 && <p className="text-sm text-slate-500">No student has written an answer to this question yet.</p>}

      <ol className="space-y-3">
        {data.answers.map((answer, index) => {
          const unchanged = (answer.marks_awarded ?? '') === (draft[answer.attempt] ?? '');
          return (
            <li key={answer.attempt} className={card}>
              <div className="mb-2 flex items-center justify-between gap-2 text-sm">
                <span className="font-medium text-slate-800 dark:text-slate-100">{hideNames ? `Script ${index + 1}` : answer.student}</span>
                {answer.marks_awarded !== null && (
                  <span className="flex items-center gap-1 text-xs text-emerald-700"><CheckCircle2 className="h-3.5 w-3.5" /> Marked{answer.marked_by ? ` by ${answer.marked_by}` : ''}</span>
                )}
              </div>
              <p className="whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-sm text-slate-900 dark:bg-slate-800 dark:text-slate-100">{answer.text_answer}</p>
              <div className="mt-3 flex items-center gap-2">
                <label className="text-sm text-slate-600 dark:text-slate-300" htmlFor={`marks-${answer.attempt}`}>Marks</label>
                <input id={`marks-${answer.attempt}`} type="number" min={0} max={Number(data.question.marks)} step="0.5"
                  value={draft[answer.attempt] ?? ''} onChange={(e) => setDraft((d) => ({ ...d, [answer.attempt]: e.target.value }))}
                  onKeyDown={(e) => { if (e.key === 'Enter' && !unchanged) void save(answer.attempt); }}
                  className={`${input} w-24`} />
                <span className="text-sm text-slate-500">/ {Number(data.question.marks)}</span>
                <button type="button" onClick={() => void save(answer.attempt)} disabled={unchanged || saving === answer.attempt} className={primary}>
                  {saving === answer.attempt && <Loader2 className="h-4 w-4 animate-spin" />} Save
                </button>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
};

const KIND_LABELS: Record<CBTObjectiveMarking['kind'], string> = {
  objective: 'Choose one',
  true_false: 'True or false',
  multiple: 'Choose all that apply',
  numeric: 'Number',
};

const plain = (html: string) => html.replace(/<[^>]*>/g, '').trim();

/** Correcting one objective question's answer, from its row in the overview. */
const AnswerKeyRow: React.FC<{ paperId: number; question: CBTObjectiveMarking; onChanged: (o: CBTMarkingOverview) => void }> = ({
  paperId, question, onChanged,
}) => {
  const [editing, setEditing] = useState(false);
  const [awardAll, setAwardAll] = useState(question.award_all);
  const [choice, setChoice] = useState(question.correct_option);
  const [number, setNumber] = useState(question.numeric_answer);
  const [margin, setMargin] = useState(question.tolerance === '0' ? '' : question.tolerance);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const percent = question.given_to ? Math.round((100 * question.correct) / question.given_to) : 0;
  const multiple = question.kind === 'multiple';
  const optionName = (option: { key: string; text: string }) =>
    question.kind === 'true_false' ? option.text : option.key;

  const apply = async () => {
    setBusy(true);
    try {
      const change = awardAll
        ? { award_all: true, reason }
        : question.kind === 'numeric'
          ? { numeric_answer: number, tolerance: margin.trim() || '0', reason }
          : { correct_option: multiple ? choice.split('').join(',') : choice, reason };
      const result = await CBTService.correctAnswerKey(paperId, question.id, change);
      toast.success(`Re-marked ${result.remarked_attempts} attempt${result.remarked_attempts === 1 ? '' : 's'}`);
      setEditing(false);
      onChanged(result.marking);
    } catch (e) {
      toast.error(cbtProblems(e)[0]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <li className="border-b border-slate-100 py-3 last:border-0 dark:border-slate-800">
      <div className="flex flex-wrap items-start gap-3">
        <span className="w-8 text-sm font-semibold text-slate-500">Q{question.number}</span>
        <div className="min-w-0 flex-1">
          <SafeHtml html={question.content} className="cbt-content line-clamp-2 text-sm text-slate-800 dark:text-slate-100" />
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs">
            {question.kind !== 'objective' && (
              <span className="rounded border border-slate-300 px-1.5 py-0.5 text-slate-600 dark:border-slate-600 dark:text-slate-300">
                {KIND_LABELS[question.kind]}{multiple && question.partial_credit ? ', part marks' : ''}
              </span>
            )}
            {question.kind === 'numeric' ? (
              <>
                <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-semibold text-emerald-800">Answer: {question.key}</span>
                {(question.common_answers ?? []).map((common) => (
                  <span key={common.answer} title={`${common.students} student${common.students === 1 ? '' : 's'} answered ${common.answer}`}
                    className={`rounded px-1.5 py-0.5 ${common.correct ? 'bg-emerald-50 text-emerald-800' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                    {common.answer} &times; {common.students}
                  </span>
                ))}
              </>
            ) : question.options.map((option) => {
              const correct = question.award_all || question.correct_option.includes(option.key);
              return (
                <span key={option.key} title={plain(option.text)}
                  className={`rounded px-1.5 py-0.5 ${correct ? 'bg-emerald-100 font-semibold text-emerald-800' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                  {optionName(option)}: {question.option_counts[option.key] ?? 0}
                </span>
              );
            })}
            {question.award_all && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-amber-800">Everyone gets the marks</span>}
          </div>
        </div>
        <span className={`w-14 text-right text-sm font-semibold ${percent < 30 ? 'text-rose-700' : 'text-slate-700 dark:text-slate-200'}`}
          title={`${question.correct} of ${question.given_to} fully right`}>{percent}%</span>
        <button type="button" onClick={() => setEditing((e) => !e)} className={button}>Change answer</button>
      </div>
      {editing && (
        <div className="ml-11 mt-3 flex flex-wrap items-end gap-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
          {!awardAll && (question.kind === 'objective' || question.kind === 'true_false') && (
            <label className="text-sm">
              <span className="block text-xs text-slate-500">Correct answer</span>
              <select value={choice} onChange={(e) => setChoice(e.target.value)} className={input}>
                {question.options.map((o) => (
                  <option key={o.key} value={o.key}>
                    {question.kind === 'true_false' ? o.text : `${o.key}: ${plain(o.text).slice(0, 40)}`}
                  </option>
                ))}
              </select>
            </label>
          )}
          {!awardAll && multiple && (
            <fieldset className="text-sm">
              <legend className="text-xs text-slate-500">Correct answers</legend>
              <div className="mt-1 flex flex-wrap gap-3">
                {question.options.map((o) => (
                  <label key={o.key} className="flex items-center gap-1" title={plain(o.text)}>
                    <input type="checkbox" checked={choice.includes(o.key)}
                      onChange={() => setChoice(toggleKey(choice, o.key))} />
                    {o.key}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          {!awardAll && question.kind === 'numeric' && (
            <>
              <label className="text-sm">
                <span className="block text-xs text-slate-500">Correct answer{question.unit ? ` (${question.unit})` : ''}</span>
                <input value={number} onChange={(e) => setNumber(e.target.value)} inputMode="decimal" maxLength={50} className={`${input} w-28`} />
              </label>
              <label className="text-sm">
                <span className="block text-xs text-slate-500">Allowed either side</span>
                <input value={margin} onChange={(e) => setMargin(e.target.value)} inputMode="decimal" placeholder="0" className={`${input} w-24`} />
              </label>
            </>
          )}
          <label className="flex items-center gap-1.5 self-center text-sm">
            <input type="checkbox" checked={awardAll} onChange={(e) => setAwardAll(e.target.checked)} />
            Give everyone the marks
          </label>
          <label className="min-w-[12rem] flex-1 text-sm">
            <span className="block text-xs text-slate-500">Reason (kept in the record)</span>
            <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} className={`${input} w-full`} />
          </label>
          <button type="button" onClick={() => void apply()} disabled={busy} className={primary}>
            {busy && <Loader2 className="h-4 w-4 animate-spin" />} Re-mark everyone
          </button>
        </div>
      )}
    </li>
  );
};

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : '');
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** Every finished attempt's score, so staff can see who got what without leaving the tab. */
const StudentScores: React.FC<{ rows: CBTStudentScore[] }> = ({ rows }) => {
  const [search, setSearch] = useState('');

  if (!rows.length) return null;

  const needle = search.trim().toLowerCase();
  const shown = needle ? rows.filter((row) => row.student.toLowerCase().includes(needle)) : rows;
  const retakes = rows.some((row) => !row.counts_for_results);
  const cell = 'px-2 py-1.5 text-right tabular-nums';

  return (
    <section className={card}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-slate-900 dark:text-white">Each student's score</h3>
          <p className="text-sm text-slate-500">Marks on this paper, before they are scaled to a score column.</p>
        </div>
        <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Find a student"
          aria-label="Find a student" className={`${input} w-44`} />
      </div>

      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[34rem] text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700">
              <th className="px-2 py-1.5 text-left font-medium">Student</th>
              <th className="px-2 py-1.5 text-left font-medium">Handed in</th>
              <th className="px-2 py-1.5 text-right font-medium">Objective</th>
              <th className="px-2 py-1.5 text-right font-medium">Typed</th>
              <th className="px-2 py-1.5 text-right font-medium">Total</th>
              <th className="px-2 py-1.5 text-right font-medium">%</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {shown.map((row) => (
              <tr key={row.attempt} className={row.counts_for_results ? '' : 'text-slate-400 dark:text-slate-500'}>
                <td className="px-2 py-1.5 text-slate-800 dark:text-slate-100">
                  {row.student}
                  {row.number > 1 && <span className="ml-1.5 text-xs text-slate-500">attempt {row.number}</span>}
                  {row.status === 'timed_out' && <span className="ml-1.5 text-xs text-amber-600">time ran out</span>}
                </td>
                <td className="px-2 py-1.5 text-left text-xs text-slate-500">{when(row.submitted_at)}</td>
                <td className={cell}>{row.objective === '' ? '—' : Number(row.objective)}</td>
                {/* A part-marked typed score reads as a zero the student earned, so hold it back. */}
                <td className={cell}>{row.text === '' || row.to_mark ? '—' : Number(row.text)}</td>
                <td className={`${cell} font-semibold text-slate-900 dark:text-white`}>
                  {row.total === null
                    ? <span className="font-normal text-xs text-amber-600">{row.to_mark} to mark</span>
                    : `${Number(row.total)} / ${Number(row.max)}`}
                </td>
                <td className={cell}>{row.percentage === null ? '' : `${row.percentage}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!shown.length && <p className="py-3 text-center text-sm text-slate-500">No student by that name sat this paper.</p>}
      </div>

      {retakes && (
        <p className="mt-2 text-xs text-slate-500">
          Greyed-out rows are earlier attempts. Only a student's last finished attempt is sent to results.
        </p>
      )}
    </section>
  );
};

const MarkingPanel: React.FC<Props> = ({ paper, onPaperChanged }) => {
  const [overview, setOverview] = useState<CBTMarkingOverview | null>(null);
  const [targets, setTargets] = useState<CBTResultTargets | null>(null);
  const [marking, setMarking] = useState<number | null>(null);
  const [session, setSession] = useState<string>(paper.result_exam_session ? String(paper.result_exam_session) : '');
  const [component, setComponent] = useState<string>(paper.result_component ? String(paper.result_component) : '');
  const [busy, setBusy] = useState(false);
  const [pushed, setPushed] = useState<CBTPushResults | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    CBTService.marking(paper.id).then(setOverview).catch((e) => setError(cbtProblems(e)[0]));
    CBTService.resultTargets(paper.id).then(setTargets).catch(() => setTargets(null));
  }, [paper.id]);

  useEffect(load, [load]);

  // Where the scores go unless staff choose otherwise: their saved choice,
  // else what the exam's type and term point to. The boxes start there.
  const savedSession = String(paper.result_exam_session ?? targets?.suggested_exam_session ?? '');
  const savedComponent = String(paper.result_component ?? targets?.suggested_component ?? '');
  useEffect(() => {
    if (!paper.result_exam_session && targets?.suggested_exam_session) setSession(String(targets.suggested_exam_session));
    if (!paper.result_component && targets?.suggested_component) setComponent(String(targets.suggested_component));
  }, [targets, paper.result_exam_session, paper.result_component]);

  if (marking !== null) {
    return <TextMarking paperId={paper.id} questionId={marking} onBack={() => { setMarking(null); load(); }} onSaved={setOverview} />;
  }
  if (!overview) {
    return error ? <p className="text-sm text-rose-700">{error}</p> : <Loader2 className="mx-auto mt-6 h-6 w-6 animate-spin text-slate-400" />;
  }

  const targetsChanged = session !== savedSession || component !== savedComponent;

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await work(); } catch (e) { setError(cbtProblems(e)[0]); } finally { setBusy(false); }
  };

  const saveTargets = () => run(async () => {
    const updated = await CBTService.updatePaper(paper.id, {
      result_exam_session: session ? Number(session) : null, result_component: component ? Number(component) : null,
    });
    onPaperChanged(updated);
    load();
    toast.success('Results destination saved');
  });

  const push = () => run(async () => {
    const result = await CBTService.pushResults(paper.id);
    setPushed(result);
    load();
  });

  const toggleAutoPush = () => run(async () => {
    onPaperChanged(await CBTService.updatePaper(paper.id, { auto_push_results: !paper.auto_push_results }));
    load();
  });

  const toggleRelease = () => run(async () => {
    onPaperChanged(await (paper.results_released_at ? CBTService.withholdResults(paper.id) : CBTService.releaseResults(paper.id)));
  });

  const chosenComponent = targets?.components.find((c) => String(c.id) === component);
  const suggestedComponent = targets?.components.find((c) => c.id === targets.suggested_component);
  // A column other than the one the exam's type fills: a Final Examination
  // sent to a CA column, say. Allowed, but worth a second look.
  const offType = chosenComponent && suggestedComponent && chosenComponent.id !== suggestedComponent.id;
  // Marking, not the release setting, is what holds a score back once staff have released it.
  const waitingOnMarking = overview.finished_attempts - overview.fully_marked;

  return (
    <div className="space-y-5">
      {error && <p className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700 dark:bg-rose-900/30 dark:text-rose-300">{error}</p>}

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ['Finished', overview.finished_attempts],
          ['Still writing', overview.in_progress],
          ['Fully marked', overview.fully_marked],
          ['Answers to mark', overview.still_to_mark],
        ].map(([label, value]) => (
          <div key={label} className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800">
            <p className="text-xs text-slate-500">{label}</p>
            <p className="text-2xl font-bold text-slate-900 dark:text-white">{value}</p>
          </div>
        ))}
      </div>

      <StudentScores rows={overview.students} />

      {overview.text.length > 0 && (
        <section className={card}>
          <h3 className="text-base font-semibold text-slate-900 dark:text-white">Typed answers</h3>
          <p className="text-sm text-slate-500">Marked by teachers, one question at a time. A blank answer scores 0 and needs no marking.</p>
          <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
            {overview.text.map((q) => (
              <li key={q.id} className="flex items-center gap-3 py-2.5">
                <span className="w-8 text-sm font-semibold text-slate-500">Q{q.number}</span>
                <SafeHtml html={q.content} className="cbt-content line-clamp-1 min-w-0 flex-1 text-sm text-slate-800 dark:text-slate-100" />
                <span className="text-sm text-slate-600 dark:text-slate-300">{q.marked} / {q.answers} marked</span>
                <button type="button" onClick={() => setMarking(q.id)} className={q.marked < q.answers ? primary : button}>
                  {q.marked < q.answers ? 'Mark' : 'Review'}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {overview.objective.length > 0 && (
        <section className={card}>
          <h3 className="text-base font-semibold text-slate-900 dark:text-white">Objective questions</h3>
          <p className="text-sm text-slate-500">
            Marked automatically. The counts show how many students chose each option, or for a number question the
            answers given most often. A question most students got wrong may have the wrong answer key: correcting it
            re-marks everyone.
          </p>
          <ul className="mt-2">
            {overview.objective.map((q) => <AnswerKeyRow key={q.id} paperId={paper.id} question={q} onChanged={setOverview} />)}
          </ul>
        </section>
      )}

      <section className={card}>
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">Send scores to results</h3>
        {targets && !targets.supported ? (
          <p className="text-sm text-slate-500">This exam's class level isn't set up for results.</p>
        ) : (
          <>
            <p className="text-sm text-slate-500">
              Each student's score is scaled to the score column's maximum and written to their draft result for this subject.
              Results already approved are left alone.
            </p>
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <label className="text-sm">
                <span className="block text-xs text-slate-500">Exam session</span>
                <select value={session} onChange={(e) => setSession(e.target.value)} className={`${input} min-w-[12rem]`}>
                  <option value="">Choose...</option>
                  {targets?.exam_sessions.map((s) => <option key={s.id} value={s.id}>{s.name} ({[s.term, s.academic_session].filter(Boolean).join(', ')})</option>)}
                </select>
              </label>
              <label className="text-sm">
                <span className="block text-xs text-slate-500">Score column{targets?.education_level ? ` (${targets.education_level})` : ''}</span>
                <select value={component} onChange={(e) => setComponent(e.target.value)} className={`${input} min-w-[10rem]`}>
                  <option value="">Choose...</option>
                  {targets?.components.map((c) => <option key={c.id} value={c.id}>{c.name} (out of {Number(c.max_score)})</option>)}
                </select>
              </label>
              {targetsChanged ? (
                <button type="button" onClick={() => void saveTargets()} disabled={busy} className={button}>Save choice</button>
              ) : (
                <button type="button" onClick={() => void push()} disabled={busy || !session || !component || overview.finished_attempts === 0} className={primary}>
                  {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />} Send scores
                </button>
              )}
            </div>
            {offType && (
              <p className="mt-2 text-xs text-amber-700">
                This exam is a {targets?.exam_type || 'kind'} whose scores go in {suggestedComponent!.name}, but {chosenComponent!.name} is chosen.
              </p>
            )}
            {targets && !targets.suggested_component && !paper.result_component && (
              <p className="mt-2 text-xs text-slate-500">
                Choose the score column. To have it chosen for you, set which exam types fill each score column in
                Settings → Exams &amp; Result → Assessment Components.
              </p>
            )}
            {targets && !overview.results.chosen_by_staff && overview.results.component && !targetsChanged && (
              <p className="mt-2 text-xs text-slate-500">Chosen from the exam's type ({targets.exam_type}) and term.</p>
            )}
            <label className="mt-3 flex items-start gap-2 text-sm">
              <input type="checkbox" checked={paper.auto_push_results} onChange={() => void toggleAutoPush()} disabled={busy}
                className="mt-0.5 rounded border-slate-300" />
              <span>
                <span className="font-medium text-slate-800 dark:text-slate-100">Send each score automatically</span>
                <span className="block text-xs text-slate-500">
                  As soon as a student's paper is fully marked - straight away for objective questions - their score goes
                  to their draft result here. Sending again after correcting an answer key updates it.
                </span>
              </span>
            </label>
            {chosenComponent && overview.fully_marked < overview.finished_attempts && (
              <p className="mt-2 text-xs text-amber-700">{overview.finished_attempts - overview.fully_marked} student(s) still have answers to mark and will be skipped.</p>
            )}
            {overview.results.pushed_at && (
              <p className="mt-2 text-xs text-slate-500">
                Last sent {new Date(overview.results.pushed_at).toLocaleString()}{overview.results.pushed_by ? ` by ${overview.results.pushed_by}` : ''}.
              </p>
            )}
            {pushed && (
              <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800">
                <p className="font-medium text-slate-800 dark:text-slate-100">Sent {pushed.pushed} score{pushed.pushed === 1 ? '' : 's'}.</p>
                {pushed.skipped.length > 0 && (
                  <ul className="mt-1 list-disc pl-5 text-slate-600 dark:text-slate-300">
                    {pushed.skipped.map((s) => <li key={s.student}>{s.student}: {s.reason}</li>)}
                  </ul>
                )}
              </div>
            )}
          </>
        )}
      </section>

      <section className={card}>
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">Students seeing their scores</h3>
        {paper.result_release === 'manual' ? (
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <p className="text-sm text-slate-600 dark:text-slate-300">
              {paper.results_released_at
                ? `Released ${new Date(paper.results_released_at).toLocaleString()}. Students see their score once their paper is fully marked.`
                : 'Not released. Students see their score only after you release it.'}
            </p>
            <button type="button" onClick={() => void toggleRelease()} disabled={busy} className={paper.results_released_at ? button : primary}>
              {paper.results_released_at ? 'Hide scores again' : 'Release scores'}
            </button>
          </div>
        ) : (
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
            {paper.result_release === 'on_submit'
              ? 'Students see their score as soon as their paper is fully marked.'
              : 'Students see their score once the exam window has closed and their paper is fully marked.'}{' '}
            Change this in Settings.
          </p>
        )}
        {waitingOnMarking > 0 && (
          <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-900/30 dark:text-amber-200">
            {plural(waitingOnMarking, 'student')} still {waitingOnMarking === 1 ? 'has' : 'have'} answers to mark.
            Until those are marked, {waitingOnMarking === 1 ? 'that student sees' : 'they see'} no score, released or not.
          </p>
        )}
      </section>
    </div>
  );
};

export default MarkingPanel;
