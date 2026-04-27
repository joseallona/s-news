from fastapi import APIRouter, Depends, HTTPException

from api.auth import require_api_key
from api.schemas import TopicOut

router = APIRouter()


def _categories_with_counts(topic):
    """Return the topic's categories enriched with live article counts."""
    from apps.articles.models import Article
    from django.db.models import Count

    counts = dict(
        Article.objects
        .filter(topic=topic, status=Article.Status.PUBLISHED)
        .exclude(category='')
        .values_list('category')
        .annotate(n=Count('id'))
        .values_list('category', 'n')
    )
    return [
        {**c, 'count': counts.get(c['name'], 0)}
        for c in (topic.categories or [])
    ]


@router.get('', response_model=list[TopicOut])
def list_topics(_key=Depends(require_api_key)):
    from apps.topics.models import Topic
    from apps.articles.models import Article

    topics = Topic.objects.filter(active=True).order_by('name')
    return [
        TopicOut(
            id=t.id,
            name=t.name,
            description=t.description,
            article_count=Article.objects.filter(
                topic=t, status=Article.Status.PUBLISHED
            ).count(),
            categories=_categories_with_counts(t),
        )
        for t in topics
    ]


@router.get('/{topic_id}', response_model=TopicOut)
def get_topic(topic_id: int, _key=Depends(require_api_key)):
    from apps.topics.models import Topic
    from apps.articles.models import Article

    try:
        t = Topic.objects.get(pk=topic_id, active=True)
    except Topic.DoesNotExist:
        raise HTTPException(status_code=404, detail='Topic not found')

    return TopicOut(
        id=t.id,
        name=t.name,
        description=t.description,
        article_count=Article.objects.filter(
            topic=t, status=Article.Status.PUBLISHED
        ).count(),
        categories=_categories_with_counts(t),
    )
