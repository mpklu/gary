"""Hardware detection utilities for model recommendation."""

from __future__ import annotations

import subprocess


def detect_ram_gb() -> int | None:
    """Detect system RAM in GB on macOS.

    Returns:
        RAM in GB as an integer, or None if detection fails.
    """
    try:
        result = subprocess.run(
            ["sysctl", "-n", "hw.memsize"],
            capture_output=True,
            text=True,
            check=True,
        )
        return int(result.stdout.strip()) // (1024 ** 3)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


def detect_hardware_info() -> dict:
    """Detect hardware info for benchmark metadata.

    Returns dict with 'machine', 'chip', 'ram_gb' keys.
    On failure, returns 'unknown' for string fields, None for ram_gb.

    Returns:
        Dict with keys: 'machine' (str), 'chip' (str), 'ram_gb' (int | None)
    """
    info: dict = {}

    # Detect machine model
    try:
        result = subprocess.run(
            ["sysctl", "-n", "hw.model"],
            capture_output=True,
            text=True,
            check=True,
        )
        info["machine"] = result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        info["machine"] = "unknown"

    # Detect chip info
    try:
        result = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.brand_string"],
            capture_output=True,
            text=True,
            check=True,
        )
        info["chip"] = result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        info["chip"] = "unknown"

    # Detect RAM
    info["ram_gb"] = detect_ram_gb()

    return info


# (min_ram_gb, ollama_tag, human_name)
MODEL_RECOMMENDATIONS = [
    (48, "gemma4:26b", "Gemma 4 26B MoE"),
    (24, "gemma4:e4b", "Gemma 4 E4B"),
    (16, "gemma4:e2b", "Gemma 4 E2B"),
    (0, "llama3", "Llama 3 8B"),
]


def recommend_model(ram_gb: int | None) -> tuple[str, str]:
    """Recommend the best local model for the available RAM.

    Args:
        ram_gb: Available RAM in GB, or None if unknown.

    Returns:
        Tuple of (ollama_tag, human_readable_name).
    """
    if ram_gb is None:
        return ("llama3", "Llama 3 8B")
    for min_ram, tag, name in MODEL_RECOMMENDATIONS:
        if ram_gb >= min_ram:
            return (tag, name)
    return ("llama3", "Llama 3 8B")
