from pydantic_settings import BaseSettings


class AppSettings(BaseSettings):
    BIONIC_BASE_URL: str = "http://localhost:1235/v1/chat/completions"
    OPENROUTER_API_KEY: str = ""
    TELEGRAM_TOKEN: str = ""
    
    class Config:
        env_file = ".env"

settings = AppSettings()
