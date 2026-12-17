from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ENV_PATH), extra="ignore")
    supabase_url: str
    supabase_anon_key: str
    supabase_jwt_secret: str = ""
    frontend_url: str = "http://localhost:5173"
    database_url: str
    stripe_secret_key: str
    stripe_price_id: str
    supportpilot_url: str = "http://localhost:8001"
    supportpilot_key: str = ""
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    llm_model: str = "openai/gpt-oss-120b"
    judge_llm_base_url: str = "https://api.groq.com/openai/v1"
    judge_llm_api_key: str = ""
    judge_llm_model: str = "qwen/qwen3.8-27b"
    judge_monitoring_enabled: bool = False
    judge_sample_rate_pct: int = 0
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"
    db_pool_min_size: int = 1
    db_pool_max_size: int = 8
    db_pool_timeout: float = 10.0

def assert_stripe_test_key(key: str) -> None:
    """Brief rule: Stripe TEST keys only; refuse startup on live or invalid keys."""
    if not key.startswith(("sk_test_", "rk_test_")):
        raise RuntimeError(
            "STRIPE_SECRET_KEY must be a Stripe TEST key (sk_test_... or rk_test_...). "
            "Live keys are refused."
        )
settings = Settings()
assert_stripe_test_key(settings.stripe_secret_key)
