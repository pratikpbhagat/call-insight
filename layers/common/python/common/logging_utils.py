"""Structured JSON logging so a support engineer can trace one call_id
through every stage of the pipeline via CloudWatch Logs Insights."""

import json
import logging
import sys


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "level": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
        }
        for key in ("call_id", "stage", "s3_bucket", "s3_key"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def get_logger(stage: str) -> logging.Logger:
    logger = logging.getLogger(stage)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def with_context(logger: logging.Logger, **context) -> logging.LoggerAdapter:
    return logging.LoggerAdapter(logger, context)
