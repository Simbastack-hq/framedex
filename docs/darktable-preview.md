# darktable second look at one frame

Experimental and unreleased. Run it from source. The output may change.

`python -m framedex.darktable_preview` is an optional local step after you have collected your picks into a new folder (step 3 of the design, [`docs/superpowers/specs/2026-12-21-darktable.md`](superpowers/specs/2026-12-21-darktable.md); the darktable workflow overview is [`docs/darktable.md`](darktable.md)). It asks a darktable 5.8.x you already have to render one RAW frame from that folder, isolated from your own darktable library and settings. You get a neutral development and, if you ask for it, the same frame at +1 EV, as small PNG files in a new folder.

It is a second look, not an edit. Nothing is attached to the RAW, no setting is saved, and the tool makes no claim that either render looks better.

It renders the file in the collection folder as that file is when you run the command. It does not read or authenticate the collection's report (`framedex-collection.json`), and it does not prove that the file still matches the original it was copied from after the handoff. If anything may have touched the folder since step 3, check it against the report first.

## Usage

```sh
python -m framedex.darktable_preview \
  --collection ~/fdx-collected/2024-08-shoot \
  --frame IMG_0412.CR3 \
  --output ~/fdx-darktable/IMG_0412 \
  --darktable ~/dt-5.8/darktable-mcp \
  --darktable-cli ~/dt-5.8/darktable-cli \
  --plus-one-ev
```

- `--collection`: the collected-set folder. It must not be a symlink.
- `--frame`: the bare file name of one RAW directly inside it, exactly as it appears on disk. No path, no pattern.
- `--output`: a new folder whose parent already exists, outside the collection.
- `--darktable`: the absolute path of a `darktable-mcp` executable you trust. The file must be called `darktable-mcp`.
- `--darktable-cli`: the absolute path of the `darktable-cli` from the same installation. The file must be called `darktable-cli` and sit in the same folder as `darktable-mcp`, reached by the same path. It is only ever run as `darktable-cli --version`.
- `--plus-one-ev`: also render the frame with one exposure step of +1.0 EV, in a fresh process.

It writes `neutral.png` and, with `--plus-one-ev`, `plus1ev.png`. Each fits inside 450 × 450 pixels. Open them next to the RAW in any viewer.

The output folder is created with mode `0700` and each PNG with mode `0600`. Your umask can only remove bits from these, so group and others never get access, whatever the umask. The modes are set at creation only; the tool never changes them later, and anything that copies the files elsewhere (a sync tool, a backup) applies its own permissions.

No third-party Python package is needed beyond the repository's base install.

## Trusted runtime

framedex does not install, download or update darktable. You choose the installation and you vouch for it. You name it explicitly as a pair: `darktable-mcp`, which renders, and the `darktable-cli` next to it, which only reports the version. No other program is ever run, and nothing is looked up on `PATH`. The tool refuses obvious mistakes, for each of the two files:

- a relative path, a symlink or anything other than a regular file
- a file you cannot execute
- a file, or its folder, that is not owned by you or root, or that others can write to
- an executable inside the collection folder
- a file not called `darktable-mcp` or `darktable-cli`, or a `darktable-cli` in a different folder, or in the same folder reached by a different path (for example through a linked folder)

darktable runs as you, with your permissions. The isolation below keeps your files out of its reach by never telling it where they are. It is not a sandbox: a malicious or broken executable could still read or write anything you can. Only point this at a darktable installation you got from a source you trust.

### Version gate

`darktable-mcp` does not report darktable's version: its `initialize` answer only names the MCP server (`serverInfo` `{"name": "darktable-mcp", "version": "0.1.0"}` on the tested 5.8.0), and `--version` or `--help` cannot be used on it because it speaks MCP on stdin and stdout. So the tool asks the companion instead:

1. Before the RAW is even copied, it runs `darktable-cli --version` in its own scratch folder, with the same replaced environment, private folders, resource limits, process group and cleanup as a render. It allows 30 seconds and reads at most 64 KiB of output; anything printed on stderr is discarded.
2. The run continues only when the command exits with status 0 and its first line is exactly `darktable 5.8.<n>`: a stable 5.8 release such as `darktable 5.8.0`. Any other version, a release candidate, a development build such as `5.8.0+42~g…`, an empty answer, a non-zero exit, a timeout or too much output stops the run before the RAW is copied. What darktable printed is never repeated in the error.
3. Each `darktable-mcp` process must then answer `initialize` with `serverInfo.name` `darktable-mcp` and protocol `2025-06-18`. Anything else ends that process before the copy's path is sent.

What these checks cannot do: they cannot prove that `darktable-mcp` and `darktable-cli` come from the same build. A matching version line from the companion and the expected server name from the MCP process are consistent with a paired 5.8 installation, nothing more. Trust in the pair remains yours, which is why both paths are explicit and must sit side by side.

### How darktable is run

The only setup tested so far:

- The official darktable 5.8.0 Linux x86_64 AppImage, extracted to a folder (not mounted, and the AppImage file itself never run).
- Two private launchers named `darktable-mcp` and `darktable-cli` in one folder. Each sets only three variables, then directly execs its unmodified packaged binary, passing all arguments as-is, with no added flags and no normalizing:
  - `APPDIR`: the extracted AppImage folder.
  - `LD_LIBRARY_PATH`: first a separately extracted Wayland client library folder (that library was missing on the test host), then the extracted `usr/lib` and `usr/lib/x86_64-linux-gnu`.
  - `XDG_DATA_DIRS`: the extracted `usr/share`, then the system `/usr/share`.

  They are needed because the tool passes no library path in the replaced environment.
- The first line of `darktable-cli --version` was exactly `darktable 5.8.0`, both when the packaged binary was run directly and when run through its launcher.

Every check above applies to the launchers you name, not to the packaged binaries or libraries they point at: keep those, and the extra Wayland library folder, where only you or root can write.

`darktable-mcp` always gets these arguments. `--read-only`, `--core`, `--library :memory:` and `--conf write_sidecar_files=never` are mandatory: the tool refuses to start darktable if any of them is missing, or if a second `--library` or `write_sidecar_files` setting would override them.

```
--read-only --core --library :memory: --configdir <scratch> --cachedir <scratch>
--disable-opencl --conf write_sidecar_files=never
```

The tool then talks to the MCP server as newline-delimited JSON-RPC on stdin and stdout: `initialize` (protocol `2025-06-18`), the checks in step 3 above, `notifications/initialized`, then a single `tools/call` of `render` with the copy's path, width and height 450 and a fixed stack. The neutral render uses an empty stack. The +1 EV render uses a new process and the stack `[{"operation": "exposure", "params": {"exposure": 1.0}}]`. No other tool and no other operation is ever called, and nothing from the command line or a file can change the stack.

The tool never calls `tools/list` and draws no conclusion from it. On the tested 5.8.0, `tools/list` still advertises tools that write even with `--read-only`, so the advertised tools say nothing about what the flags allow. The safety rests on the mandatory flags, the in-memory library, the private folders, the disposable copy and the single fixed `render` call, not on what the server lists.

The answer must contain exactly one `image/png` item, at most 4 MiB once decoded. Its base64 data is decoded and checked for PNG structure only: the PNG signature; a valid checksum on every chunk; the 13-byte header chunk first and only once, with a width and height from 1 to 450; at most one palette chunk, before the image data; one unbroken run of image-data chunks holding some data; no unknown critical chunk; and the end marker last, with nothing after it. Pixels are not decompressed or decoded, so a PNG that passes can still fail to open or show the wrong picture. The checks catch truncation and corruption, not a well-formed image of something else.

When the program is not darktable's MCP server, or speaks a different protocol, the run fails with a timeout, a malformed-response error or the `initialize` check and writes nothing. `darktable-cli` is never used to render, and there is no fallback to any other renderer.

### AppImage caveat

The tested setup uses the AppImage's extracted contents through launchers (see [How darktable is run](#how-darktable-is-run)). Running the AppImage file itself, or launchers that run it or mount it, is untested. An AppImage is a single file, so on its own it cannot be the `darktable-mcp` and `darktable-cli` pair. The replaced environment is the likely obstacle: it carries only `PATH=/usr/bin:/bin` and the private folders, so a launcher cannot count on variables your desktop session or the AppImage runtime would normally provide, such as `APPDIR`, `APPIMAGE` or a library path. Mounting the image also needs FUSE and its helper on `/usr/bin` or `/bin`. Any of these can make the version check or `initialize` fail; the run then stops and writes nothing. If you try it, have each launcher set everything it needs itself. The process-group kill at the end should also stop a mount helper started inside the group, but that has not been tested.

## Isolation and privacy

- The RAW is read once and copied into a new scratch folder in the system temporary folder as `frame.<ext>`. It is opened with links refused and without blocking, so a pipe or device swapped in after the checks cannot hang the open, and is then refused because it is not the file that was checked. The copy is alone there: no XMP, no sibling file, not the original name.
- The scratch folder and every private folder inside it are created with mode `0700` (owner only; the umask can only narrow it). The copy is created `0600`, then set to exactly `0400` (read-only, owner only) before darktable sees it.
- darktable only ever gets the scratch copy's path. The original path and name are never on its command line, in its environment or in its messages.
- Each darktable process, the `darktable-cli --version` check included, gets its own empty config, cache, home, runtime and temporary folders inside the scratch folder. Each `darktable-mcp` process also gets an in-memory library and `write_sidecar_files=never`. Your darktable library, settings and styles are never opened.
- `darktable-cli` runs before the RAW is copied, so the scratch folder holds no copy while it runs, and it gets no path except its own folders.
- The environment is replaced, not inherited: only `PATH=/usr/bin:/bin`, the private folders, `LANG=C.UTF-8` and `OMP_NUM_THREADS=2`. No display, session bus or library path is passed on.
- XMP files next to the RAW, including edits from other tools, are never copied and never read.
- Before writing anything, the tool checks that the RAW and every entry in the collection folder (names, sizes, modification times) are exactly as they were before the render. A new, removed or rewritten file there, such as a sidecar, fails the run.
- No network access, no model call, no upload. darktable's own behaviour is darktable's: the tool does not block network access for it.
- darktable's error output is discarded. Error messages from this tool never repeat the frame name, the collection path or anything darktable printed.

## Upper bounds

All are module constants in `src/framedex/darktable_preview.py`.

| What | Bound |
| --- | --- |
| RAW size copied | 1 GiB |
| Free space required for scratch | RAW size + 256 MiB |
| darktable processes | `darktable-cli --version` once, then `darktable-mcp` once, or twice with `--plus-one-ev`, one after the other |
| Wall time of the version check | 30 s, then the whole process group is killed |
| Output read from the version check | 64 KiB, stderr discarded |
| Wall time per render process | 180 s, then the whole process group is killed |
| CPU time per process | 360 s (`RLIMIT_CPU`) |
| Address space per process | 8 GiB (`RLIMIT_AS`) |
| Largest file darktable may write | 512 MiB (`RLIMIT_FSIZE`) |
| Open files | 1024 (`RLIMIT_NOFILE`), no core dumps |
| Threads requested | `OMP_NUM_THREADS=2` |
| stdout read | 8 MiB per message, 16 MiB and 64 messages per process, read in chunks, never all at once |
| PNG accepted | 4 MiB each |
| Files written | at most 2, into a new folder |

There is no cap on the number of files darktable writes into its scratch folders or on their total size. Each file is capped by `RLIMIT_FSIZE`, and the whole scratch folder is deleted when the run ends.

## Cleanup

- The scratch folder, holding the version check's folders, the copy and darktable's config and cache, is deleted when the run ends, whether it succeeded, failed or was interrupted with Ctrl-C.
- Each darktable process group, the version check's included, is always killed before the tool moves on. After a successful render the process first gets 5 seconds to exit after its stdin is closed. This also stops helpers it started, such as an AppImage mount.
- Outputs are written only after both renders and every check passed. Each file is created new and never replaces an existing one. If writing fails, the files and the output folder this run created are removed.
- The output folder holds private pictures (owner-only modes, see [Usage](#usage)). Delete it when you are done.

Exit code 0 means every requested file was written. Code 1 means darktable failed, misbehaved, did not identify as `darktable-mcp`, or the collection changed, and nothing was written. A version check that fails, times out or exits non-zero is also code 1, before the RAW is copied. Code 2 means the run was refused before the RAW was copied: a check on the paths, the flags or the frame failed, or `darktable-cli` reported something other than a stable 5.8.x.

## Limits

- The tool does not read or authenticate the collection's report and cannot prove the folder came from step 3, or that the frame still matches its original after the handoff. It renders the file as it is when requested. You name the folder and the frame.
- The executable and frame checks happen just before use. A file swapped in that instant could still be used. Run it on folders and executables you control.
- The version gate trusts what `darktable-cli` prints. It cannot prove the two files are one build, that the launchers start the binaries you expect, or that the packaged libraries are untouched. See [Version gate](#version-gate).
- Only stable 5.8.x is accepted. A newer darktable is refused until its arguments and MCP answers have been checked and the pattern in the module is widened.
- POSIX only. It relies on process groups and resource limits. The only tested setup is the official 5.8.0 Linux x86_64 AppImage, extracted, through two private launchers (see [How darktable is run](#how-darktable-is-run)). Running the AppImage file itself (see [AppImage caveat](#appimage-caveat)), macOS, Windows, other darktable versions and builds, GPUs and camera models are untested.
- `RLIMIT_AS` caps address space, not resident memory. Some builds may reserve more than 8 GiB of address space and fail to start; lower or raise the constant after measuring on your machine.
- On a slow machine a large RAW may need more than 180 seconds and will be refused.
- The +1 EV step depends on darktable's exposure module. darktable may apply its own default modules to an empty stack; "neutral" means no edits from this tool, not an unprocessed image.
- No claim is made about how either render looks or whether it helps you choose. The spec asks to measure whether photographers actually recover frames this way before any rendering default is recommended.
- The tests use two fake scripts in place of `darktable-mcp` and `darktable-cli`, and invented bytes. darktable itself is not part of the test suite.
