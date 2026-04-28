from django.db import models


class Source(models.Model):
    name = models.CharField(max_length=200)
    url = models.URLField(max_length=2048, unique=True)
    topics = models.ManyToManyField('topics.Topic', related_name='sources',
        help_text="Topics this source feeds. The relevance pipeline picks the best-scoring topic per article at scrape time.")
    scrape_config = models.JSONField(default=dict, blank=True, help_text="Spider config: selectors, pagination, sections to crawl")
    active = models.BooleanField(default=True)
    rewrite_enabled = models.BooleanField(default=True)
    scrape_interval = models.PositiveIntegerField(default=60, help_text="How often to scrape, in minutes")
    country = models.CharField(max_length=3, blank=True, help_text="ISO 2-letter country code of the outlet (ES, AR, MX…)")
    last_scraped_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    discovery_note = models.CharField(max_length=200, blank=True,
        help_text="Set during source discovery when the URL probe failed. Source is created as inactive; review and reactivate manually.")

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['name']


class Proxy(models.Model):
    class Protocol(models.TextChoices):
        HTTP = 'http', 'HTTP'
        HTTPS = 'https', 'HTTPS'
        SOCKS4 = 'socks4', 'SOCKS4'
        SOCKS5 = 'socks5', 'SOCKS5'

    address = models.CharField(max_length=200, unique=True)
    protocol = models.CharField(max_length=6, choices=Protocol.choices, default=Protocol.HTTP)
    active = models.BooleanField(default=True)
    fail_count = models.IntegerField(default=0)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.protocol}://{self.address}"

    class Meta:
        verbose_name_plural = 'proxies'
        ordering = ['fail_count', '-last_used_at']
