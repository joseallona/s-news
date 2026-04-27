import logging

from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

logger = logging.getLogger(__name__)


@receiver(post_save, sender='topics.Topic')
def on_topic_created(sender, instance, created, **kwargs):
    if not created or not instance.description:
        return

    try:
        from apps.topics.models import Topic
        Topic.objects.filter(pk=instance.pk).update(
            discovery_status=Topic.DiscoveryStatus.PENDING,
            discovery_error='',
        )
        from tasks.discover import generate_ontology_and_discover
        generate_ontology_and_discover.delay(instance.id)
        logger.info("Queued ontology + source discovery for topic '%s'", instance.name)
    except Exception as exc:
        logger.warning("Could not queue discovery for topic %d: %s", instance.id, exc)


@receiver(pre_delete, sender='topics.Topic')
def stop_topic_tasks(sender, instance, **kwargs):
    """Purge queued tasks and mark pending rewrites as skipped before topic deletion."""
    try:
        from celery import current_app
        from apps.articles.models import Article

        current_app.control.purge()

        skipped = Article.objects.filter(
            topic=instance,
            rewrite_status__in=[Article.RewriteStatus.PENDING, Article.RewriteStatus.PROCESSING],
        ).update(rewrite_status=Article.RewriteStatus.SKIPPED)

        logger.info(
            "Topic '%s': queues purged, %d pending rewrite(s) skipped before deletion",
            instance.name, skipped,
        )
    except Exception as exc:
        logger.warning("Task cleanup failed for topic '%s': %s", instance.name, exc)


@receiver(pre_delete, sender='topics.Topic')
def cleanup_topic_lsh(sender, instance, **kwargs):
    """Remove all MinHash LSH entries for this topic's articles before cascade deletion."""
    try:
        from apps.articles.models import Article
        from dedup.minhash import _lsh

        url_hashes = list(
            Article.objects.filter(topic=instance)
            .exclude(minhash_signature=None)
            .values_list('url_hash', flat=True)
        )

        if not url_hashes:
            return

        lsh = _lsh()
        removed = 0
        for key in url_hashes:
            try:
                if key in lsh:
                    lsh.remove(key)
                    removed += 1
            except Exception:
                pass

        logger.info(
            "Topic '%s' deleted — removed %d/%d LSH entries",
            instance.name, removed, len(url_hashes),
        )
    except Exception as exc:
        logger.warning("LSH cleanup failed for topic '%s': %s", instance.name, exc)
