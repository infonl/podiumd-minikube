"""The type of a Kubernetes object, or any other parsed YAML or JSON mapping, and YAML parsing."""

import re

from collections.abc import Iterable
from typing import Any
from typing import cast

import yaml

# Parsed kubectl JSON and Helm YAML: keys and nesting differ per kind.
Doc = dict[str, Any]  # pyright: ignore[reportExplicitAny]

# libyaml: a --full render loads in 0.3 s instead of 3.1 s, dumps in 0.06 s instead of 0.5 s.
YAML_LOADER: type[yaml.SafeLoader] = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # pylint: disable=invalid-name
_LibyamlDumper: type[yaml.SafeDumper] = getattr(yaml, "CSafeDumper", yaml.SafeDumper)

# Strings PyYAML writes plain but Helm's Go YAML reads as numbers: OIN "00000001234567890000" became 1.23456789e+12.
_GO_NUMBER = re.compile(
    r"[-+]?(?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9_]+)(?:[eE][-+]?[0-9]+)?|[-+]?0[xXbBoO][0-9a-fA-F_]+"
)


class YamlDumper(_LibyamlDumper):
    """libyaml's safe dumper that quotes strings Go YAML would read as numbers."""


def _represent_str(dumper: yaml.SafeDumper, text: str) -> yaml.ScalarNode:
    if _GO_NUMBER.fullmatch(text):
        return dumper.represent_scalar("tag:yaml.org,2002:str", text, style='"')  # pyright: ignore[reportUnknownMemberType]
    return dumper.represent_str(text)


YamlDumper.add_representer(str, _represent_str)


def parse_yaml(text: str) -> Doc | None:
    """Return the YAML document in text: a mapping, None when empty."""
    return cast("Doc | None", yaml.load(text, YAML_LOADER))  # nosec B506  # noqa: S506 - a safe loader


def serialize_yaml_all(docs: Iterable[object], *, sort_keys: bool = False) -> str:
    """Return docs as a multi-document YAML stream."""
    return yaml.dump_all(docs, Dumper=YamlDumper, default_flow_style=False, sort_keys=sort_keys)


def serialize_yaml(data: object, *, sort_keys: bool = True) -> str:
    """Return data as one YAML document."""
    return serialize_yaml_all([data], sort_keys=sort_keys)
