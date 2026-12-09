import { useState, useEffect } from "react";
import { API_TIMEOUT_MS, PORTFOLIO_API_BASE } from "../constants";

export interface PortfolioProject {
  title: string;
  deployed_url: string;
  description: string;
  technology: string;
  emoji?: string;
}

export interface PortfolioInfo {
  github_url: string;
  email: string;
}

interface PaginatedResponse<T> {
  results?: T[];
}

function extractList<T>(data: PaginatedResponse<T> | T[]): T[] {
  if (Array.isArray(data)) {
    return data;
  }
  return Array.isArray(data.results) ? data.results : [];
}

let projectsPromise: Promise<PortfolioProject[]> | null = null;
let infoPromise: Promise<PortfolioInfo | null> | null = null;

function fetchPortfolioProjects(): Promise<PortfolioProject[]> {
  projectsPromise ??= fetch(`${PORTFOLIO_API_BASE}/projects/`, {
    signal: AbortSignal.timeout(API_TIMEOUT_MS),
  })
    .then(async (res) => {
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = (await res.json()) as
        | PaginatedResponse<PortfolioProject>
        | PortfolioProject[];
      return extractList(data);
    })
    .catch((err: unknown) => {
      projectsPromise = null;
      throw err;
    });
  return projectsPromise;
}

function fetchPortfolioInfo(): Promise<PortfolioInfo | null> {
  infoPromise ??= fetch(`${PORTFOLIO_API_BASE}/info/`, {
    signal: AbortSignal.timeout(API_TIMEOUT_MS),
  })
    .then(async (res) => {
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = (await res.json()) as
        | PaginatedResponse<PortfolioInfo>
        | PortfolioInfo[];
      const results = extractList(data);
      return results.length > 0 ? results[0] : null;
    })
    .catch((err: unknown) => {
      infoPromise = null;
      throw err;
    });
  return infoPromise;
}

export function usePortfolioData(): {
  projects: PortfolioProject[];
  info: PortfolioInfo | null;
} {
  const [projects, setProjects] = useState<PortfolioProject[]>([]);
  const [info, setInfo] = useState<PortfolioInfo | null>(null);

  useEffect(() => {
    let isMounted = true;

    void fetchPortfolioProjects()
      .then((items) => {
        if (isMounted) setProjects(items);
      })
      .catch((err: unknown) => {
        if (import.meta.env.DEV) console.error(err);
      });

    void fetchPortfolioInfo()
      .then((item) => {
        if (isMounted) setInfo(item);
      })
      .catch((err: unknown) => {
        if (import.meta.env.DEV) console.error(err);
      });

    return () => {
      isMounted = false;
    };
  }, []);

  return { projects, info };
}
