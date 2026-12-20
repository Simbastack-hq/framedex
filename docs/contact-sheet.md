# Contact sheet

Experimental prototype for [issue #33](https://github.com/Simbastack-hq/framedex/issues/33). It is not part of a tagged release and its decisions format may change.

`tools/contact-sheet.html` is one self-contained page for reviewing a single shortlist from [`fdx-selects`](selects.md). Open it in a browser straight from disk. It needs no server, no install and no network. It makes no requests, keeps nothing in browser storage and never scans a folder.

The page is built like a comparison tool for photographs. The frames are the page. Everything else waits until you ask for it.

## Use it

1. Open `tools/contact-sheet.html` in a current Chromium, Firefox or Safari. It opens on a synthetic demo shoot, so there is something to try straight away.
2. Choose **Open your shortlist…** above the demo and pick the JSON written by `fdx-query --json | fdx-selects > shortlist.json`. You can also drop the file anywhere on the page, or use **Menu** then **Open shortlist…**.
3. Choose **Attach previews…** and pick JPEG or PNG files of the same shoot. A line above the frames offers this until you have done it. Dropping the files on the page works too.
4. Pick, unpick, pin and swap frames. The top bar counts changes not yet exported and each changed card carries an orange dot.
5. Choose **Export decisions** to start a download of your choices as a separate JSON file. The button turns solid when there is something to export. Check that the file arrived and keep it. The page keeps no copy.
6. Later, open the same shortlist and choose **Menu** then **Open decisions…** to carry on.

**Menu** then **Show the demo shoot** brings the demo back at any time.

## The demo shoot

The demo is synthetic. Its nine frames are tiles of one computer made contact print that is embedded in the page. None of them is a real photograph and none comes from an archive. The page says so in the top bar, above the frames, in the larger view and in the text alternative of every demo image. Decisions exported from the demo carry `"demo": true` and `demo` in the file name.

The print is a 3 by 3 grid. Each tile is 3:2 and so is the whole print. The top row is the river burst `IMG_0412`, `IMG_0413` and `IMG_0414`. The middle row is the lioness `IMG_0520`, the elephants `IMG_0601` and the giraffe `IMG_0810`. The bottom row is the roller burst `IMG_0733`, `IMG_0734` and `IMG_0735`. The page draws the print at three times the size of a frame and shifts it so one tile shows.

The lioness opens on her JPEG with the RAW file as her alternate. The RAW and the clip stay offline, exactly as real ones would, so the demo also shows what an offline frame looks like.

The page stores nothing, so it cannot tell a first visit from a later one. It opens on the demo every time. Changes made to the demo are never treated as unsaved work. Opening a shortlist or closing the page never asks about them.

A copy of the page in which the print has not been embedded still works. Its demo frames appear as empty boxes marked DEMO.

## What a card shows

Each card is one suggestion from the shortlist, in shortlist order.

- The chosen frame, large. Clips and RAW files stay offline because the page decodes no video and no RAW. An offline frame is an empty box crossed corner to corner, with a short word for the reason.
- The rank and the file name. Folders stay out of the ordinary view. The full ids are kept in the exported decisions.
- Two small controls at the right. The pin locks the stack. The round check shows that the stack is picked and unpicks it.
- One quiet line with the rating and who gave it, the kind of stack and the recorded time. An editor rating is brighter than a model rating. Select the line to open the details.
- The details. They hold the indexer's description, which is text copied from the records, and the shortlist's evidence lines under **Why it was suggested**, as written. A label says when the description was not assessed on the frame you are looking at. That happens when the editor kept a non-primary frame of a burst and when you swap to an alternate. The label is amber in both cases.
- The stack. A burst or a RAW + JPEG pair is one stack. Its frames sit under the card, three across, with the original pick first. A white bar marks the chosen frame. A stack is not a scene. `fdx-selects` has no scene grouping yet and the page does not invent one.

When you swap to an alternate, the quiet line stops showing the rating and reads "Alternate, judge by eye". The rating and description stay with the original pick.

States read at a glance.

| State | How it looks |
|---|---|
| Picked | Full frame and a filled round check |
| Unpicked | Dimmed grey frame, struck through name, empty circle and the word Unpicked |
| Pinned | Orange outline around the frame and an orange pin |
| Changed, not exported | Orange dot beside the name |
| Offline | Empty crossed box with RAW, VIDEO, OFFLINE, AMBIGUOUS or REFUSED |
| Keyboard focus | White outline around the whole card |

## The larger view

The larger view is where you judge a gesture. It shows every frame of one stack side by side, as large as the window allows. A single frame fills the window. On a phone each frame takes the full width and the frames follow one another.

Open it with Enter on a focused card, a double click on the frame or the corner button on the frame. The corner button appears when you point at a card or focus it and is always visible on touch screens.

- Select a frame to make it the chosen one. The keys 0 to 9 do the same.
- **Pin** and **Unpick** act on the stack in view. P and X do the same.
- The arrows at the top left, or the Left and Right keys, move to the previous or next suggestion without closing the view.
- The line at the bottom is the indexer's description with the same honesty label as on the card.
- Esc or the close button returns to the sheet with the same card focused.

## Editing

| Action | Mouse or touch | Key on a focused card |
|---|---|---|
| Move between cards | Tab | Arrow keys, Home, End |
| Pick or unpick | The round check | Space or X |
| Pin the stack | The pin | P |
| Show an alternate as the chosen frame | Select its frame under the card | 1 to 9 |
| Back to the original pick | Select the first frame under the card | 0 |
| Open the larger view | Double click the frame or use its corner button | Enter |
| Undo the last change | The undo arrow in the top bar | Z, Ctrl+Z or Cmd+Z |
| Open sheet details and keys | Menu, then Sheet details and keys | ? |

Every suggestion starts picked. A pin locks the stack as picked with its chosen frame. Unpin it before unpicking or swapping. Unpicked means not chosen for this brief. It is not a cull and it changes nothing in the archive. Undo goes back one change at a time. The browser warns before closing the page with changes to an opened shortlist that were not exported. Opening another shortlist, the demo or a decisions file asks first when there are such changes. It asks once the new file has been read and checked, so edits made while it loads are covered too.

## Menu and sheet details

The top bar holds only what a review needs all the time. That is the name of the open sheet, the count of changes not exported, Undo, Export decisions and Menu.

**Menu** holds the rest. Open shortlist, Show the demo shoot, Attach previews, Clear previews, Open decisions, Frame size and Sheet details and keys. Frame size sets how many cards fit across. Small shows more frames, Large shows two across on a laptop.

**Sheet details and keys** opens a panel with three parts. The first is where the sheet came from, how many photos and clips were suggested and requested, the filters, what was left out and the shortlist fingerprint. The second is the list of keys. The third explains how the page works.

On a phone the top bar scrolls away with the page so it never covers a frame. On a larger screen it stays in place.

## Decisions file

Export starts a browser download of a new file named like `framedex-decisions-1a2b3c4d5e6f.json`. Where it lands depends on your browser. The file holds editor choices only and never repeats machine ratings or descriptions.

```json
{
  "format": "fdx-contact-sheet-decisions",
  "version": 1,
  "shortlist_sha256": "…64 hex characters…",
  "demo": false,
  "exported_at": "2026-12-20T10:00:00.000Z",
  "decisions": [
    {"id": "/Volumes/SSD/2024-08/IMG_0413.JPG", "media_type": "image", "rank": 1,
     "state": "picked", "chosen": "/Volumes/SSD/2024-08/IMG_0412.JPG", "pinned": true}
  ]
}
```

`id` is the stack's original pick and `chosen` is the frame you prefer from that stack. There is one entry per stack in shortlist order. `shortlist_sha256` is a SHA-256 of the shortlist with its keys sorted. Opening decisions is all or nothing. A file is refused when the fingerprint differs, so decisions from another shoot or an edited shortlist never apply. It is also refused when it misses or repeats a stack, chooses a frame outside its stack, pins an unpicked stack, carries unknown fields or is larger than 52 MB.

The page cannot tell whether the download finished or whether you cancelled a save dialog. Once the download starts the top bar reads "Download started · keep the file" and changes no longer count as not exported. Check that the file arrived before closing the page.

Every accepted shortlist fits that 52 MB limit. On opening, the page measures the largest export the shortlist allows, with every stack choosing its longest file name and both the original and the chosen id written out. A shortlist whose export could exceed the limit is refused with a request to split the shoot. Ordinary shortlists stay far below it.

## Previews

Previews come only from files you pick or drop yourself. The page never opens a path or URL from the JSON. A dropped folder is ignored.

- A file is shown when its name exactly matches the file name of one id in the shortlist, case included.
- Two ids with the same file name in different folders stay offline. The card adds "name shared" beside the name.
- A name stays offline as AMBIGUOUS once more than one chosen file carries it. That holds even when size and date match and even when you picked the same file twice, in one go or in a later Attach previews. The page never decides two files are the same from their metadata.
- Only `.jpg`, `.jpeg` and `.png` ids are previewed, and the file's first bytes must really be JPEG or PNG. A file that cannot be read is refused.
- Files that match nothing are counted and ignored. The count appears in the line above the frames.

To recover from an ambiguous name, choose **Menu** then **Clear previews**. It forgets every chosen file and keeps your decisions. Then attach the right files again. Reopening the shortlist also clears all previews, but it resets your choices, so export first.

A preview is a file name suggestion, not proof of identity. Matching by name cannot show that a file is the frame the record describes. Judge the preview by eye.

A preview is shown whole inside a 3:2 box. A vertical frame keeps its shape and leaves dark space at the sides.

Image addresses for previews exist only while a name has exactly one chosen file. They are released when a name becomes ambiguous, on Clear previews and when another shortlist opens. If you open another shortlist or attach more files while earlier files are still being checked, the earlier result is dropped and never shown on the new sheet.

## Validation

Every item in `photos` and `videos` is checked. The shortlist is refused, with a message that never repeats a value from the file, when any of these hold.

- The file is not JSON, is larger than 25 MB, cannot be read or is not an object with `photos`, `videos`, `summary` and `omitted`.
- An item is not in its list's media type, its rank is out of order, its rating does not fit its rating source, or a field has the wrong type.
- An id or an alternate id is empty or only whitespace.
- A group has an empty or whitespace-only id.
- An id appears twice anywhere, as a pick or an alternate.
- Alternates appear without a group.
- Its largest possible decisions export would exceed 52 MB.

The summary is read on a best effort basis. Counts and filters that are missing or have the wrong type are left out of the sheet details and never refuse the file. The entries in `omitted` are not shown or checked beyond being a list.

The page builds every element with text nodes and never inserts markup from the file. A content security policy blocks any network request and allows images only from local blobs and the embedded demo print. The page loads no fonts, no scripts and no styles from anywhere else. Its icons are drawn by the page itself.

## Limits

- Prototype. It reviews one shortlist at a time and has no scene grouping, clock correction or reconnect flow.
- Metadata only. Ranking and descriptions come from `fdx-selects`. Nothing here judges composition.
- No video, RAW or HEIC previews.
- The larger view compares the frames of one stack. It does not zoom into a frame and does not compare frames from two different stacks.
- Recorded times are shown as written in the records. The page reshapes them for reading and does no time zone arithmetic.
- The demo print is synthetic and exists only to show how the page behaves.
- The browser's JSON parser keeps the last of two repeated keys. `fdx-selects` never writes repeated keys.
- The shortlist, previews and decisions file contain private paths and descriptions. Keep them local.

## Hooks for scripts

These selectors are kept stable for browser checks.

| Selector | What it is |
|---|---|
| `#shortlist-input`, `#decisions-input`, `#preview-input` | The three hidden file inputs |
| `#error` | The refusal message |
| `#export-decisions`, `#undo` | Always visible in the top bar |
| `#menu-button`, `#menu-panel` | The menu and its panel |
| `#open-shortlist`, `#load-demo`, `#attach-previews`, `#clear-previews`, `#open-decisions`, `#density`, `#open-info` | Inside the menu panel. Open the menu first |
| `#welcome`, `#welcome-open`, `#demo-note` | The band above the demo frames |
| `#attach-inline` | The Attach previews button in the line above the frames |
| `#sheet-name`, `#demo-badge`, `#save-state` | Top bar text |
| `#sheet`, `#grid-photos`, `#grid-videos`, `#c-photos`, `#c-videos`, `#preview-note` | The sheet and its counts |
| `.card`, `#card-0` and so on, with `.is-unpicked`, `.is-pinned`, `.is-changed` | One suggestion and its state |
| `[data-role="pick"]`, `[data-role="pin"]`, `[data-role="alt-0"]` and so on | Controls inside a card |
| `[data-role="view"]`, `[data-role="why"]` | The corner button and the details line inside a card |
| `#viewer`, `#v-frames`, `#v-prev`, `#v-next`, `#v-pin`, `#v-pick`, `#v-close`, `[data-role="v-alt-0"]` and so on | The larger view |
| `#info`, `#overview`, `#guide`, `#info-close` | Sheet details |

## Tests

`tests/contact_sheet.test.mjs` checks validation, best effort summaries, fingerprints, decisions, the export size limit, preview matching including name collisions, the demo fixture and its place in the synthetic print, the sizing of the larger view, the stable hooks and the absence of network or storage calls with Node built-ins only. The async loading guards, the layout and the keyboard handling live in the page script and are checked in a real browser, not in these tests. Run it with `node --test tests/contact_sheet.test.mjs`. Python users can skip it.
