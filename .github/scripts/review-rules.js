// Shared rules for .github/workflows/ai-review.yml. Loaded only from a checkout of the default branch
// (never from a pull request), by the review gate and by /merge, so both apply the same rules to the
// same fixed commit.
'use strict';

const TEXT_EXT = new Set(['py', 'md', 'txt', 'json', 'html', 'css', 'js', 'toml', 'cfg', 'ini', 'yml', 'yaml', 'xml', 'csv',
  'iss', 'bat', 'cmd', 'ps1', 'sh', 'spec', 'mdc']);   // text, even where another rule makes them manual
const BOT = 'github-actions[bot]';
const LEDGER = '<!-- ai-review:ledger -->';

const under = (p, list) => list.some((d) => (d.endsWith('/') ? p.startsWith(d) : p === d));
// Windows file systems ignore case: owner-only checks compare lowercased, so Conftest.py or
// Kanzen/Updater.py can't slip past. (ALLOWED_PATHS stays case-sensitive, the stricter way.)
const underCI = (p, list) => under(p.toLowerCase(), list.map((d) => d.toLowerCase()));
const base = (p) => p.split('/').pop();

// Files that coding agents read as instructions. Never written into the review tree; always manual.
function isAgentInstructionFile(p) {
  const name = base(p);
  return /^CLAUDE.*\.md$/i.test(name) || /^AGENTS\.md$/i.test(name) || /\.mdc$/i.test(name) ||
    p.split('/').some((s) => ['.claude', '.cursor'].includes(s.toLowerCase()));
}

// files: entries of the compare API (filename, previous_filename, status, changes, patch) for the
// fixed range merge-base...head_sha. Returns the reasons the PR needs the owner (empty: AI may approve).
function pathRules(files, env) {
  const ALLOWED = env.ALLOWED_PATHS.split(' ');
  const MANUAL = env.MANUAL_PATHS.split(' ');
  const SECURITY = new RegExp(env.SECURITY_PATTERN);
  const SCAN = env.SCAN_PATHS.split(' ');
  // extra pattern for tests/: ways test code could fake a passing run or reach outside the test
  const TESTS = new RegExp(env.TEST_PATTERN);
  const paths = files.flatMap((f) => [f.filename, f.previous_filename]).filter(Boolean);
  const list = (xs) => xs.slice(0, 8).join(', ') + (xs.length > 8 ? ', ...' : '');
  const reasons = [];

  const outside = paths.filter((p) => !under(p, ALLOWED));
  if (outside.length) reasons.push(`changes files outside the AI-approvable paths: ${list(outside)}`);
  const owned = paths.filter((p) => underCI(p, MANUAL) || base(p).toLowerCase() === 'conftest.py');
  if (owned.length) reasons.push(`changes owner-only files: ${list(owned)}`);
  const agent = paths.filter(isAgentInstructionFile);
  if (agent.length) reasons.push(`adds or changes agent instruction files: ${list(agent)}`);

  const opaque = [];
  const sensitive = new Set();
  for (const f of files) {
    const ext = base(f.filename).includes('.') ? base(f.filename).split('.').pop().toLowerCase() : '';
    const pureRename = f.status === 'renamed' && !f.changes;
    if ((ext && !TEXT_EXT.has(ext)) || (!f.patch && !pureRename)) { opaque.push(f.filename); continue; }
    if (!under(f.filename, SCAN) || !f.patch) continue;
    const isTest = f.filename.startsWith('tests/');
    // every added or removed line (a hunk body has no file headers, so "+++"/"---" lines are content)
    for (const line of f.patch.split('\n')) {
      if (/^[+-]/.test(line) && (SECURITY.test(line) || (isTest && TESTS.test(line)))) { sensitive.add(f.filename); break; }
    }
  }
  if (opaque.length) reasons.push(`changes files that can't be reviewed as text (binary, unusual type or too large): ${list(opaque)}`);
  if (sensitive.size) reasons.push(`changes security- or file-safety-sensitive lines in ${list([...sensitive])}`);
  return reasons;
}

// The per-PR ledger: one bot comment recording every review that started (whatever its outcome).
function readLedger(comments) {
  const c = comments.find((x) => x.user?.login === BOT && x.body?.includes(LEDGER));
  let starts = [];
  try {
    const m = /<!-- ai-review:data (.*?) -->/s.exec(c?.body ?? '');
    const parsed = m ? JSON.parse(m[1]) : [];
    if (Array.isArray(parsed)) starts = parsed.filter((s) => s && typeof s.at === 'string' && typeof s.by === 'string');
  } catch {}
  return { comment: c, starts };
}

function ledgerBody(starts, quota) {
  const counted = starts.filter((s) => s.by !== 'owner').length;
  return `${LEDGER}\n<sub>AI reviews started for this PR: ${starts.length} (${counted} of ${quota} automatic/collaborator reviews used).</sub>\n` +
    `<!-- ai-review:data ${JSON.stringify(starts).replace(/--/g, '\\u002d\\u002d')} -->`;
}

// Review starts recorded today (UTC) across the repository, from ledger comments updated today.
async function startsToday(github, repo) {
  const today = new Date().toISOString().slice(0, 10);
  const comments = await github.paginate(github.rest.issues.listCommentsForRepo, {
    ...repo, since: `${today}T00:00:00Z`, per_page: 100,
  });
  return comments.filter((c) => c.user?.login === BOT && c.body?.includes(LEDGER))
    .flatMap((c) => readLedger([c]).starts).filter((s) => s.at.startsWith(today));
}

module.exports = { pathRules, isAgentInstructionFile, readLedger, ledgerBody, startsToday, BOT };
