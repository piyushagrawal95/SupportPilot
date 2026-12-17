from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ENV_PATH), extra="ignore")
    database_url: str
    stripe_secret_key: str
    stripe_webhook_secret: str
    internal_api_key: str
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    llm_model: str = "openai/gpt-oss-120b"
    judge_llm_base_url: str = "https://api.groq.com/openai/v1"
    judge_llm_api_key: str = ""
    judge_llm_model: str = "qwen/qwen3.8-27b"
    judge_monitoring_enabled: bool = False
    judge_sample_rate_pct: int = 0
    fallback_llm_base_url: str = ""
    fallback_llm_api_key: str = ""
    fallback_llm_model: str = ""
    openai_api_key: str = ""
    openrouter_api_key: str = ""
    email_provider: str = "log"
    email_from: str = ""
    email_from_name: str = "CloudNotes Support"
    maileroo_api_key: str = ""
    maileroo_base_url: str = "https://smtp.maileroo.com/api/v2"
    jwt_secret: str
    frontend_url: str = "http://localhost:5174"
    cloudnotes_frontend_url: str = "http://localhost:5173"
    cloudnotes_backend_url: str = "http://localhost:8000"
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    cors_origins: str = "http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173,http://127.0.0.1:5174,http://localhost:3000"
    allowed_llm_hosts: str = ""
    trusted_proxies: str = "127.0.0.1,::1"

def assert_stripe_test_key(key:str) -> None:
    # Refuse startup if Stripe secret key is not a TEST key
    if not key.startswith(("sk_test_","rk_test_")):
        raise RuntimeError(
            "STRIPE_SECRET_KEY must be a Stripe TEST key. Live keys are refused"
        )


settings=Settings()
assert_stripe_test_key(settings.stripe_secret_key)

