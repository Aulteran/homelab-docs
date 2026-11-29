// Generates testdata/fixtures/hijri.json using Node's built-in ICU "islamic-civil"
// calendar as the oracle. No npm packages. Output is deterministic (fixed date list,
// fixed key order, 2-space indent). Usage: node scripts/gen_hijri_fixtures.mjs
import { writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const fmt = new Intl.DateTimeFormat('en-u-ca-islamic-civil', {
  timeZone: 'UTC',
  year: 'numeric',
  month: 'numeric',
  day: 'numeric',
});

function hijriOf(ms) {
  const parts = {};
  for (const p of fmt.formatToParts(new Date(ms))) parts[p.type] = p.value;
  return { year: Number(parts.year), month: Number(parts.month), day: Number(parts.day) };
}

const DAY = 86400000;
const start = Date.UTC(1990, 0, 1);
const end = Date.UTC(2077, 11, 31);
const stamps = new Set();
// A date every 79 days (coprime-ish with the 29/30-day months, so all days of month occur).
for (let t = start; t <= end; t += 79 * DAY) stamps.add(t);
// Anchors and edge cases.
for (const [y, m, d] of [
  [2024, 3, 11], [2026, 3, 20], [2028, 2, 29], [2000, 1, 1], [2077, 12, 31], [2025, 3, 1], [2025, 3, 30],
]) {
  stamps.add(Date.UTC(y, m - 1, d));
}

const cases = [...stamps].sort((a, b) => a - b).map((t) => {
  const g = new Date(t);
  const iso = g.toISOString().slice(0, 10);
  return { gregorian: iso, hijri: hijriOf(t) };
});

const out = {
  oracle: `node ${process.version} Intl islamic-civil (ICU ${process.versions.icu})`,
  cases: cases.map((c) => ({
    gregorian: c.gregorian,
    hijri: { day: c.hijri.day, month: c.hijri.month, year: c.hijri.year },
  })),
};

const here = dirname(fileURLToPath(import.meta.url));
const target = join(here, '..', 'testdata', 'fixtures', 'hijri.json');
writeFileSync(target, JSON.stringify(out, null, 2) + '\n');
console.error(`wrote ${cases.length} cases to ${target}`);
