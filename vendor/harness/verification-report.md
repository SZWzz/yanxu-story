# Local verification report

Produced by `scripts/verify_release.py` for the `yanxu-harness` distribution,
version 0.5.0a1. This is a **local** verification: no artifact has been
uploaded anywhere.

## Environment and provenance

| Item | Value |
| --- | --- |
| Python | 3.12.15 |
| implementation | CPython |
| platform | Linux-7.0.0-1017-azure-x86_64-with-glibc2.39 |
| built from | `/home/runner/work/yanxu-harness/yanxu-harness` |
| version | `0.5.0a1` |
| commit | `c6f8dca24b435c3ee7bab5802c3b1a02b7b0f712` |
| working tree | clean at build time |

The commit is what `git rev-parse HEAD` reported in the directory the artifacts
were built from. If it is absent, this was not a git checkout and the artifacts
cannot be tied to a revision.

## Artifacts

| Kind | File | Bytes | sha256 |
| --- | --- | --- | --- |
| wheel | `yanxu_harness-0.5.0a1-py3-none-any.whl` | 749530 | `7628bdf6d6133855289d616f1b07ed4e2257a0b80d24248b5536fe5a2efad5ee` |
| sdist | `yanxu_harness-0.5.0a1.tar.gz` | 1810527 | `6ccf0a924de1a918045691f0323c2677a224fc12aace35a9bdbc3fd2451826cb` |

The digests are also in `SHA256SUMS`.

## What was checked

* the wheel and the sdist were built with no index access (`--no-index` from the
  prepared wheelhouse);
* each was installed into a **throwaway virtual environment outside the source tree**,
  and the imported module was asserted to come from that environment's site-packages
  rather than from this checkout;
* the package's tests and the examples were copied out of the tree and run there
  against the installed artifact;
* the wheel contains no `tests/`, `examples/`, `scripts/` or `docs/` entries, no
  build residue and no junk files;
* the sdist contains its packaging metadata, documentation, examples, scripts and
  tests, and no build residue other than its own `SOURCES.txt` manifest.

## Contents

* wheel: 143 entries
* sdist: 407 entries

## Coverage of this run

This run says exactly what it observed and nothing about machines it did not see:

* it built and installed the artifacts with the interpreter named above, on the
  platform named above;
* it did **not** execute any other Python version or platform. Whether other
  versions work is recorded, per interpreter, in the package's
  `docs/verification.md` — not asserted here;
* it called no real model provider (the provider tests use a loopback server, and
  the optional real-provider script is outside the gate);
* it uploaded nothing: no index, no release page, no tag.

See `docs/verification.md` in the package for the failure-window matrix and the
per-interpreter record.
