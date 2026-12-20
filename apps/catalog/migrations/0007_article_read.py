from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('catalog', '0006_blue_dashboard'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name='ArticleRead', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('read_at', models.DateTimeField(auto_now_add=True)),
        ('article', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='catalog.article')),
        ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
    ], options={'constraints':[models.UniqueConstraint(fields=('owner','article'), name='one_article_read_per_owner')]})]
