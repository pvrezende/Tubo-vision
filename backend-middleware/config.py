from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "Backend Test API"
    debug: bool = False

    # API principal configuration
    api_base_url: str = "http://localhost:8000"

    # default serial configuration used at startup (can be overridden in .env)
    serial_port: str | None = None         # ex: "COM9" or "/dev/ttyUSB0"
    serial_baudrate: int = 115200
    serial_autoconnect: bool = False       # if true, try to open port on startup

    # aceitar/ignorar variáveis extras no .env (ex.: DB_* definidas no ambiente de composição)
    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


settings = Settings()
