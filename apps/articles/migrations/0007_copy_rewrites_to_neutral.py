from django.db import migrations


def copy_rewrites_to_neutral(apps, schema_editor):
    Article = apps.get_model('articles', 'Article')
    qs = Article.objects.exclude(title_rewritten='', content_rewritten='')
    for a in qs.iterator(chunk_size=200):
        Article.objects.filter(pk=a.pk).update(
            title_rewritten_neutral=a.title_rewritten or '',
            content_rewritten_neutral=a.content_rewritten or '',
        )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ('articles', '0006_article_content_rewritten_center_and_more'),
    ]
    operations = [
        migrations.RunPython(copy_rewrites_to_neutral, noop_reverse),
    ]
