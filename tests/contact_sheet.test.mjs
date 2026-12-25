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

// ---- photo sheet: Review photos straight from chosen files -------------------
// Invented names, sizes and dates only. Stand-ins for File carry no bytes.
const chosen = (name, size = 1000, lastModified = 1700000000000) => ({ name, size, lastModified });
const ui = () => /<script id="fdx-ui">([\s\S]*?)<\/script>/.exec(html)[1];
const fnBody = (src, head) => {
  const at = src.indexOf(head);
  assert.ok(at >= 0, head);
  return src.slice(at, src.indexOf('\n  }\n', at));
};

test('chosen photos become an unranked whole-shoot manifest in name order', () => {
  const files = [chosen('b.png', 2), chosen('a.JPG', 4812345), chosen('A_1.jpeg', 7), chosen('notes.txt'), chosen('IMG_1.CR3')];
  const before = JSON.stringify(files);
  const { manifest, onSheet, leftOut } = C.buildSelection(files);
  assert.equal(JSON.stringify(files), before, 'the chosen list is only read');
  const m = C.validateCull(manifest);
  // Code unit order, so upper case sorts before lower case.
  assert.deepEqual(plain(m.stacks.map((s) => s.id)), ['A_1.jpeg', 'a.JPG', 'b.png']);
  assert.deepEqual(plain(onSheet), [2, 1, 0]);
  assert.deepEqual(plain(manifest.suggested), []);
  assert.equal(manifest.sheet.summary.source, C.SELECTION);
  assert.ok(m.stacks.every((s) => s.rating === null && s.source === 'none' && s.time === null && s.group === null && s.scene === null && !s.alternates.length));
  assert.deepEqual(plain(m.stacks[1].evidence), ['chosen from disk', '4812345 bytes']);
  assert.deepEqual(plain(leftOut.map((g) => [g.id, g.reason, g.index])), [['IMG_1.CR3', 'raw_not_decoded', 4], ['notes.txt', 'not_jpeg_or_png', 3]]);
  // Every chosen file is on the sheet or left out with a reason.
  assert.equal(m.inputRecords, files.length);
  assert.equal(m.frames + m.gaps.length, files.length);
  // It opens on All in name order, with nothing picked and nothing suggested.
  const state = C.initialState(m.stacks, true);
  assert.ok(state.every((st) => !st.picked && !st.pinned && !st.second));
  assert.deepEqual(plain(C.viewList('all', m.suggested, C.chronoOrder(m.stacks), state, false)), [0, 1, 2]);
  assert.deepEqual(plain(C.viewList('suggested', m.suggested, C.chronoOrder(m.stacks), state, false)), []);
});

test('names alike in case or Unicode form are all left out and every omission is listed', () => {
  const files = [chosen('Caf\u00e9.jpg'), chosen('Cafe\u0301.jpg'), chosen('IMG_2.JPG'), chosen('img_2.jpg'), chosen('Stra\u00dfe.jpg'),
    chosen('STRASSE.JPG'), chosen('ok.png'), chosen('x/y.jpg'), chosen('   '), chosen('a\\b.png'), chosen('z'.repeat(5000) + '.jpg'),
    chosen('IMG_3.cr3'), chosen('img_3.CR3'), chosen('<img src=x onerror=alert(1)>.jpg')];
  const { manifest, onSheet, leftOut } = C.buildSelection(files);
  const m = C.validateCull(manifest);
  assert.deepEqual(plain(m.stacks.map((s) => s.id)), ['<img src=x onerror=alert(1)>.jpg', 'ok.png'], 'markup in a name stays plain data');
  assert.equal(onSheet.length + leftOut.length, files.length);
  assert.deepEqual([...onSheet, ...leftOut.map((g) => g.index)].sort((a, b) => a - b), files.map((_, k) => k), 'each chosen file is accounted for once');
  const reason = (k) => leftOut.find((g) => g.index === k).reason;
  for (const k of [0, 1, 2, 3, 4, 5, 11, 12]) assert.equal(reason(k), 'name_repeated', files[k].name);
  for (const k of [7, 8, 9, 10]) assert.equal(reason(k), 'name_not_usable', String(k));
  // A name that cannot be an id is named by its place in name order. A slash name stays readable as text.
  assert.equal(leftOut.find((g) => g.index === 8).id, '#1');
  assert.equal(leftOut.find((g) => g.index === 10).id, '#' + files.length);
  assert.equal(leftOut.find((g) => g.index === 7).id, 'x/y.jpg');
  assert.ok(!m.stacks.some((s) => /[\\/]/.test(s.id)));
});

test('a refused choice names no file and the limits hold', () => {
  const quiet = (files, re) => assert.throws(() => C.buildSelection(files), (e) => vmRejection(e) && re.test(e.message) && !e.message.includes('<img'));
  quiet([chosen('<img src=x>.txt'), chosen('<img src=x>.CR3')], /^None of the chosen files is a JPEG or PNG\.$/);
  quiet([chosen('<img src=x>.jpg'), chosen('<IMG SRC=X>.JPG')], /no chosen jpeg or png has a name of its own/i);
  quiet([], /None of the chosen files/);
  assert.equal(C.LIMITS.stacks, 12000);
  assert.equal(C.LIMITS.gaps, 100000);
  const many = (n, ext) => Array.from({ length: n }, (_, k) => chosen('IMG_' + k + ext, 10));
  assert.equal(C.validateCull(C.buildSelection(many(12000, '.jpg')).manifest).stacks.length, 12000);
  quiet(many(12001, '.jpg'), /^Choose at most 12,000 photos at a time\.$/);
  quiet(many(100001, '.txt'), /^Choose at most 100,000 files at a time\.$/);
  assert.throws(() => C.buildSelection([{ name: 'a.jpg' }]), /could not be read/);
});

test('the photo fingerprint binds every chosen file by name, size and date, in any order', async () => {
  const set = () => [chosen('a.jpg', 10, 1), chosen('b.jpg', 20, 2), chosen('c.CR3', 30, 3)];
  const sha = (files) => C.fingerprint(C.buildSelection(files).manifest);
  const base = await sha(set());
  assert.match(base, /^[0-9a-f]{64}$/);
  assert.equal(await sha(set().reverse()), base, 'choosing order does not matter');
  const changed = [
    (f) => { f[1].size = 21; },             // a photo resized
    (f) => { f[0].lastModified = 9; },      // a photo re-dated
    (f) => { f[2].size = 31; },             // a left-out file differs
    (f) => { f.push(chosen('d.txt')); },    // one more left-out file
    (f) => { f.pop(); },                    // one left-out file fewer
    (f) => { delete f[0].lastModified; },   // a date the browser did not give
  ];
  for (const change of changed) {
    const f = set();
    change(f);
    assert.notEqual(await sha(f), base, change.toString());
  }
});

test('photo sheet decisions reopen only on exactly the same chosen files', async () => {
  const files = () => [...Array.from({ length: 5 }, (_, n) => chosen('IMG_' + n + '.jpg', 100 + n, 1000 + n)), chosen('IMG_9.CR3', 50, 5)];
  const open = async (list) => {
    const built = C.buildSelection(list);
    return { stacks: C.validateCull(built.manifest).stacks, sha: await C.fingerprint(built.manifest) };
  };
  const first = await open(files());
  const state = C.initialState(first.stacks, true);
  state[1] = { ...state[1], picked: true };
  state[3] = { ...state[3], second: true };
  state[4] = { ...state[4], picked: true, pinned: true };
  const doc = plain(C.buildDecisions(first.stacks, state, first.sha, false, '2026-12-20T00:00:00Z', true));
  assert.equal(doc.version, 2);
  assert.equal(doc.manifest_sha256, first.sha);
  // The same files chosen again in another order restore everything.
  const again = await open(files().reverse());
  assert.equal(again.sha, first.sha);
  assert.equal(C.selectionMismatch(doc, again.stacks, again.sha), null);
  assert.deepEqual(plain(C.parseDecisions(doc, again.stacks, again.sha, true)), plain(state));
  // Anything else is refused whole, with counts only. Nothing is narrowed to the files that still match.
  const cases = [
    [(f) => f.splice(0, 1), /^1 of the 5 photos these decisions name is not among the chosen files\./],
    [(f) => f.splice(0, 2), /^2 of the 5 photos these decisions name are not among the chosen files\./],
    [(f) => f.push(chosen('IMG_7.jpg')), /^The chosen files hold 1 photo these decisions do not name\./],
    [(f) => { f[2].size += 1; }, /^The photo names match, but a file size or date differs/],
    [(f) => { f[2].lastModified += 1; }, /^The photo names match, but a file size or date differs/],
    [(f) => { f[5].size += 1; }, /or the files left out are not the same/],
  ];
  for (const [change, re] of cases) {
    const f = files();
    change(f);
    const other = await open(f);
    assert.notEqual(other.sha, first.sha);
    const why = C.selectionMismatch(doc, other.stacks, other.sha);
    assert.match(why, re);
    assert.match(why, /Nothing was applied\.$/);
    assert.ok(!why.includes('IMG_'), 'no file name is repeated');
    assert.throws(() => C.parseDecisions(doc, other.stacks, other.sha, true), /different or changed/);
  }
  // Other files fall through to the usual reasons.
  assert.equal(C.selectionMismatch({ format: 'other' }, first.stacks, 'x'), null);
  const v1 = demo();
  const v1Stacks = C.validateShortlist(v1);
  assert.equal(C.selectionMismatch(plain(C.buildDecisions(v1Stacks, C.initialState(v1Stacks), await C.fingerprint(v1), false, null)), first.stacks, first.sha), null);
});

test('a page turn releases what left and keeps refusals', () => {
  const prev = new Map([
    ['a.jpg', { status: 'shown', url: 'blob:a' }], ['b.jpg', { status: 'shown', url: 'blob:b' }],
    ['c.jpg', { status: 'bad' }], ['d.jpg', { status: 'matched' }], ['e.jpg', { status: 'matched' }],
  ]);
  const snapshot = JSON.stringify([...prev]);
  const plan = C.pagePlan(prev, new Set(['b.jpg', 'c.jpg', 'd.jpg']));
  assert.deepEqual(plain(plan.release), ['blob:a']);
  assert.deepEqual(plain(plan.next.get('a.jpg')), { status: 'matched' });
  assert.equal(plan.next.get('b.jpg').url, 'blob:b');
  assert.equal(plan.next.get('c.jpg').status, 'bad');
  assert.deepEqual(plain(plan.check), ['d.jpg'], 'only unchecked photos in view are read');
  assert.equal(JSON.stringify([...prev]), snapshot, 'the old map is not touched');
  // Back on the first page, the released photo is checked again.
  assert.deepEqual(plain(C.pagePlan(plan.next, new Set(['a.jpg'])).check), ['a.jpg']);
});

// A stand-in for the browser side of checkFiles. Every read and decode
// resolves on a later turn, so overlap and stale results are real.
const JPEG = Uint8Array.from([0xff, 0xd8, 0xff, 0xe0]);
const PNG = Uint8Array.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const later = (fn) => new Promise((resolve, reject) => setImmediate(() => { try { resolve(fn()); } catch (e) { reject(e); } }));
// meter, when given, counts reads and decodes in flight across several ios.
function fakeIo(limit = 2, meter) {
  const io = {
    limit, maxBytes: 100, alive: true, active: 0, peak: 0, heads: [], made: [], revoked: [], reported: [], log: [], n: 0,
    live: () => io.alive,
    head: (f) => { io.heads.push(f.name); m.active++; m.peak = Math.max(m.peak, m.active);
      return later(() => { m.active--; if (f.head === 'throw') throw new Error('moved'); return f.head; }); },
    url: (f) => { const u = 'blob:' + (++io.n) + ':' + f.name; io.made.push(u); return u; },
    decodes: (u) => { m.active++; m.peak = Math.max(m.peak, m.active);
      return later(() => { m.active--; io.log.push('decoded ' + u); if (io.onDecode) io.onDecode(u); return !u.endsWith(':bad-pixels.jpg'); }); },
    revoke: (u) => io.revoked.push(u),
    report: (id, r) => { io.log.push('report ' + id); io.reported.push([id, r]); if (io.onReport) io.onReport(id, r); },
  };
  const m = meter || io;
  return io;
}
const job = (name, head, size = 10) => ({ id: name, file: { name, size, head } });

test('page files are read, sniffed and decoded a few at a time before they show', async () => {
  const io = fakeIo(2);
  const jobs = [job('a.jpg', JPEG), job('b.png', JPEG), job('c.jpg', 'throw'), job('bad-pixels.jpg', JPEG), job('e.jpg', JPEG, 1000),
    job('f.jpg', JPEG), job('g.png', PNG), job('h.jpg', PNG)];
  await C.checkFiles(jobs, io);
  const got = Object.fromEntries(io.reported.map(([id, r]) => [id, r.status]));
  assert.deepEqual(got, { 'a.jpg': 'shown', 'b.png': 'bad', 'c.jpg': 'unreadable', 'bad-pixels.jpg': 'undecodable', 'e.jpg': 'too-big',
    'f.jpg': 'shown', 'g.png': 'shown', 'h.jpg': 'bad' });
  assert.ok(!io.heads.includes('e.jpg'), 'a file over the size cap is never read');
  assert.equal(io.peak, 2, 'never more than the limit at once');
  // Only sniffed files get an address. A failed decode releases its address and never reports one.
  assert.deepEqual(io.made.map((u) => u.split(':').pop()), ['a.jpg', 'bad-pixels.jpg', 'f.jpg', 'g.png']);
  assert.deepEqual(io.revoked.map((u) => u.split(':').pop()), ['bad-pixels.jpg']);
  for (const [id, r] of io.reported) {
    if (r.status !== 'shown') { assert.equal(r.url, undefined, id); continue; }
    assert.ok(io.made.includes(r.url) && !io.revoked.includes(r.url), id);
    assert.ok(io.log.indexOf('decoded ' + r.url) < io.log.indexOf('report ' + id), id + ' decoded before shown');
  }
});

test('a page turn during checks drops every older result and releases its addresses', async () => {
  // The page turns right after the first photo shows. The second worker is mid-decode.
  const io = fakeIo(2);
  io.onReport = () => { io.alive = false; };
  await C.checkFiles(['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg', 'p5.jpg'].map((n) => job(n, JPEG)), io);
  assert.equal(io.reported.length, 1);
  assert.equal(io.heads.length, 2, 'nothing new is read once stale');
  const shown = io.reported[0][1].url;
  assert.deepEqual(io.made.filter((u) => u !== shown).sort(), io.revoked.slice().sort(), 'every other address is released');
  assert.ok(!io.revoked.includes(shown));
  // Stale while the bytes are read: no address is made at all.
  const reading = fakeIo(1);
  reading.head = (f) => later(() => { reading.alive = false; return JPEG; });
  await C.checkFiles([job('q.jpg', JPEG)], reading);
  assert.deepEqual([reading.made, reading.reported], [[], []]);
  // Stale while decoding: the decoded address is released and nothing is reported.
  const drawing = fakeIo(1);
  drawing.onDecode = () => { drawing.alive = false; };
  await C.checkFiles([job('r.jpg', JPEG)], drawing);
  assert.equal(drawing.reported.length, 0);
  assert.deepEqual(drawing.revoked, drawing.made);
  assert.equal(drawing.made.length, 1);
});

test('file sizes read plainly', () => {
  assert.deepEqual([0, 1, 999, 2500, 999499, 999500, 4812345, -1, NaN].map((n) => C.fileSize(n)),
    ['0 bytes', '1 byte', '999 bytes', '3 KB', '999 KB', '1.0 MB', '4.8 MB', 'Size unknown', 'Size unknown']);
});

test('the page wires Review photos through the picker, guards each step and keeps old sheets as they were', () => {
  for (const id of ['welcome-photos', 'open-photos', 'photos-input', 'selection-note']) {
    assert.equal(html.split('id="' + id + '"').length - 1, 1, 'exactly one #' + id);
  }
  assert.match(html, /<input type="file" id="photos-input" accept="\.jpg,\.jpeg,\.png,image\/jpeg,image\/png" multiple hidden>/);
  assert.match(html, /class="primary" id="welcome-photos"/);
  assert.match(html, /<button type="button" id="welcome-open">/);
  // Only the explicit picker or a drop. No folder access of any kind.
  for (const api of ['showDirectoryPicker', 'showOpenFilePicker', 'webkitGetAsEntry', 'getAsFileSystemHandle', 'webkitRelativePath', 'webkitdirectory']) {
    assert.ok(!html.includes(api), api);
  }
  const src = ui();
  assert.match(src, /\$\('#welcome-photos'\)\.addEventListener\('click', \(\) => \$\('#photos-input'\)\.click\(\)\)/);
  assert.match(src, /\$\('#open-photos'\)\.addEventListener\('click', \(\) => \$\('#photos-input'\)\.click\(\)\)/);
  assert.match(src, /pickFile\(\$\('#photos-input'\), openPhotos\)/);
  // A refused choice returns before anything opens. The open asks about unsaved work like any other sheet.
  const photos = fnBody(src, 'function openPhotos(list) {');
  assert.ok(photos.indexOf('C.buildSelection(') < photos.indexOf("return showError('Photos refused. '"));
  assert.ok(photos.indexOf("return showError('Photos refused. '") < photos.indexOf('return openSheet('));
  assert.match(fnBody(src, 'async function openSheet('), /if \(mustAsk\(\) && !confirm\(/);
  // Decisions on a photo sheet: counts-only refusal first, then a question every time. No narrowing helper exists.
  const decisions = fnBody(src, 'async function openDecisions(file) {');
  assert.ok(decisions.indexOf('C.selectionMismatch(') < decisions.indexOf('C.parseDecisions('));
  assert.match(decisions, /if \(S\.sel && !confirm\(/);
  assert.equal(C.narrowToDecisions, undefined);
  // Only the page in view and the larger view are checked, with a stale guard tied to this sheet.
  const check = fnBody(src, 'function checkPage() {');
  assert.ok(check.indexOf('C.pagePlan(') < check.indexOf('CHECKS.run('));
  assert.ok(check.indexOf('URL.revokeObjectURL(u)') < check.indexOf('CHECKS.run('), 'released before new reads start');
  assert.match(check, /S\.list\.slice\(S\.page \* PAGE, \(S\.page \+ 1\) \* PAGE\)/);
  assert.match(check, /V\.i >= 0/);
  assert.match(check, /live: \(\) => t === T\.previews && S\.sel === sel/);
  // One queue made once for the whole page, so the bound holds across page turns and sheets.
  assert.match(src, /const CHECKS = C\.checkQueue\(PAGE_CHECKS\);/);
  assert.equal((src.match(/C\.checkQueue\(/g) || []).length, 1);
  assert.ok(!src.includes('C.checkFiles('), 'no per-call queue in the page');
  assert.match(fnBody(src, 'function renderCull(focusI) {'), /checkPage\(\);/);
  assert.match(fnBody(src, 'function renderViewer(focusChosen) {'), /checkPage\(\);/);
  // A new sheet bumps the same counter, so a check from the last sheet never lands.
  assert.match(fnBody(src, 'function resetPreviews('), /T\.previews\+\+/);
  // Rescued is gated on the photo sheet in one place used by the card, the viewer and the counts.
  assert.match(src, /const isRescued = \(i\) => Boolean\(S\.cull\) && !S\.sel && /);
  assert.equal((src.match(/!S\.sug\.has\(i\)/g) || []).length, 1);
  assert.equal((src.match(/isRescued\(i\)/g) || []).length, 3);
  // Suggested is hidden and V skips it. Attach and Clear previews stay off. Drops on a photo sheet are refused.
  assert.match(src, /\$\('#views \[data-view=suggested\]'\)\.hidden = Boolean\(S\.sel\)/);
  assert.match(src, /S\.sel \? C\.VIEWS\.filter\(\(v\) => v !== 'suggested'\) : C\.VIEWS/);
  assert.match(src, /\$\('#attach-previews'\)\.disabled = !open \|\| S\.demo \|\| Boolean\(S\.sel\)/);
  assert.match(src, /This sheet holds the files you chose\. Export, then choose Review photos to start again\./);
  assert.match(src, /To carry on, choose the same files, then Open decisions\./);
});

// ---- review fixes: own extensions, sharp-s folding, one shared queue, stale errors, held downloads ----

test('only own picture extensions count and sharp s folds with ss, so lookalikes are all left out', () => {
  // The reported case: only ok.jpg may reach the sheet.
  const reported = C.buildSelection(['ok.jpg', 'ß.jpg', 'ẞ.jpg', 'x.constructor'].map((name) => ({ name, size: 2, lastModified: 4 })));
  assert.deepEqual(plain(reported.manifest.sheet.photos.map((p) => p.id)), ['ok.jpg']);
  const why = Object.fromEntries(reported.leftOut.map((g) => [g.id, g.reason]));
  assert.deepEqual(why, { 'ß.jpg': 'name_repeated', 'ẞ.jpg': 'name_repeated', 'x.constructor': 'not_jpeg_or_png' });
  // Duplicate variants. Each group is one name on a case or form insensitive disk, so every copy is left out.
  const groups = [
    ['ss.jpg', 'SS.JPG', 'ß.JPG', 'ẞ.jpg'],
    ['Straße.png', 'STRAẞE.png', 'strasse.PNG'],
    ['\uff4f\uff4b2.jpg', 'OK2.jpg'],          // fullwidth letters and digit
    ['\ufb01le.jpg', 'FILE.jpg'],               // fi ligature
    ['\u212a.png', 'k.png'],                    // Kelvin sign
  ];
  const odd = ['y.CONSTRUCTOR', 'z.constructor', 'w.toString', 'v.valueOf', 'u.__proto__'];
  const files = [...groups.flat(), ...odd, 'plain.png', 'sz.jpg'].map((name) => chosen(name));
  const { manifest, onSheet, leftOut } = C.buildSelection(files);
  assert.deepEqual(plain(C.validateCull(manifest).stacks.map((s) => s.id)), ['plain.png', 'sz.jpg']);
  assert.equal(onSheet.length + leftOut.length, files.length);
  for (const name of groups.flat()) assert.equal(leftOut.find((g) => g.id === name).reason, 'name_repeated', name);
  for (const name of odd) assert.equal(leftOut.find((g) => g.id === name).reason, 'not_jpeg_or_png', name);
  // Nothing but lookalikes and prototype names is still refused whole.
  assert.throws(() => C.buildSelection([chosen('ß.jpg'), chosen('ẞ.jpg'), chosen('x.constructor')]), /no chosen jpeg or png has a name of its own/i);
  assert.throws(() => C.buildSelection([chosen('x.constructor')]), (e) => vmRejection(e) && e.message === 'None of the chosen files is a JPEG or PNG.');
  // A record named like a prototype key is unsupported, never matched or read.
  const stacks = pairs(['/s/x.constructor'], ['/s/a.jpg']);
  const { byId } = C.matchPreviews(stacks, [chosen('x.constructor'), chosen('a.jpg')]);
  assert.equal(byId.get('/s/x.constructor').status, 'unsupported');
  assert.equal(byId.get('/s/a.jpg').status, 'matched');
});

test('a prototype extension is refused before any read', async () => {
  const io = fakeIo(2);
  await C.checkFiles([job('x.constructor', JPEG), job('y.CONSTRUCTOR', JPEG)], io);
  assert.deepEqual(io.reported.map(([id, r]) => [id, r.status]), [['x.constructor', 'bad'], ['y.CONSTRUCTOR', 'bad']]);
  assert.deepEqual([io.heads, io.made], [[], []]);
});

// Waits on later turns until cond holds, so tests follow real interleavings.
const until = async (cond) => {
  for (let n = 0; n < 2000 && !cond(); n++) await new Promise((r) => setImmediate(r));
  assert.ok(cond(), 'condition reached');
};

test('one queue keeps at most four checks in flight across overlapping page turns and drops stale work', async () => {
  const meter = { active: 0, peak: 0 };
  const queue = C.checkQueue(4);
  const names = (p, n) => Array.from({ length: n }, (_, k) => job(p + k + '.jpg', JPEG));
  // Page 1 decodes hang until released, like large photos still decoding.
  const page1 = fakeIo(4, meter);
  let release;
  const gate = new Promise((r) => { release = r; });
  page1.decodes = (u) => { meter.active++; meter.peak = Math.max(meter.peak, meter.active); return gate.then(() => { meter.active--; return true; }); };
  const r1 = queue.run(names('a', 8), page1);
  await until(() => page1.made.length === 4);
  assert.equal(queue.active(), 4);
  assert.equal(meter.active, 4, 'four decodes are pending');
  // Turn to page 2 while all four still decode. Nothing of page 2 may start yet.
  page1.alive = false;
  const page2 = fakeIo(4, meter);
  const r2 = queue.run(names('b', 8), page2);
  assert.equal(queue.waiting(), 8, 'the waiting rest of page 1 is dropped');
  await until(() => true);
  assert.deepEqual(page2.heads, [], 'page 2 waits for a free place');
  assert.equal(meter.active, 4);
  // Turn again to page 3 before page 2 ever ran.
  page2.alive = false;
  const page3 = fakeIo(4, meter);
  const r3 = queue.run(names('c', 6), page3);
  assert.equal(queue.waiting(), 6, 'stale page 2 is skipped unread');
  release();
  await Promise.all([r1, r2, r3]);
  assert.equal(meter.peak, 4, 'never more than four in flight, old and new together');
  assert.equal(queue.active(), 0);
  assert.equal(queue.waiting(), 0);
  // Page 1: four started, none reported, every address it made released.
  assert.equal(page1.heads.length, 4);
  assert.deepEqual(page1.reported, []);
  assert.deepEqual(page1.revoked.slice().sort(), page1.made.slice().sort());
  // Page 2 never read a byte.
  assert.deepEqual([page2.heads, page2.made, page2.reported], [[], [], []]);
  // Page 3 shows everything and keeps its addresses.
  assert.deepEqual(page3.reported.map(([id, r]) => [id, r.status]), names('c', 6).map((j) => [j.id, 'shown']));
  assert.deepEqual(page3.revoked, []);
});

test('a check that throws is refused, never left on the checking mark, and the queue carries on', async () => {
  const io = fakeIo(1);
  io.url = (f) => { if (f.name === 'boom.jpg') throw new Error('no address'); const u = 'blob:' + f.name; io.made.push(u); return u; };
  let first = true;
  io.onReport = () => { if (first) { first = false; throw new Error('drawing failed'); } };
  await C.checkFiles([job('a.jpg', JPEG), job('boom.jpg', JPEG), job('c.jpg', JPEG)], io);
  assert.deepEqual(io.reported.map(([id, r]) => [id, r.status]), [['a.jpg', 'shown'], ['boom.jpg', 'unreadable'], ['c.jpg', 'shown']]);
});

test('closing the larger view on an empty Picked list still lets its photo go', () => {
  // Three photos. The one in the larger view is the only pick, then unpicked there, so Picked is empty.
  const { manifest } = C.buildSelection([chosen('a.jpg'), chosen('b.jpg'), chosen('c.jpg')]);
  const m = C.validateCull(manifest);
  const state = C.initialState(m.stacks, true);
  const list = C.viewList('picked', m.suggested, C.chronoOrder(m.stacks), state, false);
  assert.deepEqual(plain(list), []);
  // While open, the larger view held b.jpg. After closing, nothing is wanted.
  const previews = new Map([['a.jpg', { status: 'matched' }], ['b.jpg', { status: 'shown', url: 'blob:b' }], ['c.jpg', { status: 'bad' }]]);
  const plan = C.pagePlan(previews, new Set());
  assert.deepEqual(plain(plan.release), ['blob:b']);
  assert.deepEqual(plain(plan.check), []);
  // The page runs that check on every close, after focus, even when no card is drawn.
  const src = ui();
  const after = fnBody(src, 'function afterViewer(i) {');
  assert.match(after, /\n    checkPage\(\);$/, 'checkPage runs unconditionally');
  assert.match(fnBody(src, 'function closeViewer(refocus) {'), /if \(refocus\) afterViewer\(i\);/);
  assert.match(src, /\$\('#viewer'\)\.addEventListener\('close', \(\) => \{ const i = V\.i; if \(i < 0\) return; V\.i = -1; afterViewer\(i\); \}\);/);
  // focusCard draws nothing for an empty list, which is why the close path checks on its own.
  assert.match(fnBody(src, 'function focusCard(i) {'), /if \(S\.list\.length\) renderCull/);
  // The larger view's own file is queued first.
  assert.match(fnBody(src, 'function checkPage() {'), /\[inView, \.\.\.plan\.check\.filter\(\(id\) => id !== inView\)\]/);
});

test('a late error from an old image never evicts the newer file with its name', () => {
  const previews = new Map([['a.jpg', { status: 'shown', url: 'blob:new' }], ['b.jpg', { status: 'matched' }]]);
  const snapshot = JSON.stringify([...previews]);
  assert.equal(C.brokenPreview(previews, 'a.jpg', 'blob:old'), null, 'an older address changes nothing');
  assert.equal(C.brokenPreview(previews, 'a.jpg', undefined), null);
  assert.equal(C.brokenPreview(previews, 'b.jpg', 'blob:new'), null, 'a record not shown changes nothing');
  assert.equal(C.brokenPreview(previews, 'zz.jpg', 'blob:new'), null);
  assert.equal(JSON.stringify([...previews]), snapshot, 'the map is only read');
  assert.deepEqual(plain(C.brokenPreview(previews, 'a.jpg', 'blob:new')), { status: 'undecodable' });
  // The page binds each image to its own address and checks it before any revoke or change.
  const src = ui();
  const broken = fnBody(src, 'function broken(id, big, url) {');
  const guard = broken.indexOf('C.brokenPreview(S.previews, id, url)');
  assert.ok(guard > 0 && broken.indexOf('if (!next) return;') > guard);
  assert.ok(broken.indexOf('if (!next) return;') < broken.indexOf('URL.revokeObjectURL('));
  assert.ok(broken.indexOf('if (!next) return;') < broken.indexOf('S.previews.set('));
  assert.ok(broken.indexOf('if (!next) return;') < broken.indexOf('replaceChildren('));
  assert.match(src, /onerror: broken\(id, big, p\.url\)/);
  assert.equal((src.match(/broken\(/g) || []).length, 2, 'one definition and one use');
});

test('a refused photo choice cancels an older open still loading', () => {
  const photos = fnBody(ui(), 'function openPhotos(list) {');
  const bump = photos.indexOf('T.open++');
  assert.ok(bump > photos.indexOf('C.buildSelection('));
  assert.ok(bump < photos.indexOf("return showError('Photos refused. '"));
  // openSheet drops any result whose generation is no longer current.
  assert.match(fnBody(ui(), 'async function openSheet('), /if \(t !== T\.open\) return;/);
});

test('changed photo sheets keep asking after a download until a person confirms', () => {
  // Pure rule.
  assert.equal(C.unsavedWork(0, false, false), null);
  assert.equal(C.unsavedWork(2, false, false), 'changes');
  assert.equal(C.unsavedWork(0, false, true), 'download', 'a download alone may have been cancelled');
  assert.equal(C.unsavedWork(3, false, true), 'changes');
  assert.equal(C.unsavedWork(5, true, true), null, 'demo edits are not work');
  // Wiring. Export holds any changed sheet but the demo, before its changes stop counting.
  const src = ui();
  const exp = fnBody(src, 'function exportDecisions() {');
  const hold = exp.indexOf('S.held = C.holdAfterExport(S.held, changedCount(), S.demo);');
  assert.ok(hold > 0 && hold < exp.indexOf('S.base = S.state.map('));
  assert.match(src, /const unsaved = \(\) => \(S\.sha \? C\.unsavedWork\(changedCount\(\), S\.demo, S\.held\) : null\);/);
  assert.match(src, /const mustAsk = \(\) => unsaved\(\) !== null;/);
  // Every replacement and closing the tab ask through mustAsk. Only a confirmed replacement clears the hold.
  const open = fnBody(src, 'async function openSheet(');
  assert.ok(open.indexOf('if (mustAsk() && !confirm(lossText()') < open.indexOf('held: false'));
  const dec = fnBody(src, 'async function openDecisions(file) {');
  assert.ok(dec.indexOf('if (S.sel && !confirm(') < dec.indexOf('S.held = false;'));
  assert.ok(dec.indexOf('if (!S.sel && mustAsk() && !confirm(') < dec.indexOf('S.held = false;'));
  assert.match(src, /window\.addEventListener\('beforeunload', \(e\) => \{ if \(mustAsk\(\)\) \{/);
  assert.equal((src.match(/S\.held = /g) || []).length, 2, 'set on export, cleared on confirmed restore');
  assert.match(src, /cannot tell whether the file was saved/);
  // The file formats are unchanged. Decisions never carry the hold.
  const doc = C.buildDecisions(C.validateCull(C.buildSelection([chosen('a.jpg')]).manifest).stacks, [{ chosen: 'a.jpg', picked: true, pinned: false, second: false }], 'f'.repeat(64), false, null, true);
  assert.deepEqual(Object.keys(doc), ['format', 'version', 'manifest_sha256', 'demo', 'exported_at', 'decisions']);
});

/* Runs the page's own exportDecisions, change count, loss text and close
   guard against stand-ins for the DOM, so the export transition is checked as
   written, not as described. */
function exportHarness(S) {
  const src = ui();
  const cut = (from, to) => {
    const at = src.indexOf(from);
    assert.ok(at >= 0, from);
    const end = src.indexOf(to, at);
    assert.ok(end > at, to);
    return src.slice(at, end);
  };
  const close = /window\.addEventListener\('beforeunload', (\(e\) => \{[\s\S]*?\} \})\);/.exec(src);
  assert.ok(close, 'the close guard is found');
  const code = [
    cut('const same = ', '\n'),
    cut('const changedCount = ', '\n'),
    cut('const unsaved = ', '\n  /* A pick outside'),
    fnBody(src, 'function exportDecisions() {') + '\n  }',
    'globalThis.page = { exportDecisions, unsaved, mustAsk, lossText, changedCount, onClose: ' + close[1] + ' };',
  ].join('\n');
  const io = { downloads: [], said: [], errors: [] };
  const box = vm.createContext({
    crypto: globalThis.crypto, TextEncoder, Blob, S,
    MAX_DECISIONS: Infinity,
    URL: { createObjectURL: () => 'blob:invented', revokeObjectURL() {} },
    document: { body: { append() {} } },
    h: (tag, props) => ({ click: () => io.downloads.push(props.download), remove() {} }),
    setTimeout() {}, renderCards() {}, clearError() {},
    showError: (m) => io.errors.push(m),
    announce: (m) => io.said.push(m),
  });
  vm.runInContext(coreSrc, box);
  box.C = box.FdxCore;
  vm.runInContext(code, box);
  return { page: box.page, io, C: box.C };
}

test('every opened sheet stays guarded after an export, a repeated export and new edits', () => {
  const sha = 'c'.repeat(64);
  const fresh = (stacks, cull, sel, isDemo) => {
    const state = C.initialState(stacks, Boolean(cull)).map((st) => plain(st));
    return { stacks, cull, sel, demo: isDemo, sha, state, base: state.map((st) => ({ ...st })), baseNote: 'No changes', held: false };
  };
  const shortlist = C.validateShortlist(demo());
  const manifest = C.validateCull(C.demoCull());
  const photos = C.validateCull(C.buildSelection([chosen('a.jpg'), chosen('b.png'), chosen('c.JPG')]).manifest);
  const modes = [
    ['JSON shortlist', () => fresh(shortlist, null, null, false)],
    ['JSON cull manifest', () => fresh(manifest.stacks, manifest, null, false)],
    ['photo sheet from disk', () => fresh(photos.stacks, photos, { files: new Map(), index: null, key: null }, false)],
  ];
  const closing = (page) => {
    const e = { prevented: false, returnValue: undefined, preventDefault() { this.prevented = true; } };
    page.onClose(e);
    return e.prevented;
  };
  const flip = (S, i) => { S.state[i] = { ...S.state[i], picked: !S.state[i].picked }; };

  for (const [label, make] of modes) {
    const S = make();
    const { page, io } = exportHarness(S);
    // Exporting an untouched sheet adds no question.
    page.exportDecisions();
    assert.equal(S.held, false, label);
    assert.equal(page.unsaved(), null, label);
    assert.equal(closing(page), false, label);
    // An edit asks as ordinary unexported work.
    flip(S, 0);
    assert.equal(page.unsaved(), 'changes', label);
    assert.equal(page.lossText(), 'Your changes are not exported.', label);
    // The export transition. Changes stop counting but the sheet stays guarded.
    page.exportDecisions();
    assert.equal(page.changedCount(), 0, label);
    assert.equal(S.held, true, label);
    assert.equal(page.unsaved(), 'download', label);
    assert.equal(page.mustAsk(), true, label);
    assert.match(page.lossText(), /only offered as a download and this page cannot tell whether the file was saved/, label);
    assert.equal(closing(page), true, label + ': closing still warns');
    assert.match(io.said.at(-1), /still asks before this sheet or its decisions are replaced/, label);
    // A repeated export without new edits does not clear the hold. The first save may have been cancelled.
    page.exportDecisions();
    assert.equal(S.held, true, label + ': repeated export');
    assert.equal(page.unsaved(), 'download', label + ': repeated export');
    assert.equal(closing(page), true, label + ': repeated export');
    // New edits on top of a held export name both losses.
    flip(S, 0);
    assert.equal(page.unsaved(), 'changes', label);
    assert.match(page.lossText(), /^Your changes are not exported\. Earlier changes were only offered as a download/, label);
    page.exportDecisions();
    assert.equal(S.held, true, label);
    assert.equal(page.unsaved(), 'download', label);
    assert.equal(io.downloads.length, 4, label + ': every export started a download');
    assert.deepEqual(io.errors, [], label);
    // The page's own confirmed replacements are the only places that clear it. Simulate one.
    S.held = false;
    assert.equal(page.unsaved(), null, label);
    assert.equal(closing(page), false, label);
  }

  // The disposable demos, shortlist and whole shoot, never hold or ask.
  for (const S of [fresh(shortlist, null, null, true), fresh(manifest.stacks, manifest, null, true)]) {
    const { page } = exportHarness(S);
    flip(S, 0);
    assert.equal(page.unsaved(), null);
    page.exportDecisions();
    page.exportDecisions();
    assert.equal(S.held, false);
    assert.equal(closing(page), false);
  }

  // Nothing open asks nothing.
  const empty = { stacks: [], cull: null, sel: null, demo: false, sha: '', state: [], base: [], held: false };
  assert.equal(exportHarness(empty).page.unsaved(), null);

  // The pure rule behind the transition.
  assert.equal(C.holdAfterExport(false, 0, false), false);
  assert.equal(C.holdAfterExport(false, 2, false), true);
  assert.equal(C.holdAfterExport(true, 0, false), true, 'a repeated export keeps the hold');
  assert.equal(C.holdAfterExport(true, 3, true), false, 'the demo never holds');
});

test('group kinds read from a file use own labels only', () => {
  const src = ui();
  assert.match(src, /const KIND = Object\.assign\(Object\.create\(null\), \{ burst: 'Burst', raw_jpeg: 'RAW \+ JPEG' \}\);/);
});

test('a late preview pick only attaches to the sheet it was opened for', () => {
  const pick = C.previewPick();
  assert.equal(pick.take(1), false, 'nothing armed attaches nothing');
  pick.arm(1);
  assert.equal(pick.take(1), true, 'same sheet attaches');
  assert.equal(pick.take(1), false, 'one press, one attach');
  // Pressed on a shortlist, then a photo sheet (or any other sheet) opened before the files came back.
  pick.arm(1);
  assert.equal(pick.take(2), false);
  assert.equal(pick.take(1), false, 'a refused pick stays spent');
  // A new sheet disarms outright, even if the counter were reused.
  pick.arm(3);
  pick.disarm();
  assert.equal(pick.take(3), false);
  // A cancelled pick takes nothing. The next press arms again and works.
  pick.arm(4);
  pick.arm(4);
  assert.equal(pick.take(4), true);
  pick.arm(0);
  assert.equal(pick.take(0), true, 'sheet 0 is a real sheet, not "unarmed"');
  // Wiring. Both buttons arm with the current sheet. The input's change takes before attaching.
  const src = ui();
  assert.match(src, /const pickPreviews = \(\) => \{ PICK\.arm\(T\.sheet\); \$\('#preview-input'\)\.click\(\); \};/);
  assert.match(src, /\$\('#attach-previews'\)\.addEventListener\('click', pickPreviews\);/);
  assert.match(src, /\$\('#attach-inline'\)\.addEventListener\('click', pickPreviews\);/);
  assert.match(src, /pickFile\(\$\('#preview-input'\), takePreviews\);/);
  assert.doesNotMatch(src, /pickFile\(\$\('#preview-input'\), attachPreviews\)/);
  const take = src.slice(src.indexOf('const takePreviews = '), src.indexOf('$(\'#attach-previews\').addEventListener'));
  assert.ok(take.indexOf('PICK.take(T.sheet)') < take.indexOf('attachPreviews(files)'));
  // Cancelling returns before the handler, so it neither attaches nor reports a stale pick.
  const pf = fnBody(src, 'function pickFile(input, handler) {');
  assert.ok(pf.indexOf('if (!files.length) return;') < pf.indexOf('await handler(files)'));
  // Opening any sheet disarms right after the sheet counter moves.
  const open = fnBody(src, 'async function openSheet(');
  assert.ok(open.indexOf('T.sheet++;') < open.indexOf('PICK.disarm();'));
  // attachPreviews refuses a photo sheet itself, before any state changes.
  const attach = fnBody(src, 'async function attachPreviews(list) {');
  assert.match(attach, /if \(!S\.sha \|\| S\.demo \|\| S\.sel\) return;/);
  assert.ok(attach.indexOf('S.sel) return;') < attach.indexOf('++T.previews'));
  // Drops skip the picker and keep their own photo-sheet refusal.
  const drop = fnBody(src, 'async function onDrop(e) {');
  assert.ok(drop.indexOf("drop.kind === 'previews' && S.sel") < drop.indexOf('await attachPreviews(pictures)'));
});

// A stand-in for mounted images. Each lives in a frame box. Refilling a box unmounts its images.
function mounted(...frames) {
  const boxes = frames.map(([src, alt]) => ({ src, alt, filled: 0 }));
  const images = () => boxes.filter((b) => !b.filled).map((b) => ({ getAttribute: (k) => (k === 'src' ? b.src : null), closest: (s) => (s === '.frame' ? b : null) }));
  return { boxes, images };
}

test('a broken address is refused everywhere it is mounted, once, and newer addresses stay', () => {
  // Photo sheet: one decoded photo on its card and in the larger view, and another photo elsewhere.
  const page = mounted(['blob:a1', false], ['blob:a1', false], ['blob:b', false]);
  const previews = new Map([['a.jpg', { status: 'shown', url: 'blob:a1' }], ['b.jpg', { status: 'shown', url: 'blob:b' }]]);
  const revoked = [];
  let draws = 0;
  // What the page's error handler does, in order: guard, release once, record, refuse every mounted copy.
  const onError = (id, url) => {
    const next = C.brokenPreview(previews, id, url);
    if (!next) return 0;
    revoked.push(url);
    previews.set(id, next);
    return C.refuseMounted(page.images(), url, (box) => { box.filled++; draws++; });
  };
  assert.equal(onError('a.jpg', 'blob:a1'), 2, 'card and larger view both turn refused');
  assert.deepEqual(page.boxes.map((b) => b.filled), [1, 1, 0], 'the other photo is untouched');
  // The second image fires its own error too. It changes nothing more.
  assert.equal(onError('a.jpg', 'blob:a1'), 0);
  assert.deepEqual(revoked, ['blob:a1'], 'revoked exactly once');
  assert.equal(draws, 2, 'no repeated drawing');
  assert.equal(previews.get('a.jpg').status, 'undecodable');
  // A newer address for the same name is kept when an older image fails late.
  const swap = mounted(['blob:old', false], ['blob:new', false]);
  const p2 = new Map([['a.jpg', { status: 'shown', url: 'blob:new' }]]);
  assert.equal(C.brokenPreview(p2, 'a.jpg', 'blob:old'), null);
  assert.equal(C.refuseMounted(swap.images(), 'blob:new', (box) => { box.filled++; }), 1);
  assert.deepEqual(swap.boxes.map((b) => b.filled), [0, 1]);
  assert.equal(C.refuseMounted(swap.images(), undefined, () => assert.fail('no address, no change')), 0);
  // JSON sheet: a JPEG address shown on its own alternate tile, as a RAW's labelled proxy and in the larger view.
  const sheet = mounted(['blob:jpg', true], ['blob:jpg', false], ['blob:jpg', false], ['blob:helper', false]);
  const sizes = [];
  assert.equal(C.refuseMounted(sheet.images(), 'blob:jpg', (box) => { box.filled++; sizes.push(!box.alt); }), 3);
  assert.deepEqual(sizes, [false, true, true], 'small tiles stay small, large frames keep their reason');
  assert.equal(sheet.boxes[3].filled, 0, 'a RAW helper preview with its own address stays');
  // Wiring. The page queries every mounted frame image and sizes each refused box by where it is.
  const broken = fnBody(ui(), 'function broken(id, big, url) {');
  assert.ok(broken.indexOf('if (!next) return;') < broken.indexOf('C.refuseMounted('));
  assert.match(broken, /C\.refuseMounted\(document\.querySelectorAll\('\.frame img'\), url, /);
  assert.match(broken, /box === own \? big : !box\.closest\('\.alt'\)/);
  assert.doesNotMatch(broken, /render(All|Cards|Cull|Viewer)\(/, 'no redraw from an error');
  assert.equal((broken.match(/URL\.revokeObjectURL\(/g) || []).length, 1);
});

/* Runs the page's own attachPreviews, Clear previews and image error handler
   against stand-ins for the DOM, with decodes held open, so the order of a
   display error and a running attach is checked as written. */
function attachHarness(stacks) {
  const src = ui();
  const from = src.indexOf('  function resetPreviews(');
  const to = src.indexOf('  /* Photo sheet only.', from);
  assert.ok(from > 0 && to > from);
  const code = src.slice(from, to) + fnBody(src, 'function broken(id, big, url) {') + '\n  }\n'
    + 'globalThis.page = { attachPreviews, clearPreviews, broken };';
  const io = { revoked: [], said: [], gates: new Map(), made: 0 };
  const note = { textContent: '', hidden: true };
  const boxes = [];
  const S = { sha: 'x', demo: false, sel: null, stacks, heldOut: [], files: [], previews: C.matchPreviews(stacks, []).byId, urls: new Set() };
  const box = vm.createContext({
    S, T: { previews: 0 }, STALE: 'stale', MAX_PREVIEW: Infinity,
    URL: { createObjectURL: (f) => 'blob:' + f.name + ':' + ++io.made, revokeObjectURL: (u) => io.revoked.push(u) },
    Image: class { set src(u) { this.u = u; } get naturalWidth() { return 1; } decode() { return new Promise((ok) => io.gates.set(this.u, ok)); } },
    $: (sel) => { assert.equal(sel, '#preview-note'); return note; },
    document: { querySelectorAll: () => boxes.filter((b) => !b.filled).map((b) => b.img) },
    offlineBox: () => 'refused', renderCards() {}, clearError() {},
    announce: (m) => io.said.push(m),
  });
  vm.runInContext(coreSrc, box);
  box.C = box.FdxCore;
  vm.runInContext(code, box);
  // A mounted frame drawing url. Refilling it unmounts its image.
  const mount = (url, alt) => {
    const b = { filled: 0, classList: { remove() {} }, replaceChildren() { b.filled++; }, closest: (s) => (s === '.alt' && alt ? b : null) };
    b.img = { getAttribute: (k) => (k === 'src' ? url : null), closest: (s) => (s === '.frame' ? b : null) };
    boxes.push(b);
    return b;
  };
  const fail = (id, b, big) => box.page.broken(id, big, b.img.getAttribute('src'))({ target: b.img });
  const settle = () => new Promise((r) => setImmediate(r));
  return { page: box.page, S, io, note, mount, fail, settle };
}
// A JPEG stand-in for a chosen file. Identity is the object, as in the page.
const jpeg = (name) => ({ name, size: 10, lastModified: 1, slice: () => ({ arrayBuffer: async () => new Uint8Array([0xff, 0xd8, 0xff, 0xe0]).buffer }) });

test('a preview refused while another file is checked stays refused and is released once', async () => {
  const D = '/demo/serengeti-2024-08/', A = D + 'IMG_0601.JPG', B = D + 'IMG_0734.JPG';
  const h = attachHarness(C.validateShortlist(demo()));
  // A is attached and shown.
  const first = h.page.attachPreviews([jpeg('IMG_0601.JPG')]);
  await h.settle();
  h.io.gates.get('blob:IMG_0601.JPG:1')(true);
  await first;
  const u1 = h.S.previews.get(A).url;
  assert.equal(u1, 'blob:IMG_0601.JPG:1');
  assert.match(h.note.textContent, /^1 preview shown by file name/);
  // A on its card and in the larger view.
  const card = h.mount(u1, false), big = h.mount(u1, false);
  // B is attached. A carries over as shown while B's decode is held open.
  const second = h.page.attachPreviews([jpeg('IMG_0734.JPG')]);
  await h.settle();
  assert.equal(h.S.previews.get(A).url, u1, 'A carried over');
  assert.equal(h.S.previews.get(B).status, 'matched');
  const gateB = h.io.gates.get('blob:IMG_0734.JPG:2');
  assert.ok(gateB, 'B is being decoded');
  // A fails to draw during the wait. Both mounted frames turn refused and the count drops at once.
  h.fail(A, card, false);
  assert.equal(h.S.previews.get(A).status, 'undecodable');
  assert.deepEqual([card.filled, big.filled], [1, 1]);
  assert.match(h.note.textContent, /^0 previews shown by file name · 1 still being checked/);
  assert.match(h.note.textContent, / · 1 refused/);
  h.fail(A, big, true); // the larger view's own late error changes nothing more
  assert.deepEqual([card.filled, big.filled], [1, 1]);
  assert.deepEqual(h.io.revoked, [], 'a JSON sheet keeps the address until the attach settles');
  // B decodes. The attach ends without restoring A.
  gateB(true);
  await second;
  assert.equal(h.S.previews.get(A).status, 'undecodable', 'A is not resurrected');
  assert.equal(h.S.previews.get(A).url, undefined);
  assert.equal(h.S.previews.get(B).status, 'shown');
  const t = C.tallyPreviews(h.S.previews);
  assert.deepEqual([t.shown, t.refused, t.checking], [1, 1, 0]);
  assert.match(h.note.textContent, /^1 preview shown by file name/);
  assert.match(h.note.textContent, / · 1 refused/);
  assert.doesNotMatch(h.note.textContent, /being checked/);
  assert.equal(h.io.said.at(-1), h.note.textContent);
  assert.deepEqual(h.io.revoked, [u1], 'the refused address is released once');
  assert.deepEqual([...h.S.urls], ['blob:IMG_0734.JPG:2']);
  // Records keep the shortlist's order.
  assert.deepEqual([...h.S.previews.keys()], [...C.matchPreviews(C.validateShortlist(demo()), []).byId.keys()]);
  // A last late error from the old address changes nothing and releases nothing again.
  const before = h.note.textContent;
  h.fail(A, h.mount(u1, false), false);
  assert.equal(h.note.textContent, before);
  assert.deepEqual(h.io.revoked, [u1]);
});

test('a refusal during an attach that goes stale or replaces the name is neither restored nor leaked', async () => {
  const D = '/demo/serengeti-2024-08/', A = D + 'IMG_0601.JPG', B = D + 'IMG_0734.JPG';
  const shownA = async () => {
    const h = attachHarness(C.validateShortlist(demo()));
    const p = h.page.attachPreviews([jpeg('IMG_0601.JPG')]);
    await h.settle();
    h.io.gates.get('blob:IMG_0601.JPG:1')(true);
    await p;
    return h;
  };
  // Stale: Clear previews lands while B is decoded, after A was refused.
  let h = await shownA();
  let card = h.mount('blob:IMG_0601.JPG:1', false);
  let run = h.page.attachPreviews([jpeg('IMG_0734.JPG')]);
  await h.settle();
  h.fail(A, card, false);
  h.page.clearPreviews();
  h.io.gates.get('blob:IMG_0734.JPG:2')(true);
  await run;
  assert.equal(h.S.previews.get(A).status, 'offline');
  assert.equal(h.S.previews.get(B).status, 'offline');
  assert.equal(h.S.urls.size, 0);
  assert.deepEqual(h.io.revoked.slice().sort(), ['blob:IMG_0601.JPG:1', 'blob:IMG_0734.JPG:2'], 'each address released once');
  assert.equal(h.io.said.at(-1), 'stale');
  assert.equal(h.note.textContent, 'Previews cleared. Attach previews to choose files again.');
  // Same name again: A turns ambiguous and its address goes before the wait. A late error from it is ignored.
  h = await shownA();
  card = h.mount('blob:IMG_0601.JPG:1', false);
  run = h.page.attachPreviews([jpeg('IMG_0601.JPG'), jpeg('IMG_0734.JPG')]);
  await h.settle();
  assert.equal(h.S.previews.get(A).status, 'file-ambiguous');
  assert.deepEqual(h.io.revoked, ['blob:IMG_0601.JPG:1']);
  const during = h.note.textContent;
  assert.equal(h.note.hidden, false, 'the note from the first attach is on screen');
  assert.match(during, /^0 previews shown by file name/, 'the visible note drops A before the wait');
  assert.match(during, / · 1 still being checked/);
  assert.match(during, / · 1 with more than one chosen file, kept offline/);
  h.fail(A, card, false);
  assert.equal(card.filled, 0, 'a stale address redraws nothing');
  assert.equal(h.note.textContent, during);
  h.io.gates.get('blob:IMG_0734.JPG:2')(true);
  await run;
  assert.equal(h.S.previews.get(A).status, 'file-ambiguous');
  assert.equal(h.S.previews.get(B).status, 'shown');
  assert.deepEqual(h.io.revoked, ['blob:IMG_0601.JPG:1'], 'released once');
  assert.deepEqual([...h.S.urls], ['blob:IMG_0734.JPG:2']);
});

// ---- a shoot embedded by python -m framedex.shoot ----------------------------
// Shaped like shoot.py output. hash stands for the pixels of the first photo.
const embeddedShoot = (hash = 'a'.repeat(64)) => {
  const item = (id, rank, alternates = []) => ({ id, media_type: 'image', rating: null, rating_source: 'none', creation_time: null, scene: null,
    group: alternates.length ? { kind: 'raw_jpeg', id: 'f0001' } : null, alternates, evidence: ['sharpest of 2', 'visual scene: s1', 'sharpness: 9'], rank });
  return {
    name: 'shoot',
    manifest: { format: 'fdx-cull', version: 1, input_records: 4, suggested: ['/s/<b>.JPG'], gaps: [{ id: '/s/clip.mov', reason: 'unsupported_format' }],
      sheet: { photos: [item('/s/A.CR3', 1, ['/s/A.JPG']), item('/s/<b>.JPG', 2)], videos: [], omitted: [],
        summary: { source: 'framedex.shoot', frames: [['/s/A.CR3', 10, hash]] } } },
    previews: { '/s/A.CR3': 'f0001-' + hash.slice(0, 12), '/s/A.JPG': 'f0002-bbbbbbbbbbbb', '/s/<b>.JPG': 'f0003-cccccccccccc' },
  };
};

test('an embedded shoot gives every frame its own preview and refuses any other address', () => {
  const { previews } = C.readShoot(embeddedShoot());
  assert.deepEqual(plain([...previews.values()].map((p) => [p.status, p.url])), [['shown', 'previews/f0001-aaaaaaaaaaaa.jpg'],
    ['shown', 'previews/f0002-bbbbbbbbbbbb.jpg'], ['shown', 'previews/f0003-cccccccccccc.jpg']]);
  for (const bad of ['../../secret', 'https://x.test/a', 'f0001', '', null]) {
    const d = embeddedShoot();
    d.previews['/s/A.JPG'] = bad;
    assert.throws(() => C.readShoot(d), vmRejection, String(bad));
  }
  const missing = embeddedShoot();
  delete missing.previews['/s/A.JPG'];
  assert.throws(() => C.readShoot(missing), /no usable preview/);
});

test('choices for an embedded shoot reopen on it and never on other photos with the same names', async () => {
  const open = async (d) => ({ stacks: C.validateCull(d.manifest).stacks, sha: await C.fingerprint(d.manifest) });
  const first = await open(embeddedShoot()), other = await open(embeddedShoot('d'.repeat(64)));
  const state = C.initialState(first.stacks, true);
  state[0] = { chosen: '/s/A.JPG', picked: true, pinned: false, second: true };
  const doc = plain(C.buildDecisions(first.stacks, state, first.sha, false, null, true));
  assert.deepEqual(plain(C.parseDecisions(doc, first.stacks, first.sha, true)), plain(state));
  assert.deepEqual(plain(other.stacks), plain(first.stacks), 'only the pictures differ');
  assert.throws(() => C.parseDecisions(doc, other.stacks, other.sha, true), /different or changed/);
});

/* Runs the page's own openSheet and openShoot against stand-ins for the DOM. */
test('a prepared page opens on its shoot, and another sheet drops its previews', async () => {
  const src = ui();
  const cut = (head) => fnBody(src, head) + '\n  }\n';
  const S = { sha: '' }, errors = [];
  const box = vm.createContext({ crypto: globalThis.crypto, TextEncoder, S, T: { open: 0, sheet: 0, decisions: 0 }, PICK: { disarm() {} }, GAP_STEP: 200,
    $: () => null, mustAsk: () => false, clearError() {}, closeViewer() {}, resetPreviews() {}, renderAll() {}, announce() {}, plural: () => '',
    showError: (m) => errors.push(m) });
  vm.runInContext(coreSrc, box);
  box.C = box.FdxCore;
  vm.runInContext('const isCull = (d) => d.format === C.CULL;' + cut('async function openSheet(') + cut('function openShoot(raw) {')
    + 'globalThis.page = { openSheet, openShoot };', box);
  box.page.openShoot('{"name":');
  assert.match(errors[0], /^Shoot refused\. /);
  assert.equal(S.sha, '', 'a damaged page opens nothing');
  await box.page.openShoot(JSON.stringify(embeddedShoot()));
  assert.deepEqual([S.shoot, S.demo, S.view, S.name], [true, false, 'suggested', 'shoot']);
  assert.ok([...S.previews.values()].every((p) => p.status === 'shown'));
  assert.ok(S.state.every((st) => !st.picked), 'nothing is picked for the editor');
  await box.page.openSheet(async () => embeddedShoot().manifest, false, 'manual');
  assert.equal(S.shoot, false);
  assert.ok([...S.previews.values()].every((p) => !p.url), 'a manual sheet waits for its own previews');
  // The page as shipped carries no shoot, so it starts on the demo.
  assert.equal(html.split('<script type="application/json" id="fdx-shoot"></script>').length, 2);
  assert.match(src, /if \(embedded\) openShoot\(embedded\);\n  else openDemo\(true\);\n/);
});

test('settling an attach keeps current records and order, overlaying only checked ids', () => {
  const current = new Map([['a', { status: 'undecodable' }], ['b', { status: 'matched' }], ['c', { status: 'offline' }]]);
  const snapshot = JSON.stringify([...current]);
  const next = C.settlePreviews(current, new Map([['b', { status: 'shown', url: 'blob:b' }]]));
  assert.deepEqual(plain([...next]), [['a', { status: 'undecodable' }], ['b', { status: 'shown', url: 'blob:b' }], ['c', { status: 'offline' }]]);
  assert.equal(JSON.stringify([...current]), snapshot, 'the current map is only read');
  assert.equal(C.previewNote({ shown: 1, rawPreviews: 0, proxies: 0, offline: 2, shared: 0, ambiguous: 0, refused: 1, checking: 0 }, 1),
    '1 preview shown by file name · 2 still offline · 1 refused · 1 chosen file name matched nothing.');
});
