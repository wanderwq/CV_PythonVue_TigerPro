"""SadTalker 256px crop pipeline. Called only inside a per-job directory."""
from pathlib import Path
import subprocess
import sys
import wave


def stage(number):
    Path("stage").write_text(str(number))


def main(root, model, portrait, audio):
    from PIL import Image, ImageOps
    try:
        with Image.open(portrait, formats=["PNG", "JPEG", "BMP", "WEBP"]) as image:
            image.thumbnail((2048, 2048))
            ImageOps.exif_transpose(image).convert("RGB").save("face.png")
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid portrait") from exc
    ffmpeg = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    try:
        subprocess.run(ffmpeg + ["-protocol_whitelist", "file", "-format_whitelist",
                       "wav,mp3,flac,ogg,aac,mov", "-i", audio, "-vn", "-ac", "1",
                       "-ar", "16000", "-c:a", "pcm_s16le", "speech.wav"],
                       timeout=120, check=True)
        with wave.open("speech.wav") as wav:
            if wav.getnframes() < 16000:
                raise ValueError("Invalid audio")
    except (subprocess.SubprocessError, wave.Error) as exc:
        raise ValueError("Invalid audio") from exc

    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    from src.utils.preprocess import CropAndExtract
    from src.utils.init_path import init_path
    from src.test_audio2coeff import Audio2Coeff
    from src.facerender.animate import AnimateFromCoeff
    from src.generate_batch import get_data
    from src.generate_facerender_batch import get_facerender_data

    stage(1)
    paths = init_path(str(model / "checkpoints"), str(root / "src/config"), 256, False, "crop")
    Path("first").mkdir()
    Path("video").mkdir()
    coeff, face, crop = CropAndExtract(paths, "cuda").generate(
        "face.png", "first", "crop", source_image_flag=True, pic_size=256)
    if not coeff:
        raise ValueError("No face detected")
    stage(2)
    batch = get_data(coeff, "speech.wav", "cuda", None, still=False)
    motion = Audio2Coeff(paths, "cuda").generate(batch, "video", 0, None)
    stage(3)
    data = get_facerender_data(motion, face, coeff, "speech.wav", 4,
                               preprocess="crop", size=256)
    video = AnimateFromCoeff(paths, "cuda").generate(
        data, "video", "face.png", crop, preprocess="crop", img_size=256)
    stage(4)
    subprocess.run(ffmpeg + ["-i", video, "-map", "0:v:0", "-map", "0:a:0",
                             "-c", "copy", "-movflags", "+faststart", "output.mp4"],
                   check=True, timeout=120)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
