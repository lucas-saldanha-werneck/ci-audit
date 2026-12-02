"""Rules that read a parsed .gitlab-ci.yml and return findings."""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict

import yaml

DEFAULT_STAGES = [".pre", "build", "test", "deploy", ".post"]
# Top-level keys that are settings, not jobs.
RESERVED = {
    "stages", "variables", "default", "include", "workflow", "image",
    "services", "cache", "before_script", "after_script",
}
SECRET_NAME = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY)", re.I)
INSTALL_CMD = re.compile(r"\b(npm (ci|install)|yarn install|pip3? install|bundle install|composer install|mvn |gradle )")
PIPE_TO_SHELL = re.compile(r"(curl|wget)[^|\n]*\|\s*(sudo\s+)?(ba)?sh\b")


class _Loader(yaml.SafeLoader):
    pass


def _reference(loader, node):
    # GitLab's !reference [job, key] tag. Keep it as a marker.
    return {"__reference__": loader.construct_sequence(node)}


_Loader.add_constructor("!reference", _reference)


@dataclass
class Finding:
    rule: str
    severity: str  # error | warning | info
    job: str
    message: str

    def to_dict(self):
        return asdict(self)


def load(text: str) -> dict:
    data = yaml.load(text, Loader=_Loader)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Top level of the file must be a mapping")
    return data


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _flat_script(job: dict) -> list[str]:
    lines: list[str] = []
    for key in ("before_script", "script", "after_script"):
        for item in _as_list(job.get(key)):
            if isinstance(item, str):
                lines.append(item)
    return lines


def _resolve(name: str, jobs: dict, seen=()) -> dict:
    """Merge `extends` parents into a job (this file only, shallow merge)."""
    job = jobs[name]
    merged: dict = {}
    for parent in _as_list(job.get("extends")):
        if parent in jobs and parent not in seen:
            merged.update(_resolve(parent, jobs, seen + (name,)))
    merged.update(job)
    return merged


def _image_name(job: dict, defaults: dict):
    image = job.get("image", defaults.get("image"))
    if isinstance(image, dict):
        image = image.get("name")
    return image if isinstance(image, str) else None


def _literal_secret(key, value) -> bool:
    if isinstance(value, dict):
        value = value.get("value")
    if not SECRET_NAME.search(str(key)) or value is None:
        return False
    text = str(value).strip()
    return bool(text) and not text.startswith("$")


def audit(data: dict) -> list[Finding]:
    findings: list[Finding] = []
    jobs = {k: v for k, v in data.items() if k not in RESERVED and isinstance(v, dict)}
    defaults = data.get("default") if isinstance(data.get("default"), dict) else {}
    has_include = "include" in data
    declared = "stages" in data
    stages = data.get("stages") or DEFAULT_STAGES

    used_stages = set()
    visible = [n for n in jobs if not n.startswith(".")]

    for name in visible:
        job = _resolve(name, jobs)
        stage = job.get("stage", "test")
        used_stages.add(stage)

        if stage not in stages:
            findings.append(Finding("unknown-stage", "error", name,
                                    f"stage '{stage}' is not in stages: {stages}"))

        is_trigger = "trigger" in job
        if "script" not in job and "run" not in job and not is_trigger:
            findings.append(Finding("no-script", "error", name,
                                    "job has no script, run or trigger"))

        for need in _as_list(job.get("needs")):
            target = need.get("job") if isinstance(need, dict) else need
            if isinstance(target, str) and target not in jobs and not has_include:
                findings.append(Finding("unknown-needs", "error", name,
                                        f"needs '{target}', but no such job in this file"))

        image = _image_name(job, defaults)
        if image and "$" not in image:
            last = image.rsplit("/", 1)[-1]
            if "@sha256:" not in image and (":" not in last or last.endswith(":latest")):
                findings.append(Finding("unpinned-image", "warning", name,
                                        f"image '{image}' has no fixed tag; builds can change without a commit"))

        if "only" in job or "except" in job:
            findings.append(Finding("legacy-only-except", "info", name,
                                    "uses only/except; rules is the current way to control when a job runs"))

        lines = _flat_script(job)
        if any(PIPE_TO_SHELL.search(line) for line in lines):
            findings.append(Finding("pipe-to-shell", "warning", name,
                                    "script pipes a download straight into a shell"))
        has_cache = job.get("cache") or defaults.get("cache") or data.get("cache")
        if any(INSTALL_CMD.search(line) for line in lines) and not has_cache:
            findings.append(Finding("no-cache", "info", name,
                                    "installs dependencies but defines no cache"))

        if not is_trigger and "timeout" not in job and "timeout" not in defaults:
            findings.append(Finding("no-timeout", "info", name,
                                    "no timeout set; a stuck job runs until the runner default"))

        job_vars = job.get("variables")
        for key, value in (job_vars.items() if isinstance(job_vars, dict) else []):
            if _literal_secret(key, value):
                findings.append(Finding("hardcoded-secret", "error", name,
                                        f"variable {key} holds a literal value; use a masked CI/CD variable"))

    global_vars = data.get("variables")
    for key, value in (global_vars.items() if isinstance(global_vars, dict) else []):
        if _literal_secret(key, value):
            findings.append(Finding("hardcoded-secret", "error", "(global)",
                                    f"variable {key} holds a literal value; use a masked CI/CD variable"))

    if declared and not has_include:
        for st in stages:
            if st not in used_stages and not st.startswith("."):
                findings.append(Finding("unused-stage", "info", "(stages)",
                                        f"stage '{st}' is declared but no job uses it"))

    if visible and not has_include and "workflow" not in data and \
            not any("rules" in _resolve(n, jobs) for n in visible):
        findings.append(Finding("no-rules", "info", "(pipeline)",
                                "no workflow:rules and no job rules; every push and merge request runs every job (duplicate pipelines are likely)"))
    return findings


SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def audit_text(text: str) -> list[Finding]:
    return sorted(audit(load(text)), key=lambda f: (SEVERITY_ORDER[f.severity], f.job, f.rule))
