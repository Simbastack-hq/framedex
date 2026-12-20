// Hermetic checks for tools/contact-sheet.html. Node built-ins only.
// Run with: node --test tests/contact_sheet.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const html = readFileSync(new URL('../tools/contact-sheet.html', import.meta.url), 'utf8');
const coreSrc = /<script id="fdx-core">([\s\S]*?)<\/script>/.exec(html)[1];
const ctx = vm.createContext({ crypto: globalThis.crypto, TextEncoder });
vm.runInContext(coreSrc, ctx);
const C = ctx.FdxCore;
// Objects from the vm realm have other prototypes. Round-trip before deepEqual.
const plain = (v) => JSON.parse(JSON.stringify(v));
const demo = () => C.demoShortlist();
// Rejections are plain Errors built inside the vm realm. Accept exactly those,
// not a TypeError or RangeError from a bug.
const VmError = vm.runInContext('Error', ctx);
const vmRejection = (e) => e instanceof VmError && e.name === 'Error';

test('demo shortlist validates and keeps raw ids', () => {
  const stacks = C.validateShortlist(demo());
  assert.equal(stacks.length, 6);
  assert.deepEqual(plain(stacks.map((s) => s.rank)), [1, 2, 3, 4, 5, 1]);
  assert.ok(stacks[0].id.startsWith('/demo/'));
  assert.equal(stacks[0].copiedAssessment, true);
  assert.equal(stacks[1].copiedAssessment, false);
  assert.equal(stacks[4].time, null);
});

test('demo opens on the lioness JPEG with its RAW as the offline alternate', () => {
  const D = '/demo/serengeti-2024-08/';
  const data = demo();
  const stacks = C.validateShortlist(data);
  assert.equal(stacks[1].id, D + 'IMG_0520.JPG');
  assert.deepEqual(plain(stacks[1].alternates), [D + 'IMG_0520.CR3']);
  const previews = C.matchPreviews(stacks, []).byId;
  assert.equal(previews.get(D + 'IMG_0520.JPG').status, 'offline');
  assert.equal(previews.get(D + 'IMG_0520.CR3').status, 'unsupported');
  // Nine JPEG frames, one RAW and one clip. The fourth roller frame is gone.
  const ids = plain(stacks.flatMap((s) => C.members(s)));
  assert.equal(ids.length, 11);
  assert.ok(!ids.some((id) => id.includes('IMG_0736')));
  assert.deepEqual(plain(stacks[3].alternates), [D + 'IMG_0733.JPG', D + 'IMG_0735.JPG']);
  // The summary still adds up. Shown records, left out records and filter misses.
  assert.equal(data.summary.input_records, ids.length + data.omitted.length + data.summary.not_matching_filters);
});

test('every demo JPEG has its own tile in the 3 by 3 synthetic print', () => {
  const D = '/demo/serengeti-2024-08/';
  const plate = plain(C.demoPlate());
  const ids = plain(C.validateShortlist(demo()).flatMap((s) => C.members(s)));
  const jpegs = ids.filter((id) => id.endsWith('.JPG')).sort();
  assert.deepEqual(Object.keys(plate).sort(), jpegs);
  assert.equal(jpegs.length, 9);
  const cells = Object.values(plate).map(([col, row]) => row * 3 + col).sort((a, b) => a - b);
  assert.deepEqual(cells, [0, 1, 2, 3, 4, 5, 6, 7, 8]);
  // [column, row] from zero. Row 1 is the river burst, row 2 the singles, row 3 the roller burst.
  assert.deepEqual(['IMG_0412.JPG', 'IMG_0413.JPG', 'IMG_0414.JPG'].map((n) => plate[D + n]), [[0, 0], [1, 0], [2, 0]]);
  assert.deepEqual(['IMG_0520.JPG', 'IMG_0601.JPG', 'IMG_0810.JPG'].map((n) => plate[D + n]), [[0, 1], [1, 1], [2, 1]]);
  assert.deepEqual(['IMG_0733.JPG', 'IMG_0734.JPG', 'IMG_0735.JPG'].map((n) => plate[D + n]), [[0, 2], [1, 2], [2, 2]]);
  assert.equal(plate[D + 'IMG_0520.CR3'], undefined);
  assert.equal(plate[D + 'CLIP_0042.MOV'], undefined);
});

test('the demo print has one slot, holds a WebP once filled and is labelled synthetic', () => {
  // The slot name is assembled here so this file never contains it whole.
  const slot = '__FDX_' + 'PLATE__';
  const m = /const PLATE = '([^']*)';/.exec(html);
  assert.ok(m, 'the page script declares the print once');
  // Filled, it is one WebP data address. The bytes must carry a RIFF WEBP header and a payload.
  const webp = /^data:image\/webp;base64,([A-Za-z0-9+/]+={0,2})$/.exec(m[1]);
  const bytes = webp ? Buffer.from(webp[1], 'base64') : null;
  const isWebp = Boolean(bytes) && bytes.length > 12 && bytes.toString('latin1', 0, 4) === 'RIFF' &&
    bytes.toString('latin1', 8, 12) === 'WEBP' && bytes.readUInt32LE(4) + 8 === bytes.length;
  assert.ok(m[1] === slot || isWebp, 'empty slot or one embedded WebP');
  assert.ok(html.split(slot).length - 1 <= 1, 'the slot appears at most once');
  assert.match(html, /Synthetic demo/);
  assert.match(html, /Synthetic demo frame /);
  assert.match(html, /not a real photograph/);
  // Each tile is shown by drawing the print at three times its box and shifting it.
  assert.match(html, /\.plate img \{[^}]*width: 300%; height: 300%/);
  assert.match(html, /\.plate\[data-c="2"\] img \{ left: -200%; \}/);
  assert.match(html, /\.plate\[data-r="2"\] img \{ top: -200%; \}/);
});

test('the larger view sizes frames to fit and prefers one row', () => {
  const fit = (n, w, h) => plain(C.fitTiles(n, w, h, 16, 36, 340));
  // A laptop window. One frame fills the height, two and three sit side by side.
  assert.deepEqual(fit(1, 1280, 680), { cols: 1, tile: 966 });
  assert.deepEqual(fit(2, 1280, 680), { cols: 2, tile: 632 });
  assert.deepEqual(fit(3, 1280, 680), { cols: 3, tile: 416 });
  // Four frames are larger as two rows of two than as one row.
  assert.deepEqual(fit(4, 1280, 680), { cols: 2, tile: 444 });
  // A long burst keeps a readable size and scrolls.
  assert.deepEqual(fit(12, 1280, 680), { cols: 3, tile: 416 });
  // A phone shows each frame at full width, one under the other.
  assert.deepEqual(fit(2, 366, 620), { cols: 1, tile: 366 });
  assert.deepEqual(fit(3, 366, 620), { cols: 1, tile: 366 });
  // Odd input never yields an unusable grid.
  for (const [n, w, h] of [[0, 1280, 680], [3, 0, 0], [5, 200, -40], [2, NaN, NaN]]) {
    const r = fit(n, w, h);
    assert.ok(Number.isInteger(r.cols) && r.cols >= 1);
    assert.ok(Number.isInteger(r.tile) && r.tile >= 1);
  }
});

test('the page keeps the hooks that scripts and browser checks rely on', () => {
  for (const id of ['shortlist-input', 'decisions-input', 'preview-input', 'error', 'export-decisions', 'undo', 'open-shortlist',
    'open-decisions', 'attach-previews', 'clear-previews', 'load-demo', 'welcome', 'welcome-open', 'demo-note', 'demo-badge',
    'save-state', 'density', 'sheet', 'overview', 'guide', 'preview-note', 'c-photos', 'c-videos', 'grid-photos', 'grid-videos', 'live',
    'viewer', 'info', 'menu-button']) {
    assert.equal(html.split('id="' + id + '"').length - 1, 1, 'exactly one #' + id);
  }
  for (const hook of ["id: 'card-' + i", "class: 'card'", "'data-role': 'pick'", "'data-role': 'pin'", "'data-role': 'alt-' + n", "'data-role': 'view'"]) {
    assert.ok(html.includes(hook), hook);
  }
});

test('validation never mutates the source records', () => {
  const data = demo();
  const before = JSON.stringify(data);
  C.validateShortlist(data);
  C.readSummary(data);
  assert.equal(JSON.stringify(data), before);
});

test('a malformed item refuses the shortlist', () => {
  const cases = [
    (d) => { d.photos[0].alternates[1] = ''; },
    (d) => { d.photos[0].alternates[1] = ' \t\n'; },
    (d) => { d.photos[0].group.id = ''; },
    (d) => { d.photos[1].group.id = '   '; },
    (d) => { d.photos[0].id = '  '; },
    (d) => { d.photos[0].media_type = 'video'; },
    (d) => { d.photos[1].rank = 7; },
    (d) => { d.photos[0].rating_source = 'oracle'; },
    (d) => { d.photos[4].rating = 'keep'; },
    (d) => { d.photos[0].rating = 'cull'; },
    (d) => { d.photos[2].alternates = [d.photos[0].id]; d.photos[2].group = { kind: 'burst', id: 'x' }; },
    (d) => { d.photos[2].alternates = ['/x/a.jpg']; },
    (d) => { d.photos[0].group = { kind: 'burst' }; },
    (d) => { d.photos[0].evidence = 'text'; },
    (d) => { d.photos[0].scene = { html: '<b>x</b>' }; },
    (d) => { d.photos[0].id = ''; },
    (d) => { delete d.omitted; },
    (d) => { d.videos = {}; },
  ];
  for (const mutate of cases) {
    const d = demo();
    mutate(d);
    assert.throws(() => C.validateShortlist(d), vmRejection);
  }
  assert.throws(() => C.validateShortlist([]), /fdx-selects/);
  assert.throws(() => C.parseJson('{"a":'), /not valid JSON/);
  const blankAlt = demo();
  blankAlt.photos[3].alternates[0] = ' ';
  assert.throws(() => C.validateShortlist(blankAlt), /empty alternate id/);
  const blankGroup = demo();
  blankGroup.photos[3].group.id = '\t';
  assert.throws(() => C.validateShortlist(blankGroup), /group with an empty id/);
});

test('summary fields are best effort and never refuse the file', () => {
  const d = demo();
  d.summary = { photos: { requested: -1, returned: 'x' }, omitted_by_reason: { 'Bad Key': 2, editor_cull: 1.5 }, filters: { keywords: [3] } };
  assert.equal(C.validateShortlist(d).length, 6);
  const s = plain(C.readSummary(d));
  assert.deepEqual(s.blocks[0], { label: 'photos', requested: null, returned: null, shortfall: null, over: null });
  assert.deepEqual(s.reasons, []);
  assert.deepEqual(s.filters, []);
});

test('errors never echo input values', () => {
  const d = demo();
  d.photos[0].media_type = '<img src=x onerror=alert(1)>';
  assert.throws(() => C.validateShortlist(d), (e) => !e.message.includes('<img'));
});

test('markup in metadata stays plain text data', () => {
  const d = demo();
  d.photos[0].scene = '<script>alert(1)</script>';
  assert.equal(C.validateShortlist(d)[0].scene, '<script>alert(1)</script>');
});

test('fingerprint ignores key order and changes with content', async () => {
  const a = demo();
  const shaA = await C.fingerprint(a);
  assert.match(shaA, /^[0-9a-f]{64}$/);
  const reordered = { omitted: a.omitted, summary: a.summary, videos: a.videos, photos: a.photos };
  assert.equal(await C.fingerprint(reordered), shaA);
  const changed = demo();
  changed.photos[0].scene += '.';
  assert.notEqual(await C.fingerprint(changed), shaA);
});

test('decisions round trip and stay separate from machine fields', async () => {
  const data = demo();
  const stacks = C.validateShortlist(data);
  const sha = await C.fingerprint(data);
  const state = C.initialState(stacks);
  state[0] = { chosen: stacks[0].alternates[1], picked: true, pinned: true };
  state[2] = { chosen: stacks[2].id, picked: false, pinned: false };
  const doc = plain(C.buildDecisions(stacks, state, sha, true, '2026-12-20T00:00:00Z'));
  assert.equal(doc.format, 'fdx-contact-sheet-decisions');
  assert.deepEqual(Object.keys(doc.decisions[0]).sort(), ['chosen', 'id', 'media_type', 'pinned', 'rank', 'state']);
  assert.equal(doc.decisions[0].id, stacks[0].id);
  assert.deepEqual(plain(C.parseDecisions(doc, stacks, sha)), plain(state));
});

test('stale or mismatched decisions are refused', async () => {
  const data = demo();
  const stacks = C.validateShortlist(data);
  const sha = await C.fingerprint(data);
  const good = () => plain(C.buildDecisions(stacks, C.initialState(stacks), sha, true, null));
  const bad = [
    (d) => { d.shortlist_sha256 = '0'.repeat(64); },
    (d) => { d.format = 'other'; },
    (d) => { d.version = 2; },
    (d) => { d.extra = 1; },
    (d) => { d.decisions.pop(); },
    (d) => { d.decisions[1] = { ...d.decisions[0] }; },
    (d) => { d.decisions[0].id = '/other/shoot/IMG_0413.JPG'; },
    (d) => { d.decisions[0].chosen = stacks[1].id; },
    (d) => { d.decisions[0].pinned = true; d.decisions[0].state = 'unpicked'; },
    (d) => { d.decisions[0].state = 'maybe'; },
    (d) => { d.decisions[0].rank = 9; },
    (d) => { d.decisions[0].note = 'x'; },
  ];
  assert.ok(C.parseDecisions(good(), stacks, sha));
  for (const mutate of bad) {
    const d = good();
    mutate(d);
    assert.throws(() => C.parseDecisions(d, stacks, sha), vmRejection);
  }
});

test('decisions from another shoot do not apply', async () => {
  const other = demo();
  other.photos[3].scene = 'A different shoot';
  const stacksOther = C.validateShortlist(other);
  const shaOther = await C.fingerprint(other);
  const doc = plain(C.buildDecisions(stacksOther, C.initialState(stacksOther), shaOther, false, null));
  const data = demo();
  const sha = await C.fingerprint(data);
  assert.notEqual(sha, shaOther);
  assert.throws(() => C.parseDecisions(doc, C.validateShortlist(data), sha), /different or changed/);
});

test('previews match one exact name only, never guess', () => {
  const d = demo();
  d.photos[2].id = '/a/IMG_0001.JPG';
  d.photos[4].id = '/b/IMG_0001.JPG';
  const stacks = C.validateShortlist(d);
  const f = (name, size = 10, lastModified = 1) => ({ name, size, lastModified });
  const files = [
    f('IMG_0413.JPG'),                               // one file, one id
    f('IMG_0412.JPG', 10), f('IMG_0412.JPG', 11),    // two different files, same name
    f('IMG_0001.JPG'),                               // name shared by two ids
    f('img_0414.jpg'),                               // case differs, no match
    f('IMG_0520.CR3'), f('stranger.png'),
  ];
  const { byId, unusedFiles } = C.matchPreviews(stacks, files);
  const D = '/demo/serengeti-2024-08/';
  assert.equal(byId.get(D + 'IMG_0413.JPG').status, 'matched');
  assert.equal(byId.get(D + 'IMG_0413.JPG').expect, 'jpeg');
  assert.equal(byId.get(D + 'IMG_0413.JPG').index, 0);
  assert.equal(byId.get(D + 'IMG_0412.JPG').status, 'file-ambiguous');
  assert.equal(byId.get('/a/IMG_0001.JPG').status, 'name-shared');
  assert.equal(byId.get('/b/IMG_0001.JPG').status, 'name-shared');
  assert.equal(byId.get(D + 'IMG_0414.JPG').status, 'offline');
  assert.equal(byId.get(D + 'IMG_0520.CR3').status, 'unsupported');
  assert.equal(byId.get(D + 'CLIP_0042.MOV').status, 'video');
  assert.equal(unusedFiles, 2);
});

test('files with one name never collapse by size or date', () => {
  const stacks = C.validateShortlist(demo());
  const D = '/demo/serengeti-2024-08/';
  const twin = () => ({ name: 'IMG_0601.JPG', size: 2048, lastModified: 1723725944000 });
  // Two different files with identical name, size and date stay ambiguous.
  assert.equal(C.matchPreviews(stacks, [twin(), twin()]).byId.get(D + 'IMG_0601.JPG').status, 'file-ambiguous');
  // Picking the same name again in a later attach keeps it ambiguous for good.
  const picks = [twin()];
  assert.equal(C.matchPreviews(stacks, picks).byId.get(D + 'IMG_0601.JPG').status, 'matched');
  picks.push(twin());
  assert.equal(C.matchPreviews(stacks, picks).byId.get(D + 'IMG_0601.JPG').status, 'file-ambiguous');
  picks.push({ name: 'IMG_0734.JPG', size: 1, lastModified: 1 });
  const later = C.matchPreviews(stacks, picks).byId;
  assert.equal(later.get(D + 'IMG_0601.JPG').status, 'file-ambiguous');
  assert.equal(later.get(D + 'IMG_0734.JPG').status, 'matched');
  assert.equal(later.get(D + 'IMG_0734.JPG').index, 2);
  // Clearing previews means matching against an empty list again.
  const cleared = C.matchPreviews(stacks, []).byId;
  assert.equal(cleared.get(D + 'IMG_0601.JPG').status, 'offline');
  assert.equal(C.matchPreviews(stacks, [twin()]).byId.get(D + 'IMG_0601.JPG').status, 'matched');
});

test('the largest possible export of the demo is measured exactly', async () => {
  const data = demo();
  const stacks = C.validateShortlist(data);
  const sha = await C.fingerprint(data);
  const longest = (s) => C.members(s).reduce((a, b) => (Buffer.byteLength(JSON.stringify(b)) > Buffer.byteLength(JSON.stringify(a)) ? b : a));
  const state = stacks.map((s) => ({ chosen: longest(s), picked: false, pinned: false }));
  const text = C.serializeDecisions(C.buildDecisions(stacks, state, sha, false, '+275760-09-13T00:00:00.000Z'));
  assert.equal(C.decisionsCeiling(stacks), Buffer.byteLength(text));
  const normal = C.serializeDecisions(C.buildDecisions(stacks, C.initialState(stacks), sha, true, new Date(0).toISOString()));
  assert.ok(Buffer.byteLength(normal) <= C.decisionsCeiling(stacks));
});

test('decisions for any shortlist under the size cap fit the decisions cap', () => {
  const L = C.LIMITS;
  const item = (id, n, alternates = []) => ({ id, media_type: 'image', rating: null, rating_source: 'none', creation_time: null,
    scene: null, group: alternates.length ? { kind: 'burst', id: 'g' } : null, alternates, evidence: [], rank: n + 1 });
  const shell = (photos) => ({ photos, videos: [], summary: {}, omitted: [] });
  // Control characters cost six bytes in JSON on both sides. Each id is written
  // twice in decisions (id and chosen), so this is the worst ratio per byte read.
  const ctl = '\u0001'.repeat(2040);
  const heavy = shell(Array.from({ length: L.items }, (_, n) => item('/x/' + n + ctl, n)));
  const heavyBytes = Buffer.byteLength(JSON.stringify(heavy));
  assert.ok(heavyBytes <= L.shortlistBytes, 'fixture must be a shortlist the page accepts');
  assert.ok(heavyBytes > 0.98 * L.shortlistBytes, 'fixture should sit near the cap');
  const stacks = C.validateShortlist(heavy);
  assert.ok(C.decisionsCeiling(stacks) <= L.decisionsBytes);
  // Long plain names with a longer alternate chosen.
  const wide = shell(Array.from({ length: L.items }, (_, n) => item('/y/' + n + 'a'.repeat(3000), n, ['/z/' + n + 'b'.repeat(L.id - 10)])));
  assert.ok(Buffer.byteLength(JSON.stringify(wide)) <= L.shortlistBytes);
  assert.ok(C.decisionsCeiling(C.validateShortlist(wide)) <= L.decisionsBytes);
  // A record set whose export could not be reopened is refused up front.
  const tooBig = shell(Array.from({ length: L.items }, (_, n) => item('/x/' + n + '\u0001'.repeat(2300), n)));
  assert.throws(() => C.validateShortlist(tooBig), /too large to reopen/);
});

test('file content must really be JPEG or PNG', () => {
  assert.equal(C.sniff(Uint8Array.from([0xff, 0xd8, 0xff, 0xe0])), 'jpeg');
  assert.equal(C.sniff(Uint8Array.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])), 'png');
  assert.equal(C.sniff(new TextEncoder().encode('<svg onload=x>')), null);
  assert.equal(C.sniff(new Uint8Array()), null);
});

test('display names drop folders', () => {
  assert.equal(C.basename('/Volumes/SSD/2024-08/IMG_1.JPG'), 'IMG_1.JPG');
  assert.equal(C.basename('C:\\shoot\\IMG_2.png'), 'IMG_2.png');
});

test('page makes no outside requests and stores nothing', () => {
  assert.match(html, /Content-Security-Policy" content="default-src 'none';/);
  const banned = [/\bfetch\(/, /XMLHttpRequest/, /WebSocket/, /sendBeacon/, /localStorage/, /sessionStorage/,
    /indexedDB/, /innerHTML/, /outerHTML/, /insertAdjacentHTML/, /document\.write/, /\beval\(/, /new Function/,
    /<link\b/, /@import/, /url\(http/, /src="http/, /href="http/, /webkitdirectory/];
  for (const re of banned) assert.doesNotMatch(html, re, String(re));
  // The only absolute URL is the SVG namespace, used to draw the icons. It is a name, not a request.
  const urls = html.match(/https?:\/\/[^\s"'<>)]+/g) || [];
  assert.deepEqual([...new Set(urls)], ['http://www.w3.org/2000/svg']);
});
