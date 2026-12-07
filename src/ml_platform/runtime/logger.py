"""
JSON logs on stdout, one object per line, for the API and the jobs. CloudWatch
Logs Insights reads their fields, including those passed as `extra`.
"""

import logging.config

from pythonjsonlogger.core import RESERVED_ATTRS


def configure_logging() -> None:
    """Call once at startup, before anything logs."""
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "json": {
                    "()": "pythonjsonlogger.json.JsonFormatter",
                    "fmt": "{levelname}{name}{message}{module}{lineno}",
                    "style": "{",
                    "rename_fields": {
                        "levelname": "level",
                        "name": "logger",
                        "lineno": "line",
                    },
                    "timestamp": True,
                    # uvicorn adds an ANSI-colored copy of some messages
                    "reserved_attrs": [*RESERVED_ATTRS, "color_message"],
                }
            },
            "handlers": {
                "stdout": {
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                    "formatter": "json",
                }
            },
            "root": {"level": "INFO", "handlers": ["stdout"]},
            "loggers": {
                # uvicorn and MLflow give these their own plain-text handlers
                "uvicorn": {"propagate": True},
                "uvicorn.access": {"propagate": True},
                "mlflow": {"propagate": True},
                "botocore": {"level": "WARNING"},
                "boto3": {"level": "WARNING"},
                "s3transfer": {"level": "WARNING"},
                "urllib3": {"level": "WARNING"},
            },
        }
    )
    logging.captureWarnings(True)
