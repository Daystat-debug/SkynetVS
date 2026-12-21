"""SkynetVS Russian NLU v2 package (ergonomic policy only, 100% offline).

Public API:
- CanonicalCommand
- ChainSegmentResult
- ChainParseResult
- canonicalize_ergonomic_command
- split_ergonomic_chain_v2
- resolve_vosk_readings_v2
- needs_current_volume
- heal_vosk_command_text
"""
from __future__ import annotations

from .app_atlas import (
    AppResolution,
    AtlasEntry,
    InstalledApp,
    PCAppIndex,
    check_dynamic_app_installed,
    ensure_background_scan,
    get_app_index,
    parse_ergonomic_app_command,
    resolve_app_alias,
)
from .asr_heal import heal_vosk_command_text, resolve_vosk_readings_v2
from .chains_v2 import ChainParseResult, ChainSegmentResult, split_ergonomic_chain_v2
from .model_v2 import (
    MIN_CONFIDENCE,
    MIN_MARGIN,
    ModelPrediction,
    NLUv2Classifier,
    classify_and_bind_v2,
    extract_features_v2,
    get_nlu_v2_model,
)
from .morphology import (
    CanonicalCommand,
    canonicalize_ergonomic_command,
    needs_current_volume,
)

__all__ = [
    "AppResolution",
    "AtlasEntry",
    "CanonicalCommand",
    "ChainParseResult",
    "ChainSegmentResult",
    "InstalledApp",
    "MIN_CONFIDENCE",
    "MIN_MARGIN",
    "ModelPrediction",
    "NLUv2Classifier",
    "PCAppIndex",
    "canonicalize_ergonomic_command",
    "check_dynamic_app_installed",
    "classify_and_bind_v2",
    "ensure_background_scan",
    "extract_features_v2",
    "get_app_index",
    "get_nlu_v2_model",
    "heal_vosk_command_text",
    "needs_current_volume",
    "parse_ergonomic_app_command",
    "resolve_app_alias",
    "resolve_vosk_readings_v2",
    "split_ergonomic_chain_v2",
]
