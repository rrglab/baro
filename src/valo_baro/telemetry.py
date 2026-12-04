"""OpenTelemetry tracing for the BARO pipeline — Future AGI 'monitor' adoption.

Each of the six pipeline stages emits an OTel span carrying score, route and
digest attributes. OTel is an optional dependency (``[otel]`` extra); without it
the tracer degrades to a no-op so the pipeline keeps running fail-closed.

Export configuration is environment-driven:

- ``OTEL_EXPORTER_OTLP_ENDPOINT`` — when set (and the SDK/exporter are
  installed), ``configure()`` wires an OTLP/HTTP span exporter so spans leave
  the process. Unset endpoint = spans are created in-process but not exported.
- ``BARO_OTEL_SERVICE_NAME`` — service name for the tracer provider
  (default ``valo_baro``).
"""

from __future__ import annotations

import contextlib
import os
from typing import Any, Iterator, Mapping

try:
    from opentelemetry import trace as _otel_trace  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional dependency
    _otel_trace = None  # type: ignore[assignment]

try:
    from opentelemetry.sdk.trace import TracerProvider  # type: ignore[import-not-found]
    from opentelemetry.sdk.trace.export import (  # type: ignore[import-not-found]
        BatchSpanProcessor,
        SimpleSpanProcessor,
    )
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-not-found]
        OTLPSpanExporter,
    )
except ImportError:  # pragma: no cover - optional SDK/exporter
    TracerProvider = None  # type: ignore[assignment,misc]
    BatchSpanProcessor = None  # type: ignore[assignment,misc]
    SimpleSpanProcessor = None  # type: ignore[assignment,misc]
    OTLPSpanExporter = None  # type: ignore[assignment,misc]

_TRACER_PROVIDER_INSTALLED = False


def configure(
    endpoint: str | None = None,
    service_name: str = "valo_baro",
    *,
    export_batch: bool = True,
) -> "PipelineTracer":
    """Set up the tracer provider and, if an OTLP endpoint is configured, an
    exporter. Returns a ready ``PipelineTracer``.

    Fail-open-but-honest: without the SDK/exporter or an endpoint, the tracer
    is created in-process (spans exist) but nothing is exported — matching the
    no-op fallback when OTel is not installed at all.
    """
    global _TRACER_PROVIDER_INSTALLED
    endpoint = endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    service = service_name or os.environ.get("BARO_OTEL_SERVICE_NAME", "valo_baro")

    if _otel_trace is None:
        return PipelineTracer(None)

    if (
        not _TRACER_PROVIDER_INSTALLED
        and TracerProvider is not None
        and BatchSpanProcessor is not None
        and SimpleSpanProcessor is not None
    ):
        from opentelemetry.sdk.resources import (  # type: ignore[import-not-found]
            Resource,
        )
        from opentelemetry.semconv.resource import (  # type: ignore[import-not-found]
            ResourceAttributes,
        )

        provider = TracerProvider(
            resource=Resource.create({ResourceAttributes.SERVICE_NAME: service})
        )
        if endpoint and OTLPSpanExporter is not None:
            exporter = OTLPSpanExporter(endpoint=endpoint)
            processor = (
                BatchSpanProcessor(exporter)
                if export_batch
                else SimpleSpanProcessor(exporter)
            )
            provider.add_span_processor(processor)
        _otel_trace.set_tracer_provider(provider)
        _TRACER_PROVIDER_INSTALLED = True

    return PipelineTracer(_otel_trace.get_tracer(service))


class _NullSpan:
    """No-op span used when OpenTelemetry is unavailable."""

    def __enter__(self) -> "_NullSpan":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        return None

    def set_attribute(self, key: str, value: Any) -> None:
        return None


class PipelineTracer:
    """Thin wrapper around an OTel Tracer; no-op without the dependency."""

    def __init__(self, tracer: Any | None = None) -> None:
        self._tracer = tracer

    @property
    def enabled(self) -> bool:
        return self._tracer is not None

    @classmethod
    def auto(cls) -> "PipelineTracer":
        """Tracer that wires the OTLP exporter when one is configured via
        ``OTEL_EXPORTER_OTLP_ENDPOINT``; otherwise spans are created in-process
        (or the no-op fallback when OTel is absent)."""
        if _otel_trace is None:
            return cls(None)
        return configure()

    @contextlib.contextmanager
    def span(self, name: str, attributes: Mapping[str, Any] | None = None) -> Iterator[Any]:
        if self._tracer is None:
            yield _NullSpan()
            return
        with self._tracer.start_as_current_span(name) as span:
            if attributes:
                for key, value in attributes.items():
                    try:
                        span.set_attribute(key, value)
                    except TypeError:  # pragma: no cover - non-OTel value
                        pass
            yield span
