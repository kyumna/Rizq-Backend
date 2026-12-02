import secrets
import uuid
import warnings
from typing import Annotated, Any, Dict, Literal
import logging
import os

from pydantic import (
    AnyUrl,
    BeforeValidator,
    PostgresDsn,
    computed_field,
    model_validator,
)
from pydantic_core import MultiHostUrl
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing_extensions import Self


def parse_cors(v: Any) -> list[str] | str:
    if isinstance(v, str) and not v.startswith("["):
        return [i.strip() for i in v.split(",")]
    elif isinstance(v, list | str):
        return v
    raise ValueError(v)


def _normalize_database_url(raw: str) -> tuple[str, dict]:
    """
    Accept a standard libpq-style URL (what Supabase/Neon/Render give you) and
    turn it into an asyncpg-compatible SQLAlchemy URL plus connect_args.

    - postgres:// and postgresql:// -> postgresql+asyncpg://
    - ?sslmode=require / ?ssl=true  -> connect_args ssl="require" (asyncpg has no sslmode param)
    - ?channel_binding=... is dropped (asyncpg does not understand it)
    - Supabase pooler on port 6543 and Neon "-pooler" hosts (PgBouncer) -> statement_cache_size=0
    """
    from sqlalchemy.engine import make_url

    url = make_url(raw)
    if url.drivername in ("postgres", "postgresql"):
        url = url.set(drivername="postgresql+asyncpg")
    query = dict(url.query)
    mode = query.pop("sslmode", None) or query.pop("ssl", None)
    query.pop("sslmode", None)
    query.pop("ssl", None)
    query.pop("channel_binding", None)
    url = url.set(query=query)
    args: dict = {}
    host = url.host or ""
    hosted = host.endswith(("neon.tech", "supabase.com", "supabase.co"))
    if (mode and str(mode).lower() not in ("disable", "false", "0")) or hosted:
        args["ssl"] = "require"
    # PgBouncer / Supavisor transaction mode has no prepared statements. Any Supabase or Neon
    # host may be behind a pooler (whatever the port), so disable them everywhere; the cost
    # on a direct connection is negligible.
    if hosted or "-pooler" in host or "pooler" in host or url.port == 6543:
        args["statement_cache_size"] = 0
        args["prepared_statement_name_func"] = lambda: f"__asyncpg_{uuid.uuid4()}__"
        query["prepared_statement_cache_size"] = "0"
        url = url.set(query=query)
    return url.render_as_string(hide_password=False), args


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Use top level .env file (one level above ./backend/)
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )
    API_PREFIX: str = "/api"
    SECRET_KEY: str = secrets.token_urlsafe(32)
    ENVIRONMENT: Literal["local", "staging", "production"] = "local"

    BACKEND_CORS_ORIGINS: Annotated[
        list[AnyUrl] | str, BeforeValidator(parse_cors)
    ] = []

    @computed_field  # type: ignore[prop-decorator]
    @property
    def all_cors_origins(self) -> list[str]:
        return [str(origin).rstrip("/") for origin in self.BACKEND_CORS_ORIGINS]

    # Optional regex for extra allowed origins, e.g. Netlify deploy previews:
    # https://.*--rizq\\.netlify\\.app
    BACKEND_CORS_ORIGIN_REGEX: str = ""

    PROJECT_NAME: str = "Rizq"
    ENABLE_ADMIN_PANEL: bool = False

    # --- Demo accounts (one-click "Try the demo") ---
    DEMO_ENABLED: bool = True
    DEMO_TTL_HOURS: int = 24
    DEMO_RATE_LIMIT_PER_HOUR: int = 30

    # --- Zakat / nisab ---
    ZAKAT_RATE_PERCENT: float = 2.5
    HAWL_DAYS: int = 354  # one lunar year
    GOLD_NISAB_GRAMS: float = 87.48
    SILVER_NISAB_GRAMS: float = 612.36
    # Free, key-less price feeds. Used by the daily fetch_nisab_rates task.
    GOLD_PRICE_API_URL: str = "https://api.gold-api.com/price/XAU"
    SILVER_PRICE_API_URL: str = "https://api.gold-api.com/price/XAG"
    FX_API_URL: str = "https://open.er-api.com/v6/latest/USD"
    # Used only if the live feeds are unreachable AND nothing is cached yet.
    FALLBACK_GOLD_USD_PER_GRAM: float = 120.0
    FALLBACK_SILVER_USD_PER_GRAM: float = 1.5

    # --- JWT ---
    # ACCESS_TOKEN_EXPIRE_MINUTES: 7 days default (10080 mins)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080
    ALGORITHM: str = "HS256"

    # --- Redis (Celery broker + result backend + cache) ---
    # Leave EMPTY for serverless hosting (Vercel): the small amount of shared state the API
    # needs (token revocation, login throttling, price cache) then lives in a Postgres table.
    REDIS_URL: str = ""

    # --- Serverless mode (Vercel) ---
    # True = no connection pooling in the app (the Supabase pooler does the pooling).
    SERVERLESS: bool = bool(os.environ.get("VERCEL"))  # Vercel sets VERCEL=1
    # Shared secret that lets a scheduler (GitHub Actions) call POST /api/v1/internal/jobs/{name}.
    # Empty disables those endpoints.
    CRON_SECRET: str = ""
    # A reminder is sent in the first scheduler run within this many minutes after the user's
    # reminder_time (GitHub Actions cannot hit an exact minute). It is sent at most once a day.
    REMINDER_WINDOW_MINUTES: int = 90

    # --- Web Push / VAPID ---
    # Generate keys once with: python -c "from py_vapid import Vapid; v=Vapid(); v.generate_keys()"
    VAPID_PRIVATE_KEY: str = ""
    VAPID_PUBLIC_KEY: str = ""
    VAPID_CLAIMS_EMAIL: str = "admin@rizq.app"

    # Full connection URL (Supabase/Render style). Takes priority over POSTGRES_* when set.
    DATABASE_URL: str = ""
    POSTGRES_SSL: bool = False
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5

    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "postgres"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def SQLALCHEMY_DATABASE_URI(self) -> PostgresDsn:
        if self.DATABASE_URL:
            return MultiHostUrl(_normalize_database_url(self.DATABASE_URL)[0])
        return MultiHostUrl.build(
            scheme="postgresql+asyncpg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_SERVER,
            port=self.POSTGRES_PORT,
            path=self.POSTGRES_DB,
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def db_connect_args(self) -> Dict[str, Any]:
        if self.DATABASE_URL:
            return _normalize_database_url(self.DATABASE_URL)[1]
        return {"ssl": "require"} if self.POSTGRES_SSL else {}

    ACS_SENDER_EMAIL: str | None = None
    ACS_CONNECTION_STRING: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def emails_enabled(self) -> bool:
        return bool(self.ACS_SENDER_EMAIL and self.ACS_CONNECTION_STRING)

    FIRST_SUPERUSER: str = "admin"
    FIRST_SUPERUSER_PASSWORD: str = "admin"
    
    SERVICE_BUS_SAS_KEY: str = ""
    SERVICE_BUS_SAS_POLICY: str = ""
    SERVICE_BUS_NAMESPACE: str = ""
    
    SENTRY_DSN: str = ""
    AZURE_APPCONFIG_CONNECTION_STRING: str = ""
    
    # Logging configuration
    LOG_REQUEST_BODY: bool = True
    LOG_RESPONSE_BODY: bool = True
    LOG_MAX_BODY_SIZE: int = 10000
    LOG_LEVEL: str = "INFO"


class AppConfigSettings:
    """
    A proxy class that wraps a Settings instance and attempts to get values
    from Azure App Configuration before falling back to the settings object.
    """
    _COMPUTED_PROPERTIES = [
        "SQLALCHEMY_DATABASE_URI",
        "db_connect_args",
        "all_cors_origins",
        "emails_enabled"
    ]
    
    def __init__(self, settings_instance: Settings):
        self._settings = settings_instance
        self._config_cache: Dict[str, Any] = {}
        self._app_config_client = None
        self._labels = []
        
        label = os.getenv("LABEL")
        
        if label:
            labels = [l.strip() for l in label.split(",")]
            self._labels.extend(labels)
        self._initialize_app_config()
    
    def _initialize_app_config(self):
        """Initialize Azure App Configuration client if connection string is available"""
        conn_string = self._settings.AZURE_APPCONFIG_CONNECTION_STRING
        if not conn_string:
            logging.info("Azure App Configuration connection string not provided, skipping initialization")
            return
            
        try:
            from azure.appconfiguration import AzureAppConfigurationClient
            self._app_config_client = AzureAppConfigurationClient.from_connection_string(conn_string)
            logging.info("Azure App Configuration client initialized successfully")
            
            # self._preload_settings()
        except ImportError:
            logging.warning("azure-appconfiguration package not installed, cannot use Azure App Configuration")
            self._app_config_client = None
        except Exception as ex:
            logging.error(f"Failed to initialize Azure App Configuration client: {ex}")
            self._app_config_client = None
    
    def _preload_settings(self):
        """Pre-load all settings from Azure App Config to avoid multiple API calls"""
        if not self._app_config_client:
            return
            
        try:
            logging.info("Pre-loading settings from Azure App Configuration")
            for label in self._labels:
                settings_list = self._app_config_client.list_configuration_settings(label_filter=label)
                for setting in settings_list:
                    key = setting.key
                    value = setting.value
                    if key not in self._config_cache:
                        self._config_cache[key] = self._convert_value(value, key)
            logging.info(f"Pre-loaded {len(self._config_cache)} settings from Azure App Configuration")
        except Exception as ex:
            logging.error(f"Error pre-loading settings: {ex}")
    
    def __getattribute__(self, name):
        """Special handling for computed properties"""
        if name.startswith('_') or name == 'get_setting':
            return super().__getattribute__(name)
            
        _computed = super().__getattribute__('_COMPUTED_PROPERTIES')
        if name in _computed:
 
            if name == "SQLALCHEMY_DATABASE_URI":
                if self.get_setting("DATABASE_URL"):
                    return MultiHostUrl(_normalize_database_url(self.get_setting("DATABASE_URL"))[0])
                return MultiHostUrl.build(
                    scheme="postgresql+asyncpg",
                    username=self.get_setting("POSTGRES_USER"),
                    password=self.get_setting("POSTGRES_PASSWORD"),
                    host=self.get_setting("POSTGRES_SERVER"),
                    port=self.get_setting("POSTGRES_PORT"),
                    path=self.get_setting("POSTGRES_DB"),
                )
            elif name == "db_connect_args":
                return self._settings.db_connect_args
            elif name == "all_cors_origins":
                cors_origins = self.get_setting("BACKEND_CORS_ORIGINS")
                return [str(origin).rstrip("/") for origin in cors_origins]
            elif name == "emails_enabled":
                return bool(self.get_setting("ACS_SENDER_EMAIL") and self.get_setting("ACS_CONNECTION_STRING"))
        
        try:
            return self.get_setting(name)
        except AttributeError:
            return self.__getattr__(name)
    
    def get_setting(self, name):
        """
        Get a setting value with priority order:
        1. From the cache
        2. From Azure App Configuration with specified labels
        3. From the Settings object (which gets values from env vars)
        """
        # First check if the value exists in our cache
        if name in self._config_cache:
            return self._config_cache[name]
            
        # Next check Azure App Config if client is available
        if self._app_config_client is not None:
            for label in self._labels:
                try:
                    setting = self._app_config_client.get_configuration_setting(
                        key=name, 
                        label=label
                    )
                    if setting and setting.value:
                        value = self._convert_value(setting.value, name) # this is optional
                        self._config_cache[name] = value
                        return value
                except Exception as ex:
                    continue
                
            logging.debug(f"Failed to retrieve config value '{name}' from Azure App Config with any label")
        
        # Fall back to the settings object (env variables)
        return getattr(self._settings, name)
    
    def __getattr__(self, name):
        """Fallback for attributes not found directly on this object"""
        return self.get_setting(name)
    
    def _convert_value(self, value: str, name: str) -> Any:
        """Convert string values from App Config to appropriate types based on settings field type"""
        # Get the type of the field from the settings class if possible
        try:
            field_info = self._settings.model_fields.get(name)
            if field_info:
                if field_info.annotation == bool:
                    return value.lower() in ('true', 't', '1', 'yes', 'y')
                elif field_info.annotation == int:
                    return int(value)
                elif field_info.annotation == float:
                    return float(value)
        except (AttributeError, ValueError):
            pass
        
        return value


_settings = Settings()

settings = AppConfigSettings(_settings)
