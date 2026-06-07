"""
utils/logging.py
────────────────
Centralised logging configuration.

• Structured JSON logs to file  → machine-parseable, grep/jq-friendly
• Rich-formatted console logs   → developer-friendly colour output
• Single call to setup_logging() used from main.py at startup

Why structlog?
  structlog binds context (run_id, stage, domain) to every log line so you
  never lose the "who was executing when this error appeared" context.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import structlog
from rich.logging import RichHandler


def setup_logging(
    log_level: str = "INFO",
    log_file: Path | None = None,
) -> structlog.BoundLogger:
    """
    Configure structlog + stdlib logging.

    Parameters
    ----------
    log_level:
        One of DEBUG / INFO / WARNING / ERROR / CRITICAL.
    log_file:
        If provided, JSON logs are also written to this path.
    """
    level = getattr(logging, log_level.upper(), logging.INFO)

    # ── stdlib handler list ───────────────────────────────────────────────
    handlers: list[logging.Handler] = [
        RichHandler(
            level=level,
            rich_tracebacks=True,
            show_path=False,
            markup=True,
        )
    ]

    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(level)
        file_handler.setFormatter(
            logging.Formatter(
                '{"time":"%(asctime)s","level":"%(levelname)s","name":"%(name)s","msg":%(message)s}',
                datefmt="%Y-%m-%dT%H:%M:%S",
            )
        )
        handlers.append(file_handler)

    logging.basicConfig(
        level=level,
        handlers=handlers,
        force=True,
    )

    # ── structlog processors chain ────────────────────────────────────────
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    return structlog.get_logger()


def get_logger(name: str | None = None) -> structlog.BoundLogger:
    """Return a bound logger; bind name so it shows up in every log line."""
    logger = structlog.get_logger()
    if name:
        logger = logger.bind(logger=name)
    return logger
