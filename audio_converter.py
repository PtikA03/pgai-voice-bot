"""
Audio Converter
Converts raw μ-law (G.711) audio from Twilio into .ogg or .mp3 files
suitable for submission.

Also handles mixing dual-channel recordings (agent + bot) into
single stereo files, and generating waveform stats for quality checking.

Requires: ffmpeg (for ogg conversion), or falls back to wave module for wav.
"""

import logging
import os
import subprocess
import struct
import wave
from pathlib import Path
from typing import Optional

logger = logging.getLogger("pgai.audio")

# Twilio μ-law audio params
MULAW_SAMPLE_RATE = 8000
MULAW_CHANNELS = 1
MULAW_SAMPLE_WIDTH = 2  # 16-bit PCM after decoding


def check_ffmpeg() -> bool:
    """Check if ffmpeg is available."""
    try:
        result = subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def mulaw_decode(mulaw_byte: int) -> int:
    """Decode a single μ-law byte to 16-bit PCM sample."""
    MULAW_BIAS = 0x84
    mulaw_byte = ~mulaw_byte & 0xFF
    sign = mulaw_byte & 0x80
    exponent = (mulaw_byte >> 4) & 0x07
    mantissa = mulaw_byte & 0x0F
    sample = ((mantissa << 1) + 33) << exponent
    sample -= MULAW_BIAS
    if sign == 0:
        sample = -sample
    return max(-32768, min(32767, sample))


def raw_mulaw_to_wav(raw_path: Path, wav_path: Path) -> bool:
    """Convert raw μ-law file to WAV."""
    try:
        with open(raw_path, "rb") as f:
            raw_data = f.read()

        # Decode μ-law to PCM
        pcm_samples = []
        for byte in raw_data:
            pcm_samples.append(mulaw_decode(byte))

        # Pack as 16-bit little-endian
        pcm_data = struct.pack(f"<{len(pcm_samples)}h", *pcm_samples)

        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(MULAW_CHANNELS)
            wf.setsampwidth(MULAW_SAMPLE_WIDTH)
            wf.setframerate(MULAW_SAMPLE_RATE)
            wf.writeframes(pcm_data)

        logger.info(f"Converted μ-law to WAV: {wav_path} ({len(pcm_samples)} samples)")
        return True

    except Exception as e:
        logger.error(f"Error converting {raw_path} to WAV: {e}")
        return False


def wav_to_ogg(wav_path: Path, ogg_path: Path) -> bool:
    """Convert WAV to OGG using ffmpeg."""
    if not check_ffmpeg():
        logger.warning("ffmpeg not available, skipping OGG conversion")
        return False

    try:
        cmd = [
            "ffmpeg", "-y",
            "-i", str(wav_path),
            "-c:a", "libvorbis",
            "-q:a", "4",
            str(ogg_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)

        if result.returncode == 0:
            logger.info(f"Converted WAV to OGG: {ogg_path}")
            return True
        else:
            logger.error(f"ffmpeg error: {result.stderr[:200]}")
            return False

    except Exception as e:
        logger.error(f"Error converting {wav_path} to OGG: {e}")
        return False


def wav_to_mp3(wav_path: Path, mp3_path: Path) -> bool:
    """Convert WAV to MP3 using ffmpeg."""
    if not check_ffmpeg():
        logger.warning("ffmpeg not available, skipping MP3 conversion")
        return False

    try:
        cmd = [
            "ffmpeg", "-y",
            "-i", str(wav_path),
            "-codec:a", "libmp3lame",
            "-b:a", "64k",
            "-ar", "8000",
            str(mp3_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)

        if result.returncode == 0:
            logger.info(f"Converted WAV to MP3: {mp3_path}")
            return True
        else:
            logger.error(f"ffmpeg error: {result.stderr[:200]}")
            return False

    except Exception as e:
        logger.error(f"Error converting {wav_path} to MP3: {e}")
        return False


def convert_call_audio(call_sid: str, output_format: str = "ogg") -> dict[str, Optional[Path]]:
    """
    Convert all raw audio files for a call to the target format.
    Returns dict of {track_name: output_path}.
    """
    recordings_dir = Path("recordings")
    results = {}

    for track in ["agent", "bot"]:
        raw_path = recordings_dir / f"{call_sid}_{track}.raw"

        if not raw_path.exists():
            logger.debug(f"No raw audio for {call_sid}_{track}")
            results[track] = None
            continue

        # Step 1: raw mulaw -> WAV
        wav_path = recordings_dir / f"{call_sid}_{track}.wav"
        if not raw_mulaw_to_wav(raw_path, wav_path):
            results[track] = None
            continue

        # Step 2: WAV -> target format
        if output_format == "ogg":
            out_path = recordings_dir / f"{call_sid}_{track}.ogg"
            success = wav_to_ogg(wav_path, out_path)
        elif output_format == "mp3":
            out_path = recordings_dir / f"{call_sid}_{track}.mp3"
            success = wav_to_mp3(wav_path, out_path)
        else:
            out_path = wav_path
            success = True

        results[track] = out_path if success else wav_path

        # Clean up intermediate WAV if we got a final format
        if success and output_format in ("ogg", "mp3") and wav_path.exists():
            wav_path.unlink()

    return results


def mix_stereo(agent_path: Path, bot_path: Path, output_path: Path) -> bool:
    """
    Mix agent (left) and bot (right) into a stereo file using ffmpeg.
    Makes it easy to hear both sides of the conversation.
    """
    if not check_ffmpeg():
        return False

    if not agent_path.exists() or not bot_path.exists():
        logger.warning("One or both audio tracks missing for stereo mix")
        return False

    try:
        cmd = [
            "ffmpeg", "-y",
            "-i", str(agent_path),
            "-i", str(bot_path),
            "-filter_complex", "[0:a][1:a]amerge=inputs=2[aout]",
            "-map", "[aout]",
            "-c:a", "libvorbis",
            str(output_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)

        if result.returncode == 0:
            logger.info(f"Stereo mix saved: {output_path}")
            return True
        else:
            logger.error(f"Stereo mix error: {result.stderr[:200]}")
            return False

    except Exception as e:
        logger.error(f"Error creating stereo mix: {e}")
        return False


def get_audio_duration(audio_path: Path) -> Optional[float]:
    """Get duration of audio file in seconds using ffprobe."""
    if not check_ffmpeg():
        return None

    try:
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            return float(result.stdout.strip())
    except Exception:
        pass
    return None


def convert_all_recordings():
    """Batch convert all raw recordings in the recordings/ directory."""
    recordings_dir = Path("recordings")
    raw_files = list(recordings_dir.glob("*.raw"))

    if not raw_files:
        logger.info("No raw recordings to convert")
        return

    logger.info(f"Converting {len(raw_files)} raw audio files...")

    # Group by call SID
    call_sids = set()
    for f in raw_files:
        # Format: {call_sid}_{track}.raw
        parts = f.stem.rsplit("_", 1)
        if len(parts) == 2:
            call_sids.add(parts[0])

    for call_sid in call_sids:
        logger.info(f"Converting audio for: {call_sid}")
        tracks = convert_call_audio(call_sid, output_format="ogg")

        # Create stereo mix if both tracks available
        if tracks.get("agent") and tracks.get("bot"):
            stereo_path = recordings_dir / f"{call_sid}_stereo.ogg"
            mix_stereo(tracks["agent"], tracks["bot"], stereo_path)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    convert_all_recordings()
