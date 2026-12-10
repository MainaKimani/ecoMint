import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token
from apps.audit.models import AuditLog
from apps.catalogue.models import Brand, Category, ConditionGrade, DeviceModel

pytestmark = pytest.mark.django_db

ADMIN = "/api/v1/admin/catalogue"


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
def phones():
    return Category.objects.create(name="Phone", kind="priced", icon="phone", has_storage=True)


@pytest.fixture
def chargers():
    return Category.objects.create(
        name="Chargers & cables",
        kind="bulk",
        icon="charger",
        weight_hint="A full shopping bag of chargers & cables is about 1–2 kg",
        quick_weights_g=[500, 1200, 2500],
    )


def test_create_category_is_audited(ops):
    response = ops.post(
        f"{ADMIN}/categories",
        {"name": "Microwaves", "kind": "bulk", "icon": "microwave", "quick_weights_g": [8000]},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["quick_weights_g"] == [8000]
    entry = AuditLog.objects.get(action="category.created")
    assert entry.actor == ops.user
    assert entry.after["name"] == "Microwaves"


def test_create_model_and_rename_it(ops, phones):
    samsung = Brand.objects.create(name="Samsung")
    created = ops.post(
        f"{ADMIN}/models",
        {"brand": samsung.pk, "category": phones.pk, "name": "Galaxy A14"},
        format="json",
    )
    assert created.status_code == 201
    model_id = created.json()["id"]

    response = ops.patch(f"{ADMIN}/models/{model_id}", {"name": "Galaxy A14 5G"}, format="json")

    assert response.json()["name"] == "Galaxy A14 5G"
    entry = AuditLog.objects.get(action="devicemodel.updated")
    assert (entry.before, entry.after) == ({"name": "Galaxy A14"}, {"name": "Galaxy A14 5G"})


def test_admin_lists_include_inactive_entries(ops):
    Brand.objects.create(name="Tecno", active=False)
    Brand.objects.create(name="Apple")

    assert [b["name"] for b in ops.get(f"{ADMIN}/brands").json()] == ["Apple", "Tecno"]


def test_unknown_entry_is_not_found(ops):
    response = ops.get(f"{ADMIN}/conditions/999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_device_models_only_in_priced_categories(ops, chargers):
    brand = Brand.objects.create(name="Oraimo")

    response = ops.post(
        f"{ADMIN}/models",
        {"brand": brand.pk, "category": chargers.pk, "name": "Cable"},
        format="json",
    )

    assert response.status_code == 400
    assert "category" in response.json()["error"]["fields"]


def test_duplicate_model_name_within_a_brand_is_refused(ops, phones):
    brand = Brand.objects.create(name="Samsung")
    DeviceModel.objects.create(brand=brand, category=phones, name="Galaxy A14")

    response = ops.post(
        f"{ADMIN}/models",
        {"brand": brand.pk, "category": phones.pk, "name": "Galaxy A14"},
        format="json",
    )

    assert response.status_code == 400


def test_weight_guidance_is_only_for_bulk_categories(ops, phones):
    response = ops.patch(
        f"{ADMIN}/categories/{phones.pk}", {"quick_weights_g": [200]}, format="json"
    )

    assert response.status_code == 400
    assert "quick_weights_g" in response.json()["error"]["fields"]


def test_category_with_models_stays_priced(ops, phones):
    DeviceModel.objects.create(brand=Brand.objects.create(name="Apple"), category=phones, name="X")

    response = ops.patch(f"{ADMIN}/categories/{phones.pk}", {"kind": "bulk"}, format="json")

    assert response.status_code == 400
    assert "kind" in response.json()["error"]["fields"]


def test_catalogue_shows_only_active_entries(minter, phones, chargers):
    apple, nokia = Brand.objects.create(name="Apple"), Brand.objects.create(name="Nokia")
    DeviceModel.objects.create(brand=apple, category=phones, name="iPhone 11")
    DeviceModel.objects.create(brand=apple, category=phones, name="iPhone 6", active=False)
    nokia.active = False
    nokia.save()
    DeviceModel.objects.create(brand=nokia, category=phones, name="3310")  # brand inactive
    ConditionGrade.objects.create(name="Powers on", description="Turns on.", position=1)
    ConditionGrade.objects.create(name="Old grade", description="-", active=False)

    body = minter.get("/api/v1/catalogue").json()

    assert [c["name"] for c in body["categories"]] == ["Chargers & cables", "Phone"]
    assert body["categories"][0]["quick_weights_g"] == [500, 1200, 2500]
    assert [b["name"] for b in body["brands"]] == ["Apple"]
    assert [m["name"] for m in body["models"]] == ["iPhone 11"]
    assert [c["name"] for c in body["conditions"]] == ["Powers on"]
