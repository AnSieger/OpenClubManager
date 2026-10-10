from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('club', '0007_invoiceemail')]
    operations = [migrations.CreateModel(
        name='InstallationSetup',
        fields=[
            ('id', models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
            ('token_hash', models.CharField(blank=True, max_length=64)),
            ('email', models.EmailField(max_length=150)),
            ('club_name', models.CharField(max_length=160)),
            ('name', models.CharField(max_length=80)),
            ('expires', models.DateTimeField(null=True)),
            ('completed_at', models.DateTimeField(null=True)),
        ],
    )]
