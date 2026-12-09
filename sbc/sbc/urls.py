"""
URL configuration for sbc project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView
from django.conf import settings
from django.conf.urls.static import static
from sbc.operations.CRUD_products import add_product, display_products
from sbc.operations.checkout import checkout
from sbc.operations.orders import orders

urlpatterns = [
    path('admin/', admin.site.urls),
    path('products/add/', add_product, name='add_product'),
    path('products/', display_products, name='product_display'),
    path('checkout/', checkout, name='checkout'),
    path('orders/', orders, name='orders'),
    path('', RedirectView.as_view(url='/products/')),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
