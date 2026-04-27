"""Fine-tune DistilBETO (Spanish DistilBERT) as a single-label article classifier.

Designed to run either locally (slow, CPU/MPS) or in a Colab/Kaggle notebook (fast, GPU).
Reads a JSONL corpus exported via `manage.py export_classifier_corpus`.

Usage:
    python train_classifier.py \\
        --corpus data/corpus_v1.jsonl \\
        --model-out models/distilbeto_energia_v1 \\
        --epochs 3 --batch-size 16

Output (saved to --model-out):
    config.json, pytorch_model.bin, tokenizer.json, label_map.json,
    eval_metrics.json (test split metrics)
"""
import argparse
import json
import random
from pathlib import Path

import numpy as np


def set_seed(seed: int = 42):
    random.seed(seed)
    np.random.seed(seed)
    try:
        import torch
        torch.manual_seed(seed)
    except ImportError:
        pass


def load_corpus(path: Path) -> list[dict]:
    examples = []
    with path.open(encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            ex = json.loads(line)
            if not ex.get('label'):
                continue
            examples.append(ex)
    return examples


def stratified_split(examples: list[dict], val_frac=0.1, test_frac=0.1, seed=42):
    """Per-label stratified split. Tiny labels go entirely to train."""
    rng = random.Random(seed)
    by_label: dict = {}
    for ex in examples:
        by_label.setdefault(ex['label'], []).append(ex)

    train, val, test = [], [], []
    for label, items in by_label.items():
        rng.shuffle(items)
        n = len(items)
        if n < 5:
            train.extend(items)
            continue
        n_test = max(1, int(round(n * test_frac)))
        n_val  = max(1, int(round(n * val_frac)))
        test.extend(items[:n_test])
        val.extend(items[n_test:n_test + n_val])
        train.extend(items[n_test + n_val:])
    return train, val, test


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--corpus', type=Path, required=True)
    p.add_argument('--model-out', type=Path, required=True)
    p.add_argument('--base-model', default='CenIA/distillbert-base-spanish-uncased')
    p.add_argument('--epochs', type=int, default=3)
    p.add_argument('--batch-size', type=int, default=16)
    p.add_argument('--learning-rate', type=float, default=5e-5)
    p.add_argument('--max-length', type=int, default=512)
    p.add_argument('--seed', type=int, default=42)
    args = p.parse_args()

    set_seed(args.seed)

    # Lazy imports — heavy deps not needed for CLI parsing
    import torch
    from datasets import Dataset
    from transformers import (
        AutoTokenizer, AutoModelForSequenceClassification,
        TrainingArguments, Trainer, DataCollatorWithPadding,
    )
    from sklearn.metrics import (
        accuracy_score, f1_score, precision_recall_fscore_support, confusion_matrix,
    )

    examples = load_corpus(args.corpus)
    if len(examples) < 30:
        raise SystemExit(f'Need at least 30 labeled examples; got {len(examples)}')

    # Build label map from observed labels (sorted for determinism)
    labels = sorted({ex['label'] for ex in examples})
    label2id = {l: i for i, l in enumerate(labels)}
    id2label = {i: l for l, i in label2id.items()}

    train, val, test = stratified_split(examples, seed=args.seed)
    print(f'Corpus: {len(examples)} total — train={len(train)}, val={len(val)}, test={len(test)}')
    print(f'Labels ({len(labels)}): {labels}')

    def to_dataset(rows):
        return Dataset.from_dict({
            'text':  [r['text']               for r in rows],
            'label': [label2id[r['label']]    for r in rows],
        })

    train_ds, val_ds, test_ds = to_dataset(train), to_dataset(val), to_dataset(test)

    tokenizer = AutoTokenizer.from_pretrained(args.base_model)

    def tokenize(batch):
        return tokenizer(batch['text'], truncation=True, max_length=args.max_length)

    train_ds = train_ds.map(tokenize, batched=True)
    val_ds   = val_ds.map(tokenize, batched=True)
    test_ds  = test_ds.map(tokenize, batched=True)

    model = AutoModelForSequenceClassification.from_pretrained(
        args.base_model, num_labels=len(labels), label2id=label2id, id2label=id2label,
    )

    def compute_metrics(eval_pred):
        logits, lbl = eval_pred
        preds = np.argmax(logits, axis=-1)
        return {
            'accuracy': accuracy_score(lbl, preds),
            'f1_macro': f1_score(lbl, preds, average='macro'),
            'f1_weighted': f1_score(lbl, preds, average='weighted'),
        }

    args.model_out.mkdir(parents=True, exist_ok=True)

    training_args = TrainingArguments(
        output_dir=str(args.model_out / 'checkpoints'),
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        eval_strategy='epoch',
        save_strategy='epoch',
        load_best_model_at_end=True,
        metric_for_best_model='f1_macro',
        greater_is_better=True,
        logging_steps=20,
        report_to='none',
        seed=args.seed,
        fp16=torch.cuda.is_available(),
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        eval_dataset=val_ds,
        tokenizer=tokenizer,
        data_collator=DataCollatorWithPadding(tokenizer=tokenizer),
        compute_metrics=compute_metrics,
    )

    trainer.train()

    # Final test eval
    test_metrics = trainer.evaluate(test_ds)
    print('TEST METRICS:', test_metrics)

    test_preds = np.argmax(trainer.predict(test_ds).predictions, axis=-1)
    test_lbl = [ex['label'] for ex in test]
    test_pred_labels = [id2label[p] for p in test_preds]
    cm = confusion_matrix(test_lbl, test_pred_labels, labels=labels)
    prfs = precision_recall_fscore_support(test_lbl, test_pred_labels, labels=labels)

    # Save model + label map + metrics
    trainer.save_model(str(args.model_out))
    tokenizer.save_pretrained(str(args.model_out))
    (args.model_out / 'label_map.json').write_text(
        json.dumps({'label2id': label2id, 'id2label': id2label}, ensure_ascii=False, indent=2),
    )
    (args.model_out / 'eval_metrics.json').write_text(json.dumps({
        'test_metrics': {k: float(v) for k, v in test_metrics.items() if isinstance(v, (int, float))},
        'per_label': {
            label: {
                'precision': float(prfs[0][i]),
                'recall':    float(prfs[1][i]),
                'f1':        float(prfs[2][i]),
                'support':   int(prfs[3][i]),
            }
            for i, label in enumerate(labels)
        },
        'confusion_matrix': cm.tolist(),
    }, ensure_ascii=False, indent=2))

    print(f'\nSaved model to {args.model_out}')
    print('Per-label F1 on test split:')
    for i, label in enumerate(labels):
        print(f'  {label:<30} f1={prfs[2][i]:.3f}  support={prfs[3][i]}')


if __name__ == '__main__':
    main()
