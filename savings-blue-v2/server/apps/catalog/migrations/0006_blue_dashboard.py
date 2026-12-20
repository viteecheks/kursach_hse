from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ('catalog', '0005_monitoring_status'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(name='SavingLabel', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=60)), ('bank', models.CharField(max_length=60)),
            ('contract', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='label', to='catalog.contract')),
        ]),
        migrations.CreateModel(name='Goal', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=60)), ('description', models.CharField(max_length=240)),
            ('target_kop', models.PositiveBigIntegerField()), ('saved_kop', models.PositiveBigIntegerField(default=0)),
            ('deadline', models.DateField(blank=True, null=True)), ('before_completion', models.JSONField(blank=True, null=True)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='savings_goals', to=settings.AUTH_USER_MODEL)),
        ], options={'ordering': ['created_at', 'pk']}),
        migrations.CreateModel(name='EventPreference', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('delivery', models.CharField(choices=[('each', 'Каждое событие'), ('digest', 'Сводка')], default='each', max_length=6)),
            ('gain', models.BooleanField(default=True)), ('rate', models.BooleanField(default=True)),
            ('due', models.BooleanField(default=True)), ('news', models.BooleanField(default=True)),
            ('owner', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='event_preference', to=settings.AUTH_USER_MODEL)),
        ]),
        migrations.CreateModel(name='Article', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('title', models.CharField(max_length=180)), ('summary', models.CharField(max_length=300)),
            ('body', models.TextField()), ('published_at', models.DateTimeField(default=django.utils.timezone.now)),
            ('published', models.BooleanField(default=False)),
        ], options={'ordering': ['-published_at', '-pk']}),
    ]
