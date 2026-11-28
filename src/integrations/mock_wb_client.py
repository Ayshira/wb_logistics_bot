from dataclasses import dataclass, field
from datetime import date

from integrations.wb_client import (
    AcceptanceWarehouse,
    AcceptanceSlot,
    AuthChallenge,
    BookedSupplyResult,
    CaptchaRequiredError,
    CooldownActiveError,
    SessionExpiredError,
    SlotUnavailableError,
    SupplyDraft,
    WBCabinet,
    WarehouseRestrictionError,
)


@dataclass
class MockWBClient:
    valid_tokens: set[str] = field(default_factory=lambda: {"tok_active_1"})
    cabinets_by_token: dict[str, list[WBCabinet]] = field(default_factory=dict)
    acceptance_warehouses: list[AcceptanceWarehouse] = field(default_factory=list)
    drafts_by_cabinet: dict[str, list[SupplyDraft]] = field(default_factory=dict)
    slots: list[AcceptanceSlot] = field(default_factory=list)

    require_captcha_on_start: bool = False
    expected_captcha: str = "q4yrm8"
    failed_captcha_attempts: int = 0
    cooldown_seconds_on_captcha_fail: int = 86400
    require_2fa: bool = False
    blocked_warehouses: set[str] = field(default_factory=set)
    fail_next_booking_with_conflict: bool = False

    _pending_phones: dict[str, str] = field(default_factory=dict)
    _booked_counter: int = 0

    def _ensure_token(self, session_token: str) -> None:
        if session_token not in self.valid_tokens:
            raise SessionExpiredError("Invalid or expired WB session")

    async def start_auth(self, phone: str) -> AuthChallenge:
        token = f"tok_{phone[-4:]}"
        self._pending_phones[token] = phone
        if self.require_captcha_on_start:
            return AuthChallenge(
                session_token=token,
                status="pending_captcha",
                captcha_image_b64="iVBORw0KGgoAAAANSUhEUg==",
            )
        return AuthChallenge(session_token=token, status="pending_sms")

    async def submit_captcha(self, session_token: str, captcha_text: str) -> AuthChallenge:
        normalized = captcha_text.strip().lower().replace(" ", "")
        if normalized != self.expected_captcha:
            self.failed_captcha_attempts += 1
            if self.failed_captcha_attempts >= 3:
                raise CooldownActiveError(self.cooldown_seconds_on_captcha_fail)
            raise CaptchaRequiredError(
                session_token=session_token,
                captcha_image_b64="iVBORw0KGgoAAAANSUhEUg==",
            )
        self.failed_captcha_attempts = 0
        return AuthChallenge(session_token=session_token, status="pending_sms")

    async def submit_sms_code(self, session_token: str, code: str) -> AuthChallenge:
        if code.strip() != "123456":
            return AuthChallenge(
                session_token=session_token,
                status="pending_sms",
                error_message="Неверный код из СМС",
            )
        if self.require_2fa:
            return AuthChallenge(session_token=session_token, status="pending_2fa")
        self.valid_tokens.add(session_token)
        return AuthChallenge(session_token=session_token, status="authenticated")

    async def submit_2fa_code(self, session_token: str, code: str) -> AuthChallenge:
        if code.strip() != "654321":
            return AuthChallenge(
                session_token=session_token,
                status="pending_2fa",
                error_message="Неверный код с почты",
            )
        self.valid_tokens.add(session_token)
        return AuthChallenge(session_token=session_token, status="authenticated")

    async def list_cabinets(self, session_token: str) -> list[WBCabinet]:
        self._ensure_token(session_token)
        return list(self.cabinets_by_token.get(session_token, []))

    async def list_acceptance_warehouses(
        self, session_token: str
    ) -> list[AcceptanceWarehouse]:
        self._ensure_token(session_token)
        return list(self.acceptance_warehouses)

    async def list_drafts(self, session_token: str, cabinet_external_id: str) -> list[SupplyDraft]:
        self._ensure_token(session_token)
        return list(self.drafts_by_cabinet.get(cabinet_external_id, []))

    async def get_acceptance_slots(
        self,
        session_token: str,
        warehouse_id: str,
        supply_type: str,
        date_from: date,
        date_to: date,
        transit_warehouse_id: str | None = None,
    ) -> list[AcceptanceSlot]:
        self._ensure_token(session_token)
        if warehouse_id in self.blocked_warehouses:
            raise WarehouseRestrictionError(f"Warehouse {warehouse_id} is restricted")
        return [
            s
            for s in self.slots
            if s.warehouse_id == warehouse_id
            and s.supply_type == supply_type
            and date_from <= s.slot_date <= date_to
        ]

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
    ) -> BookedSupplyResult:
        self._ensure_token(session_token)
        if warehouse_id in self.blocked_warehouses:
            raise WarehouseRestrictionError(f"Warehouse {warehouse_id} is restricted")
        if self.fail_next_booking_with_conflict:
            self.fail_next_booking_with_conflict = False
            raise SlotUnavailableError("Slot already taken")

        matched = next(
            (
                s
                for s in self.slots
                if s.warehouse_id == warehouse_id
                and s.supply_type == supply_type
                and s.slot_date == slot_date
                and s.coefficient <= max_coefficient
            ),
            None,
        )
        if matched is None:
            raise SlotUnavailableError("No matching slot or coefficient exceeds limit")

        self._booked_counter += 1
        return BookedSupplyResult(
            supply_id=f"SUP-{self._booked_counter}",
            warehouse_id=warehouse_id,
            slot_date=slot_date,
            coefficient=matched.coefficient,
        )
