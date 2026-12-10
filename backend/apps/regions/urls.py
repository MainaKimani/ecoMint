from django.urls import path

from . import views

urlpatterns = [
    path("regions/lookup", views.RegionLookupView.as_view()),
    path("regions/interest", views.AreaInterestView.as_view()),
    path("admin/regions", views.AdminRegionList.as_view()),
    path("admin/regions/<int:pk>", views.AdminRegionDetail.as_view()),
]
