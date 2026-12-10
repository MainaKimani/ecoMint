from django.urls import path

from . import views

urlpatterns = [
    path("admin/riders/<int:rider_id>/rate-agreements", views.AdminRiderRateAgreements.as_view()),
    path("admin/rate-agreements/<int:pk>", views.AdminRateAgreementDetail.as_view()),
]
