/**
 * Exam Document Uploader Component
 *
 * Allows teachers to upload existing exam documents (PDF, Word, or CSV) and
 * automatically parse them into the platform's exam format.
 *
 * Features:
 * - Drag & drop file upload
 * - PDF, Word, and CSV document support
 * - Real-time parsing progress
 * - Preview of parsed content before importing
 * - Confidence level indication
 * - Warning messages for parsing issues
 */

import React, { useState, useRef, DragEvent, ChangeEvent } from 'react';
import { Button } from '../ui/button';
import { Card } from '../ui/card';
import {
  parseExamDocument,
  parseExamPastedText,
  convertParsedDataToExamFormat,
} from '../../services/DocumentParserService';
import { announceConversionWarnings } from './ExamPlainPage';

interface ExamDocumentUploaderProps {
  onImport: (examData: any) => void;
  onCancel: () => void;
}

type ImportMode = 'upload' | 'paste';

export const ExamDocumentUploader: React.FC<ExamDocumentUploaderProps> = ({
  onImport,
  onCancel,
}) => {
  const [mode, setMode] = useState<ImportMode>('upload');
  const [file, setFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [isParsing, setIsParsing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [pastedText, setPastedText] = useState('');

  const supportedFormats = ['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/msword', 'text/csv', 'application/csv'];
  const supportedExtensions = ['.pdf', '.docx', '.doc', '.csv'];

  const handleDragEnter = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);

    const droppedFile = e.dataTransfer.files[0];
    if (droppedFile) {
      validateAndSetFile(droppedFile);
    }
  };

  const handleFileSelect = (e: ChangeEvent<HTMLInputElement>) => {
    const selectedFile = e.target.files?.[0];
    if (selectedFile) {
      validateAndSetFile(selectedFile);
    }
  };

  const validateAndSetFile = (file: File) => {
    setError(null);

    // Check file type
    const fileExtension = '.' + file.name.split('.').pop()?.toLowerCase();
    if (!supportedExtensions.includes(fileExtension)) {
      setError('Unsupported file format. Please upload a PDF, Word, or CSV file (.pdf, .docx, .doc, .csv).');
      return;
    }

    // Check file size (max 10MB)
    const maxSize = 10 * 1024 * 1024; // 10MB
    if (file.size > maxSize) {
      setError(`File size (${(file.size / 1024 / 1024).toFixed(2)}MB) exceeds the 10MB limit.`);
      return;
    }

    setFile(file);
    parseDocument(file);
  };

  const parseDocument = async (file: File) => {
    setIsParsing(true);
    setError(null);

    try {
      console.log('📄 Starting document parsing...');
      const parsed = await parseExamDocument(file);
      console.log('✅ Document parsed successfully:', parsed);

      // Hand the questions straight to the form. A separate confirmation step
      // loses them silently — the parse succeeds, the uploader gets closed,
      // and saving then complains there are no questions. Everything stays
      // editable in the form, so previewing here buys nothing.
      const examData = convertParsedDataToExamFormat(parsed);
      onImport(examData);
      announceConversionWarnings(examData);
    } catch (err) {
      console.error('❌ Document parsing error:', err);
      const errorMessage = err instanceof Error ? err.message : 'Failed to parse document';

      // Extract helpful information from error if available
      const errorData = (err as any)?.response?.data;
      if (errorData) {
        // Build comprehensive error message with help text
        let fullError = errorData.detail || errorMessage;

        if (errorData.help) {
          fullError += '\n\n' + errorData.help;
        }

        if (errorData.example) {
          fullError += '\n\n' + errorData.example;
        }

        if (errorData.warnings && errorData.warnings.length > 0) {
          fullError += '\n\nIssues found:\n' + errorData.warnings.join('\n');
        }

        setError(fullError);
      } else {
        setError(errorMessage);
      }

      // Fall back to the drop zone, which is where the error box lives, and
      // clear the input too — otherwise re-picking the same file fires no
      // change event and the retry appears to do nothing.
      setFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    } finally {
      setIsParsing(false);
    }
  };

  const parsePastedText = async () => {
    if (!pastedText.trim()) {
      setError('Paste your exam questions into the box first.');
      return;
    }

    setIsParsing(true);
    setError(null);

    try {
      console.log('📋 Starting pasted-text parsing...');
      const parsed = await parseExamPastedText(pastedText);
      console.log('✅ Pasted text parsed successfully:', parsed);

      // Same reasoning as parseDocument: hand the questions straight to the
      // form rather than a confirmation step that just loses them.
      const examData = convertParsedDataToExamFormat(parsed);
      onImport(examData);
      announceConversionWarnings(examData);
      setPastedText('');
    } catch (err) {
      console.error('❌ Pasted-text parsing error:', err);
      const errorMessage = err instanceof Error ? err.message : 'Failed to parse the pasted text';

      const errorData = (err as any)?.response?.data;
      if (errorData) {
        let fullError = errorData.detail || errorMessage;

        if (errorData.help) {
          fullError += '\n\n' + errorData.help;
        }

        if (errorData.example) {
          fullError += '\n\n' + errorData.example;
        }

        if (errorData.warnings && errorData.warnings.length > 0) {
          fullError += '\n\nIssues found:\n' + errorData.warnings.join('\n');
        }

        setError(fullError);
      } else {
        setError(errorMessage);
      }
    } finally {
      setIsParsing(false);
    }
  };

  const [showFormatGuide, setShowFormatGuide] = useState(false);

  return (
    <div className="space-y-6">
      <div className="text-center">
        <h2 className="text-2xl font-bold text-gray-900">Import Exam Questions</h2>
        <p className="mt-2 text-sm text-gray-600">
          {mode === 'upload'
            ? "Upload a PDF, Word, or CSV file containing your exam questions, and we'll automatically convert it to the platform format."
            : "Paste your exam questions from Word, Google Docs, or anywhere else, and we'll automatically detect and format them."}
        </p>
        <button
          onClick={() => setShowFormatGuide(!showFormatGuide)}
          className="mt-2 text-xs text-primary-600 hover:text-primary-800 underline"
        >
          {showFormatGuide ? 'Hide' : 'View'} document format guide
        </button>
      </div>

      {/* Mode toggle */}
      {!isParsing && (
        <div className="flex justify-center">
          <div className="inline-flex rounded-lg border border-gray-200 bg-gray-50 p-1">
            <button
              type="button"
              onClick={() => { setMode('upload'); setError(null); }}
              className={`px-4 py-1.5 text-sm font-medium rounded-md transition-colors ${
                mode === 'upload'
                  ? 'bg-white text-gray-900 shadow-sm'
                  : 'text-gray-500 hover:text-gray-700'
              }`}
            >
              📄 Upload File
            </button>
            <button
              type="button"
              onClick={() => { setMode('paste'); setError(null); }}
              className={`px-4 py-1.5 text-sm font-medium rounded-md transition-colors ${
                mode === 'paste'
                  ? 'bg-white text-gray-900 shadow-sm'
                  : 'text-gray-500 hover:text-gray-700'
              }`}
            >
              📋 Paste Text
            </button>
          </div>
        </div>
      )}

      {/* Format Guide */}
      {showFormatGuide && (
        <div className="rounded-lg bg-primary-50 p-4 border border-primary-200 text-left">
          <h3 className="text-sm font-semibold text-primary-900 mb-2">
            {mode === 'paste' ? 'Pasted Text Format Guide' : 'Document Format Guide'}
          </h3>
          <div className="text-xs text-primary-800 space-y-2">
            {mode === 'paste' ? (
              <>
                <p><strong>Your pasted text should have:</strong></p>
                <ul className="list-disc list-inside space-y-1 ml-2">
                  <li>Each question on its own line (numbering is optional for multiple choice)</li>
                  <li>Multiple choice options labeled A., B., C., D., E., each on their own line</li>
                  <li>Theory questions numbered (1., 2., 3., etc.)</li>
                  <li>Optional: Section headers like "Section A" or "Objective Questions"</li>
                  <li>Optional: a line like "Answer: B" under a question's options, or a star after the correct one (B. 4 *)</li>
                  <li>Optional: a trailing "Marking Guide" or "Answer Key" listing the correct answer for each objective question</li>
                </ul>
                <div className="mt-3 bg-white p-3 rounded border border-primary-300 font-mono text-xs">
                  <p className="font-semibold mb-2">Example Format:</p>
                  <pre className="whitespace-pre-wrap">
{`Section A - Objective

What is 2 + 2?
A. 2
B. 3
C. 4
D. 5

Section B - Theory

1. Explain photosynthesis. (10 marks)

Marking Guide
1. C`}
                  </pre>
                </div>
              </>
            ) : (
              <>
                <p><strong>Your document should contain:</strong></p>
                <ul className="list-disc list-inside space-y-1 ml-2">
                  <li>Numbered questions (1., 2., 3., etc.)</li>
                  <li>For multiple choice: options labeled A., B., C., D., E.</li>
                  <li>Optional: Section headers like "Section A" or "OBJECTIVE QUESTIONS"</li>
                  <li>Optional: Marks indicated as (5 marks) or [10m]</li>
                </ul>
                <p className="mt-2"><strong>To bring in the correct answers, do any one of these:</strong></p>
                <ul className="list-disc list-inside space-y-1 ml-2">
                  <li>In Word, make the correct option <strong>bold</strong>, <u>underlined</u> or highlighted</li>
                  <li>Put a line like <code>Answer: B</code> under the options</li>
                  <li>Put a star after the correct option: <code>B. goes *</code></li>
                  <li>End the paper with a <em>Marking Guide</em> or <em>Answer Key</em> listing <code>1. B</code>, <code>2. C</code>…</li>
                </ul>
                <div className="mt-3 bg-white p-3 rounded border border-primary-300 font-mono text-xs">
                  <p className="font-semibold mb-2">Example Format:</p>
                  <pre className="whitespace-pre-wrap">
{`SECTION A: OBJECTIVE

1. What is 2 + 2?
   A. 2
   B. 3
   C. 4
   D. 5

SECTION B: THEORY

1. Explain photosynthesis. (10 marks)

2. Solve the following:
   a. 2x + 5 = 15
   b. 3x - 7 = 20`}
                  </pre>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {mode === 'upload' && !file && (
        <>
          {/* Upload Area */}
          <div
            className={`
              relative border-2 border-dashed rounded-lg p-12 text-center
              transition-colors duration-200
              ${isDragging
                ? 'border-primary-500 bg-primary-50'
                : 'border-gray-300 bg-gray-50 hover:border-gray-400'
              }
            `}
            onDragEnter={handleDragEnter}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
          >
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              accept=".pdf,.docx,.doc,.csv"
              onChange={handleFileSelect}
            />

            <div className="space-y-4">
              <div className="text-6xl">📄</div>
              <div>
                <h3 className="text-lg font-semibold text-gray-900">
                  {isDragging ? 'Drop your file here' : 'Drag and drop your exam document'}
                </h3>
                <p className="mt-1 text-sm text-gray-500">or</p>
                <Button
                  onClick={() => fileInputRef.current?.click()}
                  className="mt-2"
                  variant="outline"
                >
                  Browse Files
                </Button>
              </div>
              <p className="text-xs text-gray-500">
                Supported formats: PDF, Word, CSV (.pdf, .docx, .doc, .csv)
                <br />
                Maximum file size: 10MB
              </p>
            </div>
          </div>

          {error && (
            <div className="rounded-lg bg-red-50 p-4 border border-red-200">
              <div className="flex">
                <div className="flex-shrink-0">
                  <svg
                    className="h-5 w-5 text-red-400"
                    viewBox="0 0 20 20"
                    fill="currentColor"
                  >
                    <path
                      fillRule="evenodd"
                      d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.707 7.293a1 1 0 00-1.414 1.414L8.586 10l-1.293 1.293a1 1 0 101.414 1.414L10 11.414l1.293 1.293a1 1 0 001.414-1.414L11.414 10l1.293-1.293a1 1 0 00-1.414-1.414L10 8.586 8.707 7.293z"
                      clipRule="evenodd"
                    />
                  </svg>
                </div>
                <div className="ml-3 flex-1">
                  <h3 className="text-sm font-medium text-red-800">Upload Error</h3>
                  <div className="mt-2 text-sm text-red-700 whitespace-pre-wrap">
                    {error}
                  </div>
                  {!showFormatGuide && (
                    <button
                      onClick={() => setShowFormatGuide(true)}
                      className="mt-3 text-xs text-primary-600 hover:text-primary-800 underline"
                    >
                      View document format guide
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}
          <div className="flex justify-end">
            <Button onClick={onCancel} variant="outline">
              Cancel
            </Button>
          </div>
        </>
      )}

      {mode === 'paste' && !isParsing && (
        <>
          {/* Paste Area */}
          <div>
            <textarea
              value={pastedText}
              onChange={(e) => setPastedText(e.target.value)}
              placeholder={
                'Paste your exam questions here…\n\n' +
                'Section A – Objective\n\n' +
                'What is 2 + 2?\n' +
                'A. 3\n' +
                'B. 4\n' +
                'C. 5\n' +
                'D. 6\n\n' +
                'Section B – Theory\n\n' +
                '1. Explain photosynthesis. (10 marks)'
              }
              rows={16}
              className="w-full rounded-lg border border-gray-300 p-4 text-sm font-mono text-gray-900
                         placeholder:text-gray-400 focus:border-primary-500 focus:ring-1 focus:ring-primary-500
                         focus:outline-none"
            />
            <p className="mt-1 text-xs text-gray-500">
              Multiple-choice questions don't need numbers — a question followed by A., B., C., D.
              options is enough. Number theory questions (1., 2., 3., …).
            </p>
          </div>

          {error && (
            <div className="rounded-lg bg-red-50 p-4 border border-red-200">
              <div className="flex">
                <div className="flex-shrink-0">
                  <svg
                    className="h-5 w-5 text-red-400"
                    viewBox="0 0 20 20"
                    fill="currentColor"
                  >
                    <path
                      fillRule="evenodd"
                      d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.707 7.293a1 1 0 00-1.414 1.414L8.586 10l-1.293 1.293a1 1 0 101.414 1.414L10 11.414l1.293 1.293a1 1 0 001.414-1.414L11.414 10l1.293-1.293a1 1 0 00-1.414-1.414L10 8.586 8.707 7.293z"
                      clipRule="evenodd"
                    />
                  </svg>
                </div>
                <div className="ml-3 flex-1">
                  <h3 className="text-sm font-medium text-red-800">Couldn't Parse Text</h3>
                  <div className="mt-2 text-sm text-red-700 whitespace-pre-wrap">
                    {error}
                  </div>
                  {!showFormatGuide && (
                    <button
                      onClick={() => setShowFormatGuide(true)}
                      className="mt-3 text-xs text-primary-600 hover:text-primary-800 underline"
                    >
                      View document format guide
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          <div className="flex justify-end gap-3">
            <Button onClick={onCancel} variant="outline">
              Cancel
            </Button>
            <Button
              onClick={parsePastedText}
              disabled={!pastedText.trim()}
            >
              Format &amp; Import
            </Button>
          </div>
        </>
      )}

      {/* Parsing Progress */}
      {isParsing && (
        <Card className="p-6">
          <div className="flex items-center justify-center space-x-4">
            <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary-600"></div>
            <div>
              <h3 className="font-semibold text-gray-900">
                {mode === 'paste' ? 'Formatting Your Questions...' : 'Parsing Document...'}
              </h3>
              <p className="text-sm text-gray-600">
                {mode === 'paste'
                  ? 'Detecting sections, questions and options from the pasted text'
                  : <>Analyzing {file?.name} and extracting questions</>}
              </p>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
};

export default ExamDocumentUploader;
