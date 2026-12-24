# Contributing

## How a change gets in

1. Open an issue first, unless the change is small. A security problem goes through [SECURITY.md](SECURITY.md).
2. Branch from `develop`: `feature/<name>`, `fix/<name>` or `chore/<name>`.
3. Open a pull request against `develop`. It is merged as one commit when the tests pass on every system.

`main` is what people install, so it only takes `develop`, at a release. Nobody pushes to either branch directly.

A release: a pull request to `develop` sets `VERSION`, the version in the install command of both READMEs, and turns
"Unreleased" in `CHANGELOG.md` into that version. Then a pull request takes `develop` into `main` with a merge commit.
The tag `v<version>` and the GitHub release are made from that commit automatically.

## Rules

- Python 3.11 or newer and the standard library only. Writing a record has to work on every system, the windows on Windows.
- The package only watches. A change that runs a test, asks a model or grades an answer does not fit.
- Every change in behaviour comes with a test. Run them with `pip install . && python -m unittest discover -s tests`.
- Every text on the screen is in `src/haze_evalwall/languages`, in every language there.
- Use fictional names, addresses and values in tests and examples.
- `README.md` has a Turkish version in `docs/`; change both languages together.
- Contributions are accepted under the Apache License 2.0, as in `LICENSE`.
