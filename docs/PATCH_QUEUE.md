# Patch series and the patch queue

A component in `upstream/manifest.json` carries its changes to the pinned
upstream revision in one of two forms:

- `"patch": "patches/xnu.patch"`: one combined diff;
- `"series": "patches/xnu/series"`: an ordered list of named patches, one per
  change, like Debian's `debian/patches/series`.

Each patch of a series is a `git format-patch` mail. Its message says what the
change does and carries two DEP-3 style trailers:

```
Origin: other, darling-lol pull request #389 (merged as d715dd1…)
Forwarded: no
```

Set `Forwarded:` to the upstream pull request URL once a change is sent to
Darling, and to `not-needed` for changes that stay here by design.

## How the pieces read a series

`scripts/patchseries.py` composes a series into the one combined diff from the
pinned revision, without the upstream source. `prepare.py`, `validate.py`,
`patchkit.py status/verify` and the tests all read that combined text, so
nothing downstream cares which form a component uses. Tests get it through
`tests/patch_sources.py`: `patch_file('xnu')` is a path to the combined diff
(the patch itself, or the composed series in a temporary file) and
`patch_text('xnu')` its text.

A file that one patch touches keeps that patch's section byte for byte. A file
that several patches touch is composed; its hunks can split differently from
what `git diff` would print for the same change, so a test should find code by
content or by the function name after `@@`, not by hunk position. `prepare.py --check-only` also applies the series one patch at
a time and checks that it builds the same tree as the composed diff.

`prepare.py` records the last applied text under the combined name
(`build/applied-patches/xnu.patch`) and reads the history of
`patches/xnu.patch`, so a checkout prepared before a component became a series
upgrades in place.

## Editing a series: the patch queue

Do not edit hunks by hand. Check the series out as commits, change them with
Git, and write them back:

```sh
python3 scripts/patchkit.py pq import xnu          # pq/xnu in build/pq/xnu, one commit per patch
cd build/pq/xnu
# a new change:            edit, git commit (then add a Pq-Name: trailer, or let export name it)
# a fix to an earlier one: git commit --fixup <commit>; git rebase -i --autosquash <pinned revision>
cd -
python3 scripts/patchkit.py pq export xnu          # rewrites patches/xnu/ and the manifest counts
```

`import` uses a separate worktree of the component repository, so the prepared
checkout in `build/darling-src` is never touched. `export` refuses to write a
series that does not rebuild the branch tree exactly. Each commit's `Pq-Name:`
trailer names its file; `export` drops the trailer from the file.

After an export, run `scripts/prepare.py` (or `update.sh`) as usual: the
checkout moves from the old combined state to the new one.

### Wider context: `patches/<name>/context`

`export` writes git's default three context lines. A test that rebuilds code
from a patch alone (CI has no Darling checkout) can need more, so
`patches/<name>/context` lists `<path> [lines]`, one per line; without a
number the section holds the whole file. `export --convert` fills it from the
sections the combined patch already wrote wider (`resplice --context N`).

## Moving a pin

```sh
python3 scripts/patchkit.py pq import xnu --force
git -C build/pq/xnu fetch origin <new revision>
git -C build/pq/xnu rebase --empty=drop --onto <new revision> <old revision>
# resolve conflicts one change at a time; git rerere remembers resolutions
python3 scripts/patchkit.py pq export xnu --base <new revision>
```

Changes upstream already made become empty commits and drop out of the series.
`--base` also moves the component's pinned revision in the manifest. The
darling superproject pin and every component revision still move together (see
issue #412); do that once every component's queue is rebased.

The same steps move a single-patch component: `import` checks the patch out as
one commit, and `export` without `--convert` writes it back as
`patches/<name>.patch` in `git diff` form, in the old file order and with the
sections it wrote wider kept wide.

### Every pin at once: `pq rebase`

```sh
python3 scripts/patchkit.py pq rebase                    # upstream master
python3 scripts/patchkit.py pq rebase --darling <commit> --dry-run
```

`pq rebase` reads, at the given Darling revision, the revision every pinned
component then records (Indium's comes from Metal's tree), rebuilds each queue
on its current pin and replays it patch by patch onto the new one with
`git merge-tree`. A patch upstream already has drops out; a patch that does not
merge is listed with its files, and the replay goes on so one run shows every
conflict (a `†` marks one that follows an earlier conflict in the same queue
and may only depend on it). A component with no patch left is removed from the
manifest. The pins move only all together, so nothing is written unless every
component replays cleanly; the exit status is then 0, and 2 on a conflict.

No Darling checkout is needed: each repository in `build/pq-rebase/` holds the
two pinned commits, fetched shallow, plus the file contents the patches touch.
A first run against a three-day gap took under a minute and 100 MB.

To fix a conflict, move that one component by hand as above (`pq import`, a
`git rebase` onto the revision the report names, `pq export --base`) and run
`pq rebase` again: the components already at their new revision are left as
they are.

### Tracking upstream every day

`.github/workflows/upstream-track.yml` runs `pq rebase` against upstream
`master` every day (and on demand, for any branch, tag or commit). When every
patch replays and `scripts/validate.py` plus the host test suite pass, it
force-pushes the result to `track/upstream` and keeps one draft pull request up
to date. When a patch conflicts or a test fails, it updates the open
"Upstream Darling tracking" issue with the report instead. A small daily gap
keeps each conflict small; `main` still moves only after a build and a match.

## Splitting a combined patch

`pq split` rebuilds a component's history as a queue: one commit for each
first-parent change of `patches/<name>.patch`, named after the pull request
that made it (`pr389-xnu-max-protection`). `export --convert` then writes the
series and deletes the combined file:

```sh
python3 scripts/patchkit.py pq split xnu
python3 scripts/patchkit.py pq export xnu --convert
```

`split` writes Git objects and the `pq/<name>` ref only, and fails unless the
history rebuilds today's patch exactly.
