"""Policy: JSON Schema validation of tool arguments (JSON Schema draft 2020-12).

Error messages list JSON pointers and violated keywords only. They never include the submitted
values, so a malicious argument cannot be echoed into logs or responses.
"""

from jsonschema import Draft202012Validator


def validate_arguments(schema: dict, arguments: dict) -> list[str]:
    validator = Draft202012Validator(schema)
    problems = []
    for error in sorted(validator.iter_errors(arguments), key=lambda e: [str(p) for p in e.path]):
        location = "/".join(str(part) for part in error.path) or "(root)"
        problems.append(f"{location}: {error.validator}")
    return problems
