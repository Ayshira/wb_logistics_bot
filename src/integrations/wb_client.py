from dataclasses import dataclass, field
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class AuthChallenge:
    session_token: str
    status: str  # "pending_captcha" | "pending_sms" | "pending_2fa" | "authenticated" | "cooldown"
    captcha_image_b64: str | None = None
    cooldown_seconds: int | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class WBCabinet:
    external_id: str
    title: str


@dataclass(frozen=True)
class AcceptanceWarehouse:
    """Склад WB для приёмки поставок (не склад продавца FBS)."""

    external_id: str
    name: str


@dataclass(frozen=True)
class DraftItem:
    barcode: str
    article: str
    quantity: int


@dataclass(frozen=True)
class SupplyDraft:
    external_id: str
    created_at_iso: str
    items: list[DraftItem] = field(default_factory=list)

    @property
    def total_items(self) -> int:
        return sum(item.quantity for item in self.items)


@dataclass(frozen=True)
class AcceptanceSlot:
    warehouse_id: str
    supply_type: str  # "box" | "monopallet" | "supersafe"
    slot_date: date
    coefficient: int  # 0 = бесплатно, 1..20 = коэффициент


@dataclass(frozen=True)
class BookedSupplyResult:
    supply_id: str
    warehouse_id: str
    slot_date: date
    coefficient: int


class WBError(Exception):
    """Базовая ошибка взаимодействия с WB."""


class CaptchaRequiredError(WBError):
    def __init__(self, session_token: str, captcha_image_b64: str):
        super().__init__("Captcha required")
        self.session_token = session_token
        self.captcha_image_b64 = captcha_image_b64


class CooldownActiveError(WBError):
    def __init__(self, retry_after_seconds: int):
        super().__init__(f"Cooldown active for {retry_after_seconds}s")
        self.retry_after_seconds = retry_after_seconds


class SessionExpiredError(WBError):
    """Сессия авторизации протухла или сброшена."""


class SlotUnavailableError(WBError):
    """Слот уже занят или не подходит под условия."""


class WarehouseRestrictionError(WBError):
    """Приёмка на склад запрещена или недоступен тип поставки/СЦ."""


class WBClientProtocol(Protocol):
    async def start_auth(self, phone: str) -> AuthChallenge: ...

    async def submit_captcha(self, session_token: str, captcha_text: str) -> AuthChallenge: ...

    async def submit_sms_code(self, session_token: str, code: str) -> AuthChallenge: ...

    async def submit_2fa_code(self, session_token: str, code: str) -> AuthChallenge: ...

    async def list_cabinets(self, session_token: str) -> list[WBCabinet]: ...

    async def list_acceptance_warehouses(
        self, session_token: str
    ) -> list[AcceptanceWarehouse]: ...

    async def list_drafts(self, session_token: str, cabinet_external_id: str) -> list[SupplyDraft]: ...

    async def get_acceptance_slots(
        self,
        session_token: str,
        warehouse_id: str,
        supply_type: str,
        date_from: date,
        date_to: date,
        transit_warehouse_id: str | None = None,
    ) -> list[AcceptanceSlot]: ...

    async def book_supply_from_draft(
        self,
        session_token: str,
        cabinet_external_id: str,
        draft_external_id: str,
        warehouse_id: str,
        supply_type: str,
        slot_date: date,
        max_coefficient: int,
        transit_warehouse_id: str | None = None,
    ) -> BookedSupplyResult: ...
