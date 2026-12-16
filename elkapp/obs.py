"""Thin ctypes binding to libobs (OBS Studio 33.x). No C++ toolchain needed.

Only what Elkk App uses is declared. Every function is looked up lazily from obs.dll
(plus the graphics functions that libobs re-exports), so a missing symbol only breaks
the feature that needs it.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import sys
from ctypes import c_bool, c_char_p, c_double, c_float, c_int, c_int64, c_size_t, c_uint32, c_uint64, c_void_p

P = c_void_p
CB = C.CFUNCTYPE

# enums ------------------------------------------------------------------------------------------
VIDEO_NV12, VIDEO_I420, VIDEO_RGBA, VIDEO_BGRA, VIDEO_BGRX = 2, 1, 6, 7, 8
CS_709, CS_SRGB = 2, 3
RANGE_PARTIAL, RANGE_FULL = 1, 2
SPK_MONO, SPK_STEREO, SPK_5_1, SPK_7_1 = 1, 2, 6, 8
SCALE_BICUBIC, SCALE_BILINEAR, SCALE_LANCZOS, SCALE_AREA = 2, 3, 4, 5
GS_RGBA, GS_BGRX, GS_BGRA = 3, 4, 5
GS_LINESTRIP, GS_LINES = 2, 1          # gs_draw_mode: POINTS, LINES, LINESTRIP, TRIS ...
ORDER_UP, ORDER_DOWN, ORDER_TOP, ORDER_BOTTOM = 1, 2, 3, 4
BOUNDS_NONE, BOUNDS_STRETCH, BOUNDS_SCALE_INNER = 0, 1, 2
EFFECT_SOLID = 3
SRC_TYPE_INPUT, SRC_TYPE_FILTER, SRC_TYPE_TRANSITION, SRC_TYPE_SCENE = 0, 1, 2, 3
OBS_SOURCE_VIDEO, OBS_SOURCE_AUDIO = 1, 2
MONITOR_NONE, MONITOR_ONLY, MONITOR_AND_OUTPUT = 0, 1, 2
ALIGN_CENTER, ALIGN_LEFT, ALIGN_RIGHT, ALIGN_TOP, ALIGN_BOTTOM = 0, 1, 2, 4, 8
MAX_CH = 8


class VideoInfo(C.Structure):
    _fields_ = [("graphics_module", c_char_p), ("fps_num", c_uint32), ("fps_den", c_uint32),
                ("base_width", c_uint32), ("base_height", c_uint32), ("output_width", c_uint32),
                ("output_height", c_uint32), ("output_format", c_int), ("adapter", c_uint32),
                ("gpu_conversion", c_bool), ("colorspace", c_int), ("range", c_int), ("scale_type", c_int)]


class AudioInfo2(C.Structure):
    _fields_ = [("samples_per_sec", c_uint32), ("speakers", c_int), ("max_buffering_ms", c_uint32),
                ("fixed_buffering", c_bool)]


class InitData(C.Structure):
    _fields_ = [("hwnd", c_void_p), ("cx", c_uint32), ("cy", c_uint32), ("num_backbuffers", c_uint32),
                ("format", c_int), ("zsformat", c_int), ("adapter", c_uint32)]


class Vec2(C.Structure):
    _fields_ = [("x", c_float), ("y", c_float)]


class Vec4(C.Structure):
    _fields_ = [("x", c_float), ("y", c_float), ("z", c_float), ("w", c_float)]


class Matrix4(C.Structure):
    _fields_ = [("x", Vec4), ("y", Vec4), ("z", Vec4), ("t", Vec4)]


class Crop(C.Structure):
    _fields_ = [("left", c_int), ("top", c_int), ("right", c_int), ("bottom", c_int)]


class CallData(C.Structure):
    _fields_ = [("stack", c_void_p), ("size", c_size_t), ("capacity", c_size_t), ("fixed", c_bool)]


# (name, restype, argtypes)
_SIGS = [
    ("obs_startup", c_bool, [c_char_p, c_char_p, P]), ("obs_shutdown", None, []),
    ("obs_reset_video", c_int, [P]), ("obs_reset_audio2", c_bool, [P]), ("obs_get_video_info", c_bool, [P]),
    ("obs_add_module_path", None, [c_char_p, c_char_p]), ("obs_load_all_modules", None, []),
    ("obs_post_load_modules", None, []),
    ("obs_enum_input_types", c_bool, [c_size_t, P]), ("obs_enum_filter_types", c_bool, [c_size_t, P]),
    ("obs_enum_transition_types", c_bool, [c_size_t, P]), ("obs_enum_output_types", c_bool, [c_size_t, P]),
    ("obs_enum_encoder_types", c_bool, [c_size_t, P]), ("obs_enum_service_types", c_bool, [c_size_t, P]),
    ("obs_source_get_display_name", c_char_p, [c_char_p]), ("obs_encoder_get_display_name", c_char_p, [c_char_p]),
    ("obs_source_get_output_flags_by_id", c_uint32, [c_char_p]) if False else None,
    ("obs_get_source_output_flags", c_uint32, [c_char_p]),
    ("obs_get_audio", P, []), ("obs_get_video", P, []),
    ("obs_set_output_source", None, [c_uint32, P]), ("obs_get_output_source", P, [c_uint32]),
    ("obs_get_source_by_name", P, [c_char_p]),
    ("obs_get_base_effect", P, [c_int]), ("obs_render_main_texture", None, []),
    ("obs_get_active_fps", c_double, []), ("obs_get_average_frame_time_ns", c_uint64, []),
    ("obs_get_total_frames", c_uint32, []), ("obs_get_lagged_frames", c_uint32, []),
    ("obs_save_sources", P, []), ("obs_load_sources", None, [P, P, P]), ("obs_save_source", P, [P]),
    ("obs_load_source", P, [P]),
    ("obs_enum_scenes", None, [P, P]), ("obs_enum_sources", None, [P, P]),
    ("obs_enum_audio_monitoring_devices", None, [P, P]), ("obs_set_audio_monitoring_device", c_bool, [c_char_p, c_char_p]),
    # display
    ("obs_display_create", P, [P, c_uint32]), ("obs_display_destroy", None, [P]),
    ("obs_display_resize", None, [P, c_uint32, c_uint32]), ("obs_display_set_enabled", None, [P, c_bool]),
    ("obs_display_add_draw_callback", None, [P, P, P]), ("obs_display_remove_draw_callback", None, [P, P, P]),
    ("obs_display_set_background_color", None, [P, c_uint32]),
    # sources
    ("obs_source_create", P, [c_char_p, c_char_p, P, P]), ("obs_source_create_private", P, [c_char_p, c_char_p, P]),
    ("obs_source_release", None, [P]), ("obs_source_get_ref", P, [P]), ("obs_source_remove", None, [P]),
    ("obs_source_update", None, [P, P]), ("obs_source_get_settings", P, [P]),
    ("obs_source_get_width", c_uint32, [P]), ("obs_source_get_height", c_uint32, [P]),
    ("obs_source_get_name", c_char_p, [P]), ("obs_source_set_name", None, [P, c_char_p]),
    ("obs_source_get_id", c_char_p, [P]), ("obs_source_get_type", c_int, [P]),
    ("obs_source_get_output_flags", c_uint32, [P]),
    ("obs_source_properties", P, [P]),
    ("obs_get_source_properties", P, [c_char_p]),
    ("obs_source_filter_add", None, [P, P]), ("obs_source_filter_remove", None, [P, P]),
    ("obs_source_enum_filters", None, [P, P, P]), ("obs_source_get_filter_by_name", P, [P, c_char_p]),
    ("obs_source_set_enabled", None, [P, c_bool]), ("obs_source_enabled", c_bool, [P]),
    ("obs_source_set_volume", None, [P, c_float]), ("obs_source_get_volume", c_float, [P]),
    ("obs_source_set_muted", None, [P, c_bool]), ("obs_source_muted", c_bool, [P]),
    ("obs_source_set_sync_offset", None, [P, c_int64]), ("obs_source_get_sync_offset", c_int64, [P]),
    ("obs_source_set_audio_mixers", None, [P, c_uint32]), ("obs_source_get_audio_mixers", c_uint32, [P]),
    ("obs_source_set_monitoring_type", None, [P, c_int]), ("obs_source_get_monitoring_type", c_int, [P]),
    ("obs_source_active", c_bool, [P]), ("obs_source_showing", c_bool, [P]),
    ("obs_source_inc_showing", None, [P]), ("obs_source_dec_showing", None, [P]),
    ("obs_source_inc_active", None, [P]), ("obs_source_dec_active", None, [P]),
    ("obs_source_video_render", None, [P]), ("obs_source_get_base_width", c_uint32, [P]),
    ("obs_source_is_group", c_bool, [P]) if False else None,
    # scenes
    ("obs_scene_create", P, [c_char_p]), ("obs_scene_get_source", P, [P]), ("obs_scene_from_source", P, [P]),
    ("obs_scene_add", P, [P, P]), ("obs_scene_enum_items", None, [P, P, P]),
    ("obs_scene_find_source", P, [P, c_char_p]), ("obs_scene_add_group", P, [P, c_char_p]),
    ("obs_scene_find_sceneitem_by_id", P, [P, c_int64]),
    ("obs_scene_release", None, [P]),
    ("obs_sceneitem_addref", None, [P]), ("obs_sceneitem_release", None, [P]), ("obs_sceneitem_remove", None, [P]),
    ("obs_sceneitem_get_source", P, [P]), ("obs_sceneitem_get_scene", P, [P]), ("obs_sceneitem_get_id", c_int64, [P]),
    ("obs_sceneitem_select", None, [P, c_bool]), ("obs_sceneitem_selected", c_bool, [P]),
    ("obs_sceneitem_locked", c_bool, [P]), ("obs_sceneitem_set_locked", c_bool, [P, c_bool]),
    ("obs_sceneitem_visible", c_bool, [P]), ("obs_sceneitem_set_visible", c_bool, [P, c_bool]),
    ("obs_sceneitem_set_pos", None, [P, P]), ("obs_sceneitem_get_pos", None, [P, P]),
    ("obs_sceneitem_set_rot", None, [P, c_float]), ("obs_sceneitem_get_rot", c_float, [P]),
    ("obs_sceneitem_set_scale", None, [P, P]), ("obs_sceneitem_get_scale", None, [P, P]),
    ("obs_sceneitem_set_alignment", None, [P, c_uint32]), ("obs_sceneitem_get_alignment", c_uint32, [P]),
    ("obs_sceneitem_set_bounds_type", None, [P, c_int]), ("obs_sceneitem_get_bounds_type", c_int, [P]),
    ("obs_sceneitem_set_bounds_alignment", None, [P, c_uint32]),
    ("obs_sceneitem_set_bounds", None, [P, P]), ("obs_sceneitem_get_bounds", None, [P, P]),
    ("obs_sceneitem_set_crop", None, [P, P]), ("obs_sceneitem_get_crop", None, [P, P]),
    ("obs_sceneitem_set_order", None, [P, c_int]), ("obs_sceneitem_get_order_position", c_int, [P]),
    ("obs_sceneitem_set_order_position", None, [P, c_int]),
    ("obs_sceneitem_get_box_transform", None, [P, P]), ("obs_sceneitem_get_draw_transform", None, [P, P]),
    ("obs_sceneitem_set_scale_filter", None, [P, c_int]),
    ("obs_sceneitem_is_group", c_bool, [P]), ("obs_sceneitem_group_get_scene", P, [P]),
    ("obs_sceneitem_group_ungroup", None, [P]), ("obs_sceneitem_group_add_item", None, [P, P]),
    ("obs_sceneitem_group_remove_item", None, [P, P]), ("obs_sceneitem_group_enum_items", None, [P, P, P]),
    ("obs_scene_insert_group", P, [P, c_char_p, P, c_size_t]) if False else None,
    ("obs_sceneitem_force_update_transform", None, [P]),
    # data
    ("obs_data_create", P, []), ("obs_data_release", None, [P]), ("obs_data_addref", None, [P]),
    ("obs_data_create_from_json", P, [c_char_p]), ("obs_data_get_json", c_char_p, [P]),
    ("obs_data_clear", None, [P]),
    ("obs_display_set_background_color", None, [P, c_uint32]),
    ("obs_set_video_levels", None, [c_float, c_float]), ("obs_get_video_sdr_white_level", c_float, []),
    ("obs_property_int_type", c_int, [P]), ("obs_property_float_type", c_int, [P]), ("obs_property_group_content", P, [P]),
    ("obs_property_int_suffix", c_char_p, [P]), ("obs_property_float_suffix", c_char_p, [P]),
    ("obs_data_set_string", None, [P, c_char_p, c_char_p]), ("obs_data_set_int", None, [P, c_char_p, C.c_longlong]),
    ("obs_data_set_double", None, [P, c_char_p, c_double]), ("obs_data_set_bool", None, [P, c_char_p, c_bool]),
    ("obs_data_set_obj", None, [P, c_char_p, P]), ("obs_data_set_array", None, [P, c_char_p, P]),
    ("obs_data_get_string", c_char_p, [P, c_char_p]), ("obs_data_get_int", C.c_longlong, [P, c_char_p]),
    ("obs_data_get_double", c_double, [P, c_char_p]), ("obs_data_get_bool", c_bool, [P, c_char_p]),
    ("obs_data_get_obj", P, [P, c_char_p]), ("obs_data_get_array", P, [P, c_char_p]),
    ("obs_data_array_create", P, []), ("obs_data_array_release", None, [P]),
    ("obs_data_array_count", c_size_t, [P]), ("obs_data_array_item", P, [P, c_size_t]),
    ("obs_data_array_push_back", c_size_t, [P, P]),
    ("obs_data_set_default_string", None, [P, c_char_p, c_char_p]),
    ("obs_data_set_default_int", None, [P, c_char_p, C.c_longlong]),
    ("obs_data_set_default_bool", None, [P, c_char_p, c_bool]),
    ("obs_data_set_default_double", None, [P, c_char_p, c_double]),
    ("obs_data_save_json_safe", c_bool, [P, c_char_p, c_char_p, c_char_p]),
    ("obs_data_create_from_json_file", P, [c_char_p]),
    ("obs_data_item_byname", P, [P, c_char_p]) if False else None,
    # properties (for generic source settings dialog)
    ("obs_properties_destroy", None, [P]), ("obs_properties_first", P, [P]), ("obs_property_next", c_bool, [P]),
    ("obs_property_name", c_char_p, [P]), ("obs_property_description", c_char_p, [P]),
    ("obs_property_get_type", c_int, [P]), ("obs_property_visible", c_bool, [P]), ("obs_property_enabled", c_bool, [P]),
    ("obs_property_long_description", c_char_p, [P]),
    ("obs_property_int_min", c_int, [P]), ("obs_property_int_max", c_int, [P]), ("obs_property_int_step", c_int, [P]),
    ("obs_property_float_min", c_double, [P]), ("obs_property_float_max", c_double, [P]),
    ("obs_property_float_step", c_double, [P]),
    ("obs_property_list_item_count", c_size_t, [P]), ("obs_property_list_item_name", c_char_p, [P, c_size_t]),
    ("obs_property_list_item_string", c_char_p, [P, c_size_t]), ("obs_property_list_item_int", C.c_longlong, [P, c_size_t]),
    ("obs_property_list_item_float", c_double, [P, c_size_t]), ("obs_property_list_type", c_int, [P]),
    ("obs_property_list_format", c_int, [P]), ("obs_property_list_item_disabled", c_bool, [P, c_size_t]),
    ("obs_property_text_type", c_int, [P]), ("obs_property_path_type", c_int, [P]),
    ("obs_property_path_filter", c_char_p, [P]), ("obs_property_path_default_path", c_char_p, [P]),
    ("obs_property_modified", c_bool, [P, P, P]),
    ("obs_property_button_clicked", c_bool, [P, P]),
    ("obs_properties_apply_settings", None, [P, P]),
    # outputs, encoders, services
    ("obs_output_create", P, [c_char_p, c_char_p, P, P]), ("obs_output_release", None, [P]),
    ("obs_output_start", c_bool, [P]), ("obs_output_stop", None, [P]), ("obs_output_force_stop", None, [P]),
    ("obs_output_active", c_bool, [P]), ("obs_output_update", None, [P, P]),
    ("obs_output_get_proc_handler", P, [P]), ("obs_output_get_last_error", c_char_p, [P]),
    ("obs_output_set_video_encoder", None, [P, P]), ("obs_output_set_audio_encoder", None, [P, P, c_size_t]),
    ("obs_output_set_service", None, [P, P]), ("obs_output_set_mixer", None, [P, c_size_t]),
    ("obs_output_set_mixers", None, [P, c_size_t]),
    ("obs_output_get_total_bytes", c_uint64, [P]), ("obs_output_get_frames_dropped", c_int, [P]),
    ("obs_output_get_total_frames", c_int, [P]), ("obs_output_get_connect_time_ms", c_int, [P]),
    ("obs_output_get_signal_handler", P, [P]),
    ("obs_video_encoder_create", P, [c_char_p, c_char_p, P, P]),
    ("obs_audio_encoder_create", P, [c_char_p, c_char_p, P, c_size_t, P]),
    ("obs_encoder_release", None, [P]), ("obs_encoder_set_video", None, [P, P]), ("obs_encoder_set_audio", None, [P, P]),
    ("obs_encoder_update", None, [P, P]), ("obs_encoder_active", c_bool, [P]),
    ("obs_service_create", P, [c_char_p, c_char_p, P, P]), ("obs_service_release", None, [P]),
    ("obs_service_update", None, [P, P]),
    # signals / procs
    ("signal_handler_connect", None, [P, c_char_p, P, P]), ("signal_handler_disconnect", None, [P, c_char_p, P, P]),
    ("proc_handler_call", c_bool, [P, c_char_p, P]),
    ("calldata_get_data", c_bool, [P, c_char_p, P, c_size_t]),
    ("bfree", None, [P]),
    # audio meters / faders
    ("obs_volmeter_create", P, [c_int]), ("obs_volmeter_destroy", None, [P]),
    ("obs_volmeter_attach_source", c_bool, [P, P]), ("obs_volmeter_detach_source", None, [P]),
    ("obs_volmeter_add_callback", None, [P, P, P]), ("obs_volmeter_remove_callback", None, [P, P, P]),
    # frontend-less hotkeys
    ("obs_hotkey_inject_event", None, [P, c_bool]) if False else None,
    # graphics
    ("gs_viewport_push", None, []), ("gs_viewport_pop", None, []), ("gs_projection_push", None, []),
    ("gs_projection_pop", None, []), ("gs_ortho", None, [c_float] * 6), ("gs_set_viewport", None, [c_int] * 4),
    ("gs_matrix_push", None, []), ("gs_matrix_pop", None, []), ("gs_matrix_mul", None, [P]),
    ("gs_matrix_identity", None, []),
    ("gs_effect_get_param_by_name", P, [P, c_char_p]), ("gs_effect_set_vec4", None, [P, P]),
    ("gs_effect_loop", c_bool, [P, c_char_p]),
    ("gs_render_start", None, [c_bool]), ("gs_render_stop", None, [c_int]), ("gs_vertex2f", None, [c_float, c_float]),
    ("gs_clear", None, [c_uint32, P, c_float, C.c_uint8]),
    ("gs_get_context", P, []), ("gs_enter_context", None, [P]), ("gs_leave_context", None, []),
    ("obs_enter_graphics", None, []), ("obs_leave_graphics", None, []),
    ("obs_open_module", c_int, [P, c_char_p, c_char_p]), ("obs_init_module", c_bool, [P]),
    ("obs_transition_set", None, [P, P]), ("obs_transition_start", c_bool, [P, c_int, c_uint32, P]),
    ("obs_transition_clear", None, [P]), ("obs_transition_get_active_source", P, [P]),
    ("obs_transition_set_size", None, [P, c_uint32, c_uint32]),
    ("obs_transition_set_alignment", None, [P, c_uint32]),
    ("obs_transition_set_scale_type", None, [P, c_int]),
    ("obs_transition_fixed", c_bool, [P]),
    ("obs_set_audio_monitoring_device", c_bool, [c_char_p, c_char_p]) if False else None,
    ("obs_audio_encoder_get_name", None, []) if False else None,
    ("obs_encoder_get_codec", c_char_p, [P]) if False else None,
    ("obs_encoder_update", None, [P, P]),
    ("obs_get_signal_handler", P, []), ("obs_get_proc_handler", P, []),
    ("obs_output_get_id", c_char_p, [P]) if False else None,
    ("obs_data_array_item", P, [P, c_size_t]),
    ("obs_source_get_private_settings", P, [P]) if False else None,
    ("obs_get_video_info", c_bool, [P]),
    ("os_gettime_ns", c_uint64, []),
    ("obs_add_data_path", None, [c_char_p]),
    ("obs_source_get_flags", c_uint32, [P]), ("obs_source_set_flags", None, [P, c_uint32]),
    ("obs_source_get_balance_value", c_float, [P]), ("obs_source_set_balance_value", None, [P, c_float]),
    ("obs_encoder_get_ref", P, [P]),
    ("obs_encoder_set_scaled_size", None, [P, c_uint32, c_uint32]),
    ("obs_encoder_set_gpu_scale_type", None, [P, c_int]),
    ("obs_encoder_get_name", c_char_p, [P]),
    ("obs_output_set_reconnect_settings", None, [P, c_int, c_int]),
    ("obs_output_get_congestion", c_float, [P]),
    ("obs_output_set_preferred_size", None, [P, c_uint32, c_uint32]),
    ("obs_output_can_pause", c_bool, [P]),
]
_SIGS = [s for s in _SIGS if s]


class Lib:
    """Loads obs.dll and exposes the declared functions as attributes (lazily bound)."""

    def __init__(self, bin_dir: str) -> None:
        self.bin_dir = bin_dir
        os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
        self._dlldir = os.add_dll_directory(bin_dir)
        self.dll = C.CDLL(os.path.join(bin_dir, "obs.dll"))
        self._sigs = {s[0]: s for s in _SIGS}
        self._bound: dict = {}

    def __getattr__(self, name: str):
        if name.startswith("_") or name not in self._sigs:
            raise AttributeError(name)
        fn = getattr(self.dll, name)
        _, res, args = self._sigs[name]
        fn.restype, fn.argtypes = res, args
        setattr(self, name, fn)
        return fn


# helpers ----------------------------------------------------------------------------------------
def b(s) -> bytes | None:
    return None if s is None else s if isinstance(s, bytes) else str(s).encode("utf-8")


def s_(p) -> str:
    return p.decode("utf-8", "replace") if p else ""


def _dispatch_log(level, msg, args, p):
    pass


LOG_HANDLER_T = CB(None, c_int, c_char_p, P, P)


def base_set_log_handler(lib: Lib, fn) -> object:
    cb = LOG_HANDLER_T(fn)
    lib.dll.base_set_log_handler(cb, None)
    return cb


def cd_int(lib: Lib, cd, name: bytes) -> int:
    v = c_int64(0)
    lib.calldata_get_data(cd, name, C.byref(v), 8)
    return int(v.value)


def cd_str(lib: Lib, cd, name: bytes) -> str:
    v = c_void_p()
    ok = lib.calldata_get_data(cd, name, C.byref(v), C.sizeof(c_void_p))
    return C.string_at(v.value).decode("utf-8", "replace") if ok and v.value else ""


def cd_free(lib: Lib, cd: CallData) -> None:
    if not cd.fixed and cd.stack:
        lib.bfree(cd.stack)
