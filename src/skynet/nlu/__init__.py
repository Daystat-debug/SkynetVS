"""SkynetVS Russian NLU v2 package (ergonomic policy only, 100% offline).

Public API:
- CanonicalCommand
- ChainSegmentResult
- ChainParseResult
- DialogueContextV2
- PersonalScenarioV2
- canonicalize_ergonomic_command
- split_ergonomic_chain_v2
- resolve_vosk_readings_v2
- resolve_phonetic_installed_app_v2
- resolve_contextual_followup_v2
- match_personal_scenario_v2
- export_approved_lessons_v2
- needs_current_volume
- heal_vosk_command_text
"""
from __future__ import annotations

from .app_atlas import (
    AppIndexSnapshot,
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
from .asr_heal import (
    heal_vosk_command_text,
    phonetic_skeleton_ru,
    resolve_phonetic_installed_app_v2,
    resolve_vosk_readings_v2,
)
from .chains_v2 import ChainParseResult, ChainSegmentResult, split_ergonomic_chain_v2
from .context_v2 import (
    CONTEXT_TRACE_TAG,
    DIALOGUE_CONTEXT_TTL_S,
    DialogueContextSnapshot,
    DialogueContextV2,
    format_context_trace_v2,
    normalize_app_target_v2,
    resolve_contextual_followup_v2,
)
from .lesson_export_v2 import (
    APPROVED_LESSONS_SCHEMA,
    approved_lessons_summary_v2,
    compute_payload_sha256_v2,
    export_approved_lessons_v2,
    exports_dir,
    map_lesson_to_nlu_v2_class,
    verify_approved_lessons_export_v2,
)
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
from .scenarios_v2 import (
    FORBIDDEN_SCENARIO_SKILLS,
    MAX_SCENARIOS,
    SCENARIO_CONTEXTS,
    SCENARIO_TRACE_TAG,
    SCENARIOS_SCHEMA,
    PersonalScenarioV2,
    add_scenario_v2,
    delete_scenario_v2,
    format_scenario_trace_v2,
    load_scenarios_v2,
    make_personal_scenario_v2,
    match_personal_scenario_v2,
    normalize_scenario_trigger,
    save_scenarios_v2,
    scenarios_path,
    split_raw_scenario_steps,
    toggle_scenario_v2,
    validate_scenario_steps,
    validate_scenario_trigger,
)

__all__ = [
    "APPROVED_LESSONS_SCHEMA",
    "AppIndexSnapshot",
    "AppResolution",
    "AtlasEntry",
    "CONTEXT_TRACE_TAG",
    "CanonicalCommand",
    "ChainParseResult",
    "ChainSegmentResult",
    "DIALOGUE_CONTEXT_TTL_S",
    "DialogueContextSnapshot",
    "DialogueContextV2",
    "FORBIDDEN_SCENARIO_SKILLS",
    "InstalledApp",
    "MAX_SCENARIOS",
    "MIN_CONFIDENCE",
    "MIN_MARGIN",
    "ModelPrediction",
    "NLUv2Classifier",
    "PCAppIndex",
    "PersonalScenarioV2",
    "SCENARIOS_SCHEMA",
    "SCENARIO_CONTEXTS",
    "SCENARIO_TRACE_TAG",
    "add_scenario_v2",
    "approved_lessons_summary_v2",
    "canonicalize_ergonomic_command",
    "check_dynamic_app_installed",
    "classify_and_bind_v2",
    "compute_payload_sha256_v2",
    "delete_scenario_v2",
    "ensure_background_scan",
    "export_approved_lessons_v2",
    "exports_dir",
    "extract_features_v2",
    "format_context_trace_v2",
    "format_scenario_trace_v2",
    "get_app_index",
    "get_nlu_v2_model",
    "heal_vosk_command_text",
    "load_scenarios_v2",
    "make_personal_scenario_v2",
    "map_lesson_to_nlu_v2_class",
    "match_personal_scenario_v2",
    "needs_current_volume",
    "normalize_app_target_v2",
    "normalize_scenario_trigger",
    "parse_ergonomic_app_command",
    "phonetic_skeleton_ru",
    "resolve_app_alias",
    "resolve_contextual_followup_v2",
    "resolve_phonetic_installed_app_v2",
    "resolve_vosk_readings_v2",
    "save_scenarios_v2",
    "scenarios_path",
    "split_ergonomic_chain_v2",
    "split_raw_scenario_steps",
    "toggle_scenario_v2",
    "validate_scenario_steps",
    "validate_scenario_trigger",
    "verify_approved_lessons_export_v2",
]
