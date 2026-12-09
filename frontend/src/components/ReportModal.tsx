import { useEffect, useId, useRef, useState } from "react";
import {
  MAX_REPORT_NOTE_LENGTH,
  REPORT_SUCCESS_CLOSE_MS,
} from "../constants";
import { submitReport } from "../utils/api";

function isPointerOutsideDialog(
  e: PointerEvent,
  dialog: HTMLDialogElement,
): boolean {
  const rect = dialog.getBoundingClientRect();
  return (
    e.clientX < rect.left ||
    e.clientX > rect.right ||
    e.clientY < rect.top ||
    e.clientY > rect.bottom
  );
}

export function ReportModal() {
  const [isOpen, setIsOpen] = useState(false);
  const [issueType, setIssueType] = useState("routing_error");
  const [userNote, setUserNote] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [success, setSuccess] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const issueTypeId = useId();
  const detailsId = useId();

  useEffect(() => {
    return () => {
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
    };
  }, []);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (isOpen) {
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") {
          dialog.showModal();
        } else {
          dialog.setAttribute("open", "");
        }
      }
    } else if (dialog.open) {
      if (typeof dialog.close === "function") {
        dialog.close();
      } else {
        dialog.removeAttribute("open");
      }
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const dialog = dialogRef.current;
    if (!dialog) return;

    const handleClose = () => {
      dialog.returnValue = "";
      setIsOpen(false);
    };
    dialog.addEventListener("close", handleClose);

    const supportsClosedBy =
      typeof HTMLDialogElement !== "undefined" &&
      "closedBy" in HTMLDialogElement.prototype;

    if (supportsClosedBy) {
      return () => {
        dialog.removeEventListener("close", handleClose);
      };
    }

    let pressedOutside = false;
    const handlePointerDown = (e: PointerEvent) => {
      pressedOutside = isPointerOutsideDialog(e, dialog);
    };
    const handlePointerUp = (e: PointerEvent) => {
      if (pressedOutside && isPointerOutsideDialog(e, dialog) && dialog.open) {
        dialog.close();
      }
      pressedOutside = false;
    };

    dialog.addEventListener("pointerdown", handlePointerDown);
    dialog.addEventListener("pointerup", handlePointerUp);
    return () => {
      dialog.removeEventListener("close", handleClose);
      dialog.removeEventListener("pointerdown", handlePointerDown);
      dialog.removeEventListener("pointerup", handlePointerUp);
    };
  }, [isOpen]);

  const handleOpen = () => {
    setSubmitError(null);
    setSuccess(false);
    setIsOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    setSubmitError(null);

    try {
      await submitReport(issueType, userNote);
      setSuccess(true);
      timeoutRef.current = setTimeout(() => {
        setIsOpen(false);
        setSuccess(false);
        setUserNote("");
      }, REPORT_SUCCESS_CLOSE_MS);
    } catch (error) {
      if (import.meta.env.DEV) {
        console.error(error);
      }
      setSubmitError("Failed to send report. Please try again later.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const closedByAttr = { closedby: "any" } as Record<string, string>;

  return (
    <>
      <button
        type="button"
        onClick={handleOpen}
        aria-label="Report an issue"
        className="fixed bottom-6 right-6 bg-brand-light dark:bg-brand-dark text-white dark:text-black hover:opacity-90 rounded-full p-4 shadow-lg transition-transform hover:scale-105 z-50 flex items-center justify-center"
      >
        <svg
          xmlns="http://www.w3.org/2000/svg"
          width="24"
          height="24"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
        </svg>
      </button>

      {isOpen && (
        <dialog
          ref={dialogRef}
          {...closedByAttr}
          aria-labelledby={titleId}
          className="m-auto w-[calc(100%-2rem)] max-w-md bg-bg-light dark:bg-bg-dark text-brand-light dark:text-brand-dark border border-gray-200 dark:border-neutral-800 rounded-lg p-6 shadow-2xl relative transition-colors duration-200 backdrop:bg-black/60 backdrop:backdrop-blur-sm"
        >
          <button
            type="button"
            onClick={() => setIsOpen(false)}
            aria-label="Close modal"
            className="absolute top-4 right-4 opacity-50 hover:opacity-100 transition-opacity"
          >
            ✕
          </button>

          <h1 id={titleId} className="text-xl font-bold mb-4">
            Report an Issue
          </h1>

          {success ? (
            <div
              role="status"
              aria-live="polite"
              className="text-green-500 font-medium text-center py-6"
            >
              Thanks for the heads up! We'll look into it.
            </div>
          ) : (
            <form
              onSubmit={(e) => {
                void handleSubmit(e);
              }}
              className="space-y-4"
            >
              {submitError && (
                <div
                  role="alert"
                  className="rounded-md border border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950/40 px-3 py-2 text-sm text-red-700 dark:text-red-300"
                >
                  {submitError}
                </div>
              )}

              <div>
                <label
                  htmlFor={issueTypeId}
                  className="block text-sm font-medium mb-1 opacity-80"
                >
                  What's wrong?
                </label>
                <select
                  id={issueTypeId}
                  name="issue_type"
                  value={issueType}
                  onChange={(e) => setIssueType(e.target.value)}
                  className="w-full rounded-md border border-gray-300 dark:border-neutral-700 bg-bg-light dark:bg-bg-dark text-brand-light dark:text-brand-dark p-2.5 focus:outline-none focus:border-brand-light dark:focus:border-brand-dark focus:ring-1 focus:ring-brand-light dark:focus:ring-brand-dark transition-colors"
                >
                  <option value="routing_error">Bad Route or Connection</option>
                  <option value="missing_data">Missing Airport or Ferry</option>
                  <option value="ui_bug">Something looks broken</option>
                  <option value="other">Other</option>
                </select>
              </div>

              <div>
                <label
                  htmlFor={detailsId}
                  className="block text-sm font-medium mb-1 opacity-80"
                >
                  Details
                </label>
                <textarea
                  id={detailsId}
                  name="user_note"
                  required
                  maxLength={MAX_REPORT_NOTE_LENGTH}
                  rows={3}
                  placeholder="Provide details..."
                  value={userNote}
                  onChange={(e) => setUserNote(e.target.value)}
                  className="w-full rounded-md border border-gray-300 dark:border-neutral-700 bg-bg-light dark:bg-bg-dark text-brand-light dark:text-brand-dark p-2.5 focus:outline-none focus:border-brand-light dark:focus:border-brand-dark focus:ring-1 focus:ring-brand-light dark:focus:ring-brand-dark transition-colors"
                />
              </div>

              <div className="flex justify-end gap-3 pt-4">
                <button
                  type="button"
                  onClick={() => setIsOpen(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 rounded-md hover:bg-gray-200 dark:bg-neutral-800 dark:text-gray-300 dark:hover:bg-neutral-700 transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="px-4 py-2 text-sm font-medium text-white dark:text-black bg-brand-light dark:bg-brand-dark rounded-md hover:opacity-90 disabled:opacity-50 transition-all"
                >
                  {isSubmitting ? "Sending..." : "Submit Report"}
                </button>
              </div>
            </form>
          )}
        </dialog>
      )}
    </>
  );
}
