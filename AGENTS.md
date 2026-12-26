# Agent rules

- **Size:** max 1,857 files and 188,713 lines of code in the whole repo. Files are all files in git. Lines are code and tests, without blank lines, comments, lockfiles and generated files.
- **Tests:** the jobs `lint`, `backend`, `unit` and `realm-wasm` in `.github/workflows/ci-pr.yml` must pass; it has the commands. Run `git submodule update --init` first.
