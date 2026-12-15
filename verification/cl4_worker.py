"""Sealed entry points. No test labels, group names or scoring logic."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cl4_language import serve
from cl4_expand import train
from cl4_reason import predict, prove


def run(x):
    if "teach" in x:
        return train(x["teach"], x["mode"])
    if "knowledge" in x:
        return prove(x["knowledge"], x["context"], x["goal"])
    return [predict(x["book"], q) for q in x["questions"]]


if __name__ == "__main__":
    serve(run)
