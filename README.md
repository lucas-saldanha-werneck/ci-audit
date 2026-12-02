# ci-audit

A small command-line tool that reads a `.gitlab-ci.yml` file and lists mistakes that are easy to make and slow to find. It runs offline and reads one file.

> Independent demo, not affiliated with GitLab.

## What it checks

| Rule | Severity | What it catches |
|---|---|---|
| `unknown-stage` | error | A job uses a stage that is not in `stages:` (a typo like `tests` for `test`) |
| `no-script` | error | A job has no `script`, `run` or `trigger` |
| `unknown-needs` | error | `needs:` names a job that is not in the file (skipped when the file uses `include:`) |
| `hardcoded-secret` | error | A variable named like a password, token or key holds a literal value |
| `unpinned-image` | warning | `image:` has no tag or uses `:latest` |
| `pipe-to-shell` | warning | A script runs `curl ... \| sh` |
| `no-cache`, `no-timeout`, `unused-stage`, `legacy-only-except`, `no-rules` | info | Housekeeping hints |

Jobs that use `extends:` inherit from parents in the same file. The `!reference` tag loads without errors.

## Run it

```bash
pip install -e ".[dev]"
ci-audit examples/sample.gitlab-ci.yml
ci-audit .gitlab-ci.yml --json
ci-audit .gitlab-ci.yml --min-severity warning
```

Exit code: `0` no errors, `1` at least one error, `2` the file could not be read.

`examples/sample.gitlab-ci.yml` is an invented file with planted mistakes. It is not from a real project.

## Tests

```bash
pytest -q
```

The tests run offline. CI runs the same command (`.github/workflows/test.yml`).

## What was tested

- 18 pytest tests, all passing locally, covering every rule, both sides where it matters (flagged and not flagged), `extends`, `!reference`, the CLI exit codes and the JSON output.
- The sample file produces the expected 4 errors and 2 warnings.
- One manual run on a public file: GitLab's own Docker template (`lib/gitlab/ci/templates/Docker.gitlab-ci.yml`, fetched on 2026-12-02, not stored in this repo). Result: no errors, no warnings, one info (`docker-build` sets no timeout).

## What was not tested

- Real-world files at scale. I ran it on one public template and on the sample, nothing else.
- `include:` files are not downloaded or merged. The tool only sees the file you give it, so it stays quiet about things that might come from an include.
- `extends` merging is shallow, and `default:` handling covers only `image`, `cache` and `timeout`. GitLab's full merge rules are not copied.
- No comparison against GitLab's own CI Lint. This tool does not validate the whole schema, and a clean result here does not mean the pipeline is valid.
- The secret check looks at variable names only. It does not scan values for key patterns.
- Only Python 3.12 was run in CI.
