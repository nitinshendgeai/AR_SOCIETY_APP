from pydantic_settings import BaseSettings
from typing import List, Optional
from functools import lru_cache


class Settings(BaseSettings):
    # App
    APP_NAME: str = "AR Society ERP"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "development"
    DEBUG: bool = False

    # Database
    DATABASE_URL: str = "postgresql://user:password@localhost:5432/ar_society_db"
    # R11 remediation (Revision 18, Increment 2): when set, ordinary request/worker traffic connects as this lower-
    # privilege role (rbac_app_runtime / rbac_worker_runtime) instead of DATABASE_URL's identity. Unset by default,
    # so today's behaviour (everything connects as DATABASE_URL's user) is unchanged until this is deliberately
    # configured per Railway service. See docs/RAILWAY_SETUP.md for the cutover steps.
    APP_DATABASE_URL: Optional[str] = None

    # JWT
    SECRET_KEY: str = "change-me-in-production-use-strong-random-key"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # CORS
    ALLOWED_ORIGINS: List[str] = ["*"]

    # Push notifications (Firebase Cloud Messaging). The service account's
    # JSON key, pasted whole; push is off while it's empty.
    FIREBASE_SERVICE_ACCOUNT_JSON: str = ""
    # Where a tapped web notification opens (the Flutter web app).
    WEB_APP_URL: str = "https://society.duxos.in"

    # Superadmin seed
    SUPERADMIN_EMAIL: Optional[str] = None
    SUPERADMIN_PASSWORD: Optional[str] = None

    # Runs the automatic tasks (reminders, alerts) in the background. Off in tests.
    SCHEDULER_ENABLED: bool = True

    # Transactional email (SMTP). While SMTP_HOST is empty, email is off
    # and every EmailService call is a no-op.
    # Authenticated SMTP needs SMTP_USE_TLS=true: STARTTLS (normally port 587)
    # with the server's certificate and the SMTP_HOST name verified. With
    # SMTP_USERNAME set and TLS off, nothing is sent. Username and password must
    # be ASCII. TLS off without a username sends unencrypted.
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_USE_TLS: bool = True

    # Encrypts the mail passwords societies save for emailing bills (app.core.secret_box): a Fernet key, separate from
    # SECRET_KEY. While empty, no society password can be saved or read. Changing or losing it means re-entering them.
    EMAIL_CREDENTIALS_KEY: str = ""

    # Notified when a society self-registers (registration details and the
    # default users + temporary passwords created for it).
    ADMIN_NOTIFICATION_EMAIL: str = "admin@duxos.in"

    # Help assistant (docs-grounded, read-only). "disabled" answers from the manuals alone; "mock" is a deterministic
    # test provider. No live provider is wired in yet and no provider credential is read anywhere.
    ASSISTANT_ENABLED: bool = True
    ASSISTANT_PROVIDER: str = "disabled"
    ASSISTANT_PROVIDER_TIMEOUT_SECONDS: float = 15.0
    ASSISTANT_MAX_QUESTION_CHARS: int = 1000
    ASSISTANT_MAX_HISTORY_TURNS: int = 6
    ASSISTANT_MAX_HISTORY_CHARS: int = 600
    ASSISTANT_MAX_ANSWER_CHARS: int = 3000
    ASSISTANT_RATE_LIMIT_PER_MINUTE: int = 20

    # Accounts Agent conversational assistant (OpenAI). Server-side only: the key is read here and nowhere else, never
    # returned by an API, logged or sent to the app. Off unless ACCOUNTS_AGENT_AI_ENABLED is true AND a key is set; the
    # deterministic Accounts Agent never depends on it. The model is a setting, not code.
    ACCOUNTS_AGENT_AI_ENABLED: bool = False
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-5.4-mini"
    OPENAI_TIMEOUT_SECONDS: float = 30.0            # one request to the provider
    OPENAI_TOTAL_TIMEOUT_SECONDS: float = 60.0      # a whole answer (retries and tool rounds included)
    OPENAI_MAX_RETRIES: int = 2                     # extra attempts for transient failures only
    OPENAI_MAX_OUTPUT_TOKENS: int = 1200            # per provider request
    CHAT_MAX_TOOL_ROUNDS: int = 4
    CHAT_MAX_MESSAGE_CHARS: int = 2000              # one question
    CHAT_MAX_ANSWER_CHARS: int = 6000               # one answer kept and returned
    CHAT_HISTORY_MESSAGES: int = 8                  # recent turns sent to the model
    CHAT_HISTORY_CHARS: int = 6000                  # …and at most this many characters of them
    CHAT_MAX_MESSAGES_PER_CONVERSATION: int = 200
    CHAT_RATE_LIMIT_PER_MINUTE: int = 10
    # Token controls for the assistant (enforced on the server; the app only mirrors them). One QUESTION may use at most
    # 8,000 estimated input tokens, 2,000 output tokens added up over every provider request of that question (tool rounds
    # included) and 10,000 tokens in all; one CONVERSATION at most 30,000 tokens and 20 questions.
    CHAT_MAX_INPUT_TOKENS_PER_QUESTION: int = 8000
    CHAT_MAX_OUTPUT_TOKENS_PER_QUESTION: int = 2000
    CHAT_MAX_TOKENS_PER_QUESTION: int = 10000
    CHAT_MAX_TOKENS_PER_CONVERSATION: int = 30000
    CHAT_MAX_QUESTIONS_PER_CONVERSATION: int = 20
    CHAT_RESERVATION_SECONDS: int = 150             # a question's reserved tokens are released after this if it never finished

    class Config:
        env_file = ".env"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
