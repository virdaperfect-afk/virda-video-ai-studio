import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

source = ROOT / "app/media/test/source.jpg"
output = ROOT / "app/media/test/virda_cinematic.mp4"

if not source.exists():
    print("ОШИБКА: Не найден source.jpg")
    sys.exit(1)

frames = 144

cmd = [
    "ffmpeg", "-y",
    "-loop", "1",
    "-i", str(source),
    "-vf",
    (
        "scale=1920:1080:force_original_aspect_ratio=increase,"
        "crop=1920:1080,"
        "zoompan="
        "z='min(zoom+0.0008,1.08)':"
        "x='iw/2-(iw/zoom/2)+(on/143)*(iw-iw/zoom)*0.35':"
        "y='ih/2-(ih/zoom/2)':"
        f"d=1:s=1280x720:fps=24,"
        "format=yuv420p"
    ),
    "-frames:v", str(frames),
    "-an",
    "-c:v", "libx264",
    "-preset", "ultrafast",
    "-crf", "23",
    "-movflags", "+faststart",
    str(output)
]

print("VIRDA: Создаю кинематографическую сцену...")
result = subprocess.run(cmd)

if result.returncode != 0:
    sys.exit("Ошибка создания видео")

print("УСПЕХ:", output)
