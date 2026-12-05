"""Input validation, format detection, and parser dispatch."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any

from methodsmith.models import (
    ErrorCode,
    MethodsmithError,
    ParsedTool,
    ParseEnvironmentData,
    ToolResponse,
)
from methodsmith.parsers.conda import is_conda_export, is_conda_yaml, parse_conda
from methodsmith.parsers.containers import is_container_list, parse_containers
from methodsmith.parsers.nextflow import is_nextflow_input, parse_nextflow
from methodsmith.parsers.tools import is_plain_tool_list, parse_plain_tools

MAX_INPUT_BYTES = 1_048_576  # 1 MiB (FR-036)
SUPPORTED_FORMATS = frozenset({"conda", "nextflow", "containers", "tools"})
IMPLEMENTED_FORMATS = frozenset({"conda", "nextflow", "containers", "tools"})

_FORMAT_LABELS = {
    "conda": "a conda environment",
    "nextflow": "a Nextflow environment",
    "containers": "a container list",
    "tools": "a plain tool list",
}


def resolve_input_text(
    content: str | None = None,
    path: str | None = None,
    max_bytes: int = MAX_INPUT_BYTES,
) -> str:
    """Load and validate raw input text from pasted ``content`` or a local ``path``.

    Enforces ``FR-010`` (content or path), ``FR-036`` (input size limit), and
    ``FR-037`` (readable regular file check).

    Args:
        content: Raw pasted environment text.
        path: Local filesystem path to a readable regular file.
        max_bytes: Maximum permitted input size in UTF-8 bytes.

    Returns:
        Validated input text.

    Raises:
        MethodsmithError: With ``INVALID_INPUT``, ``INPUT_TOO_LARGE``,
            ``PATH_NOT_ALLOWED``, or ``PARSE_ERROR`` when validation fails.
    """
    if content is not None and path is not None:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Provide either 'content' or 'path', not both.",
            hint="Pass raw text in 'content' or a file path in 'path'.",
        )
    if content is None and path is None:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Either 'content' or 'path' must be provided.",
            hint="Pass raw text in 'content' or a local file path in 'path'.",
        )

    if content is not None:
        encoded_size = len(content.encode("utf-8"))
        if encoded_size > max_bytes:
            raise MethodsmithError(
                code=ErrorCode.INPUT_TOO_LARGE,
                message=(
                    f"Input content exceeds the {max_bytes}-byte limit "
                    f"({encoded_size} bytes)."
                ),
                hint="Provide a smaller environment file or trim unrelated sections.",
            )
        if not content.strip():
            raise MethodsmithError(
                code=ErrorCode.INVALID_INPUT,
                message="Input content is empty.",
                hint="Provide non-empty environment content.",
            )
        return content

    assert path is not None
    if not path.strip() or "\x00" in path:
        raise MethodsmithError(
            code=ErrorCode.PATH_NOT_ALLOWED,
            message="Invalid or empty file path.",
            hint="Provide a valid path to a readable regular file.",
        )

    file_path = Path(path)
    try:
        file_stat = os.stat(file_path)
    except OSError as exc:
        raise MethodsmithError(
            code=ErrorCode.PATH_NOT_ALLOWED,
            message=f"Path is not accessible: {exc.strerror or exc}",
            hint="Ensure the path exists and points to a readable regular file.",
        ) from exc

    if not stat.S_ISREG(file_stat.st_mode):
        raise MethodsmithError(
            code=ErrorCode.PATH_NOT_ALLOWED,
            message="Path must point to a readable regular file.",
            hint="Directories, devices, and special files are not allowed.",
        )

    if file_stat.st_size > max_bytes:
        raise MethodsmithError(
            code=ErrorCode.INPUT_TOO_LARGE,
            message=(
                f"File exceeds the {max_bytes}-byte limit ({file_stat.st_size} bytes)."
            ),
            hint="Provide a smaller environment file.",
        )

    try:
        text = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise MethodsmithError(
            code=ErrorCode.PARSE_ERROR,
            message="File could not be decoded as UTF-8 text.",
            hint="Provide a plain-text UTF-8 environment file.",
        ) from exc
    except OSError as exc:
        raise MethodsmithError(
            code=ErrorCode.PATH_NOT_ALLOWED,
            message=f"File could not be read: {exc.strerror or exc}",
            hint="Check file permissions and ensure it is a readable regular file.",
        ) from exc

    if len(text.encode("utf-8")) > max_bytes:
        raise MethodsmithError(
            code=ErrorCode.INPUT_TOO_LARGE,
            message=f"Decoded file content exceeds the {max_bytes}-byte limit.",
            hint="Provide a smaller environment file.",
        )

    if not text.strip():
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Input file is empty.",
            hint="Provide a non-empty environment file.",
        )

    return text


def detect_format(text: str) -> str:
    """Automatically detect the pipeline environment format from text.

    Checks conda, Nextflow, container lists, and structured plain tool lists.

    Args:
        text: Validated environment text.

    Returns:
        Detected format identifier (``conda``, ``nextflow``, ``containers``,
        or ``tools``).

    Raises:
        MethodsmithError: With ``ErrorCode.UNSUPPORTED_FORMAT`` when the input
            does not match any supported format.
    """
    if is_conda_export(text) or is_conda_yaml(text):
        return "conda"
    if is_nextflow_input(text):
        return "nextflow"
    if is_container_list(text):
        return "containers"
    if is_plain_tool_list(text):
        return "tools"

    raise MethodsmithError(
        code=ErrorCode.UNSUPPORTED_FORMAT,
        message="Could not detect the input format.",
        hint=(
            "Supply a format hint or use a supported format. "
            "Supported formats: conda, nextflow, containers, tools."
        ),
    )


def parse_environment_input(
    content: str | None = None,
    path: str | None = None,
    format: str | None = None,
) -> ToolResponse:
    """Parse an environment description and return a structured ToolResponse.

    Args:
        content: Pasted environment file content.
        path: Local file path to a readable regular file.
        format: Optional format hint (``conda``, ``nextflow``, ``containers``,
            or ``tools``).

    Returns:
        ToolResponse containing ``summary``, ``data`` (``detected_format``,
        ``tools``, and ``unparsed_lines`` when present), and ``warnings``.

    Raises:
        MethodsmithError: On invalid input, disallowed path, oversized input,
            unsupported format, or parse errors.
    """
    if format is not None:
        normalised_format = format.strip().lower()
        if normalised_format not in SUPPORTED_FORMATS:
            raise MethodsmithError(
                code=ErrorCode.UNSUPPORTED_FORMAT,
                message=f"Unsupported format hint '{format}'.",
                hint="Supported formats: conda, nextflow, containers, tools.",
            )
        target_format = normalised_format
    else:
        target_format = ""

    text = resolve_input_text(content=content, path=path)
    detected = target_format or detect_format(text)

    tools: list[ParsedTool]
    warnings: list[str]
    unparsed_lines: list[str] = []

    if detected == "conda":
        tools, warnings = parse_conda(text)
    elif detected == "nextflow":
        tools, warnings = parse_nextflow(text)
    elif detected == "containers":
        tools, warnings, unparsed_lines = parse_containers(text)
    elif detected == "tools":
        tools, warnings, unparsed_lines = parse_plain_tools(text)
    else:  # pragma: no cover - guarded above
        raise MethodsmithError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message=f"Unsupported format '{detected}'.",
            hint="Supported formats: conda, nextflow, containers, tools.",
        )

    total = len(tools)
    unpinned = sum(1 for tool in tools if not tool.pinned)
    tool_word = "tool" if total == 1 else "tools"
    label = _FORMAT_LABELS.get(detected, detected)
    if unpinned == 0:
        summary = f"Parsed {total} {tool_word} from {label}."
    else:
        verb = "is" if unpinned == 1 else "are"
        summary = (
            f"Parsed {total} {tool_word} from {label}. {unpinned} {verb} unpinned."
        )

    payload = ParseEnvironmentData(
        detected_format=detected,
        tools=tools,
        unparsed_lines=unparsed_lines,
    )
    data_dict: dict[str, Any] = payload.model_dump(mode="json")
    if not unparsed_lines:
        data_dict.pop("unparsed_lines", None)

    return ToolResponse(
        summary=summary,
        data=data_dict,
        warnings=warnings,
    )
