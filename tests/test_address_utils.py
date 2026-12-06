from services.address_utils import municipality_from_address as town


def test_barangay_town_province():
    assert town("Malingin, Daanbantayan, Cebu") == "Daanbantayan"
    assert town("Carbon, Bogo, Cebu") == "Bogo"


def test_short_and_noisy_addresses():
    assert town("Medellin, Cebu") == "Medellin"
    assert town("Medellin") == "Medellin"
    assert town("Brgy 1, Bantayan, Cebu, 6052, Philippines") == "Bantayan"


def test_blank():
    assert town("") == "" and town(None) == "" and town("nan") == ""
