"""Private, one-context worker for Whisper.net.Runtime.Vulkan 1.9.6 on Windows x64."""

import ctypes as c
import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path

from . import turbo_assets as assets
from .turbo_assets import TurboError

# whisper.h at whisper.cpp 96ec4d9823e9d0211944172da35f9f29134af990.
# Both structs are passed by value. Update together with the pinned binaries.
Int, Bool, Float = c.c_int, c.c_bool, c.c_float
Ptr, String, Size = c.c_void_p, c.c_char_p, c.c_size_t
Log = c.CFUNCTYPE(None, Int, String, Ptr)


def _fields(*groups):
    return [(name, kind) for kind, names in groups for name in names.split()]


class Context(c.Structure):
    _fields_ = _fields(
        (Bool, "use_gpu flash_attn"),
        (Int, "gpu_device"),
        (Bool, "dtw_token_timestamps"),
        (Int, "dtw_aheads_preset dtw_n_top"),
        (Size, "n_heads"),
        (Ptr, "heads"),
        (Size, "dtw_mem_size"),
    )


class Params(c.Structure):
    _fields_ = _fields(
        (Int, "strategy n_threads n_max_text_ctx offset_ms duration_ms"),
        (
            Bool,
            (
                "translate no_context no_timestamps single_segment print_special "
                "print_progress print_realtime print_timestamps token_timestamps"
            ),
        ),
        (Float, "thold_pt thold_ptsum"),
        (Int, "max_len"),
        (Bool, "split_on_word"),
        (Int, "max_tokens"),
        (Bool, "debug_mode"),
        (Int, "audio_ctx"),
        (Bool, "tdrz_enable"),
        (String, "suppress_regex initial_prompt"),
        (Bool, "carry_initial_prompt"),
        (Ptr, "prompt_tokens"),
        (Int, "prompt_n_tokens"),
        (String, "language"),
        (Bool, "detect_language suppress_blank suppress_nst"),
        (
            Float,
            (
                "temperature max_initial_ts length_penalty temperature_inc "
                "entropy_thold logprob_thold no_speech_thold"
            ),
        ),
        (Int, "best_of beam_size"),
        (Float, "patience"),
        (
            Ptr,
            (
                "seg seg_data progress progress_data encoder encoder_data "
                "abort abort_data logits logits_data grammar_rules"
            ),
        ),
        (Size, "n_grammar_rules i_start_rule"),
        (Float, "grammar_penalty"),
        (Bool, "vad"),
        (String, "vad_model_path"),
        (Float, "threshold"),
        (Int, "min_speech_duration_ms min_silence_duration_ms"),
        (Float, "max_speech_duration_s"),
        (Int, "speech_pad_ms"),
        (Float, "samples_overlap"),
    )


def _library(root, stack):
    import win32file

    assets.check_layout(root)
    for path, spec in assets.files(root):
        # Deny replacement or writes between hashing and native use.
        handle = win32file.CreateFile(
            str(path),
            win32file.GENERIC_READ,
            win32file.FILE_SHARE_READ,
            None,
            win32file.OPEN_EXISTING,
            0,
            None,
        )
        stack.callback(handle.Close)
        with path.open("rb") as source:
            if not assets.verified(source, spec):
                raise TurboError(assets.CORRUPT)
    # Restrict dependency lookup to the verified folder and System32.
    dll = c.CDLL(str(root / "win-x64" / "whisper.dll"), winmode=0x100 | 0x800)
    for name, result, *args in [
        ("version", String),
        ("log_set", None, Log, Ptr),
        ("context_default_params", Context),
        ("full_default_params", Params, Int),
        ("init_from_file_with_params", Ptr, String, Context),
        ("full", Int, Ptr, Params, c.POINTER(Float), Int),
        ("full_n_segments", Int, Ptr),
        ("full_get_segment_text", String, Ptr, Int),
        ("free", None, Ptr),
    ]:
        function = getattr(dll, "whisper_" + name)
        function.argtypes = args
        function.restype = result
    if dll.whisper_version() != b"1.9.6-dev":
        raise TurboError(assets.CORRUPT)
    return dll


def _decode(dll, context, pcm, prompt):
    import numpy as np

    samples = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
    if len(samples) < 3200 or np.max(np.abs(samples)) < 0.003:
        return ""
    params = dll.whisper_full_default_params(0)  # Greedy, no temperature fallback.
    params.n_threads = 4
    params.language = b"en"
    params.no_context = True
    params.initial_prompt = prompt.encode("utf-8") if prompt else None
    # Longer turns need Whisper's timestamp-based window advancement.
    params.no_timestamps = params.single_segment = len(samples) <= 30 * 16000
    params.print_progress = params.print_realtime = params.print_timestamps = False
    params.temperature = params.temperature_inc = 0
    params.best_of = 1
    if dll.whisper_full(
        context, params, samples.ctypes.data_as(c.POINTER(Float)), len(samples)
    ):
        raise TurboError(
            "Turbo could not transcribe this turn. Restart the mic or choose Automatic."
        )
    return "".join(
        dll.whisper_full_get_segment_text(context, i).decode()
        for i in range(dll.whisper_full_n_segments(context))
    ).strip()


def _reply(**fields):
    print(json.dumps(fields), flush=True)


def _serve(root):
    kernel = c.WinDLL("kernel32")
    kernel.SetErrorMode(0x8003)  # Suppress system error dialogs.
    if not kernel.SetDefaultDllDirectories(0x800):  # System32, never CWD or PATH.
        raise TurboError(assets.UNSUPPORTED)
    vulkan = False

    @Log
    def log(level, message, data):
        nonlocal vulkan
        if message and b"using Vulkan0 backend" in message:
            vulkan = True

    with ExitStack() as stack:
        dll = _library(root, stack)
        dll.whisper_log_set(log, None)
        opts = dll.whisper_context_default_params()
        opts.use_gpu = opts.flash_attn = True
        opts.gpu_device = 0
        # The pinned native build takes a narrow filename. Keep it ASCII even
        # for a user profile containing non-ASCII characters.
        os.chdir(root)
        context = dll.whisper_init_from_file_with_params(assets.MODEL.encode(), opts)
        if not context:
            raise TurboError("Turbo could not load. Check Vulkan and free GPU memory.")
        stack.callback(dll.whisper_free, context)
        if not vulkan:
            raise TurboError(
                "Turbo needs a working Vulkan GPU. Check the driver or choose Automatic."
            )
        _reply(ready=True)
        stream = sys.stdin.buffer
        while line := stream.readline(4096):
            size, prompt = json.loads(line)
            if not 0 <= size <= 60 * 32000 or size % 2:
                return
            pcm = stream.read(size)
            if len(pcm) != size:
                return
            _reply(text=_decode(dll, context, pcm, prompt))
            del pcm, prompt, line


if __name__ == "__main__":
    try:
        _serve(Path(sys.argv[1]))
    except TurboError as exc:
        _reply(error=str(exc))
    except Exception:  # noqa: BLE001 - never emit private diagnostics
        _reply(
            error="Turbo unavailable. Check the Vulkan driver and repair Turbo in Audio settings."
        )
