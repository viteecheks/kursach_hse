from django.contrib import admin
from django.urls import path

from apps.catalog.views import index

urlpatterns = [path("", index), path("admin/", admin.site.urls)]
