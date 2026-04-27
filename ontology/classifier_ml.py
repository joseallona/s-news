"""ML-based article classifier (drop-in replacement for `categorize.classify_article`).

Loads a fine-tuned DistilBETO (or any HF sequence-classification model) once per process,
predicts a category in ~30-50ms on CPU. Falls back to LLM classification if the model
artifacts aren't present, so this module is safe to wire in before training is done.
"""
import json
import logging
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

# Default location relative to BASE_DIR; can be overridden via settings.CLASSIFIER_MODEL_PATH
_DEFAULT_PATH = 'training/models/distilbeto_energia_v1'

_pipeline = None
_label_map: dict | None = None


def _model_path() -> Path:
    raw = getattr(settings, 'CLASSIFIER_MODEL_PATH', None) or _DEFAULT_PATH
    p = Path(raw)
    if not p.is_absolute():
        p = Path(settings.BASE_DIR) / p
    return p


def _load():
    global _pipeline, _label_map
    if _pipeline is not None:
        return _pipeline

    path = _model_path()
    if not (path / 'config.json').exists():
        logger.info("ML classifier artifacts not found at %s — will fall back to LLM", path)
        return None

    try:
        import torch
        from transformers import AutoTokenizer, AutoModelForSequenceClassification, pipeline
    except ImportError:
        logger.warning("transformers not installed — ML classifier disabled")
        return None

    tokenizer = AutoTokenizer.from_pretrained(str(path))
    model = AutoModelForSequenceClassification.from_pretrained(str(path))
    device = 0 if torch.cuda.is_available() else -1
    _pipeline = pipeline(
        'text-classification',
        model=model,
        tokenizer=tokenizer,
        device=device,
        truncation=True,
        max_length=512,
        top_k=1,
    )
    label_map_file = path / 'label_map.json'
    if label_map_file.exists():
        _label_map = json.loads(label_map_file.read_text())
    logger.info("ML classifier loaded from %s", path)
    return _pipeline


def predict(text: str) -> str | None:
    """Return the predicted category name, or None if the ML model isn't available."""
    pipe = _load()
    if pipe is None:
        return None
    out = pipe(text)
    # `top_k=1` returns [[{label, score}]]
    if isinstance(out, list) and out and isinstance(out[0], list):
        return out[0][0]['label']
    if isinstance(out, list) and out:
        return out[0]['label']
    return None


def classify_article(article_id: int) -> str:
    """Drop-in replacement for ontology.categorize.classify_article.
    Uses the ML model when available, falls back to LLM-based classification."""
    from apps.articles.models import Article

    article = Article.objects.select_related('topic').get(pk=article_id)
    text_parts = [article.title]
    if article.summary:
        text_parts.append(article.summary)
    text_parts.append((article.content_original or '')[:1500])
    text = ' '.join(p.strip() for p in text_parts if p)

    label = predict(text)
    if label:
        Article.objects.filter(pk=article_id).update(category=label)
        return label

    # Fallback: LLM-based classification
    from ontology import categorize
    return categorize.classify_article(article_id)
