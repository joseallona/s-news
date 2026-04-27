from django.db import models
from pgvector.django import VectorField


class Article(models.Model):
    class Status(models.TextChoices):
        PENDING_REVIEW = 'pending_review', 'Pending Review'
        PUBLISHED = 'published', 'Published'
        DUPLICATE = 'duplicate', 'Duplicate'
        REJECTED = 'rejected', 'Rejected'

    class RewriteStatus(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PROCESSING = 'processing', 'Processing'
        APPROVED = 'approved', 'Approved'
        FAILED = 'failed', 'Failed'
        SKIPPED = 'skipped', 'Skipped'

    # Identity
    url = models.URLField(max_length=2048)
    url_hash = models.CharField(max_length=64, unique=True, db_index=True)
    canonical_url = models.URLField(max_length=2048, blank=True)

    # Content
    title = models.CharField(max_length=512)
    title_rewritten = models.CharField(max_length=512, blank=True)  # legacy / active default
    content_original = models.TextField()
    content_markdown = models.TextField(blank=True, help_text="Original content with heading structure preserved (Markdown)")
    content_rewritten = models.TextField(blank=True)  # legacy / active default
    summary = models.TextField(blank=True)

    # Bias variants
    title_rewritten_neutral   = models.CharField(max_length=512, blank=True)
    title_rewritten_left      = models.CharField(max_length=512, blank=True)
    title_rewritten_center    = models.CharField(max_length=512, blank=True)
    title_rewritten_right     = models.CharField(max_length=512, blank=True)
    content_rewritten_neutral = models.TextField(blank=True)
    content_rewritten_left    = models.TextField(blank=True)
    content_rewritten_center  = models.TextField(blank=True)
    content_rewritten_right   = models.TextField(blank=True)

    # Rich metadata
    author = models.CharField(max_length=300, blank=True)
    section = models.CharField(max_length=200, blank=True)
    category = models.CharField(max_length=80, blank=True, db_index=True, help_text="Auto-classified bucket from Topic.categories")
    tags = models.JSONField(default=list, blank=True)
    images = models.JSONField(default=list, blank=True, help_text="[{url, alt, caption}]")
    main_image = models.URLField(max_length=2048, blank=True)
    word_count = models.IntegerField(default=0)

    # Timestamps
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    scraped_at = models.DateTimeField(auto_now_add=True)

    # Relations
    source = models.ForeignKey('sources.Source', on_delete=models.CASCADE, related_name='articles')
    topic = models.ForeignKey('topics.Topic', on_delete=models.CASCADE, related_name='articles')

    # Pinning
    pin_order = models.PositiveIntegerField(null=True, blank=True, db_index=True, help_text="Manual sort order. Lower = higher. Pinned articles appear first.")
    pinned_until = models.DateTimeField(null=True, blank=True, help_text="Pin expires at this time. Blank = permanent pin.")

    # Relevance
    relevance_score = models.FloatField(default=0.0, db_index=True)
    geo_relevant = models.BooleanField(default=False, help_text="Article content mentions the topic's focus country")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_REVIEW, db_index=True)

    # Deduplication
    minhash_signature = models.BinaryField(null=True, blank=True)
    embedding = VectorField(dimensions=384, null=True, blank=True)
    canonical = models.ForeignKey(
        'self', null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='duplicates',
        help_text="Points to the first-seen version if this is a duplicate"
    )

    # Rewriting
    rewrite_status = models.CharField(max_length=20, choices=RewriteStatus.choices, default=RewriteStatus.PENDING)
    rewrite_score = models.FloatField(null=True, blank=True)
    rewrite_verified = models.BooleanField(default=False)
    rewrite_diff_json = models.JSONField(null=True, blank=True)

    @property
    def reading_time(self):
        """Estimated reading time in minutes."""
        return max(1, round(self.word_count / 200))

    def __str__(self):
        return self.title

    class Meta:
        ordering = ['-published_at']
        indexes = [
            models.Index(fields=['status', 'topic']),
            models.Index(fields=['rewrite_status']),
        ]
