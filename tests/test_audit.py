import json
from pathlib import Path

from ci_audit.audit import audit_text, load
from ci_audit.cli import main

SAMPLE = Path(__file__).parent.parent / "examples" / "sample.gitlab-ci.yml"


def rules(text):
    return {(f.rule, f.job) for f in audit_text(text)}


def test_unknown_stage():
    y = "stages: [build]\nj:\n  stage: nope\n  script: [ls]\n"
    assert ("unknown-stage", "j") in rules(y)


def test_default_stage_is_test_and_allowed():
    assert not any(r == "unknown-stage" for r, _ in rules("j:\n  script: [ls]\n"))


def test_no_script():
    assert ("no-script", "j") in rules("j:\n  stage: test\n")


def test_trigger_job_needs_no_script():
    assert ("no-script", "j") not in rules("j:\n  trigger: other/project\n")


def test_unknown_needs_only_without_include():
    y = "a:\n  script: [x]\n  needs: [ghost]\n"
    assert ("unknown-needs", "a") in rules(y)
    assert ("unknown-needs", "a") not in rules("include: other.yml\n" + y)


def test_unpinned_image_variants():
    cases = [("node", True), ("node:latest", True), ("node:20", False),
             ("registry.example.com:5000/app", True),
             ("registry.example.com:5000/app:1.2", False),
             ("node@sha256:abc", False), ("$CI_IMAGE", False)]
    for image, flagged in cases:
        y = f"j:\n  image: {image}\n  script: [x]\n"
        assert (("unpinned-image", "j") in rules(y)) is flagged, image


def test_default_image_is_checked():
    y = "default:\n  image: python\nj:\n  script: [x]\n"
    assert ("unpinned-image", "j") in rules(y)


def test_hardcoded_secret_literal_vs_reference():
    assert ("hardcoded-secret", "(global)") in rules('variables:\n  API_TOKEN: "abc"\nj:\n  script: [x]\n')
    assert ("hardcoded-secret", "(global)") not in rules('variables:\n  API_TOKEN: "$VAULT_TOKEN"\nj:\n  script: [x]\n')
    assert ("hardcoded-secret", "j") in rules("j:\n  variables:\n    DB_PASSWORD:\n      value: hunter2\n  script: [x]\n")


def test_pipe_to_shell():
    assert ("pipe-to-shell", "j") in rules("j:\n  script:\n    - curl -sSL x.invalid | bash\n")
    assert ("pipe-to-shell", "j") not in rules("j:\n  script:\n    - curl -o f x.invalid\n")


def test_no_cache_only_when_installing():
    assert ("no-cache", "j") in rules("j:\n  script: [npm ci]\n")
    assert ("no-cache", "j") not in rules("j:\n  script: [npm ci]\n  cache:\n    paths: [node_modules]\n")
    assert ("no-cache", "j") not in rules("j:\n  script: [echo hi]\n")


def test_extends_inherits_script_and_image():
    y = ".base:\n  image: node:20\n  script: [echo]\nj:\n  extends: .base\n"
    r = rules(y)
    assert ("no-script", "j") not in r
    assert ("unpinned-image", "j") not in r


def test_hidden_jobs_are_not_reported():
    assert not any(job == ".tpl" for _, job in rules(".tpl:\n  image: node\n"))


def test_reference_tag_loads():
    y = "j:\n  script:\n    - !reference [.setup, script]\n    - echo hi\n"
    assert "j" in load(y)
    assert ("no-script", "j") not in rules(y)


def test_legacy_only_except_and_no_rules():
    r = rules("j:\n  script: [x]\n  only: [main]\n")
    assert ("legacy-only-except", "j") in r
    assert ("no-rules", "(pipeline)") in r
    assert ("no-rules", "(pipeline)") not in rules("j:\n  script: [x]\n  rules:\n    - if: $CI\n")


def test_unused_stage():
    y = "stages: [build, deploy]\nj:\n  stage: build\n  script: [x]\n"
    assert ("unused-stage", "(stages)") in rules(y)


def test_clean_file_has_no_errors_or_warnings():
    y = ("workflow:\n  rules:\n    - if: $CI_COMMIT_BRANCH\n"
         "j:\n  image: node:20\n  timeout: 5m\n  script: [npm test]\n  cache:\n    paths: [node_modules]\n")
    assert [f for f in audit_text(y) if f.severity != "info"] == []


def test_sample_file_expected_findings():
    r = {f.rule for f in audit_text(SAMPLE.read_text())}
    assert {"unknown-stage", "unknown-needs", "no-script", "hardcoded-secret",
            "pipe-to-shell", "unpinned-image", "legacy-only-except"} <= r


def test_cli_exit_codes_and_json(tmp_path, capsys):
    good = tmp_path / "g.yml"
    good.write_text("j:\n  image: a:1\n  timeout: 1m\n  script: [x]\n  rules:\n    - if: $CI\n")
    assert main([str(good)]) == 0
    capsys.readouterr()
    assert main([str(SAMPLE), "--json"]) == 1
    out = capsys.readouterr().out
    assert any(f["rule"] == "unknown-stage" for f in json.loads(out))
    bad = tmp_path / "b.yml"
    bad.write_text("- just\n- a list\n")
    assert main([str(bad)]) == 2
