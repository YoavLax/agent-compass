import { useState } from "react";
import type { Report } from "../api";
import { badgeMarkdown } from "../badge";

export function BadgeCard({ report }: { report: Report }) {
  const [copied, setCopied] = useState(false);
  // Online scans report their source as "owner/name".
  const repo = report.meta.source;
  // A badge states the overall score, so a single-platform view does not offer one.
  if (report.meta.mode !== "online-scan" || report.platform !== "all") return null;
  const markdown = badgeMarkdown(report, repo);

  function copy() {
    navigator.clipboard?.writeText(markdown).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2500);
    });
  }

  return (
    <section aria-label="Add a score badge to your README" className="card space-y-3 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm font-semibold text-gray-900 dark:text-night-text">
          Add this badge to your README
        </p>
        <button
          type="button"
          onClick={copy}
          className="focus-ring inline-flex h-9 items-center rounded-lg bg-brand px-4 text-sm font-semibold text-white hover:bg-brand-hover"
        >
          {copied ? "Copied \u2713" : "Copy Markdown"}
        </button>
      </div>
      <code className="block select-all overflow-x-auto whitespace-nowrap text-xs text-gray-600 dark:text-night-muted">
        {markdown}
      </code>
    </section>
  );
}

export default BadgeCard;
