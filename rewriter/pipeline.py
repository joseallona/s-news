import logging
from rewriter import extractor, rewrite as rewriter, verifier
from rewriter.rewrite import VALID_BIASES

logger = logging.getLogger(__name__)


def run(article_id: int) -> None:
    """Generate all 4 bias variants of an article. Verification uses the neutral version."""
    from apps.articles.models import Article

    try:
        article = Article.objects.get(pk=article_id)
    except Article.DoesNotExist:
        logger.warning("Article %d not found for rewriting", article_id)
        return

    Article.objects.filter(pk=article_id).update(
        rewrite_status=Article.RewriteStatus.PROCESSING
    )

    extracted = extractor.extract(article.content_original)

    variants: dict[str, dict[str, str]] = {}
    try:
        for bias in VALID_BIASES:
            content = rewriter.generate(
                content=article.content_original,
                entities=extracted['entities'],
                numbers=extracted['numbers'],
                quotes=extracted['quotes'],
                bias=bias,
            )
            title = rewriter.generate_title(
                article.title, source_name=article.source.name, bias=bias,
            )
            variants[bias] = {'content': content, 'title': title}
    except RuntimeError as exc:
        logger.error("Rewrite generation failed for article %d: %s", article_id, exc)
        Article.objects.filter(pk=article_id).update(
            rewrite_status=Article.RewriteStatus.FAILED,
            rewrite_diff_json={'error': str(exc)},
        )
        return

    # Verification runs against the neutral variant only — bias variants are by definition slanted
    neutral = variants['neutral']
    passed, diff = verifier.run(
        original=article.content_original,
        rewritten=neutral['content'],
        entities=extracted['entities'],
        quotes=extracted['quotes'],
    )
    score = diff.get('similarity', {}).get('score') if not passed else verifier.similarity(
        article.content_original, neutral['content']
    )

    update = {
        # Legacy fields default to the neutral variant
        'content_rewritten': neutral['content'],
        'title_rewritten':   neutral['title'],
        'rewrite_score': score,
        'rewrite_verified': passed,
        'rewrite_diff_json': diff or None,
        'rewrite_status': (
            Article.RewriteStatus.APPROVED if passed else Article.RewriteStatus.FAILED
        ),
    }
    for bias, v in variants.items():
        update[f'content_rewritten_{bias}'] = v['content']
        update[f'title_rewritten_{bias}']   = v['title']

    Article.objects.filter(pk=article_id).update(**update)

    if passed:
        logger.info("Article %d rewritten (4 biases) and verified (score=%.2f)", article_id, score or 0)
    else:
        logger.warning("Article %d rewrite failed verification: %s", article_id, diff)
