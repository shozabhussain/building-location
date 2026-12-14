"""Request context shared by API and service flow logs."""

from contextvars import ContextVar


correlation_id = ContextVar("location_correlation_id", default="-")
