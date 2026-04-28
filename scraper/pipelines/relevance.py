from ontology import scorer
from apps.articles.models import Article


class RelevancePipeline:
    """Pick the best-scoring topic for the article from the source's candidate topics.

    Each candidate is scored independently against its own ontology and country
    settings. The highest geo-weighted score wins.
    """

    def process_item(self, item, spider):
        text = f"{item['title']} {item['content']}"
        title = item.get('title', '')
        source_country = item.get('source_country', '')
        candidates = item.get('candidate_topics') or []

        best = None
        for cand in candidates:
            base = scorer.score(text, cand.get('ontology', {}), title=title)
            focus = cand.get('focus_country', '')
            is_geo = scorer.geo_relevant(text, focus)
            final = scorer.apply_country_weight(
                base, source_country, focus, is_geo,
                cand.get('international_pct', 100),
            )
            if best is None or final > best['score']:
                best = {'topic_id': cand['topic_id'], 'score': final, 'is_geo': is_geo}

        if best is None:
            # No candidates — shouldn't reach here (spider validates), but bail safely
            return item

        item['topic_id'] = best['topic_id']
        item['relevance_score'] = best['score']
        item['geo_relevant'] = best['is_geo']
        item['status'] = Article.Status.PUBLISHED
        return item
