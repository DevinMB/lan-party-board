"""Configuration loaded from environment variables (with optional .env support)."""
import os
from pathlib import Path
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"


def _load_dotenv() -> None:
    env_path = ROOT_DIR / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        os.environ.setdefault(k, v)


_load_dotenv()


def normalize_ollama_url(raw: str) -> str:
    """Normalize a bare IP, host:port, or full URL into a clean Ollama base URL.

    Examples:
      '192.168.10.250'        -> 'http://192.168.10.250:11434'
      '192.168.10.250:11435'  -> 'http://192.168.10.250:11435'
      'http://192.168.10.250' -> 'http://192.168.10.250:11434'
      'https://ollama.lan'    -> 'https://ollama.lan'
    """
    val = (raw or "").strip().rstrip("/")
    if not val:
        return ""
    if "://" not in val:
        val = "http://" + val
    parsed = urlparse(val)
    if not parsed.hostname:
        return ""
    scheme = parsed.scheme or "http"
    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = parsed.port
    if port is None and scheme == "http":
        port = 11434
    netloc = f"{host}:{port}" if port is not None else host
    path = parsed.path.rstrip("/")
    return f"{scheme}://{netloc}{path}"


class Settings:
    @property
    def port(self) -> int:
        return int(os.environ.get("PORT", "8080"))

    @property
    def host(self) -> str:
        return os.environ.get("HOST", "0.0.0.0")

    @property
    def data_dir(self) -> Path:
        p = Path(os.environ.get("DATA_DIR", str(ROOT_DIR / "data")))
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_path(self) -> Path:
        return self.data_dir / "lanboard.db"

    @property
    def public_url(self) -> str:
        return os.environ.get("PUBLIC_URL", "").strip().rstrip("/")

    @property
    def admin_pin(self) -> str:
        return os.environ.get("ADMIN_PIN", "1337").strip()

    @property
    def admin_only_tag(self) -> str:
        # Optional: set to your exact gamer tag (e.g. PlayerOne) to lock /admin strictly to one account
        return os.environ.get("ADMIN_ONLY_TAG", "").strip()

    @property
    def bee_icon_password(self) -> str:
        # Special admin password required to select the restricted 🐝 Bee player icon
        return os.environ.get("BEE_ICON_PASSWORD", "atlas").strip()

    @property
    def checkpoint_max_unpinned(self) -> int:
        return max(5, int(os.environ.get("CHECKPOINT_MAX", "40")))

    @property
    def legacy_state_path(self) -> str:
        return os.environ.get("LEGACY_STATE_PATH", "").strip()

    @property
    def ollama_host(self) -> str:
        raw = os.environ.get("OLLAMA_HOST", "").strip()
        if raw:
            return raw
        base = os.environ.get("LLM_BASE_URL", "").strip()
        return base

    @property
    def llm_provider(self) -> str:
        explicit = os.environ.get("LLM_PROVIDER", "").strip().lower()
        if explicit:
            return explicit
        if os.environ.get("OLLAMA_HOST", "").strip():
            return "ollama"
        return "builtin"

    @property
    def llm_base_url(self) -> str:
        raw = os.environ.get("OLLAMA_HOST", "").strip() or os.environ.get("LLM_BASE_URL", "").strip()
        if raw:
            return normalize_ollama_url(raw) or raw.rstrip("/")
        return "http://localhost:11434"

    @property
    def llm_model(self) -> str:
        # Optional: leave empty to auto-pick the first available model on Ollama
        return os.environ.get("LLM_MODEL", "").strip()

    @property
    def llm_api_key(self) -> str:
        return os.environ.get("LLM_API_KEY", "").strip()

    @property
    def llm_timeout_secs(self) -> float:
        return float(os.environ.get("LLM_TIMEOUT_SECS", "25"))


settings = Settings()
