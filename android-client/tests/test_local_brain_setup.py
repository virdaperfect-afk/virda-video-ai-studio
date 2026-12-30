from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_termux_installer_exists_and_targets_arm64():
    script = (ROOT / "scripts" / "install_llama_termux.sh").read_text()
    assert "aarch64" in script
    assert "llama-server" in script
    assert "GGML_NATIVE=OFF" in script


def test_model_downloader_uses_qwen_q4_k_m():
    script = (ROOT / "scripts" / "download_qwen_model.sh").read_text()
    assert "Qwen2.5-1.5B-Instruct-GGUF" in script
    assert "q4_k_m.gguf" in script
    assert "1800000" in script


def test_runtime_binds_loopback_and_matches_downloaded_model():
    script = (ROOT / "scripts" / "start_local_brain.sh").read_text()
    assert "qwen2.5-1.5b-instruct-q4_k_m.gguf" in script
    assert "--host 127.0.0.1" in script


def test_docs_explain_first_download_and_offline_boundary():
    docs = (ROOT / "docs" / "LOCAL_BRAIN_ANDROID.md").read_text()
    assert "Для первой установки интернет нужен" in docs
    assert "авиарежим" in docs
    assert "не считается практически поддерживаемой" in docs


def test_virda_termux_launcher_exists():
    script = (ROOT / "scripts" / "start_virda_termux.sh").read_text()
    assert "uvicorn" in script
    assert "127.0.0.1" in script


def test_termux_installer_does_not_require_libomp():
    script = (ROOT / "scripts" / "install_llama_termux.sh").read_text()
    assert "libomp" not in script.split("pkg install -y", 1)[1].split("\n", 1)[0]
    assert "-DGGML_OPENMP=OFF" in script
