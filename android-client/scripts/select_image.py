from pathlib import Path
import shutil

root = Path.home() / "storage/shared/Download"
extensions = {".jpg", ".jpeg", ".png", ".webp"}

files = sorted(
    p for p in root.rglob("*")
    if p.is_file() and p.suffix.lower() in extensions
)

if not files:
    print("Фотографии не найдены")
    raise SystemExit(1)

for i, p in enumerate(files, 1):
    print(f"{i}. {p.name}")

try:
    n = int(input("\nВведи номер фотографии: "))
except ValueError:
    print("Нужно ввести число")
    raise SystemExit(1)

if not 1 <= n <= len(files):
    print("Неверный номер")
    raise SystemExit(1)

source = files[n-1]
destination = Path("app/media/test/source.jpg")

shutil.copy2(source, destination)

print("\nФОТОГРАФИЯ ПОДКЛЮЧЕНА!")
print(source)
print(destination)
