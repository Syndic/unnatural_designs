# A ware's own source patterns live in its directory

The pattern sets that say which ware a file counts toward are split into one module per thing an
edit can count toward: `common_file_pattern_set.py` for what every ware is built from,
`repository_file_pattern_set.py` for files of no ware, and a `source_file_pattern_set.py` in each
ware's directory for what else that ware is built from. Each module is in the set it defines. An
edit to a pattern set changes what counts toward a version, so it has to count toward exactly the
wares whose versions it can move: every ware, none, or one.

Because a ware's module is imported from its directory, every segment of a ware's directory path
is a Python identifier. `meta/devcontainer_base` is spelled with an underscore for that reason.

## Considered options

### One module holding every set — rejected

An edit to any one ware's patterns would be an edit to a file every ware's set must hold, so it
would count toward every ware and raise each one's minimum bump.

### One module per ware, together under `meta/scripts/` — rejected

It gives the same granularity, and directory names stay free. But each module then sits outside
its ware's directory, so each ware's set needs a pattern for its own module, and the repository
set an exclusion for them. In the ware's directory the module is covered by the prefix the ware's
set already holds, and what a ware is built from is read beside the ware.

### In the ware's directory, except where the directory's name cannot be imported — rejected

A ware under a hyphenated directory would keep its module elsewhere. That is two layouts and a
rule for choosing between them, kept to preserve a spelling.

## Consequences

- A directory whose name an `import` statement cannot spell, such as one with a hyphen, is renamed
  before a ware is registered under it.
- Non-Python wares carry one Python file. It is constants only, and its `py_library` is visible to
  `//meta/scripts` alone.
