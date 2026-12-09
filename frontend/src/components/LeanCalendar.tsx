import { useState } from "react";
import { toISODate, isDateInSlidingWindow } from "../utils/dateUtils";

interface CalendarProps {
  selectedDate: Date;
  onDateSelect: (date: Date) => void;
  availableDates: string[];
  windowStart?: string;
  windowEnd?: string;
}

const DAYS_OF_WEEK = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"] as const;

export function LeanCalendar({
  selectedDate,
  onDateSelect,
  availableDates,
  windowStart,
  windowEnd,
}: CalendarProps) {
  const selectedMonthKey = `${selectedDate.getFullYear()}-${selectedDate.getMonth()}`;
  const [trackedMonthKey, setTrackedMonthKey] = useState(selectedMonthKey);
  const [currentMonthView, setCurrentMonthView] = useState(
    () => new Date(selectedDate.getFullYear(), selectedDate.getMonth(), 1),
  );

  // Sync displayed calendar month when selectedDate jumps to another month externally
  if (trackedMonthKey !== selectedMonthKey) {
    setTrackedMonthKey(selectedMonthKey);
    setCurrentMonthView(
      new Date(selectedDate.getFullYear(), selectedDate.getMonth(), 1),
    );
  }

  const year = currentMonthView.getFullYear();
  const month = currentMonthView.getMonth();
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const firstDayOfMonth = new Date(year, month, 1).getDay();

  const prevMonth = () => setCurrentMonthView(new Date(year, month - 1, 1));
  const nextMonth = () => setCurrentMonthView(new Date(year, month + 1, 1));

  return (
    <div className="w-full min-w-75 bg-bg-light dark:bg-bg-dark rounded-xl border border-gray-200 dark:border-neutral-800 shadow-2xl p-4 transition-colors duration-200">
      <div className="flex justify-between items-center mb-4 text-brand-light dark:text-brand-dark">
        <button
          type="button"
          onClick={prevMonth}
          aria-label="Previous month"
          className="p-2 hover:bg-gray-100 dark:hover:bg-neutral-900 rounded-full font-bold transition-colors"
        >
          &lt;
        </button>
        <span className="font-bold text-lg tracking-wide">
          {currentMonthView.toLocaleString("default", {
            month: "long",
            year: "numeric",
          })}
        </span>
        <button
          type="button"
          onClick={nextMonth}
          aria-label="Next month"
          className="p-2 hover:bg-gray-100 dark:hover:bg-neutral-900 rounded-full font-bold transition-colors"
        >
          &gt;
        </button>
      </div>

      <div className="grid grid-cols-7 gap-1 text-center mb-2">
        {DAYS_OF_WEEK.map((day) => (
          <div
            key={day}
            className="text-xs font-bold text-neutral-400 uppercase tracking-wider"
          >
            {day}
          </div>
        ))}
      </div>

      <div className="grid grid-cols-7 gap-1">
        {Array.from({ length: firstDayOfMonth }).map((_, i) => (
          // eslint-disable-next-line @eslint-react/no-array-index-key
          <div key={`empty-${i}`} className="p-2"></div>
        ))}

        {Array.from({ length: daysInMonth }).map((_, i) => {
          const date = new Date(year, month, i + 1);
          const dateStr = toISODate(date);
          const isSelected = toISODate(selectedDate) === dateStr;
          const hasTravel = availableDates.includes(dateStr);
          const isToday = toISODate(new Date()) === dateStr;
          const isClickable = isDateInSlidingWindow(
            date,
            new Date(),
            windowStart,
            windowEnd,
          );

          return (
            <button
              key={dateStr}
              type="button"
              onClick={() => {
                onDateSelect(date);
              }}
              disabled={!isClickable}
              className={`
                p-2 rounded-full w-9 h-9 flex flex-col items-center justify-center text-sm mx-auto transition-all font-medium relative
                ${isSelected ? "bg-brand-light text-white dark:bg-brand-dark dark:text-black font-bold shadow-md" : ""}
                ${!isSelected && hasTravel ? "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-300 font-semibold ring-1 ring-green-500/40 hover:bg-green-200 dark:hover:bg-green-900/70 cursor-pointer" : ""}
                ${!isSelected && !hasTravel && isClickable ? "text-neutral-700 dark:text-neutral-300 hover:bg-gray-100 dark:hover:bg-neutral-800 cursor-pointer" : ""}
                ${!isClickable && !isSelected ? "opacity-20 cursor-not-allowed text-neutral-400 dark:text-neutral-600" : ""}
                ${isToday && !isSelected ? "border border-brand-light dark:border-brand-dark" : ""}
              `}
            >
              {i + 1}
              {!isSelected && hasTravel && (
                <span className="w-1 h-1 bg-green-500 dark:bg-green-400 rounded-full absolute bottom-1"></span>
              )}
            </button>
          );
        })}
      </div>

      <div className="mt-5 pt-3 border-t border-gray-100 dark:border-neutral-900 flex items-center justify-center gap-6 text-xs text-neutral-500 dark:text-neutral-400 font-medium tracking-wide">
        <div className="flex items-center gap-2">
          <div className="w-2.5 h-2.5 bg-green-400 dark:bg-green-500 rounded-full shadow-[0_0_8px_rgba(34,197,94,0.4)]"></div>{" "}
          Active Routes
        </div>
      </div>
    </div>
  );
}
