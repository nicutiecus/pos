# Generated manually to match AccountingSettings.accounting_strict_mode.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0012_accountingsettings_default_bad_debt_expense_account_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='accountingsettings',
            name='accounting_strict_mode',
            field=models.BooleanField(
                default=False,
                help_text=(
                    'Block sales and write-offs when accounting is enabled but required '
                    'accounts or opening balances are missing.'
                ),
            ),
        ),
    ]
