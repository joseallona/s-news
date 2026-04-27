import hashlib
import secrets

from django.db import models


class ScrapeJob(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        RUNNING = 'running', 'Running'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'

    source = models.ForeignKey('sources.Source', on_delete=models.CASCADE, related_name='jobs')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    articles_found = models.IntegerField(default=0)
    duplicates_found = models.IntegerField(default=0)
    errors = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.source} — {self.status} ({self.created_at:%Y-%m-%d %H:%M})"

    class Meta:
        ordering = ['-created_at']


class APIKey(models.Model):
    name = models.CharField(max_length=200, help_text="e.g. 'WordPress site - example.com'")
    key_hash = models.CharField(max_length=64, unique=True, editable=False)
    active = models.BooleanField(default=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @classmethod
    def generate(cls, name: str) -> tuple['APIKey', str]:
        """Creates a new key. Returns (instance, raw_key). Raw key is shown once, never stored."""
        raw_key = secrets.token_urlsafe(32)
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        instance = cls.objects.create(name=name, key_hash=key_hash)
        return instance, raw_key

    @classmethod
    def verify(cls, raw_key: str) -> 'APIKey | None':
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        return cls.objects.filter(key_hash=key_hash, active=True).first()

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['-created_at']
