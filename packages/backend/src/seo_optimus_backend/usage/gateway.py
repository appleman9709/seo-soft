"""Closed capability registry and an explicitly synthetic async adapter.

The fixture's external receipt is committed in a separate transaction. Tests can
therefore reproduce acceptance followed by a lost gateway receipt/crashed worker.
No HTTP, real prices, real models, credentials or arbitrary actions are accepted.
"""

from dataclasses import dataclass
from decimal import Decimal
from importlib.resources import files
from typing import Protocol
from uuid import UUID

from sqlalchemy import Engine, select

from seo_optimus_backend.config import load_settings
from seo_optimus_backend.identity.repository import AccessError, worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.usage.contracts import (
    CapabilityOut,
    ProviderRequest,
    RateCard,
    Receipt,
    ReceiptState,
    Scenario,
)
from seo_optimus_backend.usage.models import FixtureReceipt


@dataclass(frozen=True)
class CallContext:
    engine: Engine
    actor: UUID
    project: UUID
    reference: UUID


class Adapter(Protocol):
    async def submit(
        self, context: CallContext, request: ProviderRequest, rate: RateCard
    ) -> Receipt: ...
    async def reconcile(self, context: CallContext) -> Receipt: ...
    async def health(self) -> bool: ...
    async def refresh_credentials(self, context: CallContext) -> bool: ...


class FixtureAdapter:
    async def refresh_credentials(self, context: CallContext) -> bool:
        return True  # Synthetic expiry only; no credentials or network.

    async def health(self) -> bool:
        return True

    async def submit(
        self, context: CallContext, request: ProviderRequest, rate: RateCard
    ) -> Receipt:
        with worker_repository(
            context.engine,
            actor_id=context.actor,
            project_id=context.project,
            permission=Permission.EDIT,
            request_id=context.reference,
        ) as repo:
            project = repo.project(context.project, Permission.EDIT)
            row = repo.session.scalar(
                select(FixtureReceipt).where(
                    FixtureReceipt.client_reference == context.reference
                )
            )
            if row is None:
                row = FixtureReceipt(
                    workspace_id=project.workspace_id,
                    project_id=project.id,
                    client_reference=context.reference,
                    attempts=0,
                    observation={},
                )
                repo.session.add(row)
            elif row.observation.get("state") != ReceiptState.REJECTED:
                return Receipt.model_validate(row.observation)
            row.attempts += 1
            if request.scenario == Scenario.FORBIDDEN:
                receipt = Receipt(
                    state=ReceiptState.REJECTED,
                    actual_usd=Decimal(0),
                    error_code="PROVIDER_FORBIDDEN",
                )
            elif row.attempts == 1 and request.scenario in {
                Scenario.RATE_LIMIT,
                Scenario.AUTH,
            }:
                receipt = Receipt(
                    state=ReceiptState.REJECTED,
                    actual_usd=Decimal(0),
                    error_code="PROVIDER_RATE_LIMIT"
                    if request.scenario == Scenario.RATE_LIMIT
                    else "CREDENTIAL_EXPIRED",
                    retry_after_seconds=1,
                )
            elif request.scenario == Scenario.UNKNOWN:
                receipt = Receipt(
                    state=ReceiptState.PENDING,
                    receipt_key=f"fixture:{context.reference.hex}",
                )
            else:
                processed = (
                    max(0, request.units - 1)
                    if request.scenario == Scenario.PARTIAL
                    else request.units
                )
                receipt = Receipt(
                    state=ReceiptState.PARTIAL
                    if processed < request.units
                    else ReceiptState.SUCCESS,
                    receipt_key=f"fixture:{context.reference.hex}",
                    processed=processed,
                    actual_usd=rate.unit_price_usd * processed,
                )
            row.observation = receipt.model_dump(mode="json")
        if request.scenario == Scenario.TIMEOUT:
            raise TimeoutError("SYNTHETIC_ACCEPTANCE_WITH_LOST_RECEIPT")
        if request.scenario == Scenario.MALFORMED:
            # Exercise boundary validation without ever trusting a malformed receipt.
            return Receipt.model_validate({"state": "invalid"})
        return receipt

    async def reconcile(self, context: CallContext) -> Receipt:
        with worker_repository(
            context.engine,
            actor_id=context.actor,
            project_id=context.project,
            permission=Permission.EDIT,
            request_id=context.reference,
        ) as repo:
            row = repo.session.scalar(
                select(FixtureReceipt).where(
                    FixtureReceipt.client_reference == context.reference
                )
            )
            # Absence is NOT proof of no acceptance. It cannot authorize resubmit.
            return (
                Receipt.model_validate(row.observation)
                if row
                else Receipt(state=ReceiptState.PENDING)
            )


class Registry:
    def __init__(
        self,
        *,
        enabled: bool = False,
        rate: RateCard | None = None,
        adapter: Adapter | None = None,
    ) -> None:
        self.enabled = enabled
        self.rate = rate or RateCard.model_validate_json(
            files("seo_optimus_backend.usage")
            .joinpath("fixture_rates.json")
            .read_text()
        )
        self.adapter = adapter or FixtureAdapter()

    def capabilities(self) -> list[CapabilityOut]:
        return [
            CapabilityOut(
                provider=self.rate.provider,
                model=self.rate.model,
                mode=self.rate.mode,
                enabled=self.enabled,
                capabilities=["check"],
                rate_version=self.rate.version,
                max_units=self.rate.max_units,
            )
        ]

    def quote(self, request: ProviderRequest) -> tuple[RateCard, Decimal]:
        if not self.enabled:
            raise AccessError("PROVIDER_DISABLED", 409)
        if request.model != self.rate.model or request.units > self.rate.max_units:
            raise AccessError("PROVIDER_CAPABILITY_UNAVAILABLE", 422)
        return self.rate, self.rate.unit_price_usd * request.units


def local_registry() -> Registry:
    return Registry(enabled=load_settings().mock_provider_enabled)
