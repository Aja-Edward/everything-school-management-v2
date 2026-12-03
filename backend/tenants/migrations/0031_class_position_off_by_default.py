# Report cards now honour show_position_on_result. It was True for every
# school but never read, and Primary/JSS/SSS templates hid the class position
# for everyone. Start every school with it off; a school that wants it turns
# it on in Settings > Academic.

from django.db import migrations, models


def switch_off_for_every_school(apps, schema_editor):
    TenantSettings = apps.get_model("tenants", "TenantSettings")
    TenantSettings.objects.filter(show_position_on_result=True).update(show_position_on_result=False)


class Migration(migrations.Migration):

    dependencies = [
        ("tenants", "0030_tenantsettings_attendance_registers_per_day"),
    ]

    operations = [
        migrations.AlterField(
            model_name="tenantsettings",
            name="show_position_on_result",
            field=models.BooleanField(
                default=False,
                help_text="Print the overall class position on report cards",
            ),
        ),
        migrations.RunPython(switch_off_for_every_school, migrations.RunPython.noop),
    ]
