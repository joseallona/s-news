from ontology import scorer
from apps.articles.models import Article


class RelevancePipeline:
    def process_item(self, item, spider):
        text = f"{item['title']} {item['content']}"
        base_score = scorer.score(text, item.get('ontology', {}), title=item.get('title', ''))

        focus_country = item.get('focus_country', '')
        source_country = item.get('source_country', '')
        international_pct = item.get('international_pct', 100)

        is_geo = scorer.geo_relevant(text, focus_country)
        final_score = scorer.apply_country_weight(
            base_score, source_country, focus_country, is_geo, international_pct
        )

        item['relevance_score'] = final_score
        item['geo_relevant'] = is_geo
        item['status'] = Article.Status.PUBLISHED
        return item
