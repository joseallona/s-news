import logging
import random
from django.utils import timezone

logger = logging.getLogger(__name__)

MAX_FAILURES = 5


class ProxyMiddleware:
    """Round-robin proxy rotation with failure tracking against the Proxy model."""

    def __init__(self):
        self.proxies = []
        self._index = 0

    @classmethod
    def from_crawler(cls, crawler):
        mw = cls()
        mw._load()
        return mw

    def _load(self):
        from apps.sources.models import Proxy
        self.proxies = list(
            Proxy.objects.filter(active=True, fail_count__lt=MAX_FAILURES)
            .values('id', 'protocol', 'address')
        )
        random.shuffle(self.proxies)
        if self.proxies:
            logger.info("ProxyMiddleware: loaded %d proxies", len(self.proxies))
        else:
            logger.info("ProxyMiddleware: no active proxies, requests will use direct connection")

    def process_request(self, request, spider):
        if not self.proxies or 'proxy' in request.meta:
            return
        proxy = self.proxies[self._index % len(self.proxies)]
        self._index += 1
        request.meta['proxy'] = f"{proxy['protocol']}://{proxy['address']}"
        request.meta['proxy_id'] = proxy['id']

    def process_response(self, request, response, spider):
        if response.status in (403, 407, 429) and 'proxy_id' in request.meta:
            self._record_failure(request.meta['proxy_id'])
        return response

    def process_exception(self, request, exception, spider):
        if 'proxy_id' in request.meta:
            self._record_failure(request.meta['proxy_id'])

    def _record_failure(self, proxy_id):
        from apps.sources.models import Proxy
        proxy = Proxy.objects.filter(pk=proxy_id).first()
        if not proxy:
            return
        proxy.fail_count += 1
        proxy.last_used_at = timezone.now()
        if proxy.fail_count >= MAX_FAILURES:
            proxy.active = False
            logger.warning("Proxy %s deactivated after %d failures", proxy.address, proxy.fail_count)
        proxy.save(update_fields=['fail_count', 'active', 'last_used_at'])
        # Remove from in-memory list
        self.proxies = [p for p in self.proxies if p['id'] != proxy_id]
