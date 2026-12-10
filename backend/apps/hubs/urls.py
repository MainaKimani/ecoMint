from django.urls import path

from . import views

urlpatterns = [
    path("admin/hubs", views.AdminHubListView.as_view()),
    path("admin/hubs/<int:hub_id>", views.AdminHubDetailView.as_view()),
]
