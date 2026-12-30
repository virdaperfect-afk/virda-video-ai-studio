from pathlib import Path
import shutil
import subprocess
import tempfile


class MovieEngine:
    def __init__(self, width=1280, height=720, fps=24):
        self.width = width
        self.height = height
        self.fps = fps
        self.ffmpeg = shutil.which("ffmpeg")

        if not self.ffmpeg:
            raise RuntimeError("FFmpeg не установлен")

    def _run(self, args):
        result = subprocess.run(
            [self.ffmpeg, "-y", *args],
            capture_output=True,
            text=True,
            timeout=600
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr[-3000:])
        return True

    def render_test(self, output, duration=5):
        output = Path(output).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)

        self._run([
            "-f", "lavfi",
            "-i", f"testsrc2=size={self.width}x{self.height}:rate={self.fps}",
            "-t", str(duration),
            "-an",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(output)
        ])
        return str(output)

    def render_image(self, image, output, duration=5):
        image = Path(image).resolve()
        output = Path(output).resolve()

        if not image.is_file():
            raise FileNotFoundError(image)

        output.parent.mkdir(parents=True, exist_ok=True)
        frames = int(duration * self.fps)

        video_filter = (
            f"scale={self.width*2}:{self.height*2}:"
            "force_original_aspect_ratio=increase,"
            f"crop={self.width*2}:{self.height*2},"
            f"zoompan=z='min(zoom+0.0005,1.08)':"
            f"d=1:s={self.width}x{self.height}:fps={self.fps},"
            "format=yuv420p"
        )

        self._run([
            "-loop", "1",
            "-framerate", str(self.fps),
            "-i", str(image),
            "-vf", video_filter,
            "-frames:v", str(frames),
            "-an",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(output)
        ])
        return str(output)

    def assemble(self, clips, output):
        clips = [Path(p).resolve() for p in clips]
        output = Path(output).resolve()

        if not clips or not all(p.is_file() for p in clips):
            raise ValueError("Не все видеосцены найдены")

        output.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False
        ) as f:
            manifest = Path(f.name)
            for clip in clips:
                path = str(clip).replace("'", "'\\''")
                f.write(f"file '{path}'\n")

        try:
            self._run([
                "-f", "concat",
                "-safe", "0",
                "-i", str(manifest),
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(output)
            ])
        finally:
            manifest.unlink(missing_ok=True)

        return str(output)
