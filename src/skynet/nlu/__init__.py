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
from .reply_variants_v2 import (
    REPLY_CATALOG,
    VALID_REPLY_PACES,
    ReplyVariantsV2,
    all_bank_phrases,
    detect_gaming_foreground,
    get_reply_variants,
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
from .tts_local_v2 import (
    DEFAULT_ACOUSTICS,
    DEFAULT_REPLY_PACE,
    VALID_ACOUSTICS,
    VOICE_PREFS_SCHEMA,
    ESpeechDaemonClient,
    LocalNeuralTtsEngine,
    LocalPcmCache,
    VoiceBankV1,
    discover_voice_bank_dir,
    discover_voice_engine_manifest,
    load_voice_prefs,
    local_pcm_cache_key,
    save_voice_prefs,
    voice_lookup_key,
    voice_prefs_path,
)
from .tts_norm_ru import (
    has_ip_address,
    normalize_for_tts_ru,
    number_to_words_ru,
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
    "DEFAULT_ACOUSTICS",
    "DEFAULT_REPLY_PACE",
    "DIALOGUE_CONTEXT_TTL_S",
    "DialogueContextSnapshot",
    "DialogueContextV2",
    "ESpeechDaemonClient",
    "FORBIDDEN_SCENARIO_SKILLS",
    "InstalledApp",
    "LocalNeuralTtsEngine",
    "LocalPcmCache",
    "MAX_SCENARIOS",
    "MIN_CONFIDENCE",
    "MIN_MARGIN",
    "ModelPrediction",
    "NLUv2Classifier",
    "PCAppIndex",
    "PersonalScenarioV2",
    "REPLY_CATALOG",
    "ReplyVariantsV2",
    "SCENARIOS_SCHEMA",
    "SCENARIO_CONTEXTS",
    "SCENARIO_TRACE_TAG",
    "VALID_ACOUSTICS",
    "VALID_REPLY_PACES",
    "VOICE_PREFS_SCHEMA",
    "VoiceBankV1",
    "add_scenario_v2",
    "all_bank_phrases",
    "approved_lessons_summary_v2",
    "canonicalize_ergonomic_command",
    "check_dynamic_app_installed",
    "classify_and_bind_v2",
    "compute_payload_sha256_v2",
    "delete_scenario_v2",
    "detect_gaming_foreground",
    "discover_voice_bank_dir",
    "discover_voice_engine_manifest",
    "ensure_background_scan",
    "export_approved_lessons_v2",
    "exports_dir",
    "extract_features_v2",
    "format_context_trace_v2",
    "format_scenario_trace_v2",
    "get_app_index",
    "get_nlu_v2_model",
    "get_reply_variants",
    "has_ip_address",
    "heal_vosk_command_text",
    "load_scenarios_v2",
    "load_voice_prefs",
    "local_pcm_cache_key",
    "make_personal_scenario_v2",
    "map_lesson_to_nlu_v2_class",
    "match_personal_scenario_v2",
    "needs_current_volume",
    "normalize_app_target_v2",
    "normalize_for_tts_ru",
    "normalize_scenario_trigger",
    "number_to_words_ru",
    "parse_ergonomic_app_command",
    "phonetic_skeleton_ru",
    "resolve_app_alias",
    "resolve_contextual_followup_v2",
    "resolve_phonetic_installed_app_v2",
    "resolve_vosk_readings_v2",
    "save_scenarios_v2",
    "save_voice_prefs",
    "scenarios_path",
    "split_ergonomic_chain_v2",
    "split_raw_scenario_steps",
    "toggle_scenario_v2",
    "validate_scenario_steps",
    "validate_scenario_trigger",
    "verify_approved_lessons_export_v2",
    "voice_lookup_key",
    "voice_prefs_path",
]
