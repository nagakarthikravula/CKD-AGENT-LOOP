"""Deterministic, fail-closed YAML loader for Member 1 Phase 3 configuration.

Security and isolation properties:
- Safe YAML parsing only (no arbitrary Python tags).
- Explicit UTF-8 decoding with strict error handling.
- Rejects duplicate mapping keys at any nesting level.
- Rejects YAML aliases/anchors/cycles (prevents cyclic bombs & alias expansion).
- Enforces file size, structural depth, and node count bounds before Pydantic.
- Performs no import-time filesystem access, no network calls, no MLflow calls,
  no dataset file reads, and no directory creation.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from ml.config.errors import ConfigErrorCode, ConfigurationError
from ml.config.path_policy import (
    resolve_artifact_root_path,
    resolve_development_dataset_path,
)
from ml.config.schemas import DevelopmentConfig, validate_tracking_uri_safety

MAX_CONFIG_FILE_BYTES = 256 * 1024  # 256 KiB
MAX_YAML_DEPTH = 16
MAX_YAML_NODES = 2000


class _StrictSafeLoader(yaml.SafeLoader):
    """SafeLoader disabling custom tags, anchors/aliases, and duplicate keys."""


def _reject_unknown_tag(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node) -> Any:
    raise ConfigurationError(
        ConfigErrorCode.CONFIG_PARSE_ERROR,
        f"Unsupported custom YAML tag {node.tag!r} is prohibited.",
        safe_context={"tag": str(node.tag)},
    )


_StrictSafeLoader.add_multi_constructor("", _reject_unknown_tag)


def _construct_strict_mapping(
    loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            hash(key)
        except TypeError as exc:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PARSE_ERROR,
                "YAML mapping keys must be hashable scalars.",
            ) from exc
        if key in mapping:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DUPLICATE_KEY,
                f"Duplicate YAML mapping key {key!r} is prohibited.",
                safe_context={"key": str(key)},
            )
        value = loader.construct_object(value_node, deep=deep)
        mapping[key] = value
    return mapping


_StrictSafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_strict_mapping,
)


def _inspect_yaml_events_and_structure(raw_text: str) -> None:
    """Inspect YAML parser events iteratively BEFORE recursive composition or object construction."""
    standard_tags = {
        "tag:yaml.org,2002:map",
        "tag:yaml.org,2002:seq",
        "tag:yaml.org,2002:str",
        "tag:yaml.org,2002:int",
        "tag:yaml.org,2002:float",
        "tag:yaml.org,2002:bool",
        "tag:yaml.org,2002:null",
    }

    # Pass 1: Iterative parser-event check for depth, node count, tags, anchors, and aliases
    # Executed BEFORE yaml.compose() / yaml.load() so deeply nested inputs never trigger RecursionError.
    depth_stack: list[str] = []
    event_node_count = 0
    try:
        for event in yaml.parse(raw_text, Loader=_StrictSafeLoader):
            if isinstance(event, yaml.AliasEvent):
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_PARSE_ERROR,
                    "YAML aliases and cyclic/anchor expansion are prohibited in configuration files.",
                )
            if isinstance(event, yaml.NodeEvent):
                if getattr(event, "anchor", None) is not None:
                    raise ConfigurationError(
                        ConfigErrorCode.CONFIG_PARSE_ERROR,
                        "YAML anchors are prohibited in configuration files.",
                    )
                event_tag = getattr(event, "tag", None)
                if event_tag is not None and event_tag not in standard_tags:
                    raise ConfigurationError(
                        ConfigErrorCode.CONFIG_PARSE_ERROR,
                        f"Unsupported YAML tag {event_tag!r} is prohibited.",
                        safe_context={"tag": str(event_tag)},
                    )

            if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
                event_node_count += 1
                depth = len(depth_stack) + 1
                if depth > MAX_YAML_DEPTH:
                    raise ConfigurationError(
                        ConfigErrorCode.CONFIG_PARSE_ERROR,
                        f"YAML nesting depth exceeds maximum allowed ({MAX_YAML_DEPTH}).",
                    )
                if event_node_count > MAX_YAML_NODES:
                    raise ConfigurationError(
                        ConfigErrorCode.CONFIG_PARSE_ERROR,
                        f"YAML node count exceeds maximum allowed ({MAX_YAML_NODES}).",
                    )
                depth_stack.append("map" if isinstance(event, yaml.MappingStartEvent) else "seq")
            elif isinstance(event, yaml.ScalarEvent):
                event_node_count += 1
                depth = len(depth_stack) + 1
                if depth > MAX_YAML_DEPTH:
                    raise ConfigurationError(
                        ConfigErrorCode.CONFIG_PARSE_ERROR,
                        f"YAML nesting depth exceeds maximum allowed ({MAX_YAML_DEPTH}).",
                    )
                if event_node_count > MAX_YAML_NODES:
                    raise ConfigurationError(
                        ConfigErrorCode.CONFIG_PARSE_ERROR,
                        f"YAML node count exceeds maximum allowed ({MAX_YAML_NODES}).",
                    )
            elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
                if depth_stack:
                    depth_stack.pop()
    except ConfigurationError:
        raise
    except (yaml.YAMLError, RecursionError) as exc:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PARSE_ERROR,
            f"Malformed or overly complex YAML syntax: {exc.__class__.__name__}.",
        ) from exc

    # Pass 2: Node tree structural complexity & custom tag check
    try:
        root_node = yaml.compose(raw_text, Loader=_StrictSafeLoader)
    except (yaml.YAMLError, RecursionError) as exc:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PARSE_ERROR,
            f"Malformed YAML document structure: {exc.__class__.__name__}.",
        ) from exc

    if root_node is None:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_SCHEMA_INVALID,
            "Configuration YAML document must not be empty.",
        )

    node_count = 0
    stack: list[tuple[yaml.Node, int]] = [(root_node, 1)]
    while stack:
        node, depth = stack.pop()
        node_count += 1
        if depth > MAX_YAML_DEPTH:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PARSE_ERROR,
                f"YAML nesting depth exceeds maximum allowed ({MAX_YAML_DEPTH}).",
            )
        if node_count > MAX_YAML_NODES:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PARSE_ERROR,
                f"YAML node count exceeds maximum allowed ({MAX_YAML_NODES}).",
            )
        if node.tag not in standard_tags:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PARSE_ERROR,
                f"Unsupported YAML tag {node.tag!r} is prohibited.",
                safe_context={"tag": str(node.tag)},
            )
        if isinstance(node, yaml.MappingNode):
            for k_node, v_node in node.value:
                stack.append((k_node, depth + 1))
                stack.append((v_node, depth + 1))
        elif isinstance(node, yaml.SequenceNode):
            for item_node in node.value:
                stack.append((item_node, depth + 1))


def _scan_for_forged_authorization_keys(obj: Any) -> None:
    """Explicitly reject caller-supplied authorization assertions anywhere in config."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in {"authorized", "is_authorized", "runtime_authorized"}:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE,
                    f"Caller-supplied authorization assertion field {k!r} is prohibited.",
                    safe_context={"field": str(k)},
                )
            _scan_for_forged_authorization_keys(v)
    elif isinstance(obj, list):
        for item in obj:
            _scan_for_forged_authorization_keys(item)


def _map_validation_error(exc: ValidationError) -> ConfigurationError:
    """Convert Pydantic ValidationError into a coherent ConfigurationError."""
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = ".".join(str(part) for part in first.get("loc", ()))
    msg = first.get("msg", "Configuration schema validation failed.")

    code = ConfigErrorCode.CONFIG_SCHEMA_INVALID
    if "model_search_domains" in loc:
        code = ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID
    elif "feature_target_policy" in loc:
        code = ConfigErrorCode.CONFIG_FEATURE_INVALID
    elif "resources" in loc:
        code = ConfigErrorCode.CONFIG_RESOURCE_INVALID
    elif "tracking" in loc:
        code = ConfigErrorCode.CONFIG_TRACKING_INVALID
    elif "execution_policy" in loc:
        code = ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE

    return ConfigurationError(
        code,
        f"Configuration validation failed at {loc or '<root>'}: {msg}",
        safe_context={"location": loc or "<root>", "error_count": len(errors)},
    )


def load_development_config(
    config_path: Path,
    *,
    project_root: Path,
    verify_dataset_exists: bool = False,
) -> DevelopmentConfig:
    """Deterministically parse and strictly validate Member 1 Phase 3 configuration.

    Parameters
    ----------
    config_path:
        Path to the YAML development configuration file.
    project_root:
        Authorized repository root used for relative path containment checks.
    verify_dataset_exists:
        When True, checks that the authorized development dataset file exists on
        disk without opening or reading its contents.
    """
    if not isinstance(config_path, Path) or not isinstance(project_root, Path):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            "config_path and project_root must be pathlib.Path instances.",
        )

    if not config_path.is_file():
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_FILE_NOT_FOUND,
            "Development configuration file not found.",
            safe_context={"config_name": config_path.name},
        )

    file_size = config_path.stat().st_size
    if file_size > MAX_CONFIG_FILE_BYTES:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PARSE_ERROR,
            f"Configuration file size ({file_size} bytes) exceeds limit ({MAX_CONFIG_FILE_BYTES} bytes).",
        )

    raw_bytes = config_path.read_bytes()
    try:
        raw_text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PARSE_ERROR,
            "Configuration file must be valid UTF-8.",
        ) from exc

    _inspect_yaml_events_and_structure(raw_text)

    try:
        parsed = yaml.load(raw_text, Loader=_StrictSafeLoader)
    except ConfigurationError:
        raise
    except (yaml.YAMLError, RecursionError) as exc:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PARSE_ERROR,
            f"YAML parsing failed: {exc.__class__.__name__}.",
        ) from exc

    if not isinstance(parsed, dict):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_SCHEMA_INVALID,
            "Top-level YAML structure must be a mapping.",
        )

    _scan_for_forged_authorization_keys(parsed)

    # Convert top-level list sequences to tuples for strict Pydantic tuple fields
    _normalize_lists_to_tuples_for_schema(parsed)

    try:
        config = DevelopmentConfig.model_validate(parsed)
    except ConfigurationError:
        raise
    except ValidationError as exc:
        raise _map_validation_error(exc) from exc

    # Path policy enforcement (no dataset reads, no directory creation)
    resolve_development_dataset_path(
        config.dataset_identity.development_relative_path,
        project_root=project_root,
        must_exist=verify_dataset_exists,
    )
    resolve_artifact_root_path(
        config.artifacts.local_root,
        project_root=project_root,
    )

    return config


def _normalize_lists_to_tuples_for_schema(parsed: dict[str, Any]) -> None:
    """Convert known YAML sequences to tuples while keeping strict scalar validation intact."""
    tuple_paths: tuple[tuple[str, ...], ...] = (
        ("dataset_identity", "prediction_months"),
        ("feature_target_policy", "eligible_predictors"),
        ("feature_target_policy", "categorical_predictors"),
        ("feature_target_policy", "numeric_predictors"),
        ("feature_target_policy", "binary_indicator_predictors"),
        ("feature_target_policy", "metadata_exclusions"),
        ("feature_target_policy", "target_exclusions"),
        ("preprocessing", "known_sex_categories"),
        ("scientific_metrics", "required_metrics"),
        ("artifacts", "expected_files"),
        ("artifacts", "require_lineage_fields"),
    )
    for section, key in tuple_paths:
        sec_val = parsed.get(section)
        if isinstance(sec_val, dict) and isinstance(sec_val.get(key), list):
            sec_val[key] = tuple(sec_val[key])

    msd = parsed.get("model_search_domains")
    if isinstance(msd, dict) and isinstance(msd.get("models"), dict):
        for model_val in msd["models"].values():
            if isinstance(model_val, dict) and isinstance(
                model_val.get("runtime_resolved_parameters"), list
            ):
                model_val["runtime_resolved_parameters"] = tuple(
                    model_val["runtime_resolved_parameters"]
                )


def resolve_future_mlflow_tracking_uri(
    config: DevelopmentConfig,
    *,
    env_override: str | None = None,
) -> str:
    """Boundary helper demonstrating fail-closed handling of MLFLOW_TRACKING_URI overrides.

    In Phase 3, `allow_env_tracking_uri_override` is False, so any non-empty
    environment override attempt is rejected rather than silently overriding
    protected configuration. Even when enabled in a future phase, embedded
    credentials and traversal syntax are rejected.
    """
    if env_override is not None and env_override != "":
        if not config.tracking.allow_env_tracking_uri_override:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TRACKING_INVALID,
                "Environment tracking URI overrides are disabled in Phase 3 configuration.",
            )
        return validate_tracking_uri_safety(env_override, allow_http_in_future=True)
    return config.tracking.tracking_uri


def read_mlflow_env_override_safely() -> str | None:
    """Read MLFLOW_TRACKING_URI only when explicitly requested by a future runtime boundary."""
    return os.environ.get("MLFLOW_TRACKING_URI")
