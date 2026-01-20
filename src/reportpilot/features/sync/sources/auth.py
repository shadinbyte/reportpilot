from collections.abc import Sequence
from pathlib import Path

from google.oauth2 import service_account

from reportpilot.core.errors import ConfigError

# Read-only scopes: the tool can never change anything in Google
GSC_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
GA4_SCOPE = "https://www.googleapis.com/auth/analytics.readonly"


def load_credentials(path: Path | None, scopes: Sequence[str]) -> service_account.Credentials:
    if path is None:
        raise ConfigError("GOOGLE_APPLICATION_CREDENTIALS is not set")
    if not path.is_file():
        raise ConfigError(f"credentials file not found: {path}")
    try:
        # google-auth ships this classmethod without type hints, so annotate the result here
        credentials: service_account.Credentials = (
            service_account.Credentials.from_service_account_file(  # type: ignore[no-untyped-call]
                str(path), scopes=list(scopes)
            )
        )
    except (ValueError, KeyError) as exc:
        # The message names the problem, never the file content
        raise ConfigError("credentials file is not a valid service account key") from exc
    return credentials
