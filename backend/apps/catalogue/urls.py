from django.urls import path

from . import views

urlpatterns = [
    path("catalogue", views.CatalogueView.as_view()),
    path("admin/catalogue/categories", views.AdminCategoryList.as_view()),
    path("admin/catalogue/categories/<int:pk>", views.AdminCategoryDetail.as_view()),
    path("admin/catalogue/brands", views.AdminBrandList.as_view()),
    path("admin/catalogue/brands/<int:pk>", views.AdminBrandDetail.as_view()),
    path("admin/catalogue/models", views.AdminDeviceModelList.as_view()),
    path("admin/catalogue/models/<int:pk>", views.AdminDeviceModelDetail.as_view()),
    path("admin/catalogue/conditions", views.AdminConditionList.as_view()),
    path("admin/catalogue/conditions/<int:pk>", views.AdminConditionDetail.as_view()),
    path("admin/price-lists", views.AdminPriceListList.as_view()),
    path("admin/price-lists/<int:pk>", views.AdminPriceListDetail.as_view()),
    path("admin/price-lists/<int:pk>/prices", views.AdminPriceListPrices.as_view()),
    path("admin/price-lists/<int:pk>/publish", views.AdminPriceListPublish.as_view()),
]
