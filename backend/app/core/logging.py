"""Application logging. Never pass patient text, contact endpoints or tokens to a logger."""

import logging


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
