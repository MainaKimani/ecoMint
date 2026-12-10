from django.urls import path

from . import views

urlpatterns = [
    path("regions/lookup", views.RegionLookupView.as_view()),
    path("regions/interest", views.AreaInterestView.as_view()),
    path("admin/regions", views.AdminRegionList.as_view()),
    path("admin/regions/<int:pk>", views.AdminRegionDetail.as_view()),
    path("admin/regions/<int:pk>/schedules", views.AdminScheduleList.as_view()),
    path("admin/schedules/<int:pk>", views.AdminScheduleDetail.as_view()),
    path("admin/regions/<int:pk>/collection-days", views.AdminCollectionDayList.as_view()),
    path("admin/collection-days/<int:pk>", views.AdminCollectionDayDetail.as_view()),
    path("admin/regions/<int:pk>/riders", views.AdminRegionRiders.as_view()),
    path("admin/regions/<int:pk>/riders/<int:rider_id>", views.AdminRegionRiderDetail.as_view()),
]
