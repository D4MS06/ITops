import pytest

from scripts.configure_jei_cartography import prepare_inventory


def inventory(tmp_path, *, gps="43.63, 7.13", duplicate=False):
    import csv
    source = tmp_path / "jei.csv"
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Nom", "Matricule au 09/11/2026", "Date Aquisition", "Coordonnées GPS", "Sens de la Tournée", "Statut au 20/11/2026", "Commentaire"])
        row = ["Journal test", "TEST-1", "42851", gps, "1", "Enlevé", "Historique conservé"]
        writer.writerow(row)
        if duplicate:
            writer.writerow(row)
    return source


def test_jei_adapter_uses_common_date_gps_and_list_validation(tmp_path):
    source = inventory(tmp_path)
    fields, records = prepare_inventory(source)
    assert len(fields) == 7
    assert sum(f["field_kind"] == "gps" for f in fields) == 1
    assert records[0]["values"]["gps_coordinates"] == "43.63, 7.13"
    assert records[0]["values"]["date_acquisition"] == "2017-04-26"
    assert records[0]["values"]["statut"] == "Enlevé"
    assert prepare_inventory(source)[1][0]["id"] == records[0]["id"]


@pytest.mark.parametrize("options", [{"gps": "91, 0"}, {"duplicate": True}])
def test_jei_adapter_refuses_invalid_positions_and_duplicate_references(tmp_path, options):
    with pytest.raises(ValueError):
        prepare_inventory(inventory(tmp_path, **options))
