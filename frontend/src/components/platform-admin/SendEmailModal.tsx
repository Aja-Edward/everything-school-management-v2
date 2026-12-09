/**
 * Send Email Modal
 *
 * Opened by the envelope button beside a school or a platform user on the
 * platform admin page. The message is emailed straight to them from the
 * platform's Brevo account (POST <endpoint> with {subject, message}).
 */

import React, { useEffect, useState } from 'react';
import { X, Loader2, Send, CheckCircle, AlertCircle } from 'lucide-react';
import api from '@/services/api';

export interface EmailTarget {
  /** Who the email is for, as shown in the dialog title. */
  name: string;
  email: string;
  /** e.g. /api/tenants/list/<id>/send-email/ */
  endpoint: string;
}

const inputCls = "w-full px-3 py-2 border border-gray-300 rounded-lg text-sm text-gray-900 placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-black focus:border-black";

const SendEmailModal: React.FC<{ target: EmailTarget | null; onClose: () => void }> = ({ target, onClose }) => {
  const [subject, setSubject] = useState('');
  const [message, setMessage] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  // Start clean for each person.
  useEffect(() => {
    setSubject(''); setMessage(''); setError(null); setSent(false); setSending(false);
  }, [target?.endpoint]);

  useEffect(() => {
    if (!target) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !sending) onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [target, sending, onClose]);

  if (!target) return null;

  const send = async () => {
    if (!subject.trim() || !message.trim()) {
      setError('Write a subject and a message.');
      return;
    }
    setSending(true);
    setError(null);
    try {
      await api.post(target.endpoint, { subject: subject.trim(), message: message.trim() });
      setSent(true);
    } catch (err: any) {
      const data = err?.response?.data;
      const detail = data?.detail
        || (data && typeof data === 'object'
          ? Object.values(data).flat().map(String).join(' ')
          : null);
      setError(detail || 'The email could not be sent. Try again in a few minutes.');
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4" onClick={() => !sending && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="send-email-title"
        className="bg-white rounded-2xl shadow-xl w-full max-w-lg"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 px-5 py-4 border-b border-gray-100">
          <div className="min-w-0">
            <h3 id="send-email-title" className="text-base font-bold text-gray-900">Email {target.name}</h3>
            <p className="text-xs text-gray-500 truncate">To: {target.email}</p>
          </div>
          <button onClick={onClose} disabled={sending} className="p-1 text-gray-400 hover:text-gray-800 rounded-lg" aria-label="Close">
            <X className="w-4 h-4" />
          </button>
        </div>

        {sent ? (
          <div className="px-5 py-8 text-center space-y-3">
            <CheckCircle className="w-10 h-10 text-gray-900 mx-auto" aria-hidden="true" />
            <p className="text-sm text-gray-800">Your email to <b>{target.email}</b> was sent.</p>
            <button onClick={onClose} className="px-4 py-2 bg-black text-white text-sm font-semibold rounded-lg hover:bg-gray-800">
              Done
            </button>
          </div>
        ) : (
          <>
            <div className="px-5 py-4 space-y-4">
              <div>
                <label htmlFor="send-email-subject" className="block text-xs font-semibold text-gray-600 mb-1">Subject</label>
                <input
                  id="send-email-subject"
                  value={subject}
                  maxLength={200}
                  onChange={(e) => setSubject(e.target.value)}
                  className={inputCls}
                  autoFocus
                />
              </div>
              <div>
                <label htmlFor="send-email-message" className="block text-xs font-semibold text-gray-600 mb-1">Message</label>
                <textarea
                  id="send-email-message"
                  value={message}
                  maxLength={10000}
                  rows={9}
                  onChange={(e) => setMessage(e.target.value)}
                  className={`${inputCls} resize-y`}
                />
                <p className="mt-1 text-xs text-gray-400">
                  It goes out in the Nuventa Cloud email design, starting "Dear" and their first name and signed with your name. Leave a blank line between paragraphs.
                </p>
              </div>
              {error && (
                <div className="flex items-start gap-2 text-sm text-red-700">
                  <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                  <p>{error}</p>
                </div>
              )}
            </div>
            <div className="flex justify-end gap-2 px-5 py-4 border-t border-gray-100">
              <button onClick={onClose} disabled={sending} className="px-4 py-2 text-sm font-medium text-gray-700 border border-gray-300 rounded-lg hover:bg-gray-100">
                Cancel
              </button>
              <button
                onClick={send}
                disabled={sending}
                className="inline-flex items-center gap-1.5 px-4 py-2 bg-black text-white text-sm font-semibold rounded-lg hover:bg-gray-800 disabled:opacity-60"
              >
                {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                {sending ? 'Sending…' : 'Send email'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

export default SendEmailModal;
