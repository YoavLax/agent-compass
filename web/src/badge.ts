import type { Report } from "./api";

const COLORS: Record<string, string> = {
  A: "brightgreen",
  B: "green",
  C: "yellow",
  D: "orange",
  E: "red",
  F: "red",
};

/** Markdown badge for a README. Mirrors `src/airx/report/badge.py`. */
export function badgeMarkdown(report: Report, repo: string): string {
  const { grade, overall } = report.score;
  const message = encodeURIComponent(`${grade} ${Math.floor(overall)}/100`);
  const image = `https://img.shields.io/badge/AI--Ready-${message}-${COLORS[grade]}`;
  const link = `${window.location.origin}${window.location.pathname}?repo=${repo}`;
  return `[![AI-Ready: ${grade}](${image})](${link})`;
}
