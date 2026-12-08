"""Composition root of the API process: wires the Postgres adapters into the
services and the services into the HTTP app. The only place that sees both
``screener.api`` and ``screener.storage``."""
