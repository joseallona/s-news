import logging

from celery import shared_task

logger = logging.getLogger(__name__)


def _set_status(topic_id, status, error=''):
    from apps.topics.models import Topic
    Topic.objects.filter(pk=topic_id).update(
        discovery_status=status,
        discovery_error=error,
    )


@shared_task
def generate_ontology_and_discover(topic_id: int) -> None:
    from apps.topics.models import Topic
    from apps.sources.models import Source
    from ontology import generator
    from ontology.source_discovery import discover

    try:
        topic = Topic.objects.get(pk=topic_id)
    except Topic.DoesNotExist:
        logger.error("Topic %d not found for discovery", topic_id)
        return

    # Step 1 — generate ontology (LLM)
    _set_status(topic_id, Topic.DiscoveryStatus.GENERATING)
    logger.info("Generating ontology for topic '%s'", topic.name)
    try:
        topic.ontology = generator.generate(topic.description)
        updated = Topic.objects.filter(pk=topic_id).update(ontology=topic.ontology)
        if not updated:
            logger.warning("Topic %d deleted during ontology generation — aborting", topic_id)
            return
    except RuntimeError as exc:
        logger.error("Ontology generation failed for topic %d: %s", topic_id, exc)
        _set_status(topic_id, Topic.DiscoveryStatus.FAILED, error=str(exc))
        return

    # Step 2 — discover sources (deterministic, no LLM)
    _set_status(topic_id, Topic.DiscoveryStatus.DISCOVERING)
    logger.info("Discovering sources for topic '%s' (deterministic)", topic.name)

    existing_domains = set(
        Source.objects.filter(topic=topic).values_list('url', flat=True)
    )

    try:
        suggestions = discover(
            topic.ontology,
            focus_country=topic.focus_country,
            existing_domains=existing_domains,
        )
    except Exception as exc:
        logger.warning("Source discovery failed for topic %d: %s", topic_id, exc)
        _set_status(topic_id, Topic.DiscoveryStatus.FAILED, error=str(exc))
        return

    if not Topic.objects.filter(pk=topic_id).exists():
        logger.warning("Topic %d deleted before sources could be saved — aborting", topic_id)
        return

    created = 0
    attached = 0
    created_inactive = 0
    for item in suggestions:
        reachable = item.get('reachable', True)
        source, was_created = Source.objects.get_or_create(
            url=item['url'],
            defaults={
                'name': item['name'],
                'active': reachable,
                'country': item.get('country', ''),
                'scrape_config': {},
                'discovery_note': item.get('discovery_note', ''),
            },
        )
        # Always attach the source to this topic (M2M — multiple topics can share a source)
        if not source.topics.filter(pk=topic_id).exists():
            source.topics.add(topic)
            attached += 1
        if was_created:
            created += 1
            if not reachable:
                created_inactive += 1

    _set_status(topic_id, Topic.DiscoveryStatus.COMPLETED)
    logger.info(
        "Topic '%s': ontology generated + %d source(s) discovered "
        "(%d new, %d inactive, %d attached to this topic)",
        topic.name, len(suggestions), created, created_inactive, attached,
    )
