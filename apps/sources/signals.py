import json
import logging

from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

logger = logging.getLogger(__name__)


@receiver(post_save, sender='sources.Source')
def sync_periodic_task(sender, instance, created, **kwargs):
    try:
        from django_celery_beat.models import IntervalSchedule, PeriodicTask

        schedule, _ = IntervalSchedule.objects.get_or_create(
            every=instance.scrape_interval,
            period=IntervalSchedule.MINUTES,
        )
        task_name = f"scrape_source_{instance.id}"

        if instance.active:
            PeriodicTask.objects.update_or_create(
                name=task_name,
                defaults={
                    'task': 'tasks.scrape.scrape_source',
                    'interval': schedule,
                    'kwargs': json.dumps({'source_id': instance.id}),
                    'enabled': True,
                },
            )
        else:
            PeriodicTask.objects.filter(name=task_name).update(enabled=False)

    except Exception as exc:
        logger.warning("Could not sync periodic task for source %d: %s", instance.id, exc)

    # First activation: scrape immediately if no jobs exist yet
    if instance.active and not instance.jobs.exists():
        try:
            from tasks.scrape import scrape_source
            scrape_source.delay(instance.id)
            logger.info("First activation of source '%s' — immediate scrape queued", instance.name)
        except Exception as exc:
            logger.warning("Could not queue immediate scrape for source %d: %s", instance.id, exc)


@receiver(pre_delete, sender='sources.Source')
def delete_periodic_task(sender, instance, **kwargs):
    try:
        from django_celery_beat.models import PeriodicTask
        PeriodicTask.objects.filter(name=f"scrape_source_{instance.id}").delete()
    except Exception as exc:
        logger.warning("Could not delete periodic task for source %d: %s", instance.id, exc)
