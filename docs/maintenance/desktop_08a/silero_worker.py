"""Evaluate the pinned, pre-downloaded Russian model on CPU, without network."""
import hashlib
from pathlib import Path
import socket
import sys
import wave

MODEL_SHA256 = "04cc9b1d08ce38bcaa9d02c488d80d3e6806d17f7eaa7c95982f36a3cbf50b2e"


def deny_network(*args):
    raise OSError("Offline benchmark")


if __name__ == "__main__":
    socket.socket.connect = deny_network
    socket.socket.connect_ex = deny_network
    import torch

    model_path, output = map(Path, sys.argv[1:3])
    with model_path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError("Unexpected Torch package")
    model = torch.package.PackageImporter(str(model_path)).load_pickle("tts_models", "model")
    torch.set_num_threads(4)
    speaker = sys.argv[3] if len(sys.argv) > 3 else "xenia"
    if speaker not in {"xenia", "baya", "aidar", "eugene"}:
        raise ValueError("Unexpected speaker")
    text = sys.stdin.buffer.read(32769).decode().strip()
    with torch.inference_mode():
        audio = model.apply_tts(text=text, speaker=speaker, sample_rate=48000)
    samples = (audio.clamp(-1, 1) * 32767).round().short().numpy().tobytes()
    with wave.open(str(output), "wb") as file:
        file.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        file.writeframes(samples)
