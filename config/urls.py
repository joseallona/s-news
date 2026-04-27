from django.contrib import admin
from django.urls import path

admin.site.site_header = 's-news'
admin.site.site_title = 's-news'
admin.site.index_title = 'Panel de Control'

urlpatterns = [
    path('admin/', admin.site.urls),
]
