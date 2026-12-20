import fs from 'node:fs';
import path from 'node:path';

export interface ReportSummary {
  id: string;
  title: string;
  group: 'audit' | 'research';
  file: string;
  sizeBytes: number;
}

const REPORT_DIRS: Array<{ group: 'audit' | 'research'; dir: string }> = [
  { group: 'audit', dir: 'reports' },
  { group: 'research', dir: 'xau-paper/reports' },
];

export function listReports(): ReportSummary[] {
  const out: ReportSummary[] = [];
  for (const { group, dir } of REPORT_DIRS) {
    const abs = path.resolve(process.cwd(), dir);
    if (!fs.existsSync(abs)) continue;
    const files = fs.readdirSync(abs).filter((f) => f.endsWith('.json')).sort();
    for (const f of files) {
      const full = path.join(abs, f);
      const stat = fs.statSync(full);
      const base = f.replace(/\.json$/, '');
      out.push({
        id: `${group}:${base}`,
        title: base.replace(/_/g, ' '),
        group,
        file: `${dir}/${f}`,
        sizeBytes: stat.size,
      });
    }
  }
  return out;
}

export function loadReportById(id: string): { meta: ReportSummary; data: unknown } | null {
  const all = listReports();
  const found = all.find((r) => r.id === id);
  if (!found) return null;
  const abs = path.resolve(process.cwd(), found.file);
  const raw = fs.readFileSync(abs, 'utf-8');
  return { meta: found, data: JSON.parse(raw) };
}
