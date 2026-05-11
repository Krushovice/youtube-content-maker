import asyncio
from pathlib import Path

import av

from app.core.exceptions import TranscriptionError


async def extract_audio_wav(video_path: str, output_path: str, sample_rate: int = 16000) -> str:
    """Extract mono 16-bit PCM WAV from video. Runs in thread pool (CPU-bound)."""
    return await asyncio.get_event_loop().run_in_executor(
        None, _extract_sync, video_path, output_path, sample_rate
    )


def _extract_sync(video_path: str, output_path: str, sample_rate: int) -> str:
    try:
        in_container = av.open(video_path)
    except av.AVError as e:
        raise TranscriptionError(f"Cannot open video for audio extraction: {e}") from e

    audio_stream = next(
        (s for s in in_container.streams if s.type == "audio"), None
    )
    if audio_stream is None:
        in_container.close()
        raise TranscriptionError("No audio stream in video file")

    out_container = av.open(output_path, mode="w", format="wav")
    out_stream = out_container.add_stream(
        "pcm_s16le",
        rate=sample_rate,
        layout="mono",
    )

    resampler = av.AudioResampler(
        format="s16",
        layout="mono",
        rate=sample_rate,
    )

    for frame in in_container.decode(audio_stream):
        resampled = resampler.resample(frame)
        for r_frame in (resampled if isinstance(resampled, list) else [resampled]):
            for packet in out_stream.encode(r_frame):
                out_container.mux(packet)

    # Flush resampler
    for r_frame in (resampler.resample(None) or []):
        for packet in out_stream.encode(r_frame):
            out_container.mux(packet)

    for packet in out_stream.encode(None):
        out_container.mux(packet)

    out_container.close()
    in_container.close()
    return output_path
