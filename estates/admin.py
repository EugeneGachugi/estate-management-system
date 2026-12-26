from django.contrib import admin

from .models import Zone, Estate, Block, HouseUnit

admin.site.register([Zone, Estate, Block, HouseUnit])
