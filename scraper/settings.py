import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')

import django
django.setup()

BOT_NAME = 'snews'
SPIDER_MODULES = ['scraper.spiders']

# Polite crawling
ROBOTSTXT_OBEY = True
DOWNLOAD_DELAY = 2
RANDOMIZE_DOWNLOAD_DELAY = True
CONCURRENT_REQUESTS = 4
CONCURRENT_REQUESTS_PER_DOMAIN = 1
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 1
AUTOTHROTTLE_MAX_DELAY = 10

USER_AGENT = (
    'Mozilla/5.0 (compatible; snews/1.0; +https://github.com/snews)'
)

# Pipelines — order matters: relevance must run before storage
ITEM_PIPELINES = {
    'scraper.pipelines.relevance.RelevancePipeline': 200,
    'scraper.pipelines.storage.StoragePipeline': 300,
}

DOWNLOADER_MIDDLEWARES = {
    'scraper.middlewares.proxy.ProxyMiddleware': 350,
}

# Logging
LOG_LEVEL = 'INFO'

# Don't follow redirects for non-article pages
REDIRECT_MAX_TIMES = 3

DEFAULT_REQUEST_HEADERS = {
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
}
