from django.urls import path

from . import views

urlpatterns = [
    path("admin/kit", views.AdminKitList.as_view()),
    path("admin/kit/<int:pk>", views.AdminKitDetail.as_view()),
    path("admin/kit/<int:pk>/issue", views.AdminKitIssue.as_view()),
    path("admin/kit/<int:pk>/return", views.AdminKitReturn.as_view()),
]
