"""Adds the keyed hash of each rider's national ID number.

Three steps because existing rows need a value before the column can be required:
add it nullable, compute it for every row, then make it required.
"""

from django.db import migrations, models

from config.encryption import blind_index


def fill_hashes(apps, schema_editor):
    RiderProfile = apps.get_model("accounts", "RiderProfile")
    for profile in RiderProfile.objects.all():
        # The historical model still decrypts: its field class is EncryptedTextField.
        profile.national_id_hash = blind_index(profile.national_id_number)
        profile.save(update_fields=["national_id_hash"])


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_riderprofile"),
    ]

    operations = [
        migrations.AddField(
            model_name="riderprofile",
            name="national_id_hash",
            field=models.CharField(editable=False, max_length=64, null=True, unique=True),
        ),
        # Reversing needs nothing: the column is dropped by undoing the AddField.
        migrations.RunPython(fill_hashes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="riderprofile",
            name="national_id_hash",
            field=models.CharField(editable=False, max_length=64, unique=True),
        ),
    ]
