from django.db import migrations, models


def copy_topic_to_topics(apps, schema_editor):
    """Carry the existing single-FK relationship into the new M2M before
    the FK is dropped. Idempotent."""
    Source = apps.get_model('sources', 'Source')
    for source in Source.objects.exclude(topic__isnull=True).iterator(chunk_size=200):
        source.topics.add(source.topic_id)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('sources', '0004_source_discovery_note'),
        ('topics', '0004_topic_categories_topic_taxonomy_refreshed_at'),
    ]

    operations = [
        # 1. Add the M2M field. Old `topic` FK is still present.
        migrations.AddField(
            model_name='source',
            name='topics',
            field=models.ManyToManyField(
                help_text='Topics this source feeds. The relevance pipeline picks the best-scoring topic per article at scrape time.',
                related_name='sources_v2',  # temporary to avoid clash with the FK's reverse name
                to='topics.topic',
            ),
        ),
        # 2. Copy each source's old single-FK topic into the new M2M.
        migrations.RunPython(copy_topic_to_topics, noop_reverse),
        # 3. Drop the old FK now that data is preserved.
        migrations.RemoveField(
            model_name='source',
            name='topic',
        ),
        # 4. Reclaim the canonical reverse-name `sources` on the M2M.
        migrations.AlterField(
            model_name='source',
            name='topics',
            field=models.ManyToManyField(
                help_text='Topics this source feeds. The relevance pipeline picks the best-scoring topic per article at scrape time.',
                related_name='sources',
                to='topics.topic',
            ),
        ),
        # 5. Now that URL is the de facto unique key, enforce it at the schema.
        migrations.AlterField(
            model_name='source',
            name='url',
            field=models.URLField(max_length=2048, unique=True),
        ),
    ]
