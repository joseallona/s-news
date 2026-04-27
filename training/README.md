# Classifier training

Fine-tune a small Spanish text classifier (DistilBETO, 67M params) to replace the LLM-based article categorizer. ~30-50ms per article on CPU vs. 2-3s for the LLM.

## Workflow

### 1. Generate the topic taxonomy (one-time per topic)

In the Django admin: **Topics → select topic → action "Regenerar categorías (async)"**. This calls the LLM once on a sample of 80 articles and stores 6-10 audience-friendly categories on `Topic.categories`.

### 2. Classify all articles (LLM-based, slow but one-time)

After taxonomy generation runs, every published article in that topic will be queued for `classify_article_task`. This produces *silver* labels using the LLM (`qwen2.5:7b`).

Wait until the queue drains. Verify counts:

```bash
docker compose exec web python manage.py shell -c "
from apps.articles.models import Article
qs = Article.objects.filter(status='published')
print('classified:', qs.exclude(category='').count(), '/', qs.count())
"
```

### 3. Hand-correct a sample (recommended, big quality lift)

Pick 100-150 random articles, especially low-confidence ones, and verify/fix their `category` in the admin. These are *gold* labels and disproportionately help the trained model on edge cases.

### 4. Export the labeled corpus

```bash
docker compose exec web python manage.py export_classifier_corpus \
    --topic Energía \
    --out training/data/corpus_energia_v1.jsonl
```

Reports per-label counts. If any label has < 10 examples, consider merging it into a sibling or the `Otros` bucket before training.

### 5. Train the classifier

**Option A — Local (M-series Mac, ~30-45 min)**:

```bash
cd training
pip install -r requirements.txt
python train_classifier.py \
    --corpus data/corpus_energia_v1.jsonl \
    --model-out models/distilbeto_energia_v1 \
    --epochs 3
```

**Option B — Free Colab (~7 min total)**:

1. Upload `training/data/corpus_energia_v1.jsonl` to Colab (or push to a private gist and `wget` it).
2. In a new GPU-runtime notebook, run:

   ```python
   !pip install -q transformers datasets accelerate scikit-learn sentencepiece
   !python train_classifier.py --corpus corpus_energia_v1.jsonl --model-out distilbeto_energia_v1 --epochs 3
   ```

3. Zip and download `distilbeto_energia_v1/`.
4. Extract into `training/models/` locally.

### 6. Wire it into the pipeline

The inference module `ontology/classifier_ml.py` auto-detects the trained model at `training/models/distilbeto_energia_v1/` and uses it when available, falling back to the LLM otherwise.

To switch the Celery task to the ML classifier, update `tasks/categorize.py::classify_article_task` to import from `ontology.classifier_ml` instead of `ontology.categorize`. Once you trust the ML model on backfilled articles, the classification step becomes fast enough to do inline (no Celery queue needed).

### 7. Iterate (active learning)

After deploying, surface low-confidence predictions in the admin (e.g. softmax max < 0.6). Hand-correct those — they become new gold labels. Retrain monthly or when ~100 corrections accumulate.

## Files

- `train_classifier.py` — HuggingFace Trainer fine-tuning. Stratified 80/10/10 split, F1-macro best-checkpoint selection, per-label test metrics, confusion matrix saved to `eval_metrics.json`.
- `requirements.txt` — separate from the backend so production images stay slim.
- `data/` — JSONL corpora (gitignored — large, regeneratable).
- `models/` — saved model artifacts (gitignored — large; commit metadata only via Hugging Face Hub if you want versioning).
- `configs/` — optional hyperparameter configs.

## Notes

- **Don't commit model weights**. They're large (~270MB) and regeneratable. Store them on Hugging Face Hub (free, supports private repos) or S3 if you need versioning.
- **Tokenizer max_length is 512**. The export script writes `title + summary + first 250 words`. Most signal is in the lede; truncating the rest is fine.
- **Class imbalance**: stratified split + `f1_macro` for best-model selection helps. If your "Otros" bucket dominates, consider downsampling or weighted loss.
