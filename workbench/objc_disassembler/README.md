# objc_disassembler

`objcdis.py` lists and disassembles the Objective-C methods of an arm64 Mach-O binary (an iOS or
macOS app's executable), annotating each instruction with the selectors, strings and imported
symbols it references. It reads the binary directly, so it needs no Xcode and runs in the
devcontainer.

No automated tests. Last checked by hand on 2026-11-29 against MeRGBW for iOS 1.2.3. `selusers .`
ran over every method without crashing, skipping only the 776 `CFString`s whose characters are in
`__bss`. `callers` and `scanall` for `configSystemModeSpeed:` found `LEDSceneView
-speedTouchUp:`'s tail call as well as the two ordinary sends. `dis` over
`LEDCommandAnalysislogic` labelled every `classref` load except four in `analysisData:WithDevice:`,
the one method with a jump table. `classes` ran with nothing skipped, and UTF-16 `CFString`s (the
app's Chinese dialogs) decoded.

## Running

It needs [LIEF](https://lief.re) and [Capstone](https://www.capstone-engine.org), which are not
project dependencies; install them into a throwaway virtualenv inside the devcontainer:

```bash
python3 -m venv /tmp/objcdis-venv && /tmp/objcdis-venv/bin/pip install lief capstone
/tmp/objcdis-venv/bin/python -I workbench/objc_disassembler/objcdis.py BINARY classes 'Manager$'
```

The subcommands are listed in the script's docstring: list a class's methods, disassemble methods
by selector, find the methods that send or load a selector, scan all code for sends of a selector,
disassemble at an address, and decode `CFString` constants. Anything it cannot parse is reported on
stderr rather than silently dropped.

## What it has to handle

Recent Xcode output differs from what older Mach-O tools expect:

- **Chained fixups.** Pointers in the data segments are stored as chained-fixup entries. A rebase
  entry's target is `raw & 0xFFFFFFFFF`, plus the image base when it is below it; an entry with
  bit 63 set is a bind, resolved through the imports instead; and a zero is a null pointer, not the
  image base.
- **Relative method lists.** Method lists use 32-bit offsets relative to each field rather than
  absolute pointers (flag `0x80000000` in the list header).
- **Selector stubs.** Calls go through `__objc_stubs`, small thunks that load a selector reference
  and branch to `objc_msgSend`; resolving each stub's selector gives readable call sites.
- **Categories.** Methods added by categories are listed in `__objc_catlist`, not in the class's
  own method list; they appear as classes named `CAT:<category>`.
- **Register tracking.** Annotations come from following `adrp`/`add`/`ldr` arithmetic. A register
  is forgotten whenever anything else writes it (including its `w` half), and calls forget the
  caller-saved registers, so a load is labelled only with an address it really computed. Tracking
  runs over a method's basic blocks: a register is known where a block starts only if every direct
  branch and fall-through into it agrees, so a value set before a `b` is not carried into code that
  only a jump reaches. A jump table could land on any block, so in a method with an indirect jump
  (`br`) every block starts with nothing known. A load through an index register (`ldr x0, [x8,
  x9]`) is not labelled.
- **Tail calls.** A method ending in a send branches to its selector stub with `b` rather than
  `bl`; `callers` and `scanall` count both. Both see only sends through `__objc_stubs`. A method
  that sends through a stub never loads the selector reference, so `selusers` lists neither kind of
  send; code that calls `objc_msgSend` directly loads it into `x1` itself, which `selusers` lists
  and `callers` and `scanall` do not.
- **`CFString` encodings.** Constant strings are UTF-8 unless their flags (`0x…d0`) mark them
  UTF-16LE. Some SDKs point a `CFString`'s characters into zerofill memory (`__bss`) they fill at
  run time; those are skipped, since the file holds no text for them.

## Limits

- arm64 only; for a universal binary it takes the arm64 slice.
- Objective-C metadata only: pure Swift classes and functions show up as unnamed code at best.
- A jump-table target in the middle of a basic block (a `switch` case reached by falling through
  from the case before it, with no branch between) still inherits the registers of the code above
  it.
- App Store binaries are FairPlay-encrypted. It reads them as installed, which works only when the
  encrypted range (`cryptsize` in `LC_ENCRYPTION_INFO_64`) is small or the binary was decrypted.
