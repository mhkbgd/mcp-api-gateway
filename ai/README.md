# AI handover notes

This folder is for AI coding agents (and new human contributors) picking up work on this repository. It records
what has been built, what is left, how the code fits together, and how to work on it without breaking the
security model.

## Reading order

1. [status.md](status.md): what is done, phase by phase, and how each part was verified.
2. [roadmap.md](roadmap.md): what to do next, prioritized, with acceptance criteria.
3. [architecture.md](architecture.md): code map, request flow, security invariants, and known gotchas.
4. [working-guide.md](working-guide.md): commands, testing, UI verification, definition of done.

Background: `SPEC.md` is the original specification (section 18 is the phased plan), and `docs/` holds the
user-facing documentation. `docs/open-items.md` lists deviations from the spec and items to re-verify.

## Rules for agents

- **Read before you build.** Check `status.md` and `roadmap.md` so you don't redo or contradict earlier work.
- **Keep the security invariants** in `architecture.md`. If a change touches auth, policy, the executor or
  logging, add or extend a test that proves the invariant still holds.
- **Flag deviations from SPEC.md** in `docs/open-items.md` instead of silently changing direction.
- **Update this folder at the end of every task:**
  - move finished items from `roadmap.md` to `status.md`;
  - add new follow-ups or known gaps to `roadmap.md`;
  - fix anything in `architecture.md` or `working-guide.md` your change made stale.
- Keep entries short and factual. Say how something was verified ("unit test X", "ran locally"), and say plainly
  when something was **not** verified.
