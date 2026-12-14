"""Caller-supplied application identity, separate from OTel trace identity."""

IDENTITY_FIELDS = ("project_id", "agent_id", "task_definition_id", "task_instance_id")


def validate_identity(values):
    result = {key: values.get(key) for key in IDENTITY_FIELDS}
    for key, value in result.items():
        if value is not None and (
            not isinstance(value, str) or not value.strip() or len(value) > 256
        ):
            raise ValueError(f"{key} must be a nonempty string of at most 256 characters")
    if result["task_instance_id"] is not None and result["task_definition_id"] is None:
        raise ValueError("task_instance_id requires task_definition_id")
    return result


def add_identity_arguments(parser):
    for key in IDENTITY_FIELDS:
        parser.add_argument(
            "--" + key.replace("_", "-"), help=f"Explicit {key}; omitted means unknown"
        )
