import os

# Django must be set up before any model imports
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')
import django
django.setup()

from fastapi import FastAPI
from api.routes import articles, topics

app = FastAPI(
    title='s-news API',
    description='News aggregation API for WordPress plugin integration',
    version='1.0.0',
)

app.include_router(articles.router, prefix='/articles', tags=['Articles'])
app.include_router(topics.router, prefix='/topics', tags=['Topics'])


@app.get('/health', tags=['Health'])
def health():
    return {'status': 'ok'}
