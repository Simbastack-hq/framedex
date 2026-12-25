# Contact sheet

Experimental prototype for [issue #33](https://github.com/Simbastack-hq/framedex/issues/33). It is not part of a tagged release and its decisions format may change.

`tools/contact-sheet.html` is one self-contained page for reviewing a single shortlist from [`fdx-selects`](selects.md), a whole shoot from the experimental [`fdx-cull` manifest](cull.md), or JPEG and PNG files you choose straight from disk, see [Reviewing photos straight from disk](#reviewing-photos-straight-from-disk). Open it in a browser straight from disk. It needs no server, no install and no network. It makes no requests, keeps nothing in browser storage and never scans a folder.

The page is built like a comparison tool for photographs. The frames are the page. Everything else waits until you ask for it.

## Use it

1. Open `tools/contact-sheet.html` in a current Chromium browser. Only Chromium has been checked. Firefox and Safari are untested. It opens on a synthetic whole-shoot demo, so there is something to try straight away.
2. Choose **Open your shortlist or manifest…** above the demo and pick the JSON written by `fdx-query --json | fdx-selects > shortlist.json` or by `python -m framedex.cull --photos 100 < records.json > manifest.json`. You can also drop the file anywhere on the page, or use **Menu** then **Open shortlist or manifest…**. The page tells the two apart by the manifest's `format` field.
3. Choose **Attach previews…** and pick JPEG or PNG files of the same shoot. A line above the frames offers this until you have done it. Dropping the files on the page works too. Drop the shortlist and the previews separately. A drop that mixes a JSON file with other files opens nothing and says so.
4. Pick, unpick, pin and swap frames. The top bar counts changes not yet exported and each changed card carries an orange dot.
5. Choose **Export decisions** to start a download of your choices as a separate JSON file. The button turns solid when there is something to export. Check that the file arrived and keep it. The page keeps no copy.
6. Later, open the same shortlist and choose **Menu** then **Open decisions…** to carry on.

Without any JSON, choose **Review photos…** above the demo, or **Menu** then **Review photos…**, and pick JPEG or PNG files. See [Reviewing photos straight from disk](#reviewing-photos-straight-from-disk).

**Menu** then **Show the demo shoot** brings the whole-shoot demo back at any time. **Show the shortlist demo** opens the earlier shortlist demo, unchanged, so decisions exported from it still open.

## Reviewing a whole shoot

A manifest from `python -m framedex.cull` puts every reviewable photo stack of a shoot on one sheet, whatever its rating. See [cull.md](cull.md) for the format. The page refuses the file whole unless its coverage adds up.

- One quiet switch above the frames holds four views with their counts.
  - **Suggested** is the first pass, in the manifest's suggestion order.
  - **Second look** holds the stacks you flagged. Only you set this flag, with S, the flag on a card or the flag in the larger view. A model rating never sets it.
  - **All** lists every stack in recorded order. Times are compared as written. Untimed stacks come last in rank order. **Hide picked** (or H) leaves only what you have not picked, so a pass through the misses is quick.
  - **Picked** holds your picks in recorded order.
- The sheet opens on Suggested, or on All when nothing was suggested. V moves to the next view.
- Nothing starts picked and nothing is dimmed. A picked stack gets a grey outline and a filled check. A pick outside the suggestions reads **Rescued** in orange. The view counts and the heading line count picks and rescues.
- Earlier culls from the editor or the model stay on the sheet as evidence, for example "Editor cull", with their evidence lines. They are never suggested and can still be picked. Nothing here rejects a frame.
- Swapping to an alternate does not pick the stack. Pick it to confirm. Pick, pin, flag and swap are separate and each is one undo step.
- A view shows 60 stacks per page. The pager sits under the frames. Page Up and Page Down turn pages, and the arrow keys, Home and End cross pages on their own. A stack that leaves the view after a change hands focus to the stack now in its place. The larger view steps through the current view and, when its stack has just left the view, steps to its old neighbours.
- On phones the switch is a two by two grid with each label on the left and its count on the right.
- A line under the switch says how many submitted records are on the sheet, for example "10 of 15 submitted records are on this sheet", or "All 15" when none are left out. It covers only the submitted records. It says nothing about files that were never indexed, and the page makes no claim about scenes or which moments matter. Stack and frame counts are in Sheet details.
- **See the 5 left out** opens Sheet details at a list of those rows by file name and reason, 200 at a time. It is hidden when nothing is left out. Folders are left out of the list.

A manifest may hold up to 12,000 stacks, 100,000 gap rows and 60 MB. A shortlist keeps its 2,000 item and 25 MB limits. Either is refused when its largest possible decisions export would pass 52 MB. Split a larger shoot into smaller manifests.

## Reviewing photos straight from disk

**Review photos…** above the demo, or **Menu** then **Review photos…**, opens the browser's file picker for JPEG and PNG files. The files you choose become a photo sheet with no JSON. Dropping JPEG or PNG files on the demo does the same. Nothing is uploaded, ranked or changed.

- Each chosen JPEG or PNG is one stack without alternates, in code unit order of its file name, so upper case names come before lower case ones. Nothing is suggested, rated or picked. The sheet opens on All. Suggested is hidden and V skips it. Second look, Picked, Hide picked, pins, undo, paging, keys and the larger view work as for a whole shoot. A pick is never called Rescued.
- The top bar names the sheet like "1,240 photos from disk". A line above the frames reads "Only the files you chose, in name order. This page cannot see the folder. Nothing is ranked." Each card reads "From disk · 4.8 MB" where a whole shoot shows its rating and time.
- Every chosen file is on the sheet or left out with a reason. The coverage line says, for example, "1,236 of 1,240 chosen files are on this sheet", and **See the 4 left out** lists the rest by full name, as plain text:
  - `name_repeated`. Two or more chosen names are the same in another case or Unicode form, such as `IMG_1.JPG` and `img_1.jpg`, an `é` stored as one or two code points, `ß`, `ẞ` and `ss`, or fullwidth letters and ligatures. Every copy is left out, so the page never picks one for you. The match is deliberately broad, so two different files can be left out together.
  - `raw_not_decoded`. A camera RAW. It is never decoded here.
  - `not_jpeg_or_png`. Any other file, including HEIC and TIFF. Only `.jpg`, `.jpeg` and `.png` count, in any case.
  - `name_not_usable`. A name with a slash or backslash, an empty name or one longer than 4,096 characters. A name that cannot be shown reads as its place in name order, like `#3`.
- When you choose the files the page reads only names, sizes and dates. It reads a photo's bytes only while its card is on the current page or it is in the larger view, the larger view's photo first. One queue serves every page, so at most four files are read or decoded at once, even when you turn pages quickly. A check already running keeps its place until it settles, because a browser cannot stop a decode, and its result is then dropped. A file shows only when it is at most 80 MB, starts with real JPEG or PNG bytes matching its extension and decodes in the browser. Until then its frame reads "…". A file that fails shows REFUSED. Turning the page releases the image addresses of photos that left, skips checks still waiting for them and releases what running ones made. Closing the larger view releases its photo too, even when the view behind it is empty. Opening another sheet does the same for every photo. A late error from an image that was already replaced never changes the newer one.
- Attach previews and Clear previews are off. Pictures dropped on a photo sheet are refused with "This sheet holds the files you chose. Export, then choose Review photos to start again." Choosing Review photos again replaces the sheet and asks first when there are changes not exported or an export is still guarded. A refused choice leaves the open sheet as it was and cancels any other sheet still loading.
- The page never opens a folder, lists a directory or asks for folder access. It sees only the files you pick or drop.
- Up to 12,000 photos and 100,000 chosen files at a time.

Inside the page a photo sheet is an ordinary `fdx-cull` version 1 manifest with no suggestions. Its items are unrated with the evidence `chosen from disk` and the size in bytes, its left-out files are its gaps and `summary.source` is `file-selection`. The summary also lists the name, size and date of every chosen file, left-out ones included. Nothing is written to disk.

### Carrying on later

Export decisions writes version 2 decisions as for any whole shoot and the page says "To carry on, choose the same files, then Open decisions." The page cannot see whether the download was saved or cancelled, so an exported photo sheet stays guarded like any other sheet, see [Decisions file](#decisions-file). Restoring decisions on a photo sheet always asks, guarded or not. The fingerprint covers the name, size and last modified date of every chosen file, in any order, left-out files included. Decisions open only after you choose exactly the same set again. Even then the page asks before it restores anything, because equal names, sizes and dates cannot prove that the files hold the same pictures. Check them by eye.

Anything else is refused whole and nothing is applied. The page never narrows the sheet to the files that still match. The message gives counts, never names, for example "12 of the 300 photos these decisions name are not among the chosen files", "The chosen files hold 3 photos these decisions do not name" or "The photo names match, but a file size or date differs, or the files left out are not the same." A copy or sync that changes a file's date is enough to refuse.

Photo sheet decisions bind to bare file names. They do not carry over to a page prepared from the same folder, described next.

## A page prepared from one folder

`python -m framedex.shoot` writes a copy of this page with one folder already loaded, RAW + JPEG pairs stacked, previews in place and a first pass suggested. See [shoot.md](shoot.md). It works like a whole shoot, with these differences.

- It opens on that shoot instead of the demo. The previews sit in the `previews` folder beside the page. Attach previews is off.
- Each card shows why the photo ranked where it did instead of a rating and a time. All is in file name order.
- Decisions bind to every path, file size and preview picture, so they never open on another shoot that reuses the same names.
- Only this copy may also load images from disk, and it builds their addresses from checked frame numbers alone. The page in `tools` is unchanged.

## The demo shoot

The page opens on a synthetic whole shoot made from the same nine tiles. Suggested holds four stacks. All adds the giraffe at sunset, which is unrated, untimed and outside the suggestions, and two earlier culls, a river frame and a roller frame, both rejected by the editor. The roller frame is not its burst's primary, so it carries no description of its own and its evidence says the rest was copied from the primary. Five input rows are not on the sheet, a clip, two frames of an interrupted burst, a repeated row and a row without an id. The shortlist demo below is one menu item away.

The demo is synthetic. Its ratings, evidence and reasons are illustrative. They follow the shape of `python -m framedex.cull` output but are not the exact output of any run. Its nine frames are tiles of one computer made contact print that is embedded in the page. None of them is a real photograph and none comes from an archive. The page says so in the top bar, above the frames, in the larger view and in the text alternative of every demo image. Decisions exported from the demo carry `"demo": true` and `demo` in the file name.

The print is a 3 by 3 grid. Each tile is 3:2 and so is the whole print. The top row is the river burst `IMG_0412`, `IMG_0413` and `IMG_0414`. The middle row is the lioness `IMG_0520`, the elephants `IMG_0601` and the giraffe `IMG_0810`. The bottom row is the roller burst `IMG_0733`, `IMG_0734` and `IMG_0735`. The page draws the print at three times the size of a frame and shifts it so one tile shows.

The lioness opens on her JPEG with the RAW file as her alternate. The RAW shows her JPEG tile with a JPEG proxy label, as a real RAW + JPEG pair would once its JPEG is attached. The clip stays offline, so the demo also shows what an offline frame looks like.

The page stores nothing, so it cannot tell a first visit from a later one. It opens on the demo every time. Changes made to the demo are never treated as unsaved work. Opening a shortlist or closing the page never asks about them.

A copy of the page in which the print has not been embedded still works. Its demo frames appear as empty boxes marked DEMO.

## What a card shows

Each card is one suggestion from the shortlist, in shortlist order.

- The chosen frame, large. The page decodes no video and no RAW. Clips stay offline. A RAW stays offline unless you attach its helper preview, see [RAW previews from a helper file](#raw-previews-from-a-helper-file), or its paired JPEG can stand in as a labelled proxy, see [RAW + JPEG proxies](#raw--jpeg-proxies). An offline frame is an empty box crossed corner to corner, with a short word for the reason.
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
| Offline | Empty crossed box with RAW, VIDEO, UNSUPPORTED, OFFLINE, AMBIGUOUS or REFUSED |
| RAW shown through its JPEG | Thin amber outline and an amber JPEG proxy label in the corner |
| Keyboard focus | White outline around the whole card |
| Picked in a whole shoot | Grey outline, filled round check and the word Picked |
| Rescued | A pick outside the suggestions, with the word Rescued in orange |
| Second look | Amber flag beside the pin and the words Second look |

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
| Flag for a second look, whole shoot only | The flag beside the pin | S |
| Next view, whole shoot only | The switch above the frames | V |
| Hide picked in All, whole shoot only | Hide picked beside the switch | H |
| Turn the page, whole shoot only | Previous and Next under the frames | Page Up, Page Down |
| Show an alternate as the chosen frame | Select its frame under the card | 1 to 9 |
| Back to the original pick | Select the first frame under the card | 0 |
| Open the larger view | Double click the frame or use its corner button | Enter |
| Undo the last change | The undo arrow in the top bar | Z, Ctrl+Z or Cmd+Z |
| Open sheet details and keys | Menu, then Sheet details and keys | ? |

Every suggestion of a shortlist starts picked. A whole shoot starts with nothing picked. Pinning also picks the stack. A pin locks the stack as picked with its chosen frame. Unpin it before unpicking or swapping. Unpicked means not chosen for this brief. It is not a cull and it changes nothing in the archive. Undo goes back one change at a time. The browser warns before closing the page with changes to an opened shortlist that were not exported. Opening another shortlist, the demo or a decisions file asks first when there are such changes. It asks once the new file has been read and checked, so edits made while it loads are covered too.

## Menu and sheet details

The top bar holds only what a review needs all the time. That is the name of the open sheet, the count of changes not exported, Undo, Export decisions and Menu.

**Menu** holds the rest. Review photos, Open shortlist or manifest, Show the demo shoot, Show the shortlist demo, Attach previews, Clear previews, Open decisions, Frame size and Sheet details and keys. Frame size sets how many cards fit across. Small shows more frames, Large shows two across on a laptop.

**Sheet details and keys** opens a panel with three parts. The first is where the sheet came from, how many photos and clips were suggested and requested, the filters, what was left out and the shortlist fingerprint. For a whole shoot it gives the stacks, frames, suggestions, earlier rejects, submitted records, the rows left out by reason and file name, and the manifest fingerprint. The second is the list of keys. The third explains how the page works.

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

A whole shoot exports version 2, named like `framedex-cull-decisions-1a2b3c4d5e6f.json`. It binds to `manifest_sha256` instead of `shortlist_sha256` and every entry carries one more field, `"second_look": true` or `false`. It holds one entry per stack, picked or not, so a reopened file restores every pick, pin, swap and flag. Version 2 opens only against the identical manifest and version 1 only against the identical shortlist. Either refuses the other kind with a message and applies nothing. Opening decisions over changes that were not exported asks first. Version 1 decisions from the earlier demo open after **Menu** then **Show the shortlist demo**.

The page cannot tell whether the download finished or whether you cancelled a save dialog. Once the download starts the top bar reads "Download started · keep the file" and changes no longer count as not exported. Check that the file arrived before closing the page.

Because a save may have been cancelled, every opened sheet, shortlist, manifest or photo sheet, stays guarded once it is exported with changes:

- Opening another sheet, dropping one, choosing Review photos again or opening decisions asks first, saying the changes were only offered as a download. Cancelling the question keeps the sheet and its guard.
- Exporting again does not lift the guard, even with no new changes, because the earlier download may never have arrived. New changes on top of a guarded export ask about both.
- The guard lifts only when you confirm a replacement: opening another sheet or restoring decisions after the question.
- Exporting a sheet without changes adds no question. The two demos never ask.

Closing or reloading the tab asks the browser to warn, but that warning is the browser's own. Its wording cannot say why, and a browser may skip it, for example when you never clicked or typed on the page, and phone browsers often do. A crash, a killed browser or a closed window can lose the page without any question. The page keeps nothing in browser storage, so nothing comes back after a reload. The only safe copy is a decisions file you have checked.

Every accepted shortlist fits that 52 MB limit. On opening, the page measures the largest export the shortlist allows, with every stack choosing its longest file name and both the original and the chosen id written out. A shortlist whose export could exceed the limit is refused with a request to split the shoot. Ordinary shortlists stay far below it.

## Previews

Previews come only from files you pick or drop yourself. The page never opens a path or URL from the JSON. A dropped folder is ignored. Previews work offline. Nothing is uploaded.

- A file is shown when its name exactly matches the file name of one id in the shortlist, case included. The folder is not compared, because a chosen file carries no folder.
- Two ids with the same file name in different folders stay offline. The card adds "name shared" beside the name.
- Names are counted over every distinct id the file holds, not only the ids on the sheet. For a shortlist that adds the ids in `omitted`. For a whole shoot it adds the gap ids, except the `#` row names of rows without an id. An id that appears twice, such as a `duplicate` gap of a frame on the sheet, counts once and does not block its own match.
- A name stays offline as AMBIGUOUS once more than one chosen file carries it. That holds even when size and date match and even when you picked the same file twice, in one go or in a later Attach previews. The page never decides two files are the same from their metadata. A preview that was already on screen is removed the moment its name turns ambiguous, before any new file is checked.
- Only `.jpg`, `.jpeg` and `.png` ids are previewed. The file's first bytes must really be JPEG or PNG and the browser must decode it. A file that cannot be read or decoded is refused and is not counted as shown.
- Video ids show VIDEO. Ids with a camera RAW extension such as `.CR3`, `.NEF`, `.ARW` or `.DNG` show RAW. Everything else, including HEIC, TIFF and Apple Photos library items, shows UNSUPPORTED.
- Files that match nothing are counted and ignored. The count appears in the line above the frames.
- When previews are dropped together with other files, the other files are skipped and a message gives their count. A JSON file dropped with anything else opens nothing.

To recover from an ambiguous name, choose **Menu** then **Clear previews**. It forgets every chosen file and keeps your decisions. Then attach the right files again. Reopening the shortlist also clears all previews, but it resets your choices, so export first.

A preview is a file name suggestion, not proof of identity. Matching by name cannot show that a file is the frame the record describes. Judge the preview by eye.

A preview is shown whole inside a 3:2 box. A vertical frame keeps its shape and leaves dark space at the sides.

Image addresses for previews exist only while a name has exactly one chosen file. They are released when a name becomes ambiguous, when a file fails to decode, on Clear previews and when another shortlist opens. If you open another shortlist, clear previews or attach more files while earlier files are still being checked, the earlier result is dropped and never shown on the new sheet.

**Attach previews…** remembers the sheet it was pressed on. If another sheet opens before the chosen files come back, for example a shortlist that finished loading or a photo sheet, nothing is attached and the page says so. Cancelling the file picker changes nothing. A photo sheet never takes previews, whichever way they arrive. Dropped previews keep their own checks.

A preview that decoded can still fail to draw later, for example when its file moves. Every frame drawn from that image turns refused together: the card, the larger view, a small tile in the stack and a RAW's JPEG proxy. A frame already showing a newer file with the same name keeps it.

### RAW + JPEG proxies

The page never decodes a RAW file. A RAW can borrow its JPEG as a proxy only in an exact known pair.

- The stack is a `raw_jpeg` group from `fdx-selects` with exactly two files, one RAW and one `.jpg` or `.jpeg`.
- Both ids sit in the same folder and share the same name before the extension, case included.
- Neither file name is shared with another id in the file, counting ids left out of the sheet.
- The JPEG itself is shown, so it matched one chosen file and decoded.

The proxy carries a thin amber outline and a JPEG proxy label. The larger view adds the JPEG's file name to the label. The RAW stays the chosen frame. Its id, rating and decision are unchanged and the exported decisions name the RAW. Bursts, other group kinds, pairs of three or more, near names and shared names never lend a proxy. A RAW without a proxy shows RAW.

### RAW previews from a helper file

An offline RAW preview helper can write `NAME.CR3.jpg` for `NAME.CR3`. Attach that file like any other preview. The page shows it for the RAW when its name is exactly the RAW file name plus `.jpg`, case included, and labels it RAW preview in amber. The id, rating and decision stay with the RAW. The page reads only the file you chose, never a path from the JSON.

- It wins over a pair proxy, so a RAW + JPEG pair shows the RAW's own preview once it is attached.
- Two chosen files with that name make it AMBIGUOUS, as with any preview.
- It is refused when the RAW name is shared with another id. The RAW then falls back to its pair proxy or shows RAW.
- When another id carries the helper name in any case, such as a real `NAME.CR3.jpg` or `NAME.cr3.JPG`, a chosen file with that name could be either one. Neither the RAW nor that record shows it. Both read AMBIGUOUS and the RAW borrows no pair proxy. This holds when either id is left out of the sheet.
- `NAME.CR3.JPG`, `NAME.jpg` and other near names never count.

### Snapshot behavior

The page works on a snapshot. It reads the shortlist once when you open it and never again. Previews point at the files as you chose them. If a file moves or changes afterwards, its preview may stop drawing and turns into a REFUSED box. Choose **Clear previews** and attach it again. An export is a snapshot of your choices at that moment.

## Validation

Every item in `photos` and `videos` is checked. The shortlist is refused, with a message that never repeats a value from the file, when any of these hold.

- The file is not JSON, is larger than 25 MB, cannot be read or is not an object with `photos`, `videos`, `summary` and `omitted`.
- An item is not in its list's media type, its rank is out of order, its rating does not fit its rating source, or a field has the wrong type.
- An id or an alternate id is empty or only whitespace.
- A group has an empty or whitespace-only id.
- An id appears twice anywhere, as a pick or an alternate.
- Alternates appear without a group.
- Its largest possible decisions export would exceed 52 MB.

A whole-shoot manifest is checked the same way and more. It is refused when any of these hold.

- The envelope is not exactly `format`, `version`, `input_records`, `suggested`, `gaps` and `sheet`, or `version` is not 1.
- `sheet.videos` or `sheet.omitted` is not empty.
- A rating is `cull` without an editor or model source. Only a manifest allows `cull`.
- `suggested` repeats a stack, names an alternate or an unknown id, or names an earlier reject.
- A gap is not exactly an `id` and a lower case `reason`. A gap other than `duplicate` names an id that is on the sheet. A `duplicate` names an id found nowhere else in the manifest.
- `input_records` is not the frames on the sheet plus the gaps.

The summary is read on a best effort basis. Counts and filters that are missing or have the wrong type are left out of the sheet details and never refuse the file. The entries in `omitted` are not shown or checked beyond being a list. Their string ids only count toward shared preview names.

The page builds every element with text nodes and never inserts markup from the file. A content security policy blocks any network request and allows images only from local blobs and the embedded demo print. The page loads no fonts, no scripts and no styles from anywhere else. Its icons are drawn by the page itself.

## Limits

- Prototype. It reviews one shortlist or one manifest at a time and has no scene grouping, clock correction or reconnect flow.
- A whole shoot is ordered by recorded time text as written. Times in different formats or zones do not interleave correctly. Untimed stacks are never placed by guess.
- Checking thousands of attached previews runs one file at a time and can take a while. Only 60 cards are drawn at once.
- The view switch, pager and keys of a whole shoot are checked in a real browser, not in the Node tests.
- Photo sheets take JPEG and PNG only. No RAW decoding, no suggestions or model calls and no folder reading. Their names, sizes and dates are the whole match for reopening decisions. One earlier browser run at phone width, before the latest fixes, covered choosing three files, saving, restoring in reverse order and refusing a missing file. Drops, paging, the larger view, cancelled confirms, the shared check queue and the download guard are covered by Node tests only, not yet in a browser.
- The download guard runs the page's own export and close handler in Node with stand-ins for the browser. No real save dialog, cancelled save or tab close has been tried in a browser, and whether a browser shows its close warning is up to the browser. Phones are untested: a phone picker that renames files or stamps dates at pick time would make every reopen refuse. Memory use with many large photos on one page is unmeasured.
- Metadata only. Ranking and descriptions come from `fdx-selects`. Nothing here judges composition.
- Previews are JPEG and PNG only. No video, HEIC, TIFF or Apple Photos previews. A RAW is never decoded. It shows only through its own helper preview file or its paired JPEG, each labelled in amber.
- Previews match by exact file name, not by folder or content. A match does not prove the file is the frame the record describes.
- Only Chromium has been checked. Firefox and Safari are untested.
- The page works on a snapshot. It does not notice when the shortlist or a preview file changes on disk.
- The larger view compares the frames of one stack. It does not zoom into a frame and does not compare frames from two different stacks.
- Recorded times are shown as written in the records. The page reshapes them for reading and does no time zone arithmetic.
- The demo print is synthetic and exists only to show how the page behaves.
- The browser's JSON parser keeps the last of two repeated keys. `fdx-selects` never writes repeated keys.
- The shortlist, previews and decisions file contain private paths and descriptions. Keep them local.

## Hooks for scripts

These selectors are kept stable for browser checks.

| Selector | What it is |
|---|---|
| `#shortlist-input`, `#decisions-input`, `#preview-input`, `#photos-input` | The four hidden file inputs |
| `#welcome-photos`, `#open-photos` | Review photos, above the demo and in the menu |
| `#selection-note` | The line above the frames of a photo sheet |
| `#error` | The refusal message |
| `#export-decisions`, `#undo` | Always visible in the top bar |
| `#menu-button`, `#menu-panel` | The menu and its panel |
| `#open-shortlist`, `#load-demo`, `#load-demo-v1`, `#attach-previews`, `#clear-previews`, `#open-decisions`, `#density`, `#open-info` | Inside the menu panel. Open the menu first |
| `#switch`, `#views`, `[data-view="suggested"]`, `[data-view="second"]`, `[data-view="all"]`, `[data-view="picked"]`, `#n-suggested`, `#n-second`, `#n-all`, `#n-picked`, `#hide-picked` | The view switch of a whole shoot and its counts |
| `#coverage`, `#coverage-text`, `#show-gaps` | The coverage line and the way to the gap list |
| `#pager`, `#page-prev`, `#page-next`, `#page-pos` | The pager under the frames |
| `#gaps-panel`, `#gap-list`, `#gaps-more` | Rows not on the sheet, inside Sheet details |
| `[data-role="flag"]`, `#v-flag`, `.is-picked`, `.is-second`, `.is-rescued` | Second look flags and whole-shoot card states |
| `#sec-videos` | The clips section, hidden for a whole shoot |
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

`tests/contact_sheet.test.mjs` checks validation, best effort summaries, fingerprints, decisions, the export size limit, preview matching including name collisions, RAW + JPEG proxy rules, RAW helper previews and their clashes, the release of newly ambiguous previews before any check, the preview counts, mixed drops, the demo fixtures and their place in the synthetic print, the sizing of the larger view, the stable hooks and the absence of network or storage calls with Node built-ins only. For a whole shoot it checks coverage, the four views and their order, earlier culls, stepping when a stack leaves a view, version 2 decisions in both directions, a 12,000 stack manifest in shuffled order and that older shortlists and their decisions still open. For photo sheets it checks the manifest built from chosen files, every left-out reason including case and Unicode repeats, both limits, the fingerprint over name, size and date, the strict reopen and its count-only refusals, the page plan that releases addresses, and the bounded file checks with a page turn in the middle, using invented names and stand-ins for files. For a shortlist, a manifest and a photo sheet it runs the page's own export with stand-ins for the browser and checks that an export with changes keeps the sheet guarded, that a repeated export keeps the guard, that the close handler still warns and that the demos never ask. It also compiles the page script without running it. The async loading guards, the layout, paging and the keyboard handling live in the page script and are checked in a real browser, not in these tests. Run it with `node --test tests/contact_sheet.test.mjs`. Python users can skip it.
