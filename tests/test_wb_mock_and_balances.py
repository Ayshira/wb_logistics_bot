from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date
import pytest

from domain.balance_service import (
    BalanceMutation,
    InsufficientBalanceError,
    ResourceType,
    consume_reserved_balance,
    release_reserved_balance,
    reserve_balance,
    topup_balance,
)
from integrations.mock_wb_client import MockWBClient
from integrations.wb_client import (
    AcceptanceWarehouse,
    AcceptanceSlot,
    CaptchaRequiredError,
    CooldownActiveError,
    DraftItem,
    SlotUnavailableError,
    SupplyDraft,
    WBCabinet,
)


@pytest.mark.asyncio
async def test_mock_auth_with_captcha_and_2fa():
    client = MockWBClient(
        require_captcha_on_start=True,
        require_2fa=True,
        cabinets_by_token={"tok_5678": [WBCabinet(external_id="cab_1", title="ИП Тест")]},
    )

    ch1 = await client.start_auth("+79991115678")
    assert ch1.status == "pending_captcha"

    with pytest.raises(CaptchaRequiredError):
        await client.submit_captcha(ch1.session_token, "wrong_code")

    ch2 = await client.submit_captcha(ch1.session_token, "Q4 yr m8")
    assert ch2.status == "pending_sms"

    ch3 = await client.submit_sms_code(ch2.session_token, "123456")
    assert ch3.status == "pending_2fa"

    ch4 = await client.submit_2fa_code(ch3.session_token, "654321")
    assert ch4.status == "authenticated"

    cabinets = await client.list_cabinets(ch4.session_token)
    assert len(cabinets) == 1
    assert cabinets[0].title == "ИП Тест"


@pytest.mark.asyncio
async def test_mock_lists_acceptance_warehouses_separately_from_cabinets():
    warehouse = AcceptanceWarehouse(external_id="507", name="Казань")
    client = MockWBClient(acceptance_warehouses=[warehouse])

    listed = await client.list_acceptance_warehouses("tok_active_1")

    assert listed == [warehouse]
    assert listed[0].external_id == "507"


@pytest.mark.asyncio
async def test_mock_captcha_cooldown_after_three_failures():
    client = MockWBClient(require_captcha_on_start=True)
    ch = await client.start_auth("+79990001122")

    for _ in range(2):
        with pytest.raises(CaptchaRequiredError):
            await client.submit_captcha(ch.session_token, "bad")

    with pytest.raises(CooldownActiveError) as exc_info:
        await client.submit_captcha(ch.session_token, "bad")

    assert exc_info.value.retry_after_seconds == 86400


@pytest.mark.asyncio
async def test_mock_booking_respects_max_coefficient_and_draft_not_mutated():
    draft = SupplyDraft(
        external_id="draft_100",
        created_at_iso="2026-11-20T10:00:00Z",
        items=[DraftItem(barcode="200100", article="ART-1", quantity=50)],
    )
    client = MockWBClient(
        drafts_by_cabinet={"cab_1": [draft]},
        slots=[
            AcceptanceSlot(
                warehouse_id="kazan",
                supply_type="box",
                slot_date=date(2026, 11, 25),
                coefficient=0,
            )
        ],
    )

    res = await client.book_supply_from_draft(
        session_token="tok_active_1",
        cabinet_external_id="cab_1",
        draft_external_id="draft_100",
        warehouse_id="kazan",
        supply_type="box",
        slot_date=date(2026, 11, 25),
        max_coefficient=5,
    )
    assert res.coefficient == 0
    assert res.supply_id.startswith("SUP-")

    drafts_after = await client.list_drafts("tok_active_1", "cab_1")
    assert drafts_after[0].total_items == 50

    # Вставлено вместо старого блока с max_coefficient=0 на слоте x0
    client_x3 = MockWBClient(
        drafts_by_cabinet={"cab_1": [draft]},
        slots=[
            AcceptanceSlot(
                warehouse_id="kazan",
                supply_type="box",
                slot_date=date(2026, 11, 26),
                coefficient=3,
            )
        ],
    )
    with pytest.raises(SlotUnavailableError):
        await client_x3.book_supply_from_draft(
            session_token="tok_active_1",
            cabinet_external_id="cab_1",
            draft_external_id="draft_100",
            warehouse_id="kazan",
            supply_type="box",
            slot_date=date(2026, 11, 26),
            max_coefficient=0,
        )

@dataclass
class _FakeConn:
    balances: dict[int, dict[str, int]] = field(default_factory=dict)
    ledger_keys: set[str] = field(default_factory=set)

    @asynccontextmanager
    async def transaction(self):
        balances_before = deepcopy(self.balances)
        ledger_before = set(self.ledger_keys)
        try:
            yield
        except Exception:
            self.balances = balances_before
            self.ledger_keys = ledger_before
            raise

    async def execute(self, query: str, *args):
        q = " ".join(query.split())
        if q.startswith("INSERT INTO balances"):
            uid = args[0]
            self.balances.setdefault(
                uid,
                {
                    "autobooking_available": 0,
                    "autobooking_reserved": 0,
                },
            )
        elif q.startswith("UPDATE balances"):
            uid, val = args[0], args[1]
            row = self.balances[uid]
            if "autobooking_available = $2, updated_at" in q:
                row["autobooking_available"] = val
            elif "autobooking_available = autobooking_available - $2" in q:
                row["autobooking_available"] -= val
                row["autobooking_reserved"] += val
            elif "autobooking_available = autobooking_available + $2" in q:
                row["autobooking_available"] += val
                row["autobooking_reserved"] -= val
            elif "autobooking_reserved = autobooking_reserved - $2" in q:
                row["autobooking_reserved"] -= val

    async def fetchrow(self, query: str, *args):
        uid = args[0]
        row = self.balances.get(uid)
        if row is None:
            return None
        return {"user_id": uid, **row}

    async def fetchval(self, query: str, *args):
        idem_key = args[-1]
        if idem_key in self.ledger_keys:
            return None
        self.ledger_keys.add(idem_key)
        return 1


@pytest.mark.asyncio
async def test_balance_lifecycle_and_idempotency():
    conn = _FakeConn()
    user_id = 42

    topup_mut = BalanceMutation(
        user_id=user_id,
        resource_type=ResourceType.AUTOBOOKING,
        amount=5,
        reference_type="payment",
        reference_id="pay_1",
        idempotency_key="idem_topup_1",
    )
    await topup_balance(conn, topup_mut)
    await topup_balance(conn, topup_mut)
    assert conn.balances[user_id]["autobooking_available"] == 5

    reserve_mutation = BalanceMutation(
        user_id=user_id,
        resource_type=ResourceType.AUTOBOOKING,
        amount=3,
        reference_type="autobooking_request",
        reference_id="req_1",
        idempotency_key="idem_res_1",
    )
    await reserve_balance(conn, reserve_mutation)
    await reserve_balance(conn, reserve_mutation)
    assert conn.balances[user_id]["autobooking_available"] == 2
    assert conn.balances[user_id]["autobooking_reserved"] == 3

    consume_mutation = BalanceMutation(
        user_id=user_id,
        resource_type=ResourceType.AUTOBOOKING,
        amount=1,
        reference_type="autobooking_request",
        reference_id="req_1",
        idempotency_key="idem_cons_1",
    )
    await consume_reserved_balance(conn, consume_mutation)
    await consume_reserved_balance(conn, consume_mutation)
    assert conn.balances[user_id]["autobooking_reserved"] == 2

    release_mutation = BalanceMutation(
        user_id=user_id,
        resource_type=ResourceType.AUTOBOOKING,
        amount=2,
        reference_type="autobooking_request",
        reference_id="req_1",
        idempotency_key="idem_rel_1",
    )
    await release_reserved_balance(conn, release_mutation)
    await release_reserved_balance(conn, release_mutation)
    assert conn.balances[user_id]["autobooking_available"] == 4
    assert conn.balances[user_id]["autobooking_reserved"] == 0

    with pytest.raises(InsufficientBalanceError):
        await reserve_balance(
            conn,
            BalanceMutation(
                user_id=user_id,
                resource_type=ResourceType.AUTOBOOKING,
                amount=10,
                reference_type="autobooking_request",
                reference_id="req_2",
                idempotency_key="idem_res_2",
            ),
        )
