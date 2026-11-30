from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_PREFIX = "NANOLAYER_"


class NanolayerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX)

    cli_location: str = ""
    propagate_cli_location: str = "1"
    force_cli_installation: str = ""

    analytics_id: str = ""
    enable_analytics: bool = False

    verbose: str = ""


ENV_CLI_LOCATION = f"{ENV_PREFIX}CLI_LOCATION"

ENV_ENABLE_ANALYTICS = f"{ENV_PREFIX}ENABLE_ANALYTICS"
ENV_ANALYTICS_ID = f"{ENV_PREFIX}ANALYTICS_ID"

ENV_PROPAGATE_CLI_LOCATION = f"{ENV_PREFIX}PROPAGATE_CLI_LOCATION"
ENV_FORCE_CLI_INSTALLATION = f"{ENV_PREFIX}FORCE_CLI_INSTALLATION"
ENV_VERBOSE = f"{ENV_PREFIX}VERBOSE"