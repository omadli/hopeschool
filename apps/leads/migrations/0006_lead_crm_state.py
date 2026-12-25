from django.db import migrations, models

CHOICES = [
    ("wait", "Kutmoqda"),
    ("sent", "CRM'da"),
    ("bad", "CRM qabul qilmadi"),
    ("old", "Ulanishdan oldingi"),
]


class Migration(migrations.Migration):

    dependencies = [
        ("leads", "0005_seed_lead_sources"),
    ]

    operations = [
        # Rows that exist before the CRM was connected must not be sent.
        migrations.AddField(
            model_name="lead",
            name="crm_state",
            field=models.CharField(
                choices=CHOICES, db_index=True, default="old", editable=False,
                max_length=10, verbose_name="CRM",
            ),
        ),
        migrations.AlterField(
            model_name="lead",
            name="crm_state",
            field=models.CharField(
                choices=CHOICES, db_default="wait", db_index=True, default="wait",
                editable=False, max_length=10, verbose_name="CRM",
            ),
        ),
    ]
