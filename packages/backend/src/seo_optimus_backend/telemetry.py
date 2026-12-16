"""Manual OTel only: allowlisted metadata, no auto URL/body/exception capture.

Local JSON log exporter and bounded span ring; no public diagnostics endpoint,
remote exporter, ambient OTEL resource/env detector or tenant metric labels.
"""

import atexit
import json
import logging
import sys
from collections import deque
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from time import monotonic
from types import MappingProxyType
from typing import Never
from uuid import UUID

from opentelemetry import trace
from opentelemetry.sdk._logs import LoggerProvider, ReadableLogRecord
from opentelemetry.sdk._logs.export import (
    LogRecordExporter,
    LogRecordExportResult,
    SimpleLogRecordProcessor,
)
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    InMemoryMetricReader,
    MetricExporter,
    MetricExportResult,
    MetricsData,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import Status, StatusCode

_context: ContextVar[Mapping[str, str]] = ContextVar(
    "seo_scope", default=MappingProxyType({})
)
IDS = frozenset(
    {"request_id", "workspace_id", "project_id", "actor_id", "job_id", "resource_id"}
)
AUDIT_ACTIONS = frozenset(
    {
        "gsc.connected",
        "gsc.selected",
        "gsc.oauth.pending",
        "gsc.oauth.key_verified",
        "gsc.oauth.quarantined",
        "gsc.oauth.authorized",
        "gsc.oauth.property_selected",
        "gsc.oauth.revoked",
        "gsc.oauth.reconciled",
        "gsc.disconnected",
        "gsc.fixture.inspection_reserved",
        "gsc.inspection_reserved",
        "workspace.created",
        "workspace.updated",
        "workspace.disabled",
        "workspace.budget_updated",
        "project.created",
        "project.updated",
        "project.deleted",
        "project.budget_updated",
        "membership.updated",
        "project_member.added",
        "project_member.removed",
        "domain.created",
        "domain.updated",
        "domain.deleted",
        "domain.verified",
        "domain.proof_not_found",
        "market.created",
        "market.updated",
        "market.deleted",
        "schedule.created",
        "schedule.updated",
    }
)


class Operation(StrEnum):
    HTTP = "http.request"
    JOB = "job.batch"
    AUDIT = "audit.intent"
    STORAGE = "storage.operation"


@contextmanager
def correlation(**ids: UUID) -> Iterator[None]:
    values = {key: value for key, value in _context.get().items() if key == "job_id"}
    values.update(
        {
            key: str(value)
            for key, value in ids.items()
            if key in IDS and isinstance(value, UUID)
        }
    )
    token = _context.set(values)
    try:
        yield
    finally:
        _context.reset(token)


def verified_scope(
    workspace: UUID, project: UUID | None, actor: UUID | None = None
) -> None:
    if not _context.get():
        return
    values = {**_context.get(), "workspace_id": str(workspace)}
    if actor is not None:
        values["actor_id"] = str(actor)
    if project is None:
        values.pop("project_id", None)
    else:
        values["project_id"] = str(project)
    _context.set(values)
    # OTel attributes cannot be deleted. Explicitly clear an earlier project when
    # a verified workspace-only operation replaces it in the same request.
    trace.get_current_span().set_attributes(
        {**values, "project_id": str(project) if project else ""}
    )


class SafeLogs(LogRecordExporter):
    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        for readable in batch:
            record = readable.log_record
            attrs = dict(record.attributes or {})
            # Exporter is a second boundary; ignore body/exceptions/unknown attrs.
            row: dict[str, str | int] = {
                "event": "seo.operation",
                "trace_id": f"{record.trace_id:032x}",
            }
            for key in IDS:
                value = attrs.get(key)
                if isinstance(value, str):
                    try:
                        row[key] = str(UUID(value))
                    except ValueError:
                        pass
            if attrs.get("operation") in set(Operation):
                row["operation"] = str(attrs["operation"])
            if attrs.get("outcome") in ("ok", "error", "attempted"):
                row["outcome"] = str(attrs["outcome"])
            logging.getLogger("seo.telemetry").info(json.dumps(row, sort_keys=True))
        return LogRecordExportResult.SUCCESS

    def shutdown(self, timeout_millis: float = 30000, **_kwargs: Never) -> None:
        pass

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


class SpanRing(SpanExporter):
    def __init__(self) -> None:
        self.items: deque[ReadableSpan] = deque(maxlen=256)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        self.items.extend(spans)
        for span in spans:
            context = span.get_span_context()
            if context is None:
                continue
            row: dict[str, str | int] = {
                "event": "seo.span",
                "operation": span.name
                if span.name in set(Operation)
                else "unclassified",
                "trace_id": f"{context.trace_id:032x}",
            }
            for key in IDS:
                value = (span.attributes or {}).get(key)
                if isinstance(value, str):
                    try:
                        row[key] = str(UUID(value))
                    except ValueError:
                        pass
            logging.getLogger("seo.telemetry").info(json.dumps(row, sort_keys=True))
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        self.items.clear()


class SafeMetrics(MetricExporter):
    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10000, **_kwargs: Never
    ) -> MetricExportResult:
        try:
            logging.getLogger("seo.telemetry").info(metrics_data.to_json(indent=None))
            return MetricExportResult.SUCCESS
        except Exception:
            return MetricExportResult.FAILURE

    def shutdown(self, timeout_millis: float = 30000, **_kwargs: Never) -> None:
        pass

    def force_flush(self, timeout_millis: float = 10000) -> bool:
        return True


@dataclass
class Observation:
    failed: bool = False


class Telemetry:
    def __init__(self) -> None:
        resource = Resource(
            {"service.name": "seo-optimus", "deployment.environment.name": "local"}
        )
        self.spans = SpanRing()
        self.traces = TracerProvider(resource=resource, shutdown_on_exit=False)
        self.traces.add_span_processor(SimpleSpanProcessor(self.spans))
        self.tracer = self.traces.get_tracer("seo-optimus")
        self.reader = InMemoryMetricReader()
        self.console_reader = PeriodicExportingMetricReader(
            SafeMetrics(), export_interval_millis=60000
        )
        self.meters = MeterProvider(
            resource=resource,
            metric_readers=[self.reader, self.console_reader],
            shutdown_on_exit=False,
            views=[
                View(
                    instrument_name="seo.operation.duration",
                    aggregation=ExplicitBucketHistogramAggregation(
                        boundaries=[0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30]
                    ),
                )
            ],
        )
        meter = self.meters.get_meter("seo-optimus")
        self.count = meter.create_counter("seo.operations", unit="{operation}")
        self.duration = meter.create_histogram("seo.operation.duration", unit="s")
        self.http_status = meter.create_counter("seo.http.responses", unit="{response}")
        self.logs = LoggerProvider(resource=resource, shutdown_on_exit=False)
        self.logs.add_log_record_processor(SimpleLogRecordProcessor(SafeLogs()))
        self.logger = self.logs.get_logger("seo-optimus")
        sink = logging.getLogger("seo.telemetry")
        sink.setLevel(logging.INFO)
        if not sink.handlers:
            sink.addHandler(logging.StreamHandler(sys.__stderr__))

    def event(self, operation: Operation, outcome: str) -> None:
        if outcome not in ("ok", "error", "attempted"):
            return
        self.logger.emit(
            body="seo.operation",
            attributes={
                **_context.get(),
                "operation": operation.value,
                "outcome": outcome,
            },
        )

    def http_result(self, status: int) -> None:
        self.http_status.add(1, {"status_class": f"{status // 100}xx"})
        if status >= 500:
            trace.get_current_span().set_status(Status(StatusCode.ERROR))

    @contextmanager
    def observe(self, operation: Operation) -> Iterator[Observation]:
        started, outcome = monotonic(), "ok"
        observation = Observation()
        with self.tracer.start_as_current_span(
            operation.value,
            attributes=_context.get(),
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                yield observation
            except BaseException:
                outcome = "error"
                span.set_status(Status(StatusCode.ERROR))
                raise
            finally:
                if observation.failed:
                    outcome = "error"
                attrs = {"operation": operation.value, "outcome": outcome}
                self.count.add(1, attrs)
                self.duration.record(monotonic() - started, attrs)
                self.event(operation, outcome)

    def close(self) -> None:
        self.logs.shutdown()
        self.traces.shutdown()
        self.meters.shutdown()


@lru_cache(maxsize=1)
def telemetry() -> Telemetry:
    instance = Telemetry()
    atexit.register(instance.close)
    return instance
