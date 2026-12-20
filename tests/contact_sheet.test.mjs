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

test('demo opens on the lioness JPEG with its RAW as the proxied alternate', () => {
  const D = '/demo/serengeti-2024-08/';
  const data = demo();
  const stacks = C.validateShortlist(data);
  assert.equal(stacks[1].id, D + 'IMG_0520.JPG');
  assert.deepEqual(plain(stacks[1].alternates), [D + 'IMG_0520.CR3']);
  const previews = C.matchPreviews(stacks, []).byId;
  assert.equal(previews.get(D + 'IMG_0520.JPG').status, 'offline');
  assert.deepEqual(plain(previews.get(D + 'IMG_0520.CR3')), { status: 'raw-proxy', proxy: D + 'IMG_0520.JPG' });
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
    'viewer', 'info', 'menu-button', 'load-demo-v1', 'switch', 'views', 'hide-picked', 'coverage', 'coverage-text', 'show-gaps', 'pager',
    'page-prev', 'page-next', 'page-pos', 'sec-videos', 'gaps-panel', 'gap-list', 'gaps-more', 'v-flag',
    'n-suggested', 'n-second', 'n-all', 'n-picked']) {
    assert.equal(html.split('id="' + id + '"').length - 1, 1, 'exactly one #' + id);
  }
  for (const view of ['suggested', 'second', 'all', 'picked']) assert.equal(html.split('data-view="' + view + '"').length - 1, 1, view);
  for (const hook of ["id: 'card-' + i", "class: 'card'", "'data-role': 'pick'", "'data-role': 'pin'", "'data-role': 'alt-' + n", "'data-role': 'view'",
    "'data-role': 'flag'", "' is-picked'", "' is-second'", "' is-rescued'"]) {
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
  assert.equal(byId.get(D + 'IMG_0520.CR3').status, 'raw-proxy');
  assert.equal(byId.get(D + 'CLIP_0042.MOV').status, 'video');
  assert.equal(unusedFiles, 2);
});

// A shortlist with one stack per case. Each stack is the primary plus its alternates.
const pairs = (...stacks) => C.validateShortlist({
  photos: stacks.map(([id, kind, alternates = []], n) => ({ id, media_type: 'image', rating: 'keep', rating_source: 'editor',
    creation_time: null, scene: null, group: kind ? { kind, id: 'g' + n } : null, alternates, evidence: [], rank: n + 1 })),
  videos: [], summary: {}, omitted: [],
});

test('a RAW borrows its JPEG only in an exact known pair', () => {
  const stacks = pairs(
    ['/s/A_1.CR3', 'raw_jpeg', ['/s/A_1.JPG']],          // RAW primary, exact pair
    ['/s/B_1.NEF', 'raw_jpeg', ['/s/B_1.jpeg']],         // jpeg spelling is still a JPEG
    ['/s/C_1.CR3', 'burst', ['/s/C_1.JPG']],             // burst never lends
    ['/s/D_1.CR3', 'raw_jpeg', ['/s/D_2.JPG']],          // names differ
    ['/s/E_1.CR3', 'raw_jpeg', ['/t/E_1.JPG']],          // folders differ
    ['/s/F_1.CR3', 'raw_jpeg', ['/s/f_1.JPG']],          // case differs
    ['/s/G_1.CR3', 'raw_jpeg', ['/s/G_1.JPG', '/s/G_1.DNG']], // three files is not an exact pair
    ['/s/H_1.CR3', 'raw_jpeg', ['/s/H_1.PNG']],          // a PNG is not the camera JPEG
    ['/s/I_1.ARW', 'RAW_JPEG', ['/s/I_1.JPG']],          // unknown group kind
    ['/s/J_1.CR3', null],                                // no group
    ['/a/K_1.CR3', 'raw_jpeg', ['/a/K_1.JPG']],          // RAW name shared with /b/K_1.CR3
    ['/b/K_1.CR3', 'raw_jpeg', ['/b/K_1.JPG']],
  );
  const { byId } = C.matchPreviews(stacks, []);
  const st = (id) => plain(byId.get(id));
  assert.deepEqual(st('/s/A_1.CR3'), { status: 'raw-proxy', proxy: '/s/A_1.JPG' });
  assert.deepEqual(st('/s/B_1.NEF'), { status: 'raw-proxy', proxy: '/s/B_1.jpeg' });
  for (const id of ['/s/C_1.CR3', '/s/D_1.CR3', '/s/E_1.CR3', '/s/F_1.CR3', '/s/G_1.CR3', '/s/G_1.DNG', '/s/H_1.CR3', '/s/I_1.ARW', '/s/J_1.CR3']) {
    assert.deepEqual(st(id), { status: 'raw' }, id);
  }
  assert.deepEqual(st('/a/K_1.CR3'), { status: 'raw' });
  assert.deepEqual(st('/b/K_1.CR3'), { status: 'raw' });
  assert.equal(st('/a/K_1.JPG').status, 'name-shared');
  // The decision still names the RAW. Nothing about the record changes.
  const state = C.initialState(stacks);
  assert.equal(C.buildDecisions(stacks, state, 'f'.repeat(64), false, null).decisions[0].chosen, '/s/A_1.CR3');
});

test('HEIC, TIFF and Photos items are unsupported, not RAW', () => {
  const stacks = pairs(['/s/IMG_1.HEIC', null], ['/s/IMG_2.tif', null], ['/s/IMG_3.TIFF', null],
    ['photos:9F1C2A7E-0000-4000-8000-000000000001', null], ['/s/IMG_4.dng', null], ['/s/IMG_5.HEIC', 'raw_jpeg', ['/s/IMG_5.JPG']]);
  const { byId } = C.matchPreviews(stacks, []);
  for (const id of ['/s/IMG_1.HEIC', '/s/IMG_2.tif', '/s/IMG_3.TIFF', 'photos:9F1C2A7E-0000-4000-8000-000000000001', '/s/IMG_5.HEIC']) {
    assert.equal(byId.get(id).status, 'unsupported', id);
  }
  assert.equal(byId.get('/s/IMG_4.dng').status, 'raw');
});

// Stand-ins for File objects. Identity is the object, as in the page.
const file = (name, size = 10) => ({ name, size, lastModified: 1 });

test('a newly ambiguous name loses its preview before any check runs', () => {
  const stacks = C.validateShortlist(demo());
  const D = '/demo/serengeti-2024-08/';
  const first = file('IMG_0601.JPG', 2048);
  let files = [first];
  let { byId } = C.matchPreviews(stacks, files);
  let { interim, release } = C.carryPreviews(new Map(), byId, files);
  assert.equal(interim.get(D + 'IMG_0601.JPG').status, 'matched');
  assert.equal(interim.get(D + 'IMG_0601.JPG').file, first);
  assert.deepEqual(plain(release), []);
  // The page then checks and decodes it. Pretend it showed.
  const shownMap = new Map(interim);
  shownMap.set(D + 'IMG_0601.JPG', { ...interim.get(D + 'IMG_0601.JPG'), status: 'shown', url: 'blob:a' });
  // Same file again in a later attach would be the same name twice. Equal size and date do not help.
  files = [first, file('IMG_0601.JPG', 2048)];
  ({ byId } = C.matchPreviews(stacks, files));
  ({ interim, release } = C.carryPreviews(shownMap, byId, files));
  assert.equal(interim.get(D + 'IMG_0601.JPG').status, 'file-ambiguous');
  assert.equal(interim.get(D + 'IMG_0601.JPG').url, undefined);
  assert.deepEqual(plain(release), ['blob:a']);
  // The old map is not touched, so a stale run cannot leak into the new one.
  assert.equal(shownMap.get(D + 'IMG_0601.JPG').url, 'blob:a');
});

test('a shown preview carries over only for the very same file', () => {
  const stacks = C.validateShortlist(demo());
  const D = '/demo/serengeti-2024-08/';
  const a = file('IMG_0601.JPG'), b = file('IMG_0734.JPG');
  const shown = new Map(C.matchPreviews(stacks, [a]).byId);
  shown.set(D + 'IMG_0601.JPG', { status: 'shown', url: 'blob:a', file: a, expect: 'jpeg', index: 0 });
  const files = [a, b];
  const { interim, release } = C.carryPreviews(shown, C.matchPreviews(stacks, files).byId, files);
  assert.equal(interim.get(D + 'IMG_0601.JPG').status, 'shown');
  assert.equal(interim.get(D + 'IMG_0601.JPG').url, 'blob:a');
  assert.equal(interim.get(D + 'IMG_0734.JPG').status, 'matched');
  assert.deepEqual(plain(release), []);
  // A different File object under the same id is checked again and the old address goes.
  const other = file('IMG_0601.JPG');
  const swapped = new Map(shown);
  swapped.set(D + 'IMG_0601.JPG', { status: 'shown', url: 'blob:a', file: other });
  const again = C.carryPreviews(swapped, C.matchPreviews(stacks, [a]).byId, [a]);
  assert.equal(again.interim.get(D + 'IMG_0601.JPG').status, 'matched');
  assert.deepEqual(plain(again.release), ['blob:a']);
  // A file that failed to decode is checked again, never carried as shown.
  const failed = new Map(shown);
  failed.set(D + 'IMG_0601.JPG', { status: 'undecodable', file: a });
  assert.equal(C.carryPreviews(failed, C.matchPreviews(stacks, [a]).byId, [a]).interim.get(D + 'IMG_0601.JPG').status, 'matched');
});

test('reattaching after Clear previews starts clean', () => {
  const stacks = C.validateShortlist(demo());
  const D = '/demo/serengeti-2024-08/';
  const a = file('IMG_0601.JPG');
  // Clear previews resets to an empty map and an empty file list.
  const cleared = C.matchPreviews(stacks, []).byId;
  const { interim, release } = C.carryPreviews(cleared, C.matchPreviews(stacks, [a]).byId, [a]);
  assert.equal(interim.get(D + 'IMG_0601.JPG').status, 'matched');
  assert.equal(interim.get(D + 'IMG_0601.JPG').file, a);
  assert.deepEqual(plain(release), []);
});

test('a broken image is never counted as shown', () => {
  const D = '/demo/serengeti-2024-08/';
  const byId = new Map([
    [D + 'IMG_0520.JPG', { status: 'shown', url: 'blob:j' }],
    [D + 'IMG_0520.CR3', { status: 'raw-proxy', proxy: D + 'IMG_0520.JPG' }],
    [D + 'IMG_0601.JPG', { status: 'undecodable' }],
    [D + 'IMG_0734.JPG', { status: 'matched' }],
    [D + 'IMG_0810.JPG', { status: 'shown' }],            // no address, not shown
    [D + 'IMG_0412.JPG', { status: 'file-ambiguous' }],
    [D + 'IMG_0413.JPG', { status: 'bad' }],
  ]);
  const t = plain(C.tallyPreviews(byId));
  assert.deepEqual(t, { shown: 1, rawPreviews: 0, proxies: 1, offline: 0, shared: 0, ambiguous: 1, refused: 2, checking: 1 });
  // Once the JPEG fails, its RAW stops counting as a proxy too.
  byId.set(D + 'IMG_0520.JPG', { status: 'undecodable' });
  assert.equal(C.tallyPreviews(byId).proxies, 0);
  assert.equal(C.tallyPreviews(byId).shown, 0);
});

test('the page invalidates previews before it awaits and decodes before it counts', () => {
  const body = /async function attachPreviews\(list\) \{([\s\S]*?)\n  \}\n/.exec(html)[1];
  const firstAwait = body.search(/\bawait [A-Za-z(]/);
  const carry = body.indexOf('C.carryPreviews(');
  assert.ok(firstAwait > 0, 'the attach flow awaits file checks');
  assert.ok(carry > 0 && carry < firstAwait, 'carryPreviews runs before the first await');
  assert.ok(body.indexOf('S.previews = interim') < firstAwait, 'the interim map is shown before the first await');
  assert.ok(body.includes('await decodes(url)'), 'every preview is decoded before it counts');
  assert.ok(body.includes('URL.revokeObjectURL(url)'), 'a failed decode releases its address');
  assert.equal((body.match(/t !== T\.previews/g) || []).length, 3, 'every await is followed by a staleness check');
});

test('mixed drops say so instead of skipping files', () => {
  const k = (...names) => plain(C.classifyDrop(names));
  assert.deepEqual(k('shortlist.json'), { kind: 'shortlist', other: 0 });
  assert.deepEqual(k('shortlist.json', 'IMG_1.JPG'), { kind: 'mixed', other: 0 });
  assert.deepEqual(k('shortlist.JSON', 'notes.txt'), { kind: 'mixed', other: 1 });
  assert.deepEqual(k('a.json', 'b.json'), { kind: 'several-json', other: 0 });
  assert.deepEqual(k('IMG_1.JPG', 'IMG_2.png'), { kind: 'previews', other: 0 });
  assert.deepEqual(k('IMG_1.JPG', 'IMG_1.CR3'), { kind: 'previews', other: 1 });
  assert.deepEqual(k('IMG_1.CR3'), { kind: 'none', other: 1 });
  assert.deepEqual(k(), { kind: 'none', other: 0 });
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

// ---- whole-shoot manifests (fdx-cull) ----------------------------------------
const cullDemo = () => C.demoCull();
const D = '/demo/serengeti-2024-08/';

test('the whole-shoot demo checks out and has a frame worth rescuing', () => {
  const m = C.validateCull(cullDemo());
  assert.equal(m.stacks.length, 7);
  assert.deepEqual(plain(m.suggested), [0, 1, 2, 3]);
  assert.equal(m.frames, 10);
  assert.equal(m.inputRecords, 15);
  assert.equal(m.inputRecords, m.frames + m.gaps.length);
  // The giraffe is unrated, untimed and outside the suggestions. It is not a reject.
  const giraffe = m.stacks.findIndex((s) => s.id === D + 'IMG_0810.JPG');
  assert.ok(giraffe >= 0 && !m.suggested.includes(giraffe));
  assert.equal(m.stacks[giraffe].rating, null);
  assert.equal(m.stacks[giraffe].time, null);
  // Earlier rejects stay on the sheet with their source as evidence.
  const rejects = plain(m.stacks.filter((s) => s.rating === 'cull').map((s) => [C.basename(s.id), s.source]));
  assert.deepEqual(rejects, [['IMG_0414.JPG', 'editor'], ['IMG_0735.JPG', 'editor']]);
  assert.ok(m.stacks[5].evidence.includes('editor rated cull'));
  // The rejected roller is a non-primary. As in cull.py its scene is dropped and the evidence says so.
  assert.equal(m.stacks[6].scene, null);
  assert.ok(m.stacks[6].evidence.some((e) => e.startsWith('editor rejected this non-primary frame') && e.endsWith('scene dropped')));
  // The kept non-primary uses the same note as fdx-selects.
  assert.ok(m.stacks[0].evidence.includes('editor kept this non-primary frame, its assessment is copied'));
  // The non-primary keep is labelled as copied, as in fdx-selects.
  assert.equal(m.stacks[0].copiedAssessment, true);
  // Every demo JPEG has a tile, so every frame on the demo sheet can be judged by eye.
  const plate = plain(C.demoPlate());
  for (const id of m.stacks.flatMap((s) => C.members(s))) if (id.endsWith('.JPG')) assert.ok(plate[id], id);
  assert.equal(C.matchPreviews(m.stacks, []).byId.get(D + 'IMG_0520.CR3').status, 'raw-proxy');
});

test('a shortlist reader refuses a whole-shoot manifest and the reverse', () => {
  assert.throws(() => C.validateShortlist(cullDemo()), /whole-shoot cull manifest/);
  assert.throws(() => C.validateCull(demo()), /fdx-cull/);
  // The envelope keeps photos out of the top level, so an older page finds no "photos" and refuses it.
  assert.equal(Object.prototype.hasOwnProperty.call(cullDemo(), 'photos'), false);
});

test('coverage checks refuse an inconsistent manifest', () => {
  const cases = [
    (d) => { d.input_records += 1; },
    (d) => { d.input_records = '15'; },
    (d) => { d.suggested.push(D + 'IMG_0414.JPG'); },          // an earlier reject
    (d) => { d.suggested.push(d.suggested[0]); },              // repeated
    (d) => { d.suggested.push(D + 'IMG_0412.JPG'); },          // an alternate, not a leader
    (d) => { d.suggested.push('/elsewhere/IMG_1.JPG'); },      // not on the sheet
    (d) => { d.suggested = 'all'; },
    (d) => { d.gaps.push({ id: D + 'IMG_0601.JPG', reason: 'non_image' }); d.input_records++; }, // non duplicate gap on the sheet
    (d) => { d.gaps.push({ id: '/x/ghost.JPG', reason: 'duplicate' }); d.input_records++; },    // duplicate of nothing
    (d) => { d.gaps[0].note = 'x'; },
    (d) => { d.gaps[0].reason = 'Bad Reason'; },
    (d) => { d.gaps[0].id = ' '; },
    (d) => { d.gaps[0] = 'x'; },
    (d) => { d.sheet.videos.push(demo().videos[0]); },
    (d) => { d.sheet.omitted.push({ id: '/x', reason: 'editor_cull' }); },
    (d) => { d.extra = true; },
    (d) => { delete d.gaps; },
    (d) => { d.version = 2; },
    (d) => { d.sheet.photos[2].rank = 9; },
    (d) => { d.sheet.photos[2].alternates = [D + 'IMG_0412.JPG']; d.sheet.photos[2].group = { kind: 'burst', id: 'x' }; },
    (d) => { d.sheet.photos[4].rating = 'cull'; },              // a cull needs a source
    (d) => { d.sheet.photos[0].rating = 'maybe'; },
    (d) => { d.sheet.photos[0].media_type = 'video'; },
  ];
  assert.ok(C.validateCull(cullDemo()));
  for (const mutate of cases) {
    const d = cullDemo();
    mutate(d);
    assert.throws(() => C.validateCull(d), vmRejection, mutate.toString());
  }
  // Rows without an id are named #<row>. One may share a name with an id that looks the same.
  const d = cullDemo();
  d.gaps.push({ id: '#3', reason: 'malformed_record' });
  d.input_records++;
  assert.equal(C.validateCull(d).gaps.length, 6);
  // Errors never repeat a value from the file.
  const bad = cullDemo();
  bad.suggested.push('<img src=x onerror=alert(1)>');
  assert.throws(() => C.validateCull(bad), (e) => !e.message.includes('<img'));
});

test('a shortlist still refuses a cull rating and keeps its own limits', () => {
  const d = demo();
  d.photos[0].rating = 'cull';
  assert.throws(() => C.validateShortlist(d), /does not fit its source/);
  assert.equal(C.LIMITS.items, 2000);
  assert.equal(C.LIMITS.shortlistBytes, 25e6);
  assert.equal(C.LIMITS.stacks, 12000);
});

test('views list the right stacks in the right order', () => {
  const m = C.validateCull(cullDemo());
  const chrono = plain(C.chronoOrder(m.stacks));
  // Recorded text order. The river reject sits beside its burst. The untimed giraffe comes last.
  assert.deepEqual(chrono.map((i) => C.basename(m.stacks[i].id)),
    ['IMG_0413.JPG', 'IMG_0414.JPG', 'IMG_0520.JPG', 'IMG_0601.JPG', 'IMG_0734.JPG', 'IMG_0735.JPG', 'IMG_0810.JPG']);
  const state = C.initialState(m.stacks, true);
  assert.ok(state.every((st) => !st.picked && !st.second && !st.pinned), 'nothing is picked or flagged for the editor');
  const list = (view, hide = false) => plain(C.viewList(view, m.suggested, chrono, state, hide));
  assert.deepEqual(list('suggested'), [0, 1, 2, 3]);
  assert.deepEqual(list('second'), []);
  assert.deepEqual(list('picked'), []);
  assert.deepEqual(list('all'), chrono);
  // Pick the giraffe and a suggestion, flag the culled roller.
  state[4] = { ...state[4], picked: true };
  state[1] = { ...state[1], picked: true };
  state[6] = { ...state[6], second: true };
  assert.deepEqual(list('picked'), [1, 4]);                     // time order, untimed last
  assert.deepEqual(list('second'), [6]);
  assert.deepEqual(list('all', true), chrono.filter((i) => i !== 1 && i !== 4));
  assert.deepEqual(list('suggested'), [0, 1, 2, 3]);           // suggestion order never changes
  assert.deepEqual(plain(C.viewCounts(m.suggested, chrono, state)), { suggested: 4, second: 1, all: 7, picked: 2 });
  // The flag and the pick are independent.
  state[6] = { ...state[6], picked: true };
  assert.deepEqual(list('second'), [6]);
  assert.deepEqual(list('picked'), [1, 6, 4]);
});

test('stepping stays consistent when a stack leaves the view', () => {
  const list = [5, 2, 9, 4];
  assert.equal(C.neighbour(list, 2, 1, 1), 9);
  assert.equal(C.neighbour(list, 2, 1, -1), 5);
  assert.equal(C.neighbour(list, 5, 0, -1), -1);
  assert.equal(C.neighbour(list, 4, 3, 1), -1);
  // Stack 2 was at place 1 and was just hidden. Next lands on what took its place, previous on what was before it.
  const after = [5, 9, 4];
  assert.equal(C.neighbour(after, 2, 1, 1), 9);
  assert.equal(C.neighbour(after, 2, 1, -1), 5);
  assert.equal(C.neighbour([], 2, 0, 1), -1);
  assert.equal(C.neighbour(after, 2, 3, 1), -1);
});

test('whole-shoot decisions round trip with flags, rescues and swaps', async () => {
  const data = cullDemo();
  const m = C.validateCull(data);
  const sha = await C.fingerprint(data);
  const state = C.initialState(m.stacks, true);
  state[4] = { ...state[4], picked: true };                                   // rescue the giraffe
  state[6] = { ...state[6], picked: true, pinned: true, second: true };       // rescue a model cull
  state[0] = { ...state[0], chosen: m.stacks[0].alternates[0], second: true }; // swap without picking
  const doc = plain(C.buildDecisions(m.stacks, state, sha, true, '2026-12-20T00:00:00Z', true));
  assert.equal(doc.format, 'fdx-contact-sheet-decisions');
  assert.equal(doc.version, 2);
  assert.equal(doc.manifest_sha256, sha);
  assert.equal(doc.shortlist_sha256, undefined);
  assert.equal(doc.decisions.length, 7);
  assert.deepEqual(Object.keys(doc.decisions[0]).sort(), ['chosen', 'id', 'media_type', 'pinned', 'rank', 'second_look', 'state']);
  assert.equal(doc.decisions[0].state, 'unpicked');
  assert.equal(doc.decisions[0].chosen, D + 'IMG_0412.JPG');
  assert.deepEqual(plain(C.parseDecisions(doc, m.stacks, sha, true)), plain(state));
  // Machine ratings never enter the file.
  assert.ok(!JSON.stringify(doc).includes('cull"'));
});

test('whole-shoot decisions bind to their manifest and their kind', async () => {
  const data = cullDemo();
  const m = C.validateCull(data);
  const sha = await C.fingerprint(data);
  const good = () => plain(C.buildDecisions(m.stacks, C.initialState(m.stacks, true), sha, true, null, true));
  const bad = [
    (d) => { d.manifest_sha256 = '0'.repeat(64); },
    (d) => { d.shortlist_sha256 = d.manifest_sha256; delete d.manifest_sha256; },
    (d) => { d.version = 1; },
    (d) => { d.decisions.pop(); },
    (d) => { delete d.decisions[0].second_look; },
    (d) => { d.decisions[0].second_look = 'yes'; },
    (d) => { d.decisions[0].pinned = true; },                  // a pin needs a pick
    (d) => { d.decisions[0].chosen = D + 'IMG_0601.JPG'; },    // outside its stack
    (d) => { d.decisions[1] = { ...d.decisions[0] }; },
    (d) => { d.extra = 1; },
  ];
  assert.ok(C.parseDecisions(good(), m.stacks, sha, true));
  for (const mutate of bad) {
    const d = good();
    mutate(d);
    assert.throws(() => C.parseDecisions(d, m.stacks, sha, true), vmRejection, mutate.toString());
  }
  // A whole-shoot file never opens on a shortlist and a shortlist file never opens on a whole shoot.
  assert.throws(() => C.parseDecisions(good(), m.stacks, sha, false), /not a shortlist/);
  const v1 = demo();
  const v1Stacks = C.validateShortlist(v1);
  const v1Sha = await C.fingerprint(v1);
  const v1Doc = plain(C.buildDecisions(v1Stacks, C.initialState(v1Stacks), v1Sha, true, null));
  assert.equal(v1Doc.version, 1);
  assert.ok(C.parseDecisions(v1Doc, v1Stacks, v1Sha));
  assert.throws(() => C.parseDecisions(v1Doc, m.stacks, sha, true), /belong to a shortlist/);
  // A changed manifest refuses old decisions.
  const changed = cullDemo();
  changed.sheet.photos[4].scene += '.';
  assert.notEqual(await C.fingerprint(changed), sha);
});

test('the shortlist demo and its decisions are unchanged', async () => {
  // Version 1 files exported from the earlier demo still bind to the same shortlist.
  const v1 = demo();
  const stacks = C.validateShortlist(v1);
  const doc = plain(C.buildDecisions(stacks, C.initialState(stacks), await C.fingerprint(v1), true, null));
  assert.deepEqual(Object.keys(doc).sort(), ['decisions', 'demo', 'exported_at', 'format', 'shortlist_sha256', 'version']);
  assert.deepEqual(Object.keys(doc.decisions[0]).sort(), ['chosen', 'id', 'media_type', 'pinned', 'rank', 'state']);
  assert.ok(doc.decisions.every((d) => d.state === 'picked'));
  // The page starts on the whole shoot and keeps the shortlist demo one menu item away.
  assert.match(html, /openDemo\(true\);\n/);
  assert.match(html, /\$\('#load-demo-v1'\)\.addEventListener\('click', \(\) => openDemo\(false, true\)\)/);
  assert.match(html, /shortlist \? C\.demoShortlist\(\) : C\.demoCull\(\)/);
});

test('a 12,000 stack shoot checks out in arbitrary order and one more is refused', () => {
  const N = C.LIMITS.stacks;
  // A fixed shuffle of capture times, every tenth untimed, bursts of three on every fifth stack.
  const photos = [];
  let alts = 0;
  for (let n = 0; n < N; n++) {
    const k = (n * 7919) % N;
    const time = n % 10 === 3 ? null : '2024-08-' + String(10 + (k % 20)).padStart(2, '0') + 'T' + String(k % 24).padStart(2, '0') + ':00:' + String(k % 60).padStart(2, '0');
    const burst = n % 5 === 0;
    const id = '/shoot/IMG_' + n + '.JPG';
    if (burst) alts += 2;
    photos.push({ id, media_type: 'image', rating: n % 9 === 0 ? 'cull' : 'keep', rating_source: n % 9 === 0 ? 'model' : 'editor',
      creation_time: time, scene: null, group: burst ? { kind: 'burst', id: 'b' + n } : null,
      alternates: burst ? ['/shoot/IMG_' + n + '_a.JPG', '/shoot/IMG_' + n + '_b.JPG'] : [], evidence: ['editor rated keep'], rank: n + 1 });
  }
  const gaps = Array.from({ length: 500 }, (_, n) => ({ id: '/shoot/CLIP_' + n + '.MOV', reason: 'non_image' }));
  const suggested = photos.filter((p) => p.rating !== 'cull').slice(0, 100).map((p) => p.id);
  const data = { format: 'fdx-cull', version: 1, input_records: N + alts + gaps.length, suggested, gaps,
    sheet: { photos, videos: [], summary: {}, omitted: [] } };
  const t0 = Date.now();
  const m = C.validateCull(data);
  const chrono = C.chronoOrder(m.stacks);
  assert.ok(Date.now() - t0 < 5000, 'checking stays quick');
  assert.equal(m.stacks.length, N);
  assert.equal(chrono.length, N);
  // Timed stacks in recorded order, then untimed ones in rank order.
  const times = Array.from(chrono, (i) => m.stacks[i].time);
  const firstUntimed = times.indexOf(null);
  assert.ok(firstUntimed > 0);
  for (let n = 1; n < firstUntimed; n++) assert.ok(times[n - 1] <= times[n]);
  assert.ok(times.slice(firstUntimed).every((t) => t === null));
  const untimedRanks = Array.from(chrono.slice(firstUntimed), (i) => m.stacks[i].rank);
  assert.deepEqual(untimedRanks, [...untimedRanks].sort((a, b) => a - b));
  // The largest export still fits the decisions cap.
  assert.ok(C.decisionsCeiling(m.stacks, true) <= C.LIMITS.decisionsBytes);
  // One page at a time. The page script draws at most 60 cards.
  assert.match(html, /const PAGE = 60,/);
  assert.match(html, /S\.list\.slice\(S\.page \* PAGE, \(S\.page \+ 1\) \* PAGE\)/);
  // One stack over the limit is refused.
  data.sheet.photos.push({ ...photos[1], id: '/shoot/extra.JPG', rank: N + 1, alternates: [], group: null });
  data.input_records++;
  assert.throws(() => C.validateCull(data), /Too many items/);
});

test('a RAW shows its exact helper preview, never a near or clashing name', () => {
  const stacks = pairs(
    ['/s/A_1.CR3', 'raw_jpeg', ['/s/A_1.JPG']],   // helper beats the pair proxy
    ['/s/B_1.NEF', null],                         // lone RAW
    ['/s/C_1.ARW', null],                         // two helper files chosen
    ['/s/D_1.CR3', null],                         // a record already has the helper name
    ['/s/D_1.CR3.jpg', null],
    ['/s/E_1.CR3', null],                         // a record has the helper name in another case
    ['/s/E_1.cr3.JPG', null],
    ['/a/F_1.CR3', null],                         // RAW name shared
    ['/b/F_1.CR3', null],
    ['/s/G_1.CR3', 'raw_jpeg', ['/s/G_1.JPG']],   // no helper chosen, pair proxy stays
    ['/s/H_1.CR3', null],                         // near names only
  );
  const files = [file('A_1.CR3.jpg'), file('B_1.NEF.jpg'), file('C_1.ARW.jpg'), file('C_1.ARW.jpg'), file('D_1.CR3.jpg'),
    file('E_1.CR3.jpg'), file('F_1.CR3.jpg'), file('H_1.CR3.JPG'), file('H_1.jpg'), file('H_1.CR3.jpeg')];
  const { byId, unusedFiles } = C.matchPreviews(stacks, files);
  const st = (id) => plain(byId.get(id));
  assert.deepEqual(st('/s/A_1.CR3'), { status: 'matched', index: 0, expect: 'jpeg', rawPreview: 'A_1.CR3.jpg' });
  assert.deepEqual(st('/s/B_1.NEF'), { status: 'matched', index: 1, expect: 'jpeg', rawPreview: 'B_1.NEF.jpg' });
  assert.deepEqual(st('/s/C_1.ARW'), { status: 'file-ambiguous' });
  // A helper name that is also a record could be either file, so neither shows it.
  assert.deepEqual(st('/s/D_1.CR3'), { status: 'helper-shared' });
  assert.deepEqual(st('/s/D_1.CR3.jpg'), { status: 'helper-shared' });
  assert.deepEqual(st('/s/E_1.CR3'), { status: 'helper-shared' });
  assert.deepEqual(st('/s/E_1.cr3.JPG'), { status: 'helper-shared' });
  assert.deepEqual(st('/a/F_1.CR3'), { status: 'raw' });
  assert.deepEqual(st('/s/G_1.CR3'), { status: 'raw-proxy', proxy: '/s/G_1.JPG' });
  assert.deepEqual(st('/s/H_1.CR3'), { status: 'raw' });
  // E_1.CR3.jpg, F_1.CR3.jpg and the three near names matched nothing.
  assert.equal(unusedFiles, 5);
  // The decision still names the RAW.
  assert.equal(C.buildDecisions(stacks, C.initialState(stacks), 'f'.repeat(64), false, null).decisions[0].chosen, '/s/A_1.CR3');
  // Once shown it counts as a RAW preview, carries over for the same file and is dropped when it turns ambiguous.
  const shown = new Map(byId);
  shown.set('/s/A_1.CR3', { ...byId.get('/s/A_1.CR3'), status: 'shown', url: 'blob:r', file: files[0] });
  assert.equal(C.tallyPreviews(shown).rawPreviews, 1);
  assert.equal(C.carryPreviews(shown, byId, files).interim.get('/s/A_1.CR3').url, 'blob:r');
  const twice = [...files, file('A_1.CR3.jpg')];
  const again = C.carryPreviews(shown, C.matchPreviews(stacks, twice).byId, twice);
  assert.equal(again.interim.get('/s/A_1.CR3').status, 'file-ambiguous');
  assert.deepEqual(plain(again.release), ['blob:r']);
});

test('a helper name shared with a record shows on neither card', () => {
  // The JPEG record must never receive the RAW preview pixels, nor the RAW the JPEG.
  const stacks = pairs(['/s/A.CR3', null], ['/s/A.CR3.jpg', null], ['/s/B.JPG', null]);
  const files = [file('A.CR3.jpg'), file('B.JPG')];
  const { byId, unusedFiles } = C.matchPreviews(stacks, files);
  assert.deepEqual(plain(byId.get('/s/A.CR3')), { status: 'helper-shared' });
  assert.deepEqual(plain(byId.get('/s/A.CR3.jpg')), { status: 'helper-shared' });
  assert.equal(byId.get('/s/B.JPG').status, 'matched');
  assert.equal(unusedFiles, 0);
  const t = C.tallyPreviews(byId);
  assert.equal(t.shared, 2);
  assert.equal(t.rawPreviews, 0);
  // A pair whose RAW helper name clashes borrows no proxy either.
  const pair = pairs(['/s/P.CR3', 'raw_jpeg', ['/s/P.JPG']], ['/t/p.cr3.jpg', null]);
  assert.deepEqual(plain(C.matchPreviews(pair, [file('P.CR3.jpg')]).byId.get('/s/P.CR3')), { status: 'helper-shared' });
});

test('names held out of the sheet still make a preview ambiguous', () => {
  const shortlist = (omitted) => {
    const d = { photos: [
      { id: '/s/A.CR3', media_type: 'image', rating: 'keep', rating_source: 'editor', creation_time: null, scene: null, group: null, alternates: [], evidence: [], rank: 1 },
      { id: '/s/B.CR3.jpg', media_type: 'image', rating: 'keep', rating_source: 'editor', creation_time: null, scene: null, group: null, alternates: [], evidence: [], rank: 2 },
      { id: '/s/C.JPG', media_type: 'image', rating: 'keep', rating_source: 'editor', creation_time: null, scene: null, group: null, alternates: [], evidence: [], rank: 3 },
    ], videos: [], summary: {}, omitted };
    return { d, stacks: C.validateShortlist(d) };
  };
  const files = [file('A.CR3.jpg'), file('B.CR3.jpg'), file('C.JPG')];
  // Without held out ids every file matches.
  let { d, stacks } = shortlist([]);
  let byId = C.matchPreviews(stacks, files, C.heldOutIds(d)).byId;
  assert.deepEqual(['/s/A.CR3', '/s/B.CR3.jpg', '/s/C.JPG'].map((id) => byId.get(id).status), ['matched', 'matched', 'matched']);
  // v1 omitted ids, in both directions and in another case. Malformed entries are skipped.
  ({ d, stacks } = shortlist([{ id: '/x/a.cr3.JPG', reason: 'editor_cull' }, { id: '/x/B.CR3', reason: 'group_incomplete' },
    { id: '/x/C.JPG', reason: 'editor_cull' }, 'junk', { id: 7 }, { reason: 'x' }]));
  assert.deepEqual(plain(C.heldOutIds(d)), ['/x/a.cr3.JPG', '/x/B.CR3', '/x/C.JPG']);
  const match = C.matchPreviews(stacks, files, C.heldOutIds(d));
  byId = match.byId;
  assert.equal(byId.get('/s/A.CR3').status, 'helper-shared');     // a held out JPEG carries the RAW's helper name
  assert.equal(byId.get('/s/B.CR3.jpg').status, 'helper-shared'); // a held out RAW could own this file
  assert.equal(byId.get('/s/C.JPG').status, 'name-shared');       // an ordinary same name
  assert.ok(match.shared.has('C.JPG'));
  // Whole shoot gap ids count the same way. #row names are not ids.
  const m = cullDemo();
  m.gaps.push({ id: '/other/IMG_0413.JPG', reason: 'non_image' }, { id: '/other/IMG_0520.CR3', reason: 'group_incomplete' });
  m.input_records += 2;
  const cull = C.validateCull(m);
  const held = C.heldOutIds(m);
  assert.ok(!held.includes('#14'));
  const demoFiles = [file('IMG_0413.JPG'), file('IMG_0601.JPG'), file('IMG_0520.JPG')];
  byId = C.matchPreviews(cull.stacks, demoFiles, held).byId;
  assert.equal(byId.get(D + 'IMG_0413.JPG').status, 'name-shared');
  assert.equal(byId.get(D + 'IMG_0520.CR3').status, 'raw');      // a shared RAW name lends no proxy
  // The duplicate gap repeats the sheet id. One distinct id never blocks its own match.
  assert.ok(held.includes(D + 'IMG_0601.JPG'));
  assert.equal(byId.get(D + 'IMG_0601.JPG').status, 'matched');
  assert.equal(C.matchPreviews(cull.stacks, [], [D + 'IMG_0601.JPG', D + 'IMG_0601.JPG']).byId.get(D + 'IMG_0601.JPG').status, 'offline');
  // The unchanged demo keeps its proxy and its matches with its own gaps.
  const plainDemo = cullDemo();
  assert.equal(C.matchPreviews(C.validateCull(plainDemo).stacks, [], C.heldOutIds(plainDemo)).byId.get(D + 'IMG_0520.CR3').status, 'raw-proxy');
  // Every page call passes the held out ids, on open, reset and attach.
  const ui = /<script id="fdx-ui">([\s\S]*?)<\/script>/.exec(html)[1];
  const calls = ui.match(/C\.matchPreviews\([^)]*\)/g);
  assert.ok(calls.length >= 3);
  for (const c of calls) assert.match(c, /heldOut/, c);
  assert.match(ui, /resetPreviews\(stacks, heldOut\)/);
});

test('a RAW-only shoot still offers Attach previews and names the helper file', () => {
  const raws = pairs(['/s/A_1.CR3', null], ['/s/B_1.DNG', null]);
  const hint = C.attachHint(C.matchPreviews(raws, []).byId);
  assert.ok(hint, 'lone RAW frames show the inline hint');
  assert.match(hint, /python -m framedex\.cull_previews/);
  assert.match(hint, /A_1\.CR3\.jpg/);
  assert.doesNotMatch(hint, /\//, 'the example is a file name, not a path');
  // Once the helper preview is attached nothing waits, so the hint goes.
  assert.equal(C.attachHint(C.matchPreviews(raws, [file('A_1.CR3.jpg'), file('B_1.DNG.jpg')]).byId), null);
  // Mixed JPEG and RAW keeps the JPEG wording and adds the RAW clue.
  const mixed = C.attachHint(C.matchPreviews(pairs(['/s/C_1.JPG', null], ['/s/D_1.NEF', null]), []).byId);
  assert.match(mixed, /Choose the JPEG or PNG files of this shoot/);
  assert.match(mixed, /D_1\.NEF\.jpg/);
  // JPEG and PNG only keep the old wording exactly. The demo pair proxy adds no RAW clue.
  const legacy = C.attachHint(C.matchPreviews(C.validateShortlist(demo()), []).byId);
  assert.equal(legacy, 'Frames stay offline until you attach previews. Choose the JPEG or PNG files of this shoot. They are matched by file name and never leave this page.');
  // Video only waits for nothing.
  const video = C.validateShortlist({ photos: [], videos: [{ id: '/s/CLIP.MOV', media_type: 'video', rating: 'keep', rating_source: 'editor',
    creation_time: null, scene: null, group: null, alternates: [], evidence: [], rank: 1 }], summary: {}, omitted: [] });
  assert.equal(C.attachHint(C.matchPreviews(video, []).byId), null);
  // The page uses the helper for the hint and never the old offline-only test.
  const ui = /<script id="fdx-ui">([\s\S]*?)<\/script>/.exec(html)[1];
  assert.ok(ui.includes('C.attachHint(S.previews)'));
  assert.ok(!ui.includes("some((r) => r.status === 'offline')"));
});

test('an empty shoot says so and never claims every stack is picked', () => {
  for (const view of C.VIEWS) {
    const two = C.emptyNote(view, 0, 2);
    assert.match(two, /no reviewable photo stacks/);
    assert.match(two, /2 submitted records were left out/);
    assert.match(two, /See the 2 left out/);
    assert.doesNotMatch(two, /picked|Hide picked/);
    assert.match(C.emptyNote(view, 0, 1), /1 submitted record was left out/);
    const none = C.emptyNote(view, 0, 0);
    assert.match(none, /no reviewable photo stacks/);
    assert.doesNotMatch(none, /left out|picked/);
  }
  // With stacks, an all-hidden view keeps its real reason.
  assert.equal(C.emptyNote('all', 3, 2), 'Every stack is picked. Turn off Hide picked to see them.');
  assert.match(C.emptyNote('suggested', 3, 0), /suggested nothing/);
  // The page hides Hide picked, and ignores H, when there is nothing to hide.
  const ui = /<script id="fdx-ui">([\s\S]*?)<\/script>/.exec(html)[1];
  assert.ok(ui.includes("hide.hidden = S.view !== 'all' || !S.chrono.length;"));
  assert.ok(ui.includes('if (!S.chrono.length) return;'));
  assert.ok(ui.includes('C.emptyNote(S.view, S.chrono.length, S.cull.gaps.length)'));
});

test('the page script compiles and keeps whole-shoot keys and touch controls', () => {
  const ui = /<script id="fdx-ui">([\s\S]*?)<\/script>/.exec(html)[1];
  assert.doesNotThrow(() => new vm.Script(ui), 'the page script parses');
  // Second look is a human flag, set only by the S key, the card flag or the viewer flag.
  assert.equal((ui.match(/second: !st\.second/g) || []).length, 1);
  assert.equal((ui.match(/toggleSecond\(/g) || []).length, 5, 'one definition, the card and viewer keys and the card and viewer buttons');
  for (const hook of ["e.key === 's' || e.key === 'S'", "e.key === 'v' || e.key === 'V'", "e.key === 'h' || e.key === 'H'", "PageDown"]) {
    assert.ok(ui.includes(hook), hook);
  }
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
