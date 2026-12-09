import { useState, useEffect, useRef, useId } from "react";
import type { Location } from "../types";
import { fetchLocations } from "../utils/api";

interface AirportSelectProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}

export function AirportSelect({
  label,
  value,
  onChange,
  placeholder,
}: AirportSelectProps) {
  const [locations, setLocations] = useState<Location[]>([]);
  const [isOpen, setIsOpen] = useState(false);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const inputId = useId();

  useEffect(() => {
    let isMounted = true;

    void fetchLocations()
      .then((data) => {
        if (isMounted && Array.isArray(data)) {
          setLocations(data);
        }
      })
      .catch((err: unknown) => {
        if (isMounted && import.meta.env.DEV) {
          console.error("Failed to load locations", err);
        }
      });

    return () => {
      isMounted = false;
    };
  }, []);

  const lowerQuery = value.toLowerCase();
  const filtered =
    value.length > 0
      ? locations.filter(
          (loc) =>
            (loc.code || "").toLowerCase().includes(lowerQuery) ||
            (loc.city || "").toLowerCase().includes(lowerQuery) ||
            (loc.name || "").toLowerCase().includes(lowerQuery),
        )
      : [];

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (
        wrapperRef.current &&
        !wrapperRef.current.contains(event.target as Node)
      ) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleSelect = (code: string) => {
    onChange(code);
    setIsOpen(false);
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = e.target.value.toUpperCase();
    onChange(val);
    setIsOpen(val.length > 0);
  };

  const getBadgeInfo = (loc: Location) => {
    if (loc.has_children) {
      return {
        label: "AIR / FERRY",
        className:
          "bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300",
      };
    }
    if (loc.location_type === "PRT") {
      return {
        label: "FERRY",
        className:
          "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300",
      };
    }
    return {
      label: "AIR",
      className:
        "bg-gray-100 text-neutral-600 dark:bg-neutral-800 dark:text-neutral-300",
    };
  };

  return (
    <div className="flex flex-col text-left relative w-full" ref={wrapperRef}>
      <label
        htmlFor={inputId}
        className="text-xs font-semibold text-neutral-600 dark:text-neutral-400 uppercase mb-1"
      >
        {label}
      </label>

      <input
        id={inputId}
        type="text"
        placeholder={placeholder}
        autoCorrect="off"
        autoCapitalize="characters"
        spellCheck={false}
        className="w-full p-3 rounded-lg bg-bg-light dark:bg-bg-dark text-brand-light dark:text-brand-dark border border-gray-300 dark:border-neutral-700 focus:border-brand-light dark:focus:border-brand-dark focus:ring-1 focus:ring-brand-light dark:focus:ring-brand-dark placeholder:normal-case transition-colors focus:outline-none uppercase"
        value={value}
        onChange={handleChange}
        onFocus={() => value && setIsOpen(true)}
      />

      {isOpen && filtered.length > 0 && (
        <ul className="absolute top-full left-0 right-0 mt-1 max-h-60 overflow-y-auto bg-bg-light dark:bg-bg-dark border border-gray-200 dark:border-neutral-800 rounded-lg shadow-xl z-50">
          {filtered.map((loc) => {
            const badge = getBadgeInfo(loc);

            return (
              <li
                key={loc.id}
                onClick={() => handleSelect(loc.code)}
                className="p-3 hover:bg-gray-50 dark:hover:bg-neutral-900 cursor-pointer border-b border-gray-100 dark:border-neutral-800 last:border-0 transition-colors"
              >
                <div className="flex justify-between items-center">
                  <span className="font-bold text-brand-light dark:text-brand-dark">
                    {loc.code}
                  </span>
                  <span className="text-xs text-neutral-500">
                    {loc.city || "Unknown City"}
                  </span>
                </div>
                <div className="flex justify-between items-center mt-1">
                  <span className="text-xs text-neutral-400 truncate max-w-[60%]">
                    {loc.name || loc.code}
                  </span>
                  <span
                    className={`text-[10px] px-1.5 py-0.5 rounded font-bold whitespace-nowrap ${badge.className}`}
                  >
                    {badge.label}
                  </span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
