import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token
from apps.audit.models import AuditLog
from apps.catalogue.models import Brand, Category, ConditionGrade, DeviceModel, PriceList

pytestmark = pytest.mark.django_db

LISTS = "/api/v1/admin/price-lists"


def client_for(user):
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    client.user = user
    return client


@pytest.fixture
def ops():
    user = User.objects.create_user("ops@example.com", "pw", name="Ops", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    return client_for(user)


@pytest.fixture
def minter():
    return client_for(User.objects.create_user("m@example.com", "pw", name="M", role="minter"))


@pytest.fixture
def catalogue():
    phones = Category.objects.create(name="Phone", kind="priced", icon="phone")
    chargers = Category.objects.create(name="Chargers", kind="bulk", icon="charger")
    a14 = DeviceModel.objects.create(
        brand=Brand.objects.create(name="Samsung"), category=phones, name="Galaxy A14"
    )
    works = ConditionGrade.objects.create(name="Powers on", description="Turns on.")
    return {"phones": phones, "chargers": chargers, "a14": a14, "works": works}


def sheet(catalogue, a14_price=1700, rate="34.00"):
    return {
        "entries": [
            {
                "device_model": catalogue["a14"].pk,
                "condition": catalogue["works"].pk,
                "amount_kes": a14_price,
            },
            {
                "category": catalogue["phones"].pk,
                "condition": catalogue["works"].pk,
                "amount_kes": 500,
            },
        ],
        "bulk_rates": [{"category": catalogue["chargers"].pk, "kes_per_kg": rate}],
    }


def published(ops, catalogue, **kwargs):
    draft = ops.post(LISTS).json()
    ops.put(f"{LISTS}/{draft['id']}/prices", sheet(catalogue, **kwargs), format="json")
    ops.post(f"{LISTS}/{draft['id']}/publish")
    return draft["id"]


def test_draft_prices_and_publish(ops, catalogue):
    draft = ops.post(LISTS)
    assert draft.status_code == 201
    assert draft.json()["status"] == "draft"
    assert draft.json()["version"] == 1
    pk = draft.json()["id"]

    prices = ops.put(f"{LISTS}/{pk}/prices", sheet(catalogue), format="json")
    assert prices.status_code == 200
    assert len(prices.json()["entries"]) == 2
    assert prices.json()["bulk_rates"] == [
        {"category": catalogue["chargers"].pk, "kes_per_kg": "34.00"}
    ]

    live = ops.post(f"{LISTS}/{pk}/publish")
    assert live.json()["status"] == "published"
    assert live.json()["published_at"]
    entry = AuditLog.objects.get(action="price_list.published")
    assert entry.after["version"] == 1
    assert len(entry.after["entries"]) == 2


def test_new_draft_copies_the_live_list_and_publishing_retires_it(ops, catalogue):
    first = published(ops, catalogue)

    draft = ops.post(LISTS).json()
    assert draft["version"] == 2
    assert len(draft["entries"]) == 2 and len(draft["bulk_rates"]) == 1

    ops.post(f"{LISTS}/{draft['id']}/publish")

    assert PriceList.objects.get(pk=first).status == "retired"
    assert PriceList.objects.get(pk=draft["id"]).status == "published"


def test_only_one_draft_at_a_time(ops):
    ops.post(LISTS)

    response = ops.post(LISTS)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "draft_exists"


def test_published_lists_cannot_change(ops, catalogue):
    pk = published(ops, catalogue)

    for response in (
        ops.patch(f"{LISTS}/{pk}", {"min_pickup_value_kes": 100}, format="json"),
        ops.put(f"{LISTS}/{pk}/prices", sheet(catalogue), format="json"),
        ops.post(f"{LISTS}/{pk}/publish"),
        ops.delete(f"{LISTS}/{pk}"),
    ):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "price_list_not_draft"


def test_draft_settings_are_audited(ops):
    pk = ops.post(LISTS).json()["id"]

    response = ops.patch(
        f"{LISTS}/{pk}",
        {"hub_weight_tolerance_pct": "7.5", "min_pickup_value_kes": 200},
        format="json",
    )

    assert response.json()["hub_weight_tolerance_pct"] == "7.5"
    entry = AuditLog.objects.get(action="price_list.updated")
    assert entry.after == {"hub_weight_tolerance_pct": "7.5", "min_pickup_value_kes": 200}


def test_discard_draft(ops):
    pk = ops.post(LISTS).json()["id"]

    assert ops.delete(f"{LISTS}/{pk}").status_code == 204
    assert not PriceList.objects.exists()
    assert ops.post(LISTS).status_code == 201


@pytest.mark.parametrize(
    "change",
    [
        lambda s, c: s["entries"].append(s["entries"][0]),  # priced twice
        lambda s, c: s["entries"][0].update(category=c["phones"].pk),  # model and category
        lambda s, c: s["entries"][1].update(category=c["chargers"].pk),  # bulk with a price
        lambda s, c: s["bulk_rates"][0].update(category=c["phones"].pk),  # priced with a rate
        lambda s, c: s["bulk_rates"].append(s["bulk_rates"][0]),  # two rates
        lambda s, c: s["bulk_rates"][0].update(kes_per_kg="-1"),
    ],
)
def test_invalid_price_sheets_are_refused(ops, catalogue, change):
    pk = ops.post(LISTS).json()["id"]
    body = sheet(catalogue)
    change(body, catalogue)

    response = ops.put(f"{LISTS}/{pk}/prices", body, format="json")

    assert response.status_code == 400
    assert PriceList.objects.get(pk=pk).entries.count() == 0


def test_catalogue_has_no_prices_before_a_list_is_published(minter, ops):
    ops.post(LISTS)  # a draft is not live

    assert minter.get("/api/v1/catalogue").json()["prices"] is None


def test_catalogue_shows_the_live_prices_for_active_entries(minter, ops, catalogue):
    published(ops, catalogue)
    catalogue["a14"].active = False
    catalogue["a14"].save()

    prices = minter.get("/api/v1/catalogue").json()["prices"]

    assert prices["version"] == 1
    assert prices["entries"] == [
        {
            "device_model": None,
            "category": catalogue["phones"].pk,
            "condition": catalogue["works"].pk,
            "amount_kes": 500,
        }
    ]
    assert prices["bulk_rates"] == [{"category": catalogue["chargers"].pk, "kes_per_kg": "34.00"}]
